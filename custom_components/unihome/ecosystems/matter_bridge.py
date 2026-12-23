# ruff: noqa: E402, F401, F811, F821, F822
"""Home Assistant manager for Matter & Google Home bridge (HAMH / Matterbridge / native HA).

Zero startup overhead when disabled: no background timers or network requests run until
enabled or explicitly invoked by the Ecosystems -> Bridge UI.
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
from collections.abc import Mapping, Sequence
import copy
import logging
import os
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from unihome.platforms.matter_bridge import (
    DEFAULT_HAMH_URL,
    DEFAULT_MATTERBRIDGE_URL,
    DOMAIN_TO_MATTER,
    BridgeFilter,
    EntitySnapshot,
    MatterBridgeClient,
    MatterBridgeClientError,
    build_export_config,
    build_filter_preview,
    detect_local_bridge_servers,
    export_hamh_bridge_config,
    generate_pairing_info,
    normalize_bridge_url,
)

from .._util import (
    area_name_map,
    enum_str,
    get_entity_entry,
)
from ..const import DOMAIN
from ..core.redact import resolve_masked_secret
from .config import devices_for_config_entries

_LOG = logging.getLogger(__name__)
STORE_VERSION = 1
STORE_KEY = f"{DOMAIN}.matter_bridge"
INJECT_BRIDGE_CLIENT = "matter_bridge_client_factory"

_DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "backend": "auto",
    "base_url": DEFAULT_HAMH_URL,
    "auth_token": "",
    "bridge_name": "UniHome Google Bridge",
    "bridge_port": 5540,
    "country_code": "CN",
    "passcode": 20202021,
    "discriminator": 3840,
    "vendor_id": 0xFFF1,
    "product_id": 0x8000,
    "project_id": "",
    "selected_bridge_id": "",
    "filter": {
        "mode": "include",
        "domains": ["light", "switch", "climate", "cover", "fan"],
        "areas": [],
        "labels": [],
        "include_entities": [],
        "exclude_entities": [],
        "merge_companion_sensors": True,
        "expose_unavailable": False,
    },
}


def _normalize_config(raw: Any) -> dict[str, Any]:
    d = raw if isinstance(raw, Mapping) else {}
    flt = BridgeFilter.from_mapping(d.get("filter") if isinstance(d.get("filter"), Mapping) else _DEFAULT_CONFIG["filter"])
    backend = str(d.get("backend") or "auto").strip().lower()
    if backend not in ("auto", "smartcore", "hamh", "matterbridge"):
        backend = "auto"
    raw_url = str(d.get("base_url") or DEFAULT_HAMH_URL).strip()
    try:
        base_url = normalize_bridge_url(raw_url)
    except MatterBridgeClientError:
        base_url = DEFAULT_HAMH_URL

    def _int_bound(key: str, default: int, lo: int, hi: int) -> int:
        val = d.get(key, default)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return default
        return max(lo, min(hi, int(val)))

    return {
        "enabled": bool(d.get("enabled", False)),
        "backend": backend,
        "base_url": base_url,
        "auth_token": str(d.get("auth_token") or "").strip(),
        "bridge_name": str(d.get("bridge_name") or _DEFAULT_CONFIG["bridge_name"]).strip()
        or _DEFAULT_CONFIG["bridge_name"],
        "bridge_port": _int_bound("bridge_port", 5540, 1024, 65535),
        "country_code": (str(d.get("country_code") or "CN").strip().upper()[:2]) or "CN",
        "passcode": _int_bound("passcode", 20202021, 1, 99_999_998),
        "discriminator": _int_bound("discriminator", 3840, 0, 4095),
        "vendor_id": _int_bound("vendor_id", 0xFFF1, 0, 0xFFFF),
        "product_id": _int_bound("product_id", 0x8000, 0, 0xFFFF),
        "project_id": str(d.get("project_id") or "").strip(),
        "selected_bridge_id": str(d.get("selected_bridge_id") or "").strip(),
        "filter": flt.to_dict(),
    }


def _area_name_map(hass: Any) -> dict[str, str]:
    try:
        from homeassistant.helpers import area_registry as ar

        area_reg = ar.async_get(hass)
    except Exception:
        return {}
    return area_name_map(area_reg)


def _public_config(cfg: Mapping[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(dict(cfg))
    tok = str(out.pop("auth_token", "") or "")
    out["has_auth_token"] = bool(tok)
    out["masked_token"] = "••••" if tok else ""
    return out


def _collect_ha_entities(hass: Any, flt: BridgeFilter | None = None) -> list[EntitySnapshot]:
    if hass is None or not hasattr(hass, "states"):
        return []
    try:
        all_states = hass.states.async_all()
    except Exception:
        return []
    if not all_states:
        return []

    cand_states: list[tuple[str, Any]] = []
    include_eids = set(flt.include_entities) if flt is not None else set()
    exclude_eids = set(flt.exclude_entities) if flt is not None else set()
    scope_domains = set(flt.domains) if flt is not None else set()
    simple_include = bool(
        flt is not None and flt.mode == "include" and not flt.areas and not flt.labels and scope_domains
    )

    for st in all_states:
        eid = str(getattr(st, "entity_id", "") or "").strip()
        if not eid or "." not in eid:
            continue
        if flt is not None:
            eid_low = eid.lower()
            dom = eid_low.partition(".")[0]
            if dom not in DOMAIN_TO_MATTER:
                continue
            if not flt.expose_unavailable and str(getattr(st, "state", "") or "").lower() == "unavailable":
                continue
            if eid_low in exclude_eids:
                continue
            if simple_include and eid_low not in include_eids and dom not in scope_domains:
                continue
        cand_states.append((eid, st))

    if not cand_states:
        return []

    ent_reg: Any = None
    dev_reg: Any = None
    area_names = _area_name_map(hass)
    try:
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
    except Exception:
        pass

    dev_area_cache: dict[str, str] = {}
    snaps: list[EntitySnapshot] = []
    for eid, st in cand_states:
        did = ""
        aid = ""
        aname = ""
        lbls: tuple[str, ...] = ()
        if ent_reg is not None:
            entry = get_entity_entry(ent_reg, eid)
            if entry is not None:
                if (
                    getattr(entry, "disabled_by", None) is not None
                    or getattr(entry, "hidden_by", None) is not None
                    or enum_str(getattr(entry, "entity_category", None)) in ("config", "diagnostic")
                ):
                    continue
                did = str(getattr(entry, "device_id", "") or "").strip()
                aid = str(getattr(entry, "area_id", "") or "").strip()
                if not aid and did and dev_reg is not None:
                    if did in dev_area_cache:
                        aid = dev_area_cache[did]
                    else:
                        dev = dev_reg.async_get(did) if hasattr(dev_reg, "async_get") else None
                        aid = str(getattr(dev, "area_id", "") or "").strip() if dev is not None else ""
                        dev_area_cache[did] = aid
                aname = area_names.get(aid, "") if aid else ""
                lbls = tuple(str(x) for x in (getattr(entry, "labels", None) or ()) if str(x))

        attrs = getattr(st, "attributes", None)
        attrs_map = dict(attrs) if isinstance(attrs, Mapping) else {}
        if aname and not attrs_map.get("area_name"):
            attrs_map["area_name"] = aname
        snaps.append(
            EntitySnapshot.from_mapping(
                {
                    "entity_id": eid,
                    "state": getattr(st, "state", "unknown"),
                    "name": attrs_map.get("friendly_name") or eid,
                    "device_class": attrs_map.get("device_class") or "",
                    "device_id": did,
                    "area_id": aid,
                    "labels": lbls,
                    "attributes": attrs_map,
                }
            )
        )
    return snaps


def _ha_native_status(hass: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "matter": {"configured": False, "loaded": 0, "disabled": 0, "device_count": 0},
        "google_assistant": {
            "configured": False,
            "loaded": 0,
            "request_sync_service": False,
        },
        "supervisor": bool(os.environ.get("SUPERVISOR_TOKEN")),
    }
    if hass is None:
        return out
    try:
        entries = getattr(hass, "config_entries", None)
        if entries is not None:
            matter_entries = list(entries.async_entries("matter") or ())
            out["matter"]["configured"] = bool(matter_entries)
            out["matter"]["loaded"] = sum(
                1 for e in matter_entries if getattr(getattr(e, "state", None), "name", "") == "LOADED"
            )
            out["matter"]["disabled"] = sum(1 for e in matter_entries if getattr(e, "disabled_by", None) is not None)
            ga_entries = list(entries.async_entries("google_assistant") or ())
            out["google_assistant"]["configured"] = bool(ga_entries)
            out["google_assistant"]["loaded"] = sum(
                1 for e in ga_entries if getattr(getattr(e, "state", None), "name", "") == "LOADED"
            )
            if matter_entries:
                matter_ids = [str(getattr(e, "entry_id", "")) for e in matter_entries if getattr(e, "entry_id", None)]
                try:
                    from homeassistant.helpers import device_registry as dr

                    out["matter"]["device_count"] = len(
                        devices_for_config_entries(dr.async_get(hass), matter_ids, dr)
                    )
                except Exception:
                    pass
    except Exception:
        pass
    try:
        svcs = getattr(hass, "services", None)
        if svcs is not None and hasattr(svcs, "has_service"):
            out["google_assistant"]["request_sync_service"] = bool(
                svcs.has_service("google_assistant", "request_sync")
            )
    except Exception:
        pass
    return out


from .base import EcosystemAdapter


_load_split_part('_matter_bridge_matterbridgemanager_1_1', globals())
class MatterBridgeManager(_MatterBridgeManagerSplitMixin1, EcosystemAdapter):
    """Private Store-backed Matter & Google Home bridge manager."""
    __slots__ = ("_config", "_lock", "_store", "entry_id", "hass")
    def __init__(self, hass: HomeAssistant, entry_id: str = DOMAIN) -> None:
        self.hass = hass
        self.entry_id = str(entry_id or DOMAIN)
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, STORE_KEY, private=True)
        self._config: dict[str, Any] | None = None
        self._lock = asyncio.Lock()


def matter_bridge_summary(
    hass: Any,
    entry: Any = None,
    *,
    cached_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build synchronous, zero-I/O Matter Bridge summary for bridges_summary."""
    if isinstance(cached_summary, Mapping) and "config" in cached_summary:
        return dict(cached_summary)
    eid = str(getattr(entry, "entry_id", DOMAIN) or DOMAIN)
    data = getattr(hass, "data", None)
    bucket = (data.get(DOMAIN) or {}).get("_matter_bridge") if isinstance(data, Mapping) else None
    cfg = _normalize_config(bucket.get(eid) if isinstance(bucket, Mapping) else None)
    return {
        "config": _public_config(cfg),
        "native_ha": _ha_native_status(hass),
    }


def matter_bridge_manager(hass: HomeAssistant, entry: Any = None) -> MatterBridgeManager:
    """Return a cached :class:`MatterBridgeManager` bound to *hass* (and optional *entry*)."""
    eid = str(getattr(entry, "entry_id", DOMAIN) or DOMAIN)
    data = getattr(hass, "data", None)
    if not isinstance(data, dict):
        return MatterBridgeManager(hass, eid)
    managers = data.setdefault(DOMAIN, {}).setdefault("_matter_bridge_managers", {})
    mgr = managers.get(eid)
    if mgr is None or mgr.hass is not hass:
        mgr = MatterBridgeManager(hass, eid)
        managers[eid] = mgr
    return mgr


async def async_quick_setup(
    hass: HomeAssistant,
    entry: Any = None,
    *,
    preset: str = "google_safe",
    areas: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run one-click Matter bridge detection, safe filter setup, and bridge commissioning."""
    return await matter_bridge_manager(hass, entry).async_quick_setup(preset=preset, areas=areas)


__all__ = [
    "INJECT_BRIDGE_CLIENT",
    "MatterBridgeManager",
    "async_quick_setup",
    "matter_bridge_manager",
    "matter_bridge_summary",
]
