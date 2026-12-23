# ruff: noqa: E402, F401, F811, F821, F822
"""XIAOMIHUB transport: direct MQTT client of our local xiaomihub.

Client only. It never advertises mDNS, never publishes retained data, never
claims a primary role and never calls the hub's HTTP write routes. It finds the
hub by itself (see :mod:`.discovery`); ``XhubConfig()`` is a complete config.

Semantics worth knowing:

* push: state docs become ``PropValue``/``Event`` on the bus;
* ``get_props`` answers from the push cache (the hub has no read request);
* ``set_props``/``call_action`` are fire-and-forget on the hub side, so code 0
  means "published". Set ``confirm_timeout_s`` to wait for the state push.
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
import logging
import math
import secrets
import ssl
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.core.types import (
    ActionCall, DeviceInfo, Event, PropKey, PropValue, TransportKind,
)
from unihome.net.backoff import Backoff, after_session, stable_after
from unihome.net.engine import cancel_tasks, finish_cleanup
from unihome.transports._common import (
    is_strict_int,
    is_valid_port,
    mark_connected,
    mark_error,
    normalize_excluded,
    parse_devices_bus_payload,
)
from unihome.transports.base import NotSupported, Transport, TransportError

from . import protocol as P
from .config import MIN_HTTP_REFRESH_S, XhubConfig
from .discovery import Candidate, build_candidates, http_bases, reported_candidate
from .hubhttp import HubHttp
from .mqtt import AuthError, MqttClient, MqttError

if TYPE_CHECKING:
    import aiohttp

_LOG = logging.getLogger(__name__)
WRITE_ACCEPTED = 1
_MAX_INFLIGHT_PER_KEY = 8
_MAX_PROPS_PER_NODE = 256
_MAX_PROPS_GLOBAL = 16384


@dataclass(slots=True)
class _PendingWrite:
    fut: asyncio.Future
    expected_value: Any
    sent_at: float
    step: float | None = None
    tol: float | None = None


def _values_match(
    reported: Any,
    expected: Any,
    *,
    step: float | None = None,
    tol: float | None = None,
) -> bool:
    """Compare reported state against expected write value with strict bool vs int separation."""
    if isinstance(reported, bool) or isinstance(expected, bool):
        return type(reported) is type(expected) and reported == expected
    if isinstance(reported, (int, float)) and isinstance(expected, (int, float)):
        rep_f = float(reported)
        exp_f = float(expected)
        if not (math.isfinite(rep_f) and math.isfinite(exp_f)):
            return False
        if tol is not None:
            return abs(rep_f - exp_f) <= max(0.0, float(tol))
        if step is not None and step > 0:
            return abs(rep_f - exp_f) <= (abs(float(step)) * 0.5 + 1e-6)
        if isinstance(reported, int) and isinstance(expected, int):
            return reported == expected
        return math.isclose(rep_f, exp_f, rel_tol=1e-9, abs_tol=1e-9)
    return type(reported) is type(expected) and reported == expected


@dataclass(slots=True)
class _Node:
    nid: str
    did: str
    pdid: int = 0
    name: str = ""
    model: str = ""
    room: str = ""
    keys: set[str] = field(default_factory=set)
    mesh: bool = False
    online: bool | None = None
    last: dict[tuple[int, int], tuple[Any, float]] = field(default_factory=dict)


_load_split_part('_transport_xiaomihubtransport_1_1', globals())
_load_split_part('_transport_xiaomihubtransport_2_2', globals())
class XiaomiHubTransport(_XiaomiHubTransportSplitMixin1, _XiaomiHubTransportSplitMixin2, Transport):
    kind = TransportKind.XIAOMIHUB
    def __init__(
        self,
        bus: EventBus,
        config: XhubConfig | None = None,
        *,
        spec_lookup: Callable[[str, int, int], Any] | None = None,
    ) -> None:
        super().__init__(bus)
        self.cfg = config or XhubConfig()
        self._spec_lookup = spec_lookup
        self._topics = P.Topics(self.cfg.topic_prefix, self.cfg.discovery_prefix)
        self._nodes: dict[str, _Node] = {}
        self._did_by_nid: dict[str, str] = {}
        self._info_by_did: dict[str, dict[str, Any]] = {}
        self._excluded: set[str] = set()
        self._excluded_nids: set[str] = set()
        self._client: MqttClient | None = None
        self._cand: Candidate | None = None
        self._last_good: Candidate | None = None
        self._bridge_online: bool | None = None
        self._connected_at: float | None = None
        self._state = "stopped"
        self._last_error = ""
        self._hub_bridge: dict[str, Any] | None = None
        self._hub_http_base = ""
        self._http: aiohttp.ClientSession | None = None
        self._tasks: list[asyncio.Task] = []
        self._stopping = False
        self._first_sweep = asyncio.Event()
        self._devices_handle: asyncio.TimerHandle | None = None
        self._inflight: dict[tuple[str, int, int], list[_PendingWrite]] = {}
        self._last_op_rtt_ms: dict[str, float] = {}
        self._pushed_event_dids: set[str] = set()
        self._ssl_ctx_cache: dict[tuple[str, bool], ssl.SSLContext] = {}
        self._prop_lru: OrderedDict[tuple[str, int, int], None] = OrderedDict()
        self._route_changed = False
        self._unsub: Any = None
