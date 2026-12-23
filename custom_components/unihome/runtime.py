# ruff: noqa: E402, F401, F811, F821, F822
"""Per-config-entry runtime: owns the stack, fans bus pushes out to entities and the panel."""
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
import copy  # noqa: F401
import gc
import inspect
import logging
import math
import random  # noqa: F401
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError  # noqa: F401
from homeassistant.helpers.dispatcher import async_dispatcher_send  # noqa: F401

from unihome.core.device_classify import APPLIANCE_DID_PREFIXES, MAINS_OCCUPANCY_MODELS

from . import _util
from .core import badge as bdg  # noqa: F401
from .core import display as disp  # noqa: F401
from .core import filters as flt
from .core import stack_adapter as sa
from .const import (  # noqa: F401
    DATA_YAML_OPTIONS,
    DEFAULT_FEATURES,
    DOMAIN,
    LOG_BUFFER,
    MESH_GATEWAY_MODEL_TOKENS,
    PANEL_URL_PATH,
    PUSH_COALESCE_S,
    fast_copy,
    hidden_tabs_from_options,
    merge_yaml_options,
    merged_options,
)
from .driver_registry import DRIVER_REGISTRY
from .entity import EntityManager, UniHomeEntity, effective_platform  # noqa: F401
from .core.latency_store import async_load_seeds, async_save_seeds
from .core.redact import scrub
from .core.supervisor import ISSUE_LOGIN, Supervisor  # noqa: F401
from .core import vrf_poll as _vrf_poll  # noqa: F401

if TYPE_CHECKING:
    from unihome.ble.router_ssh_proxy import RouterBleProxyManager
_load_split_part('_runtime_part_4', globals())


from .runtime_domains import (  # noqa: E402
    BleMeshOpsMixin,
    CatalogFiltersBusMixin,
    DeviceRegistryMixin,
    PanelStatusMixin,
    PollingVrfMixin,
    bind_runtime_module as _bind_runtime_domains,
)


_load_split_part('_runtime_unihomeruntime_1_1', globals())
_load_split_part('_runtime_unihomeruntime_2_2', globals())
_load_split_part('_runtime_unihomeruntime_3_3', globals())
class UniHomeRuntime(_UniHomeRuntimeSplitMixin1, _UniHomeRuntimeSplitMixin2, _UniHomeRuntimeSplitMixin3, PollingVrfMixin,
    BleMeshOpsMixin,
    CatalogFiltersBusMixin,
    PanelStatusMixin,
    DeviceRegistryMixin,):
    def __init__(self, hass: HomeAssistant, entry: Any, stack: Any, bus: Any, account: Any = None,
                 wizard: Any = None) -> None:
        self.hass = hass
        self.entry = entry
        self.stack = stack
        self.bus = bus
        self.hub = stack.hub
        self.hub.refresh_filter = self._active_refresh_keys
        self.account = account
        if wizard is None:
            from .core.wizard import RootWizard

            wizard = RootWizard(lambda: list(self.hub.devices.values()))
        self.wizard = wizard
        self._refreshed: set[str] = set()
        self._refreshing: set[str] = set()
        self._flex_applied: set[str] = set()
        self._flex_inflight: set[str] = set()
        self._bulk_adding: bool = False
        self._refresh_failed_at: dict[str, float] = {}
        self._heavy_read_at: dict[tuple[str, int, int], float] = {}
        self._seeds_loaded = False
        self._seed_load_task: asyncio.Task | None = None
        self.pending_region: str | None = None    # region of a running cloud login
        self.reload_scheduled = False
        self._poll_task: asyncio.Task | None = None
        self._poll_interval: int = 0
        self._poll_backoff: dict[str, tuple[int, float]] = {}
        self._sleepy_cloud_poll_at: dict[str, float] = {}
        self._fast_occ_backoff: dict[str, tuple[int, float]] = {}
        self.manager = EntityManager(self)
        self._scene_adder: Callable[[list[Any]], None] | None = None
        self._scene_entities: dict[str, Any] = {}
        self.logs = LogBuffer()
        self.excluded: set[str] = set()          # dids dropped by the import filters
        self.bridge_only: set[str] = set()       # dids exposed only to SmartCore bridges (no HA entities)
        self.bridge_only_eids: dict[str, list[str]] = {}
        self.started = time.time()
        self._listeners: dict[str, tuple[DeviceCb, ...]] = {}
        dom_data = getattr(hass, "data", None)
        if isinstance(dom_data, dict):
            eid_key = str(getattr(entry, "entry_id", "") or "_default")
            self._trigger_dids: dict[str, int] = (
                dom_data.setdefault(DOMAIN, {}).setdefault("_trigger_dids", {}).setdefault(eid_key, {})
            )
        else:
            self._trigger_dids = {}
        self._ent_listeners: dict[str, list[Any]] = {}
        self._ent_prop_idx: dict[str, tuple[dict[tuple[int, int], tuple[Any, ...]], tuple[Any, ...]]] = {}
        self._enable_refresh_handles: dict[str, asyncio.TimerHandle] = {}
        self._pending_props: dict[str, Any] = {}
        self._prop_notify_scheduled = False
        self._unsubs: list[Callable[[], None]] = []
        self._panel_subs: list[Callable[[dict[str, Any]], None]] = []
        self._log_cancels: list[Callable[[], None]] = []
        self._shared_log_pending: collections.deque[dict[str, Any]] | None = None
        self._shared_log_handle: asyncio.TimerHandle | None = None
        self._shared_log_cb: Callable[[dict[str, Any]], None] | None = None
        self._dirty: set[str] = set()
        self._dirty_state_only: set[str] = set()
        self._flush_handle: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task] = set()
        self._init_sem = asyncio.Semaphore(4)
        self.applied_options: dict[str, Any] = dict(entry.options)
        self.pins: dict[str, str] = {}
        self.pending_pins: dict[str, str] = {}   # stored pins whose path cannot reach yet
        self.latency_history: dict[str, collections.deque[float]] = {}
        self._sample_handle: asyncio.TimerHandle | None = None
        self._health_handle: asyncio.TimerHandle | None = None   # Path Health push
        self._trim_handle: asyncio.TimerHandle | None = None
        self._cloud_stat_handle: asyncio.TimerHandle | None = None
        self._cloud_stat_next_at: float = 0.0
        self._cloud_stats: dict[str, dict[str, Any]] = {}
        self._cloud_stat_specs: dict[str, tuple[str, str, float]] = {}
        self._cloud_stat_dates: dict[str, tuple[int, int, int]] = {}
        self._pushing_shared_log: bool = False
        self._suppress_shared_log_recursion: bool = False
        self._scene_sync_lock = asyncio.Lock()
        self._cached_version: str | None = _INTEGRATION_VERSION or _STALE_INTEGRATION_VERSION
        self._product_names: dict[str, str] = {}
        self._active_product_names: dict[tuple[bool, str], str] = {}
        self._known_catalog_models: set[str] = set()
        self._dev_reg_sig: dict[str, tuple[Any, ...]] = {}
        self._ble_checked_unknown_macs: dict[str, float] = {}
        self._product_names_loaded: bool = False
        self._product_names_warming: bool = False
        self._product_names_preload_task: asyncio.Task[Any] | None = None
        self._bridged_ha_cache: dict[str, dict[str, Any]] = {}
        self._devices_rev: int = 1
        self._ai: Any = _AI_UNSET
        self._stopped = False
        self._stop_done = False
        self._stop_lock = asyncio.Lock()
        self._stop_task: asyncio.Task[None] | None = None
        self._started_at: float = time.monotonic()
        self._local_ready_ev: asyncio.Event | None = None
        self._initial_sync_done = False
        self.last_seen: dict[str, float] = {}     # did -> wall time of its last push (link stats)
        self.supervisor = Supervisor(self, DOMAIN)
        self.reauth_started = False
        self.filters = flt.stored(entry.options)
        self._compiled_filters_src: Any = self.filters
        self._compiled_filters: Any = _compile_filter_obj(self.filters)
        self._esphome: Any = None
        if esphome_enabled(entry.options):
            self._ensure_esphome()
        self.mesh_pool: Any = getattr(stack, "mesh_pool", None)
        if self.mesh_pool is None:
            for tr in getattr(stack, "transports", None) or ():
                if getattr(tr, "pool", None) is not None and sa.kind_str(getattr(tr, "kind", "")) == "esphome_mesh":
                    self.mesh_pool = tr.pool
                    break
        self._mesh_mgr_detach: Callable[[], None] | None = None
        self._esphome_bridge: Any = None
        self._router_ble: RouterBleProxyManager | None = None
        self._ext_reg_idx: Any = None
        self._ext_reg_idx_fp: Any = None
        self._ext_reg_gen: int = 0
        if self.option("ble_ssh_proxies"):
            rble = self.router_ble
            if self.mesh_pool is not None and callable(getattr(self.mesh_pool, "set_excluded_sources", None)):
                self.mesh_pool.set_excluded_sources(rble.proxy_ids())
        self._sgcc: Any = _SGCC_UNSET
        self.sgcc_bridge: Any = None
        self._video: Any = _VIDEO_UNSET
        self._router_wan: Any = None
        self._router_wan_lock = asyncio.Lock()
        self._deferred_add_task: asyncio.Task[Any] | None = None
        self._post_trim_handle: asyncio.TimerHandle | None = None
        self._auto_trim_handle: asyncio.TimerHandle | None = None
        self._cloud_room_sync_handle: asyncio.TimerHandle | None = None
        from .core.light_groups import LightGroupManager

        self.light_groups = LightGroupManager(hass, entry, self)
        from unihome.core.customizes.store import set_user_customizes

        set_user_customizes(self.option("customizes") or {})
        from .core.device_notices import DeviceNotices

        self.notices = DeviceNotices(self)        # device added / removed notices
    # ``merged_options`` copies defaults; ``option()`` caches one merged view and
    # avoids full-dict equality when the underlying options mapping object hasn't changed,
    # checking only the requested key for in-place edits and returning fast copies.
    _opt_src: Any = None
    _opt_raw: dict[str, Any] | None = None
    _opt_yaml_src: Any = None
    _opt_yaml: dict[str, Any] | None = None
    _opt_merged: dict[str, Any] | None = None
    _stopped: bool = False
    _dirty_state_only: set[str] | None = None
    _started_at: float = 0.0
    _local_ready_ev: asyncio.Event | None = None
    _initial_sync_done: bool = True
    _STOP_TIMEOUT_S: float = 5.0
    _poll_backoff: dict[str, tuple[int, float]] | None = None
    _unpushed_poll_at: dict[str, float] | None = None
    _catchup_poll_at: dict[str, float] | None = None
    _pending_props: dict[str, Any] | None = None
    _prop_notify_scheduled: bool = False
    _reg_idx_src: Any = None
    _reg_idx_fp: tuple[int, Any] = (-1, None)
    _did_to_dev_id: dict[str, str] | None = None
    _ent_listeners: dict[str, tuple[Any, ...]] | None = None
    _ent_prop_idx: dict[str, tuple[dict[tuple[int, int], tuple[Any, ...]], tuple[Any, ...]]] | None = None
    _cloud_stat_handle: asyncio.TimerHandle | None = None
    _cloud_stats: dict[str, dict[str, Any]] | None = None
    _cloud_stat_specs: dict[str, tuple[str, str, float]] | None = None
    _product_names: dict[str, str] | None = None
    _active_product_names: dict[tuple[bool, str], str] | None = None
    _known_catalog_models: set[str] | None = None
    _dev_reg_sig: dict[str, tuple[Any, ...]] | None = None
    _ble_checked_unknown_macs: dict[str, float] | None = None
    _shared_log_pending: collections.deque[dict[str, Any]] | None = None
    _shared_log_handle: asyncio.TimerHandle | None = None
    _shared_log_cb: Callable[[dict[str, Any]], None] | None = None
    _ai: Any = None
    _smartcore: Any = None
    _router_wan: Any = None
    _product_names_loaded: bool = False
    _product_names_warming: bool = False
    _product_names_preload_task: asyncio.Task[Any] | None = None
    _esphome: Any = None
    _esphome_bridge: Any = None
    _product_names_store: Any = None
    _last_esphome_room_assign_ts: float | None = None
    _known_esphome_room_nids: set[str] | None = None
    _compiled_filters: Any = None
    _compiled_filters_src: Any = None
    _flex_applied: set[str] | None = None
    _flex_inflight: set[str] | None = None
    _bulk_adding: bool = False
    _cloud_deleted_dids: set[str] | None = None


def _host_of(t: Any) -> str:
    """The host a path talks to, when it has exactly one (central hub, gateway)."""
    cfg = getattr(t, "config", None)
    host = getattr(cfg, "host", None) or (getattr(t, "endpoint", None) or (None,))[0]
    return str(host) if isinstance(host, str) else ""


def _safe(fn: Any) -> Any:
    if not callable(fn):
        return None
    try:
        return fn()
    except Exception as e:
        return {"error": type(e).__name__}


_INTEGRATION_VERSION: str | None = None
_STALE_INTEGRATION_VERSION: str | None = None
_SPEC_PAGE_URL_FN: Callable[[str | None, str | None], str | None] | None = None
_TR_EXPLAIN_PAIR: tuple[Any, Any] | None = None


def _spec_page_url(model: str | None, urn: str | None) -> str | None:
    global _SPEC_PAGE_URL_FN
    fn = _SPEC_PAGE_URL_FN
    if fn is None:
        from unihome.core.spec import spec_page_url

        _SPEC_PAGE_URL_FN = fn = spec_page_url
    return fn(model, urn)


def _transport_router_explain() -> tuple[Any, Any]:
    global _TR_EXPLAIN_PAIR
    pair = _TR_EXPLAIN_PAIR
    if pair is None:
        try:
            from unihome.router.router import TransportRouter

            pair = _TR_EXPLAIN_PAIR = (TransportRouter, TransportRouter.explain)
        except Exception:
            return None, None
    return pair


def integration_version() -> str:
    global _INTEGRATION_VERSION, _STALE_INTEGRATION_VERSION
    if _INTEGRATION_VERSION is not None:
        return _INTEGRATION_VERSION
    import json

    try:
        _INTEGRATION_VERSION = str(json.loads((Path(__file__).parent / "manifest.json").read_text())["version"])
        _STALE_INTEGRATION_VERSION = _INTEGRATION_VERSION
    except Exception:
        _INTEGRATION_VERSION = "0"
    return _INTEGRATION_VERSION


def reset_integration_version() -> None:
    """Clear the cached manifest version so in-place upgrades pick up new files on reload."""
    global _INTEGRATION_VERSION, _STALE_INTEGRATION_VERSION
    if _INTEGRATION_VERSION is not None:
        _STALE_INTEGRATION_VERSION = _INTEGRATION_VERSION
    _INTEGRATION_VERSION = None


def get_device_by_did(dev_reg: Any, did: str, config_entry_id: str | None = None) -> Any:
    """Resolve a HA DeviceEntry for ``(DOMAIN, did)`` by identifier."""
    return _util.get_device_by_did(dev_reg, did, config_entry_id)


def room_of(info: Any) -> str | None:
    extra = getattr(info, "extra", None) or {}
    room = extra.get("room") or extra.get("room_name")
    return str(room) if room else None


_FW_KEYS = ("fw_version", "cloud_fw_version", "fw_ver", "firmware_version", "firmware")
_NATIVE_PARSE_VERSION_KEY = getattr(
    __import__("unihome.core.native", fromlist=["get_native_core"]).get_native_core(),
    "parse_version_key",
    None,
)


def version_key(v: str) -> tuple[int, ...]:
    """``"1.4.1_0012"`` -> ``(1, 4, 1, 12)`` for ordering firmware versions."""
    if _NATIVE_PARSE_VERSION_KEY is not None:
        return _NATIVE_PARSE_VERSION_KEY(str(v))
    return tuple(int(x) for x in _DIGIT_RE.findall(v)[:8])


def sw_version(info: Any) -> str | None:
    """Newest firmware version any source reported (cloud list, central hub, LAN info)."""
    extra = getattr(info, "extra", None) or {}
    found: list[str] = []
    for src in (extra, extra.get("extra") if isinstance(extra.get("extra"), Mapping) else {}):
        for k in _FW_KEYS:
            v = src.get(k)
            if isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip():
                found.append(str(v).strip()[:64])
    if not found:
        return None
    return max(found, key=version_key)     # max keeps the first of equal keys


def manufacturer(model: str | None) -> str:
    vendor = (model or "").split(".", 1)[0].lower()
    return {
        "lumi": "Aqara",
        "yeelink": "Yeelight",
        "zhimi": "Smartmi",
        "chuangmi": "Chuangmi",
        "roborock": "Roborock",
        "dreame": "Dreame",
        "narwa": "Narwal",
        "narwal": "Narwal",
        "yunwhale": "Narwal",
        "dmaker": "Dmaker",
        "gree": "Gree",
        "midea": "Midea",
        "daikin": "Daikin",
        "aux": "AUX",
        "broadlink": "Broadlink",
        "tuya": "Tuya",
        "haier": "Haier",
        "zhonghong": "ZhongHong",
        "aqara": "Aqara",
        "bosch": "Bosch",
        "siemens": "Siemens",
        "neff": "Neff",
        "gaggenau": "Gaggenau",
        "homeconnect": "Bosch / Siemens",
        "tplink": "TP-Link",
        "shelly": "Shelly",
        "yeelight": "Yeelight",
        "wiz": "WiZ",
        "hue": "Philips Hue",
        "signify": "Philips Hue",
    }.get(vendor, "Xiaomi")


_bind_runtime_domains(sys.modules[__name__])
