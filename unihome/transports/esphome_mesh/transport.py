# ruff: noqa: E402, F401, F811, F821, F822
"""UniHome Transport implementation for ESPHome Bluetooth Mesh (GATT Proxy + 0x2A ADV + passive RX)."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import collections
import contextlib
import logging
import math
import struct
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from unihome.ble import mesh as meshmod
from unihome.ble.adapter import BleAdapter, MeshNode
from unihome.ble.mibeacon import normalize_mac
from unihome.core.bus import AVAILABILITY, DEVICES, PROP, AvailEvent, DevicesEvent, EventBus
from unihome.core.types import (
    ActionCall,
    DeviceInfo,
    PropKey,
    PropValue,
    TransportKind,
)
from unihome.net.engine import spawn_bg_task
from unihome.transports._common import is_sleepy_mesh_model, mark_connected, mark_error
from unihome.transports.base import DeviceOffline, NotSupported, Transport, TransportError

from .health import (
    HealthMonitorConfig,
    LifeguardObserver,
    MeshHealthTracker,
    MeshProbeScheduler,
    PowerSource,
    ProbeCommand,
    ProbeOutcome,
    TrafficSource,
    classify_power_source,
)
from .pool import ActiveGattSession, EspHomeProxyPool, ProxyConfig, proxy_seeds_within_epsilon
from .state import (
    MeshDeviceSpec,
    MeshRule,
    MeshSeqUnavailableError,
    MeshStateStore,
    normalize_single_light_sig_rules,
)

_LOG = logging.getLogger(__name__)
DEFAULT_ACK_TIMEOUT_S = 3.0
_BATCH_ACK_TIMEOUT_CAP_S = 0.8
_GET_CONCURRENCY = 3
_MAX_CACHED_PROPS = 2048
_SLEEPY_CACHE_TTL_S = 60.0
_CONFIRMED_ONLINE_TTL_S = 1800.0
_ADV_SEEN_THROTTLE_S = 5.0
_MISSING = object()
_ST_HB_LE = struct.Struct("<HB")
_ST_HhB_LE = struct.Struct("<HhB")
_ST_HHhB_LE = struct.Struct("<HHhB")
_LIGHT_SET_NOTIFY = {1: "8204", 2: "824E", 3: "8266", 4: "8278"}


def _pct_to_lightness(pct: int, *, pct_scale: bool = False) -> int:
    val = max(0, min(100, int(pct)))
    if pct_scale:
        return val
    return 0 if val == 0 else max(1, min(65535, round(val * 65535 / 100)))


def _resolve_rule_target(
    dev: MeshDeviceSpec,
    siid: int,
    piid: int,
    *,
    for_set: bool = False,
) -> tuple[int, str, str, bool]:
    is_grp = meshmod.is_group_address(dev.pri_address)
    is_curtain = dev.category in ("curtain", "cover")
    is_climate = dev.category == "climate"
    rule = dev.learned_rules.get((siid, piid))
    notify = rule.notify.upper() if rule is not None else "C5"
    fmt = rule.fmt if rule is not None else dev.formats.get((siid, piid), "")
    idx = rule.index if rule is not None else 0

    if is_curtain:
        notify, idx = "C5", 0
        if not fmt:
            fmt = "uint8"
    elif is_climate:
        notify, idx = "C5", 0
    elif rule is None and dev.proto in ("auto", "sig"):
        if dev.category in ("switch", "plug") and piid == 1 and 2 <= siid < 2 + max(1, dev.ele_num):
            notify, idx = "8204", 0 if is_grp else (siid - 2)
        elif for_set and dev.category in ("light", "dimmer", "cct_light", "rgb_light") and siid == 2:
            notify = _LIGHT_SET_NOTIFY.get(piid, notify)
    if dev.proto == "miot":
        notify, idx = "C5", 0
    elif notify == "824E" and meshmod.sig_lightness_uses_raw_u16(
        dev.formats, getattr(dev, "prop_ranges", None), (siid, piid)
    ):
        fmt = "uint16"

    dst = dev.pri_address if is_grp else (dev.pri_address + idx)
    return dst, notify, fmt, is_grp


def _encode_set_access(
    dev: MeshDeviceSpec,
    siid: int,
    piid: int,
    value: Any,
    tid: int,
) -> tuple[int, bytes, str]:
    """Encode a property write into ``(dst_unicast_or_group, access_bytes, notify_tag)``."""
    dst, notify, fmt, is_grp = _resolve_rule_target(dev, siid, piid, for_set=True)
    t = tid & 0xFF
    if notify == "8204":
        op = meshmod.OP_ONOFF_SET_UNACK if is_grp else meshmod.OP_ONOFF_SET
        return dst, op + bytes([1 if bool(value) else 0, t]), "8204"
    if notify == "824E":
        op = meshmod.OP_LIGHTNESS_SET_UNACK if is_grp else meshmod.OP_LIGHTNESS_SET
        eff_formats = dev.formats if (siid, piid) in dev.formats else ({(siid, piid): fmt} if fmt else {})
        lightness_u16 = meshmod.miot_to_sig_lightness(
            int(value),
            eff_formats,
            getattr(dev, "prop_ranges", None),
            (siid, piid),
            pct_scale=meshmod.is_pct_sig_lightness_model(getattr(dev, "model", "")),
        )
        return dst, op + meshmod._U16_LE.pack(lightness_u16) + bytes([t]), "824E"
    if notify in ("8266", "8260"):
        kelvin = max(800, min(20000, int(value)))
        op = meshmod.OP_CTL_TEMP_SET_UNACK if is_grp else meshmod.OP_CTL_TEMP_SET
        return dst, op + meshmod._HH_LE.pack(kelvin, 0) + bytes([t]), notify
    if notify == "8278":
        if isinstance(value, (tuple, list)) and len(value) >= 3:
            hue16, sat16, light16 = meshmod.rgb_to_hsl16(int(value[0]), int(value[1]), int(value[2]))
        else:
            hue16, sat16, light16 = meshmod.rgb24_to_hsl16(int(value))
        return dst, meshmod.encode_hsl_set(light16, hue16, sat16, t, ack=not is_grp), "8278"

    if not fmt:
        if isinstance(value, bool):
            fmt = "bool"
        elif isinstance(value, float):
            fmt = "float"
        elif isinstance(value, int):
            fmt = "uint8" if 0 <= value <= 255 else ("uint16" if 0 <= value <= 65535 else "uint32")
        else:
            fmt = "string"
    val_bytes, miot_type = meshmod.encode_miot_typed_value(fmt, value)
    return dst, meshmod.encode_miot_set(siid, piid, val_bytes, ack=not is_grp, tid=t, miot_type=miot_type), "C5"


def _encode_get_access(dev: MeshDeviceSpec, siid: int, piid: int) -> tuple[int, bytes]:
    dst, notify, _fmt, _is_grp = _resolve_rule_target(dev, siid, piid, for_set=False)
    if notify == "8204":
        return dst, meshmod.OP_ONOFF_GET
    if notify == "824E":
        return dst, meshmod.OP_LIGHTNESS_GET
    if notify == "8266":
        return dst, meshmod.OP_CTL_TEMP_GET
    if notify == "8260":
        return dst, meshmod.OP_CTL_GET
    if notify == "8278":
        return dst, meshmod.OP_LIGHT_HSL_GET
    return dst, meshmod.encode_miot_get(siid, piid)


def _parse_key16(val: Any) -> bytes | None:
    if isinstance(val, Mapping):
        val = val.get("key") or val.get("net_key") or val.get("app_key") or val.get("dev_key")
    if isinstance(val, (bytes, bytearray)):
        b = bytes(val)
        return b if len(b) == 16 else None
    if isinstance(val, str):
        s = val.strip()
        if len(s) == 32:
            with contextlib.suppress(ValueError):
                b = bytes.fromhex(s)
                return b if len(b) == 16 else None
    return None


def _infer_mesh_category(model: str, current: str = "") -> str:
    m = model.lower()
    if any(tok in m for tok in ("light", "bulb", "lamp", "ceiling")):
        return "light"
    if any(tok in m for tok in ("curtain", "cover", "blind")):
        return "curtain"
    if any(tok in m for tok in ("aircondition", "thermostat", "heater", "climate")):
        return "climate"
    if "plug" in m or "outlet" in m:
        return "plug"
    if any(tok in m for tok in ("remote", "button", "knob", "wireless_switch")):
        return "remote"
    if any(tok in m for tok in ("sensor", "magnet", "motion", "thermometer", "hygrometer", "water_leak", "smoke")):
        return "sensor"
    if ".lock." in m or m.endswith(".lock") or "door_lock" in m:
        return "lock"
    return current or "switch"


def _is_sleepy_mesh_device(dev: MeshDeviceSpec) -> bool:
    """Return True for passive/battery BLE Mesh categories without mains actuators."""
    return is_sleepy_mesh_model(dev.model, dev.category)


class _PendingMeshVerify:
    __slots__ = (
        "already_waited",
        "category",
        "did",
        "event",
        "last_reported",
        "matched",
        "piid",
        "received_any",
        "siid",
        "target",
        "task",
    )

    def __init__(
        self,
        *,
        did: str,
        siid: int,
        piid: int,
        target: Any,
        category: str,
        already_waited: bool = False,
    ) -> None:
        self.did = did
        self.siid = siid
        self.piid = piid
        self.target = target
        self.category = category
        self.already_waited = bool(already_waited)
        self.event = asyncio.Event()
        self.matched = False
        self.received_any = False
        self.last_reported: Any = None
        self.task: asyncio.Task[None] | None = None


_load_split_part('_transport_esphomemeshtransport_1_1', globals())
_load_split_part('_transport_esphomemeshtransport_2_2', globals())
_load_split_part('_transport_esphomemeshtransport_3_3', globals())
class EspHomeMeshTransport(_EspHomeMeshTransportSplitMixin1, _EspHomeMeshTransportSplitMixin2, _EspHomeMeshTransportSplitMixin3, Transport):
    """BLE Mesh 2.0 / 1.0 transport backed by ESPHome Bluetooth proxies."""
    kind: TransportKind = TransportKind.ESPHOME_MESH
    def __init__(
        self,
        bus: EventBus,
        state: MeshStateStore,
        *,
        adapter: BleAdapter | None = None,
        proxies: list[ProxyConfig] | None = None,
        esphome_manager: Any | None = None,
        external_gatt_active: Callable[[], bool] | None = None,
        ack_timeout_s: float = DEFAULT_ACK_TIMEOUT_S,
        client_factory: Callable[[ProxyConfig], Any] | None = None,
        key_provider: Any | None = None,
        command_verify: bool = True,
        command_retries: int = 2,
        verify_wait_s: float = 0.85,
        verify_get_wait_s: float = 1.2,
        clock: Callable[[], float] = time.monotonic,
        health_config: HealthMonitorConfig | None = None,
        health_monitor: bool = True,
        fresh_online_checker: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__(bus)
        self.state = state
        self.adapter = adapter or BleAdapter(bus)
        self._clock = clock
        self._health_monitor_enabled = bool(health_monitor)
        self._health_tracker = MeshHealthTracker(health_config, clock=self._clock)
        self._lifeguard = LifeguardObserver()
        self._fresh_online_checker = fresh_online_checker
        self._mac_to_did: dict[str, str] = {}
        self._last_adv_seen_ts: dict[str, float] = {}
        self._active_writes = 0
        self._unsub_adv_health: Callable[[], None] | None = None
        self.ack_timeout_s = max(0.05, float(ack_timeout_s))
        self._key_provider = key_provider
        self.command_verify = bool(command_verify)
        self.command_retries = max(0, min(3, int(command_retries)))
        self._verify_wait_s = max(0.05, float(verify_wait_s))
        self._verify_get_wait_s = max(0.05, float(verify_get_wait_s))
        self._pending_cmd_verify: dict[tuple[str, int, int], _PendingMeshVerify] = {}
        self._cmd_verify_tasks: set[asyncio.Task[None]] = set()
        self._cmd_verify_stats: dict[str, int] = {
            "confirmed": 0,
            "retries": 0,
            "recovered": 0,
            "queries": 0,
            "mismatches": 0,
            "unacked": 0,
        }
        self._heard_dids: set[str] = set()
        self._heard_ts: dict[str, float] = {}
        self._unacked_streak: dict[str, int] = {}
        self._heard_prop_dids: set[str] = set()
        self._heard_prop_keys: dict[str, set[tuple[int, int]]] = {}
        self._heard_prop_key_ts: dict[tuple[str, int, int], float] = {}
        self._unreachable_dids: set[str] = set()
        self._reset_dids: set[str] = set()
        self._sig_u16_seen: set[str] = set()
        self._last_tx_meta: collections.OrderedDict[str, tuple[float, str]] = collections.OrderedDict()
        self._cached_props: collections.OrderedDict[tuple[str, int, int], Any] = collections.OrderedDict()
        self._cached_prop_ts: dict[tuple[str, int, int], float] = {}
        self.avg_ack_ms: float | None = None
        self._write_locks: dict[str, asyncio.Lock] = {}
        self._seq_alloc_lock = asyncio.Lock()
        self._stopped = False
        self.decoder: meshmod.MeshDecoder | None = None
        self.correlator = meshmod.TxCorrelator()
        self.pool = EspHomeProxyPool(
            self.adapter,
            self.state,
            decoder=self.decoder,
            correlator=self.correlator,
            external_gatt_active=external_gatt_active,
            source=self.kind,
            client_factory=client_factory,
            on_gatt_connected=self._on_gatt_connected,
            on_gatt_disconnected=self._on_gatt_disconnected,
        )
        self.mesh_pool = self.pool
        if self.state.keys_ready:
            self.state.ensure_rpl_isolation(persist=False)
            if self.state._seq_dirty and getattr(self.state, "_loaded", False) and self.state.path is not None:
                self.state._schedule_urgent_save()
            self.decoder = self._build_decoder()
            self.pool.decoder = self.decoder
        if self.state.proxy_health_seeds:
            self.pool.import_health_seeds(self.state.proxy_health_seeds)
        if proxies:
            self.pool.set_proxies(proxies)
        self._esphome_manager = esphome_manager
        self._mgr_detach: Callable[[], None] | None = None
        self._probe_scheduler = MeshProbeScheduler(
            self._health_tracker,
            self._probe_device,
            on_offline=self._on_health_offline,
            on_online=self._on_health_online,
            is_control_busy=lambda: self._active_writes > 0,
            is_gateway_connected=lambda: bool(self.pool.has_connected_proxy or self.pool.has_adv_tx),
            is_tx_ready=lambda: self.channel != "passive",
            is_fresh_on_other_path=self._fresh_online_checker,
            observer=self._lifeguard,
            clock=self._clock,
        )
        self._register_health_devices()
        self._sync_mesh_to_adapter()
        self._unsub_mesh_learn = self.adapter.add_mesh_listener(self._learn_from_message)
        self._attach_adv_health_listener()


def create_transport(
    kind: TransportKind,
    bus: EventBus,
    options: dict[str, Any] | None = None,
    providers: Any | None = None,
) -> EspHomeMeshTransport:
    """Factory entry point used by ``unihome.stack.default_factory``."""
    del kind
    opts = options or {}
    state_path = opts.get("state_path")
    state = opts.get("state")
    if state is None:
        state = MeshStateStore(
            state_path,
            net_key=bytes.fromhex(str(opts["net_key"])) if opts.get("net_key") else b"",
            app_key=bytes.fromhex(str(opts["app_key"])) if opts.get("app_key") else b"",
            iv_index=int(opts.get("iv_index") or 0),
            auto_load=False,
        )
    proxies = [
        ProxyConfig(
            host=str(p["host"]),
            port=int(p.get("port") or 6053),
            noise_psk=str(p.get("noise_psk") or ""),
            name=str(p.get("proxy_id") or p.get("name") or ""),
            enabled=bool(p.get("enabled", True)),
            mac=str(p.get("mac") or "").strip().upper(),
        )
        for p in (opts.get("proxies") or ())
        if isinstance(p, dict) and p.get("host")
    ]
    key_provider = opts.get("key_provider") or (getattr(providers, "tokens", None) if providers is not None else None)
    tr = EspHomeMeshTransport(
        bus,
        state,
        adapter=opts.get("adapter"),
        proxies=proxies,
        esphome_manager=opts.get("esphome_manager"),
        external_gatt_active=opts.get("external_gatt_active"),
        ack_timeout_s=float(opts.get("ack_timeout_s") or DEFAULT_ACK_TIMEOUT_S),
        key_provider=key_provider,
    )
    if key_provider is not None:
        tr.sync_keys(persist=False)
    return tr
