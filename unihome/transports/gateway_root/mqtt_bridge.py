# ruff: noqa: E402, F401, F811, F821, F822
"""Bridge the rooted gateway's internal MQTT to the UniHome bus + Transport.

:class:`MqttBridge` subscribes to the in-gateway broker, decodes Zigbee reports
and MiBeacon BLE events (see :mod:`.converters`), publishes them on the
:class:`~unihome.core.bus.EventBus`, and keeps a device registry + prop cache.

:class:`GatewayRootTransport` is the :class:`~unihome.transports.base.Transport`
implementation: it drives the bridge and turns ``get_props`` / ``set_props`` /
``call_action`` into commands published back to the gateway, correlating the
replies that come back over the bus.

Nothing roots a device here; the gateway must already be rooted and its broker
reachable. Use :mod:`.root` / :mod:`.panel` for the (gated) rooting flow.
"""
from __future__ import annotations

from unihome._split_loader import load_split_part as _load_split_part


import asyncio
import contextlib
import logging
import os
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Set as AbstractSet
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import islice
from typing import Any

from unihome.core.bus import AVAILABILITY, DEVICES, EVENT, PROP, AvailEvent, DevicesEvent, EventBus
from unihome.core.device_classify import (
    LUMI_MOTION_MODEL_PREFIXES,
    MAINS_OCCUPANCY_MODELS,
    is_sleepy_device_info,
)
from unihome.core.native import get_native_core
from unihome.core.types import (
    ActionCall,
    DeviceInfo,
    Event,
    PropKey,
    PropValue,
    TransportKind,
)
from unihome.net.backoff import Backoff, after_session, extended_delay, stable_after
from unihome.net.engine import cancel_tasks
from unihome.net.jsonwire import dumps_bytes, loads_object
from unihome.net.mqtt import MqttError
from unihome.transports._common import (
    is_sleepy_mesh_model,
    is_strict_int,
    mark_connected,
    mark_error,
    normalize_excluded,
    should_emit_prop,
)
from unihome.transports.base import (
    AmbiguousTransportError,
    NotSupported,
    Transport,
    TransportError,
    TransportHealth,
)

from . import control as _ctl
from .converters import ble as ble_conv
from .converters import catalog as _cat_conv
from .converters import mgl03 as mgl03_conv
from .converters import zigbee as zigbee_conv
from .mqtt import AsyncMqttClient, MqttClient

_LOG = logging.getLogger(__name__)
_NC = get_native_core()
_PROP_DIFF_CACHE_CLS = _NC.PropDiffCache
_ZIGBEE_GATE_CLS = getattr(_NC, "NativeZigbeeTelemetryGate", None)
_NATIVE_PARSE_ZB = getattr(_NC, "parse_zigbee_report_py", None)

ResMap = Mapping[str, tuple[int, int]]

# gateway topics the bridge works with (XG3-style). All overridable via config.
DEFAULT_SUB_TOPICS = ("zigbee/send", "miio/report", "miio/command_ack")
DEFAULT_ZIGBEE_SEND = "zigbee/recv"
DEFAULT_MIIO_SEND = "miio/command"
CODE_TIMEOUT = -704001  # no confirmation from the gateway in time (local code)
CODE_NO_VALUE = -4001   # push-only device with no cached value yet
CODE_MESH_OFFLINE = -30013
_POLL_CACHE_TTL_S = 1.0
_MIIO_RPC_DEAD_COOLDOWN_S = 120.0
_MESH_READ_BACKOFF_S = 60.0
_MAINS_MESH_SENSOR_MODELS = MAINS_OCCUPANCY_MODELS
_GROUP_FALLBACK_CODES = frozenset({
    CODE_MESH_OFFLINE,
    -704030013,
    -4004,
    -4003,
    CODE_NO_VALUE,
    -704040002,
    CODE_TIMEOUT,
})


_LUMI_3_1_85 = _cat_conv.lumi_key("3.1.85")
_LUMI_0_3_85 = _cat_conv.lumi_key("0.3.85")
_LUMI_8_0_2008 = _cat_conv.lumi_key("8.0.2008")
_LUMI_13_1_85 = _cat_conv.lumi_key("13.1.85")
# Heartbeat-only diagnostic numeric deadbands: (deadband, force_interval_ms)
_HEARTBEAT_NUMERIC_DEADBANDS: dict[tuple[int, int], tuple[float, int]] = {
    k: v
    for k, v in (
        (_cat_conv.lumi_key("8.0.2006"), (1.0, 60_000)),   # chip temperature (°C)
        (_cat_conv.lumi_key("8.0.2007"), (3.0, 30_000)),   # Zigbee LQI
        (_cat_conv.lumi_key("8.0.2036"), (3.0, 30_000)),   # parent/RSSI diagnostic
    )
    if k is not None
}
_WS_SW1_MAP: dict[tuple[int, int], int] = {_LUMI_13_1_85: 2} if _LUMI_13_1_85 is not None else {}


def _ws_map(pairs: tuple[tuple[str, int], ...]) -> dict[tuple[int, int], int]:
    out: dict[tuple[int, int], int] = {}
    for res_name, siid in pairs:
        k = _cat_conv.lumi_key(res_name)
        if k is not None:
            out[k] = siid
    return out


_WS_SW2_MAP = _ws_map((("13.1.85", 2), ("13.2.85", 3), ("13.5.85", 4)))
_WS_B2_MAP = _ws_map((("13.1.85", 2), ("13.2.85", 3)))
_WS_B4_MAP = _ws_map((("13.1.85", 2), ("13.2.85", 3), ("13.3.85", 4), ("13.4.85", 5)))
_WS_B6_MAP = _ws_map((
    ("13.1.85", 2), ("13.2.85", 3), ("13.3.85", 4),
    ("13.4.85", 5), ("13.6.85", 6), ("13.7.85", 7),
))
_BTN_EIID: dict[str, int] = {"single": 1, "double": 2, "hold": 3}


def is_mesh_urn(urn: str) -> bool:
    """Return True when *urn* identifies a BLE Mesh device by its ``:0000c8xx`` suffix."""
    return len(urn) >= 9 and urn[-9:-2] == ":0000c8" and all(c in "0123456789abcdef" for c in urn[-2:])


def _wireless_switch_siid_map(model_low: str, has_urn: bool) -> dict[tuple[int, int], int]:
    """Map legacy lumi button ``(siid, eiid)`` keys to MIoT-Spec-V2 ``switch-sensor`` siids."""
    if model_low.startswith(("lumi.sensor_switch", "lumi.remote.b1")) or (
        has_urn and model_low.startswith("lumi.sensor_86sw1")
    ):
        return _WS_SW1_MAP
    if not has_urn:
        return {}
    if model_low.startswith(("lumi.sensor_86sw2", "lumi.remote.b286acn")):
        return _WS_SW2_MAP
    if model_low.startswith("lumi.remote.b286opcn01"):
        return _WS_B2_MAP
    if model_low.startswith("lumi.remote.b486opcn01"):
        return _WS_B4_MAP
    if model_low.startswith("lumi.remote.b686opcn01"):
        return _WS_B6_MAP
    return {}


@lru_cache(maxsize=512)
def _zigbee_model_traits(
    model_low: str, has_urn: bool
) -> tuple[bool, bool, bool, bool, dict[tuple[int, int], int]]:
    is_miot_motion = model_low == "lumi.sensor_motion.v2" or (
        has_urn and model_low.startswith(LUMI_MOTION_MODEL_PREFIXES)
    )
    is_miot_magnet = has_urn and model_low.startswith(("lumi.sensor_magnet", "lumi.magnet."))
    is_miot_wleak = has_urn and model_low.startswith("lumi.sensor_wleak")
    is_miot_smoke = has_urn and model_low.startswith("lumi.sensor_smoke")
    return (
        is_miot_motion,
        is_miot_magnet,
        is_miot_wleak,
        is_miot_smoke,
        _wireless_switch_siid_map(model_low, has_urn),
    )


def _is_connection_refused(exc: BaseException) -> bool:
    """Return True if *exc* or its short cause/context chain is a ConnectionRefusedError."""
    cur: BaseException | None = exc
    for _ in range(5):
        if cur is None:
            return False
        if isinstance(cur, ConnectionRefusedError):
            return True
        nxt = cur.__cause__ if cur.__cause__ is not None else cur.__context__
        cur = nxt if nxt is not cur else None
    return False


@dataclass(slots=True)
class GatewayRootConfig:
    host: str = "127.0.0.1"
    port: int = 1883
    username: str | None = None
    password: str | None = None
    client_id: str = "unihome-gwroot"
    gateway_did: str | None = None
    model_class: str = ""
    gateway_token: str | None = field(default=None, repr=False)
    subscribe_topics: tuple[str, ...] = DEFAULT_SUB_TOPICS
    zigbee_send_topic: str = DEFAULT_ZIGBEE_SEND
    zigbee_recv_topic: str = "zigbee/send"
    miio_send_topic: str = DEFAULT_MIIO_SEND
    devices: list[DeviceInfo] = field(default_factory=list)
    res_map: ResMap | None = None
    get_timeout: float = 3.0
    mesh_get_timeout: float = 1.5
    set_timeout: float = 3.0
    partial_grace: float = 0.25
    cache_ttl: float = 30.0          # cached props older than this are re-read
    reconnect_min: float = 1.0       # backoff bounds after a lost broker connection
    reconnect_max: float = 60.0
    disconnect_grace: float = 0.0    # optional offline grace window (s) before marking offline
    auto_recover_mqtt: bool = False
    recover_min_failures: int = 3
    recover_boot_grace_s: float = 20.0
    recover_cooldown_s: float = 300.0
    recover_max_attempts: int = 3


_load_split_part('_mqtt_bridge_mqttbridge_1_1', globals())
_load_split_part('_mqtt_bridge_mqttbridge_2_2', globals())
class MqttBridge(_MqttBridgeSplitMixin1, _MqttBridgeSplitMixin2):
    """Decode broker traffic onto the bus; publish commands back."""
    def __init__(self, bus: EventBus, client: MqttClient, config: GatewayRootConfig) -> None:
        self.bus = bus
        self.client = client
        self.config = config
        self.devices: dict[str, DeviceInfo] = {d.did: d for d in config.devices}
        self._excluded: set[str] = set()
        self.cache: dict[tuple[str, int, int], PropValue] = {}
        self.cache_ts: dict[tuple[str, int, int], float] = {}
        self.cache_from_push: dict[tuple[str, int, int], bool] = {}
        self.clock: Callable[[], float] = time.monotonic
        self.connected = False
        self.on_state: Callable[[bool], None] | None = None  # transport health hook
        self.on_pre_connected: Callable[[], Awaitable[None]] | None = None
        self.on_error: Callable[[BaseException], None] | None = None
        self.mqtt_recover: Callable[[], Awaitable[Any]] | None = None
        self.recovery_status: str = "idle"
        self.recovery_reason: str = ""
        self.recovery_hint: str = ""
        self.recovery_attempts: int = 0
        self.recovery_last_attempt_ts: float = 0.0
        self.recovery_last_ok_ts: float = 0.0
        self._recovery_last_mono: float = 0.0
        self._refused_streak: int = 0
        self._last_start_refused: bool = False
        self._recovery_lock = asyncio.Lock()
        self._stopping = False
        self._reconnect_task: asyncio.Task | None = None
        self._disconnect_grace: asyncio.TimerHandle | None = None
        self._connected_at: float = 0.0
        self._gw_did_cache: str | None = None
        self._gw_did_dirty: bool = True
        self._force_pair_until: float = 0.0
        self._bg_tasks: set[asyncio.Task] = set()
        self._recent_events: dict[tuple[str, int, int], tuple[float, str]] = {}
        self.heard: set[str] = set()
        self.prop_pushed: set[str] = set()
        self.prop_pushed_keys: dict[str, set[tuple[int, int]]] = {}
        self.pending_miio_ids: set[int] = set()
        self.pending_miio_reads: set[int] = set()
        self.pending_miio_targets: dict[int, list[tuple[str, int, int]]] = {}
        self.miio_ack_seen: bool = False
        self.mesh_group_members: dict[str, list[str]] = {}
        self._write_ack_cbs: list[Callable[[str, int, int, int], None]] = []
        self._prop_cbs: list[Callable[[PropValue], None]] = []
        self._prop_diff = _PROP_DIFF_CACHE_CLS(32768)
        self._zigbee_gate: Any = _ZIGBEE_GATE_CLS(16384) if _ZIGBEE_GATE_CLS is not None else None
        self.reconnects = 0
        self.instance_id = f"{self.config.host}:{self.config.port}"
        self._origin: Any = self
        self._unsub_prop: Callable[[], None] | None = self.bus.subscribe(PROP, self._on_bus_prop)
        self._index_group_members(self.devices.values())


_load_split_part('_mqtt_bridge_gatewayroottransport_1_3', globals())
_load_split_part('_mqtt_bridge_gatewayroottransport_2_4', globals())
class GatewayRootTransport(_GatewayRootTransportSplitMixin1, _GatewayRootTransportSplitMixin2, Transport):
    kind = TransportKind.GATEWAY_ROOT
    supports_active_mesh_read: bool = True
    def __init__(
        self,
        bus: EventBus,
        config: GatewayRootConfig | None = None,
        *,
        mqtt_client: MqttClient | None = None,
        bridge: MqttBridge | None = None,
    ) -> None:
        super().__init__(bus)
        self.config = config or GatewayRootConfig()
        if bridge is not None:
            self.bridge = bridge
        else:
            cid = self.config.client_id
            if mqtt_client is None and cid == "unihome-gwroot":
                cid = f"unihome-gwroot-{os.urandom(3).hex()}"
            client = mqtt_client or AsyncMqttClient(
                self.config.host, self.config.port,
                client_id=cid,
                username=self.config.username, password=self.config.password,
            )
            self.bridge = MqttBridge(bus, client, self.config)
        if getattr(self.bridge, "_origin", self.bridge) is self.bridge:
            self.bridge._origin = self
        self.health = TransportHealth(
            kind=self.kind,
            instance_id=f"{self.config.host}:{self.config.port}",
        )
        self.bridge.on_state = self._on_bridge_state
        self.bridge.on_pre_connected = self._warm_ping_before_ready
        self.bridge.on_error = self._on_bridge_error
        if hasattr(self.bridge, "mqtt_recover") and self.bridge.mqtt_recover is None:
            self.bridge.mqtt_recover = self._default_mqtt_recover
        self._peers: tuple[GatewayRootTransport, ...] = ()
        self._excluded: set[str] = set()
        self._miio_req_id = 1000
        self._last_op_rtt_ms: dict[str, float] = {}
        self._has_ping_rtt = False
        self._rtt_from_op = False
        self._rtt_spike_pending = False
        self._ping_cb_count = 0
        self._ping_probe_task: asyncio.Task[None] | None = None
        self._active_mesh_read_ok: set[str] = set()
        self._mesh_read_backoff_until: dict[str, float] = {}
        self._miio_rpc_dead_until: float = 0.0
        self._miio_rpc_warned: bool = False
        on_ping_reg = getattr(getattr(self.bridge, "client", None), "on_ping", None)
        if callable(on_ping_reg):
            on_ping_reg(self._on_ping_rtt)
