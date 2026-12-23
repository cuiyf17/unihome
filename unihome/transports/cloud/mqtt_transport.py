# ruff: noqa: E402, F401, F811, F821, F822
"""CLOUD_MQTT transport: Xiaomi cloud push (property changes, events, online state).

Push only. Control requests raise :class:`NotSupported`, so the router moves on
to CLOUD_HTTP. Authentication uses the OAuth access token as MQTT password; a
rejected CONNACK forces a token refresh before the next reconnect.
"""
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
import contextlib
import inspect
import logging
import secrets
import ssl as _ssl
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.native import get_native_core
from unihome.core.types import ActionCall, DeviceInfo, Event, PropKey, PropValue, TransportKind
from unihome.net.engine import cancel_tasks, finish_cleanup, record_connected
from unihome.net.jsonwire import loads
from unihome.net.mqtt import MqttClient as _BaseMqttClient, can_use_native_mqtt
from unihome.transports._common import (
    coerce_int,
    is_presence_model,
    normalize_excluded,
    parse_devices_bus_payload,
    should_emit_prop,
)
from unihome.transports.base import NotSupported, Transport, TransportError
from unihome.transports.cloud.api import AuthError, is_ghost_cloud_did
from unihome.transports.cloud.mqtt_client import MqttClient
from unihome.transports.cloud.oauth import OAuthClient
from unihome.transports.cloud.regions import CloudEndpoints

_LOG = logging.getLogger(__name__)
_PROP_DIFF_CACHE_CLS = get_native_core().PropDiffCache

_NON_CLOUD_DID_PREFIXES = (
    "xh_", "gwroot:", "aqara:", "esphome:", "haier:", "miwifi.",
    "homeconnect:", "zhonghong:", "tuya:", "gree:", "daikin:", "broadlink:",
    "midea:", "shelly:", "tplink:", "wiz:", "yeelight:", "hue:",
)
_RC_SESSION_TAKEN_OVER = 0x8E
_REFUSED_RETRY_S = 60.0
_MAX_UNWATCHED_DIDS = 4096
_CONFIRMED_ONLINE_TTL_S = 1800.0


def _is_cloud_watchable_did(did: str) -> bool:
    """Return True if ``did`` is a real Xiaomi cloud DID safe for MQTT topic filters.

    Literal ``#`` is allowed only inside non-terminal DIDs (e.g. ``12345#1`` VRF sub-devices),
    while bare/leading/trailing ``#``, ``##``, ``/``, ``+``, whitespace, and NUL are rejected.
    """
    if not isinstance(did, str) or not did:
        return False
    if "\x00" in did or "/" in did or "+" in did or any(ch.isspace() for ch in did):
        return False
    if "#" in did and (did.startswith("#") or did.endswith("#") or "##" in did):
        return False
    if is_ghost_cloud_did(did):
        return False
    return not did.lower().startswith(_NON_CLOUD_DID_PREFIXES)


def _topic_kind(topic: str) -> str:
    if topic.endswith("/up/properties_changed/#"):
        return "properties_changed"
    if topic.endswith("/up/event_occured/#"):
        return "event_occured"
    if topic.endswith("/state/#"):
        return "state"
    return "other"


def device_topics(did: str) -> list[str]:
    topics = [
        f"device/{did}/up/properties_changed/#",
        f"device/{did}/up/event_occured/#",
    ]
    if not did.startswith(("proxy.", "blt.")):
        topics.append(f"device/{did}/state/#")
    return topics


_load_split_part('_mqtt_transport_cloudmqtttransport_1_1', globals())
_load_split_part('_mqtt_transport_cloudmqtttransport_2_2', globals())
class CloudMqttTransport(_CloudMqttTransportSplitMixin1, _CloudMqttTransportSplitMixin2, Transport):
    kind = TransportKind.CLOUD_MQTT
    def __init__(
        self,
        bus: EventBus,
        oauth: OAuthClient,
        *,
        endpoints: CloudEndpoints | None = None,
        device_source: Transport | None = None,
        initial_dids: Iterable[str] = (),
        client_uuid: str | None = None,
        ssl_context: _ssl.SSLContext | None = None,
        keepalive: int = 60,
        on_auth_error: Callable[[BaseException], Any] | None = None,
        client_factory: Callable[..., MqttClient] = MqttClient,
        **client_kw: Any,
    ) -> None:
        super().__init__(bus)
        self.oauth = oauth
        self.endpoints = endpoints or oauth.endpoints
        self.device_source = device_source
        self._on_auth_error = on_auth_error
        self._initial_dids: tuple[str, ...] = tuple(
            dict.fromkeys(did for d in initial_dids if d and _is_cloud_watchable_did(did := str(d)))
        )
        raw_dev_id = str(getattr(oauth, "device_id", "") or "").removeprefix("ha.")
        self.client_uuid = client_uuid or raw_dev_id or secrets.token_hex(16)
        self._force_refresh = False
        self._stopped = True
        self._want_reconnect = bool(client_kw.get("reconnect", True))
        self._auth_paused = False
        self._auth_retried_once = False
        self._last_token: str | None = None
        self._watched: set[str] = set()
        self._confirmed_topics: set[str] = set()
        self._pushed_dids: set[str] = set()
        self._pushed_keys: dict[str, set[tuple[int, int]]] = {}
        self._refused_topics: dict[str, set[str]] = {}
        self._refused_counts: dict[str, int] = {}
        self._refused_retry_at: dict[str, float] = {}
        self._prop_diff = _PROP_DIFF_CACHE_CLS(32768)
        self._pending_watch: set[str] = set()
        self._intent_ver: dict[str, int] = {}
        self._known_dids: set[str] = set(self._initial_dids)
        self._online_dids: set[str] = set()
        self._explicit_offline_dids: set[str] = set()
        self._disconnect_offline_dids: set[str] = set()
        self._confirmed_online_dids: dict[str, float] = {}
        self._unwatched_dids: set[str] = set()
        self._device_models: dict[str, str] = {}
        self._excluded: set[str] = set()
        self._unsub_devices: Callable[[], None] | None = None
        self._unsub_prop: Callable[[], None] | None = self.bus.subscribe(topics.PROP, self._on_bus_prop)
        self._watch_lock = asyncio.Lock()
        self._watch_tasks: set[asyncio.Task[Any]] = set()
        self._start_task: asyncio.Task[None] | None = None
        self._need_default_ssl = ssl_context is None and self.endpoints.mqtt_tls
        chunk = client_kw.pop("subscribe_chunk", 48)
        version = client_kw.pop("version", 5)
        ready_after_restore = client_kw.pop("ready_after_restore", True)
        self.client = client_factory(
            self.endpoints.mqtt_host,
            self.endpoints.mqtt_port,
            client_id=f"ha.{self.client_uuid}",
            credentials=self._credentials,
            ssl=ssl_context,
            keepalive=keepalive,
            on_message=self._on_message,
            on_connect=self._on_connect,
            on_disconnect=self._on_disconnect,
            on_auth_failed=self._on_auth_failed,
            on_ping=self._on_ping_rtt,
            subscribe_chunk=chunk,
            version=version,
            ready_after_restore=ready_after_restore,
            **client_kw,
        )
