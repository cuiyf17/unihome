# ruff: noqa: E402, F401, F811, F821, F822
"""SmartCore OmniSwitchboard manager unifying HAP, Matter, Gemini, Drivers, and HA via Rust OmniStateEngine."""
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
from collections.abc import Iterable, Iterator, Mapping, MutableMapping
from contextlib import suppress
import logging
import math
import re
import time
from typing import Any
import uuid

from homeassistant.core import Context, HomeAssistant, callback

from unihome.net.jsonwire import dumps_compact as _json_dumps, loads as _json_loads

from .._util import (
    accepts_kw,
    enum_str,
    get_entity_entry,
    iter_area_entries,
    iter_device_entries,
    run_blocking,
    update_entry_options,
)

_LOG = logging.getLogger(__name__)
_DRAIN_INTERVAL_S = 0.05
_DRAIN_IDLE_MAX_S = 0.25
_SELF_CTX_TTL_MS = 2500

_INGEST_NOOP = 0
_INGEST_PUSHED = 1 << 0
_INGEST_REMOVED = 1 << 1
_INGEST_NEED_META = 1 << 2
_INGEST_ADMITTED_HAP = 1 << 3
_INGEST_ADMITTED_MATTER = 1 << 4


def _get_native() -> Any:
    from ..native import get_native_core

    return get_native_core()


class _RustLastPushedView(MutableMapping[str, tuple[str, dict[str, Any]]]):
    """Zero-duplication MutableMapping proxy reading `(state, attrs)` straight from Rust `OmniStateEngine`."""

    __slots__ = ("_fallback", "_mgr")

    def __init__(self, mgr: SmartCoreOmniManager) -> None:
        self._mgr = mgr
        self._fallback: dict[str, tuple[str, dict[str, Any]]] = {}

    def __getitem__(self, key: str) -> tuple[str, dict[str, Any]]:
        eng = self._mgr._state_engine
        if eng is not None:
            got = eng.get_last_pushed(key)
            if got is not None:
                return (str(got[0]), dict(got[1]))
        if key in self._fallback:
            return self._fallback[key]
        raise KeyError(key)

    def __setitem__(self, key: str, value: tuple[str, dict[str, Any]]) -> None:
        self._fallback[key] = value

    def __delitem__(self, key: str) -> None:
        removed = False
        eng = self._mgr._state_engine
        if eng is not None:
            removed = bool(eng.drop_last_pushed(key))
        if key in self._fallback:
            del self._fallback[key]
            removed = True
        if not removed:
            raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        eng = self._mgr._state_engine
        seen: set[str] = set()
        if eng is not None:
            for k in eng.all_last_pushed_eids():
                seen.add(k)
                yield k
        for k in self._fallback:
            if k not in seen:
                yield k

    def __len__(self) -> int:
        eng = self._mgr._state_engine
        if eng is None:
            return len(self._fallback)
        eids = set(eng.all_last_pushed_eids())
        eids.update(self._fallback)
        return len(eids)

    def clear(self) -> None:
        self._fallback.clear()
        eng = self._mgr._state_engine
        if eng is not None:
            for k in eng.all_last_pushed_eids():
                eng.drop_last_pushed(k)


def _compile_hap_rust_filters(nat: Any, hap_mgr: Any) -> list[Any]:
    """Compile running primary & sub-bridge HAP filter dicts into Rust `CompiledEntityFilter`s."""
    flt_cls = getattr(nat, "CompiledEntityFilter", None)
    if not callable(flt_cls) or hap_mgr is None:
        return []
    out: list[Any] = []
    cfg = getattr(hap_mgr, "_config", None) or {}
    if getattr(hap_mgr, "_server", None) is not None:
        active = cfg.get("active")
        flt = active.get("filter") if isinstance(active, Mapping) else None
        out.append(flt_cls(flt if isinstance(flt, Mapping) else None))
    bridges = cfg.get("bridges") or {}
    for bid in getattr(hap_mgr, "_sub_servers", ()) or ():
        bcfg = bridges.get(bid)
        flt = bcfg.get("filter") if isinstance(bcfg, Mapping) else None
        out.append(flt_cls(flt if isinstance(flt, Mapping) else None))
    return out


def _compile_matter_rust_filter(nat: Any, mat_mgr: Any) -> Any:
    """Compile simple single-clause Matter filters into Rust `CompiledEntityFilter`, else `None` for fallback."""
    flt_cls = getattr(nat, "CompiledEntityFilter", None)
    if not callable(flt_cls) or mat_mgr is None or not getattr(mat_mgr, "_running", False):
        return None
    if getattr(mat_mgr, "_bridged_eids", None) is None:
        return None
    flt = (getattr(mat_mgr, "_config", None) or {}).get("filter")
    if not isinstance(flt, Mapping) or not flt:
        return flt_cls(None)
    raw_flt = flt.get("raw_hamh_filter")
    raw_inc_mode = raw_flt.get("includeMode") if isinstance(raw_flt, Mapping) else None
    inc_all = (
        str(flt.get("include_mode") or flt.get("includeMode") or raw_inc_mode or "any")
        .strip()
        .lower()
        == "all"
    )
    has_sec_inc = bool(flt.get("areas") or flt.get("labels") or flt.get("platforms"))
    has_pri_inc = bool(flt.get("domains") or flt.get("include_entities") or flt.get("include_patterns"))
    mode = str(flt.get("mode") or ("include" if (has_pri_inc or has_sec_inc) else "all")).strip().lower()
    if not has_pri_inc and not has_sec_inc and mode == "include":
        return None
    if inc_all or (has_pri_inc and has_sec_inc):
        return None
    translated = {
        "include_domains": list(flt.get("domains") or ()),
        "include_entities": list(flt.get("include_entities") or ()),
        "include_entity_globs": list(flt.get("include_patterns") or ()),
        "include_areas": list(flt.get("areas") or ()),
        "include_labels": list(flt.get("labels") or ()),
        "include_platforms": list(flt.get("platforms") or ()),
        "exclude_domains": list(flt.get("exclude_domains") or ()),
        "exclude_entities": list(flt.get("exclude_entities") or ()),
        "exclude_entity_globs": list(flt.get("exclude_patterns") or ()),
        "exclude_areas": list(flt.get("exclude_areas") or ()),
        "exclude_labels": list(flt.get("exclude_labels") or ()),
        "exclude_platforms": list(flt.get("exclude_platforms") or ()),
    }
    return flt_cls(translated)


from .base import ManagedBridge


_load_split_part('_omni_bridge_smartcoreomnimanager_1_1', globals())
_load_split_part('_omni_bridge_smartcoreomnimanager_2_2', globals())
_load_split_part('_omni_bridge_smartcoreomnimanager_3_3', globals())
class SmartCoreOmniManager(_SmartCoreOmniManagerSplitMixin1, _SmartCoreOmniManagerSplitMixin2, _SmartCoreOmniManagerSplitMixin3, ManagedBridge):
    """Owns the shared Rust ``OmniSwitchboard`` + ``OmniStateEngine`` & coordinates HAP, Matter, and Gemini."""
    __slots__ = (
        "_bg_tasks",
        "_bridge_only_desc_map",
        "_bridge_refresh_pending",
        "_bus_unsubs",
        "_did_to_eids",
        "_drain_pending",
        "_drain_running",
        "_drain_task",
        "_eid_to_ent_desc",
        "_entity_meta",
        "_er_mod",
        "_er_unsub",
        "_gemini",
        "_ha_started_unsub",
        "_ha_unsub",
        "_hap",
        "_internal_opt_snapshot",
        "_last_pushed",
        "_matter",
        "_mdns",
        "_native",
        "_objs_index_sig",
        "_self_ctx",
        "_stagger",
        "_started",
        "_state_engine",
        "_stopped",
        "_switchboard",
        "_tracked_eids",
        "_wakeup_fd",
        "hass",
        "rt",
    )
    def __init__(self, hass: HomeAssistant, rt: Any) -> None:
        self.hass = hass
        self.rt = rt
        self._native: Any = None
        self._switchboard: Any = None
        self._state_engine: Any = None
        self._mdns: Any = None
        self._stagger: Any = None
        self._hap: Any = None
        self._matter: Any = None
        self._gemini: Any = None
        self._drain_task: asyncio.Task[Any] | None = None
        self._drain_running = False
        self._drain_pending = False
        self._wakeup_fd: int | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._ha_started_unsub: Any = None
        self._ha_unsub: Any = None
        self._er_unsub: Any = None
        self._bus_unsubs: list[Any] = []
        self._self_ctx: dict[str, float] = {}
        self._entity_meta: dict[str, dict[str, Any]] = {}
        self._did_to_eids: dict[str, tuple[str, ...]] = {}
        self._eid_to_ent_desc: dict[str, tuple[Any, str, Any, Any]] = {}
        self._objs_index_sig: tuple[int, int] | None = None
        self._bridge_only_desc_map: dict[str, tuple[str, Any]] = {}
        self._bridge_refresh_pending = False
        self._last_pushed: MutableMapping[str, tuple[str, dict[str, Any]]] = _RustLastPushedView(self)
        self._tracked_eids: frozenset[str] | None = None
        self._er_mod: Any = None
        self._internal_opt_snapshot: str | None = None
        self._started = False
        self._stopped = False


_ORIG_PUSH_ONE = SmartCoreOmniManager._push_snapshot_to_switchboard
_SANITIZE_FN: Any = False


def _json_safe_dict(raw: Mapping[str, Any]) -> dict[str, Any]:
    global _SANITIZE_FN
    if _SANITIZE_FN is False:
        with suppress(Exception):
            _SANITIZE_FN = getattr(_get_native(), "sanitize_ha_attrs_py", None)
        if not callable(_SANITIZE_FN):
            _SANITIZE_FN = None
    if _SANITIZE_FN is not None:
        return _SANITIZE_FN(raw)
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if str(k) in ("entity_picture", "icon", "access_token"):
            continue
        if (isinstance(v, float) and math.isfinite(v)) or isinstance(v, (str, int, bool)) or v is None:
            out[str(k)] = v
        elif isinstance(v, (list, tuple)):
            out[str(k)] = [
                x
                for x in v
                if (isinstance(x, float) and math.isfinite(x)) or isinstance(x, (str, int, bool)) or x is None
            ][:16]
    return out


__all__ = ["SmartCoreOmniManager"]
