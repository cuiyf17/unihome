"""SmartCore OmniSwitchboard manager unifying HAP, Matter, Gemini, Drivers, and HA."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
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
_MAX_SELF_CONTEXTS = 2048
_PRUNE_SELF_CONTEXTS_AT = 64


def _get_native() -> Any:
    from ..native import get_native_core

    return get_native_core()


class SmartCoreOmniManager:
    """Owns the shared Rust ``OmniSwitchboard`` & coordinates HAP, Matter, and Gemini."""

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
        self._bus_unsubs: list[Any] = []
        self._self_ctx: dict[str, float] = {}
        self._entity_meta: dict[str, dict[str, Any]] = {}
        self._did_to_eids: dict[str, tuple[str, ...]] = {}
        self._eid_to_ent_desc: dict[str, tuple[Any, str, Any, Any]] = {}
        self._objs_index_sig: tuple[int, int] | None = None
        self._bridge_only_desc_map: dict[str, tuple[str, Any]] = {}
        self._bridge_refresh_pending = False
        self._last_pushed: dict[str, tuple[str, dict[str, Any]]] = {}
        self._tracked_eids: frozenset[str] | None = None
        self._er_mod: Any = None
        self._internal_opt_snapshot: str | None = None
        self._started = False
        self._stopped = False

    def _ensure_rust_core(self) -> Any:
        if self._switchboard is None:
            nat = _get_native()
            self._native = nat
            self._switchboard = nat.OmniSwitchboard(1500)
            self._mdns = nat.MdnsAdvertiser(self._switchboard)
            stagger_cls = getattr(nat, "BatchStaggerQueue", None)
            if callable(stagger_cls):
                with suppress(Exception):
                    self._stagger = stagger_cls()
            with suppress(Exception):
                from unihome.net.io_hub import bind_switchboard

                bind_switchboard(self._switchboard)
        return self._switchboard

    def _invalidate_entity_index(self, eid: str | None = None) -> None:
        if eid is None:
            self._eid_to_ent_desc.clear()
            self._objs_index_sig = None
            return
        self._eid_to_ent_desc.pop(eid, None)
        for d_key, eids in list(self._did_to_eids.items()):
            if eid in eids:
                kept = tuple(item for item in eids if item != eid)
                if kept:
                    self._did_to_eids[d_key] = kept
                else:
                    self._did_to_eids.pop(d_key, None)
        stagger = self._stagger
        if stagger is not None and callable(getattr(stagger, "remove_target", None)):
            with suppress(Exception):
                stagger.remove_target(eid)

    def _resolve_ent_desc(self, did: str, eid: str) -> tuple[str, Any, Any]:
        mgr = getattr(self.rt, "manager", None)
        objs = getattr(mgr, "objects", None) if mgr is not None else None
        if isinstance(objs, Mapping):
            sig = (id(objs), len(objs))

            def _rebuild_idx() -> None:
                idx: dict[str, tuple[Any, str, Any, Any]] = {}
                for obj_key, ent in objs.items():
                    ent_eid = getattr(ent, "entity_id", None)
                    ent_did = str(getattr(ent, "did", "") or "")
                    ent_desc = getattr(ent, "desc", None)
                    if isinstance(ent_eid, str) and ent_eid and ent_desc is not None:
                        idx[ent_eid] = (obj_key, ent_did, ent_desc, ent)
                self._eid_to_ent_desc = idx
                self._objs_index_sig = sig

            rebuilt = False
            if self._objs_index_sig != sig:
                _rebuild_idx()
                rebuilt = True
            hit = self._eid_to_ent_desc.get(eid)
            if hit is not None:
                h_key, h_did, h_desc, h_ent = hit
                if not (
                    objs.get(h_key) is h_ent
                    and getattr(h_ent, "entity_id", None) == eid
                    and getattr(h_ent, "desc", None) is h_desc
                    and str(getattr(h_ent, "did", "") or "") == h_did
                ):
                    if not rebuilt:
                        _rebuild_idx()
                        rebuilt = True
                        hit = self._eid_to_ent_desc.get(eid)
                    else:
                        hit = None
            elif eid and not rebuilt and eid not in self._bridge_only_desc_map:
                _rebuild_idx()
                rebuilt = True
                hit = self._eid_to_ent_desc.get(eid)
            if hit is not None:
                _, h_did, h_desc, h_ent = hit
                if not did or h_did == did:
                    return (did or h_did), h_desc, h_ent
        bo_entry = self._bridge_only_desc_map.get(eid)
        if bo_entry is not None and (not did or bo_entry[0] == did):
            bo_did, bo_desc = bo_entry
            ent_obj = objs.get(f"{bo_did}_{getattr(bo_desc, 'key', '')}") if isinstance(objs, Mapping) else None
            return bo_did, bo_desc, ent_obj
        if mgr is not None and hasattr(mgr, "entity_rows"):
            with suppress(Exception):
                rows = mgr.entity_rows(did)
                matched = next((r for r in rows if r.get("entity_id") == eid), None)
                if matched is not None:
                    descs = (getattr(mgr, "descs", None) or {}).get(did, ())
                    desc = next((d for d in descs if getattr(d, "key", None) == matched.get("key")), None)
                    if desc is not None:
                        ent_obj = objs.get(f"{did}_{getattr(desc, 'key', '')}") if isinstance(objs, Mapping) else None
                        return did, desc, ent_obj
        return did, None, None

    @property
    def switchboard(self) -> Any:
        return self._ensure_rust_core()

    @property
    def mdns(self) -> Any:
        self._ensure_rust_core()
        return self._mdns

    @property
    def hap(self) -> Any:
        if self._hap is None:
            from .smartcore_hap import SmartCoreHapManager

            self._hap = SmartCoreHapManager(self.hass, self)
        return self._hap

    @property
    def matter(self) -> Any:
        if self._matter is None:
            from .smartcore_matter import SmartCoreMatterManager

            self._matter = SmartCoreMatterManager(self.hass, self)
        return self._matter

    @property
    def gemini(self) -> Any:
        if self._gemini is None:
            from ..ai.gemini_home import SmartCoreGeminiManager

            self._gemini = SmartCoreGeminiManager(self.hass, self)
        return self._gemini

    def is_runtime_running(self) -> bool:
        if self._switchboard is None:
            return False
        return bool(self._switchboard.is_runtime_running())

    # ------------------------------------------------------------------ HA sync

    def _get_entity_registry(self) -> Any:
        if self._er_mod is None:
            from homeassistant.helpers import entity_registry as er

            self._er_mod = er
        return self._er_mod.async_get(self.hass)

    def recompute_tracked_entities(self) -> None:
        """Restrict hot state listeners to entities exposed by active filtered bridges."""
        sets: list[frozenset[str]] = []
        any_running = False
        unbounded = False
        if self._hap is not None and getattr(self._hap, "_running", False):
            any_running = True
            bridged = getattr(self._hap, "_bridged_eids", None)
            if bridged is None:
                unbounded = True
            else:
                sets.append(bridged)
        if not unbounded and self._matter is not None and getattr(self._matter, "_running", False):
            any_running = True
            bridged = getattr(self._matter, "_bridged_eids", None)
            if bridged is None:
                unbounded = True
            else:
                sets.append(bridged)
        if not unbounded and self._gemini is not None and getattr(self._gemini, "_running", False):
            any_running = True
            exp = getattr(self._gemini, "_resolved_exposed", None)
            cfg_exp = getattr(self._gemini, "_config", {}).get("exposed_entities")
            target = cfg_exp if cfg_exp is not None else exp
            if target is None:
                unbounded = True
            else:
                sets.append(frozenset(str(e) for e in target if e))
        if not any_running or unbounded:
            self._tracked_eids = None
            self._invalidate_entity_index()
            return
        tracked = frozenset().union(*sets) if sets else frozenset()
        self._tracked_eids = tracked
        self._invalidate_entity_index()
        if self._last_pushed:
            self._last_pushed = {k: v for k, v in self._last_pushed.items() if k in tracked}

    def _refresh_did_index(self, did_by_eid: Mapping[str, str] | None = None) -> None:
        mapping = self._unihome_did_map() if did_by_eid is None else did_by_eid
        by_did: dict[str, list[str]] = {}
        for eid, did in mapping.items():
            by_did.setdefault(did, []).append(eid)
        self._did_to_eids = {did: tuple(eids) for did, eids in by_did.items()}

    @staticmethod
    def _bridge_only_eid(did: str, desc: Any, ent_reg: Any = None) -> str | None:
        from ..const import DOMAIN
        from ..entity import effective_platform

        domain = effective_platform(desc)
        if domain is None:
            return None
        key = str(getattr(desc, "key", "") or "state")
        get_eid = getattr(ent_reg, "async_get_entity_id", None) if ent_reg is not None else None
        if callable(get_eid):
            with suppress(Exception):
                existing = get_eid(domain, DOMAIN, f"{did}_{key}")
                if isinstance(existing, str) and existing:
                    return existing
        slug = re.sub(r"[^a-z0-9_]+", "_", f"{did}_{key}".lower()).strip("_")
        return f"{domain}.unihome_bo_{slug}"

    def _bridge_only_state_attrs(
        self,
        did: str,
        info: Any,
        desc: Any,
    ) -> tuple[str, dict[str, Any]]:
        if not self.rt.available(did):
            return "unavailable", {}
        opts = getattr(desc, "options", None) or {}
        attrs: dict[str, Any] = {}
        dev_name = str(getattr(info, "name", None) or did).strip()
        desc_name = str(getattr(desc, "name", None) or getattr(desc, "key", "") or "").strip()
        attrs["friendly_name"] = f"{dev_name} {desc_name}".strip() if desc_name and not getattr(desc, "primary", False) else dev_name
        unit = getattr(desc, "unit", None) or opts.get("unit_of_measurement")
        if unit:
            attrs["unit_of_measurement"] = unit
        dc = getattr(desc, "device_class", None) or opts.get("device_class")
        if dc:
            attrs["device_class"] = str(dc)

        from ..entity import effective_platform

        domain = effective_platform(desc) or "sensor"
        props = getattr(desc, "props", None) or {}

        def _val(prop_key: str) -> Any:
            ref = props.get(prop_key)
            if ref is None:
                return None
            return self.rt.value(did, ref.siid, ref.piid)

        if domain in ("switch", "light", "fan"):
            raw_on = _val("on")
            inv = bool(opts.get("invert", False))
            state_str = "unknown" if raw_on is None else ("on" if (not bool(raw_on) if inv else bool(raw_on)) else "off")
            if domain == "light":
                bri = _val("brightness")
                if bri is not None:
                    attrs["brightness"] = bri
                ct = _val("color_temp_kelvin") or _val("color_temperature")
                if ct is not None:
                    attrs["color_temp_kelvin"] = ct
            elif domain == "fan":
                pct = _val("percentage") or _val("speed")
                if pct is not None:
                    attrs["percentage"] = pct
            return state_str, attrs

        if domain == "binary_sensor":
            raw_v = _val("on")
            if raw_v is None:
                raw_v = _val("value")
            if raw_v is None and props:
                first_ref = next(iter(props.values()))
                raw_v = self.rt.value(did, first_ref.siid, first_ref.piid)
            inv = bool(opts.get("invert", False))
            state_str = "unknown" if raw_v is None else ("on" if (not bool(raw_v) if inv else bool(raw_v)) else "off")
            return state_str, attrs

        if domain == "climate":
            on_val = _val("on")
            mode_val = _val("mode")
            cur_t = _val("temperature") or _val("current_temperature")
            tgt_t = _val("target_temperature")
            if cur_t is not None:
                attrs["current_temperature"] = cur_t
            if tgt_t is not None:
                attrs["temperature"] = tgt_t
            if on_val is False:
                state_str = "off"
            elif isinstance(mode_val, str) and mode_val:
                state_str = mode_val.lower()
            elif on_val is True:
                state_str = "heat_cool"
            else:
                state_str = "unknown"
            return state_str, attrs

        if domain == "cover":
            pos = _val("current_position")
            if pos is not None:
                attrs["current_position"] = pos
            status = _val("status")
            state_str = str(status).lower() if isinstance(status, str) and status else ("open" if pos and pos > 0 else "closed" if pos == 0 else "unknown")
            return state_str, attrs

        for k in ("value", "state", "status"):
            v = _val(k)
            if v is not None:
                return str(v), attrs
        for ref in props.values():
            v = self.rt.value(did, ref.siid, ref.piid)
            if v is not None:
                return str(v), attrs
        return "unknown", attrs

    def _load_registries(self) -> tuple[dict[str, str], dict[str, str], Any]:
        area_names: dict[str, str] = {}
        dev_areas: dict[str, str] = {}
        ent_reg: Any = None
        try:
            from homeassistant.helpers import (
                area_registry as ar,
                device_registry as dr,
            )

            for area in iter_area_entries(ar.async_get(self.hass)):
                aid = str(getattr(area, "id", "") or "").strip()
                name = str(getattr(area, "name", "") or "").strip()
                if aid and name:
                    area_names[aid] = name
            for dev in iter_device_entries(dr.async_get(self.hass)):
                did_reg = str(getattr(dev, "id", "") or "").strip()
                aid = str(getattr(dev, "area_id", "") or "").strip()
                if did_reg and aid:
                    dev_areas[did_reg] = aid
            ent_reg = self._get_entity_registry()
        except Exception:
            pass
        return area_names, dev_areas, ent_reg

    @staticmethod
    def _is_entry_filtered(entry: Any) -> bool:
        if entry is None:
            return False
        return bool(
            getattr(entry, "disabled_by", None) is not None
            or getattr(entry, "hidden_by", None) is not None
            or enum_str(getattr(entry, "entity_category", None)) in ("config", "diagnostic")
        )

    @staticmethod
    def _meta_from_sources(
        eid: str,
        attrs: Mapping[str, Any],
        entry: Any,
        area_names: Mapping[str, str],
        dev_areas: Mapping[str, str],
        unihome_did: str,
    ) -> dict[str, Any]:
        aid = str(getattr(entry, "area_id", "") or "").strip() if entry is not None else ""
        if not aid and entry is not None:
            dev_id = str(getattr(entry, "device_id", "") or "").strip()
            aid = dev_areas.get(dev_id, "")
        area_name = area_names.get(aid, "") or str(attrs.get("area_name") or "")
        raw_aliases = list(getattr(entry, "aliases", None) or ()) if entry is not None else []
        aliases = list(dict.fromkeys(str(a).strip() for a in raw_aliases if str(a).strip()))
        labels = (
            [str(x).strip() for x in (getattr(entry, "labels", None) or ()) if str(x).strip()]
            if entry is not None
            else []
        )
        platform = str(getattr(entry, "platform", "") or "").strip() if entry is not None else ""
        name = str(
            (getattr(entry, "name", None) if entry is not None else None)
            or attrs.get("friendly_name")
            or (getattr(entry, "original_name", None) if entry is not None else None)
            or eid
        ).strip()
        return {
            "did": unihome_did,
            "name": name,
            "room": area_name,
            "area_id": aid,
            "area_name": area_name,
            "aliases": aliases,
            "labels": labels,
            "platform": platform,
        }

    def build_entity_snapshots(self) -> list[dict[str, Any]]:
        """Collect all HA states enriched with live Room, Labels, Aliases, and UniHome DID."""
        states_mgr = getattr(self.hass, "states", None)
        all_states: list[Any] = []
        if states_mgr is not None:
            with suppress(Exception):
                all_states = list(states_mgr.async_all())

        area_names, dev_areas, ent_reg = self._load_registries()
        did_by_eid = self._unihome_did_map()
        self._refresh_did_index(did_by_eid)

        snapshots: list[dict[str, Any]] = []
        new_meta: dict[str, dict[str, Any]] = {}
        seen_eids: set[str] = set()
        now_ms = int(time.time() * 1000)
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "").strip()
            if not eid or "." not in eid:
                continue
            domain = eid.split(".", 1)[0].lower()
            raw_attrs = getattr(st, "attributes", None) or {}
            entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
            if self._is_entry_filtered(entry):
                continue
            meta = self._meta_from_sources(
                eid, raw_attrs, entry, area_names, dev_areas, did_by_eid.get(eid, "")
            )
            seen_eids.add(eid)
            new_meta[eid] = meta
            attrs_safe = _json_safe_dict(raw_attrs)
            state_str = str(getattr(st, "state", "unknown") or "unknown")
            snapshots.append({
                "entity_id": eid,
                "did": meta["did"],
                "name": meta["name"],
                "room": meta["room"],
                "area_id": meta["area_id"],
                "area_name": meta["area_name"],
                "domain": domain,
                "aliases": list(meta["aliases"]),
                "labels": list(meta["labels"]),
                "platform": meta["platform"],
                "state": state_str,
                "attributes": attrs_safe,
                "ranges": {},
                "fast_path": bool(meta["did"]),
                "updated_at_ms": now_ms,
                "revision": 0,
            })

        bo_dids = sorted(getattr(self.rt, "bridge_only", ()) or ())
        new_bo_map: dict[str, tuple[str, Any]] = {}
        bo_eids: dict[str, list[str]] = {}
        if bo_dids:
            from ..entity import effective_platform

            hub = getattr(self.rt, "hub", None)
            mgr = getattr(self.rt, "manager", None)
            descs_by_did = getattr(mgr, "descs", None) or {}
            for did in bo_dids:
                info = hub.device(did) if hub is not None and callable(getattr(hub, "device", None)) else None
                for desc in descs_by_did.get(did, ()) or ():
                    domain = effective_platform(desc)
                    if domain is None or getattr(desc, "disabled", False):
                        continue
                    eid = self._bridge_only_eid(did, desc, ent_reg=ent_reg)
                    if not eid or eid in seen_eids:
                        continue
                    entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
                    if self._is_entry_filtered(entry):
                        continue
                    seen_eids.add(eid)
                    new_bo_map[eid] = (did, desc)
                    bo_eids.setdefault(did, []).append(eid)
                    did_by_eid[eid] = did
                    state_str, attrs_raw = self._bridge_only_state_attrs(did, info, desc)
                    attrs_safe = _json_safe_dict(attrs_raw)
                    room = str(getattr(info, "room", "") or "").strip()
                    if entry is not None:
                        meta = self._meta_from_sources(
                            eid, attrs_raw, entry, area_names, dev_areas, did
                        )
                        if not meta["room"] and room:
                            meta["room"] = room
                            meta["area_name"] = room
                    else:
                        name = str(attrs_raw.get("friendly_name") or eid)
                        meta = {
                            "did": did,
                            "name": name,
                            "room": room,
                            "area_id": "",
                            "area_name": room,
                            "aliases": [],
                            "labels": [],
                            "platform": "unihome",
                        }
                    new_meta[eid] = meta
                    snapshots.append({
                        "entity_id": eid,
                        "did": did,
                        "name": meta["name"],
                        "room": meta["room"],
                        "area_id": meta["area_id"],
                        "area_name": meta["area_name"],
                        "domain": domain,
                        "aliases": list(meta["aliases"]),
                        "labels": list(meta["labels"]),
                        "platform": meta["platform"] or "unihome",
                        "state": state_str,
                        "attributes": attrs_safe,
                        "ranges": {},
                        "fast_path": True,
                        "updated_at_ms": now_ms,
                        "revision": 0,
                    })
        self._bridge_only_desc_map = new_bo_map
        if hasattr(self.rt, "bridge_only_eids"):
            self.rt.bridge_only_eids = bo_eids
        if new_bo_map:
            self._refresh_did_index(did_by_eid)
        self._entity_meta = new_meta
        return snapshots

    def _unihome_did_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return mapping
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            for ent in objs.values():
                eid = getattr(ent, "entity_id", None)
                did = getattr(ent, "did", None)
                if isinstance(eid, str) and eid and did:
                    mapping[eid] = str(did)
            if mapping:
                return mapping
        hub = getattr(self.rt, "hub", None)
        if hasattr(mgr, "entity_rows") and hub is not None:
            for did in list(getattr(hub, "devices", {}) or ()):
                with suppress(Exception):
                    for row in mgr.entity_rows(did):
                        eid = row.get("entity_id")
                        if isinstance(eid, str) and eid:
                            mapping[eid] = str(did)
        for eid, (did, _desc) in self._bridge_only_desc_map.items():
            mapping.setdefault(eid, did)
        return mapping

    def _push_snapshots_to_switchboard(
        self,
        sb: Any,
        snaps: list[dict[str, Any]],
        origin: str,
    ) -> None:
        if not snaps:
            return
        batch_fn = getattr(sb, "update_states_batch_py", None)
        if callable(batch_fn):
            batch_fn(snaps, origin)
            return
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            for s in snaps:
                one_fn(s, origin)
            return
        for s in snaps:
            sb.update_state_json(_json_dumps(s, allow_nan=False, ensure_ascii=False), origin)

    def _push_snapshot_to_switchboard(self, sb: Any, snap: dict[str, Any], origin: str) -> None:
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            one_fn(snap, origin)
            return
        sb.update_state_json(_json_dumps(snap, allow_nan=False, ensure_ascii=False), origin)

    def sync_all_to_switchboard(
        self,
        origin: str = "ha",
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        self._invalidate_entity_index()
        sb = self._ensure_rust_core()
        snaps = self.build_entity_snapshots() if snapshots is None else snapshots
        self._push_snapshots_to_switchboard(sb, snaps, origin)
        for s in snaps:
            eid = str(s.get("entity_id") or "")
            if eid:
                attrs = s.get("attributes")
                self._last_pushed[eid] = (
                    str(s.get("state") or "unknown"),
                    dict(attrs) if isinstance(attrs, Mapping) else {},
                )
        return snaps

    # ------------------------------------------------------------ Start / Stop

    def _ensure_listeners(self) -> None:
        if self._started or self._stopped:
            return
        self._started = True
        self._ensure_rust_core()

        ha_bus = getattr(self.hass, "bus", None)
        listen = getattr(ha_bus, "async_listen", None)
        if callable(listen) and self._ha_unsub is None:
            self._ha_unsub = listen("state_changed", self._on_ha_state_changed)

        rt_bus = getattr(self.rt, "bus", None)
        if rt_bus is not None and not self._bus_unsubs:
            with suppress(Exception):
                from ..core import stack_adapter as sa

                prop_topic, *_ = sa.bus_topics()
                self._bus_unsubs.append(rt_bus.subscribe(prop_topic, self._on_unihome_prop))

        if self._wakeup_fd is None and self._drain_task is None:
            sb = self._ensure_rust_core()
            fd_fn = getattr(sb, "wakeup_fd", None)
            loop = getattr(self.hass, "loop", None)
            add_reader = getattr(loop, "add_reader", None)
            if callable(fd_fn) and callable(add_reader):
                with suppress(Exception):
                    fd = fd_fn()
                    if isinstance(fd, int) and fd >= 0:
                        add_reader(fd, self._on_switchboard_wakeup)
                        self._wakeup_fd = fd
                        self._on_switchboard_wakeup()
        if self._wakeup_fd is None and self._drain_task is None:
            coro = self._drain_loop()
            create_bg = getattr(self.hass, "async_create_background_task", None)
            if callable(create_bg):
                self._drain_task = create_bg(coro, name="unihome_smartcore_omni_drain")
            else:
                self._drain_task = asyncio.create_task(coro)

    def ensure_active(self) -> None:
        """Reactivate listeners and switchboard after an earlier stop."""
        self._stopped = False
        self._ensure_listeners()

    def start_enabled(self) -> None:
        """Start only SmartCore modules explicitly enabled in ``entry.options['smartcore']``."""
        opts = self.smartcore_options()
        hap_en = bool((opts.get("hap") or {}).get("enabled"))
        mat_en = bool((opts.get("matter") or {}).get("enabled"))
        gem_en = bool((opts.get("gemini") or {}).get("enabled"))
        if not (hap_en or mat_en or gem_en):
            return
        self._stopped = False
        self._ensure_listeners()
        snaps = self.sync_all_to_switchboard("ha")
        if hap_en:
            self._spawn_bg(self.hap.async_ensure_started(snapshots=snaps))
        if mat_en:
            self._spawn_bg(self.matter.async_ensure_started(snapshots=snaps))
        if gem_en:
            self._spawn_bg(
                self.gemini.async_apply_module_options(
                    opts.get("gemini") or {}, enabled=True, sync_snapshots=False
                )
            )
        if not getattr(self.hass, "is_running", True) and self._ha_started_unsub is None:
            ha_bus = getattr(self.hass, "bus", None)
            listen_once = getattr(ha_bus, "async_listen_once", None)
            if callable(listen_once):
                self._ha_started_unsub = listen_once("homeassistant_started", self._on_ha_started)

    @callback
    def _on_ha_started(self, _event: Any = None) -> None:
        self._ha_started_unsub = None
        if self._stopped:
            return
        self._spawn_bg(self._async_post_ha_start_refresh())

    async def _async_post_ha_start_refresh(self) -> None:
        await self.async_refresh_snapshots()

    async def async_refresh_snapshots(self) -> list[dict[str, Any]]:
        if self._stopped:
            return []
        snaps = self.sync_all_to_switchboard("ha")
        if self._hap is not None and self._hap._running:
            await self._hap.async_refresh_devices(snapshots=snaps)
        if self._matter is not None and self._matter._running:
            await self._matter.async_refresh_devices(snapshots=snaps)
        return snaps

    def update_module_options(self, section: str, patch: Mapping[str, Any]) -> None:
        """Persist a SmartCore section into ``entry.options['smartcore']`` without triggering reload loops."""
        sc = dict(self.smartcore_options())
        sec = dict(sc.get(section) or {})
        sec.update(patch)
        sc[section] = sec
        self._internal_opt_snapshot = _json_dumps(sc, sort_keys=True, ensure_ascii=False, default=str)
        with suppress(Exception):
            update_entry_options(self.hass, self.rt.entry, smartcore=sc)

    async def async_apply_options(self) -> None:
        """Apply live ``entry.options['smartcore']`` enable/disable and config transitions."""
        opts = self.smartcore_options()
        if self._internal_opt_snapshot is not None:
            prev_sig = self._internal_opt_snapshot
            self._internal_opt_snapshot = None
            cur_sig = _json_dumps(opts, sort_keys=True, ensure_ascii=False, default=str)
            if cur_sig == prev_sig:
                return
        hap_opt = opts.get("hap") if isinstance(opts.get("hap"), Mapping) else {}
        mat_opt = opts.get("matter") if isinstance(opts.get("matter"), Mapping) else {}
        gem_opt = opts.get("gemini") if isinstance(opts.get("gemini"), Mapping) else {}
        hap_en = bool(hap_opt.get("enabled"))
        mat_en = bool(mat_opt.get("enabled"))
        gem_en = bool(gem_opt.get("enabled"))

        if not (hap_en or mat_en or gem_en):
            if self._hap is not None:
                await self._hap._async_load_store()
                self._hap._config["enabled"] = False
                await self._hap._async_save_store()
            if self._matter is not None:
                await self._matter._async_load_store()
                self._matter._config["enabled"] = False
                await self._matter._async_save_store()
            if self._gemini is not None:
                await self._gemini.async_apply_module_options({}, enabled=False)
            await self.async_stop()
            return

        self._stopped = False
        self._ensure_listeners()
        self.sync_all_to_switchboard("ha")

        if hap_en:
            hap_mgr = self.hap
            await hap_mgr._async_load_store(need_import_state=True)
            hap_patch: dict[str, Any] = {}
            if hap_opt.get("bridge_name"):
                hap_patch["bridge_name"] = str(hap_opt["bridge_name"]).strip()
            if hap_opt.get("port") is not None:
                hap_patch["port"] = int(hap_opt["port"])
            if hap_patch and isinstance(hap_mgr._config.get("active"), Mapping):
                active = dict(hap_mgr._config["active"])
                changed = any(active.get(k) != v for k, v in hap_patch.items())
                if changed:
                    active.update(hap_patch)
                    hap_mgr._config["active"] = active
                    hap_mgr._config["enabled"] = True
                    await hap_mgr._async_save_store()
                    await hap_mgr.async_start(active)
                else:
                    await hap_mgr.async_ensure_started()
            else:
                await hap_mgr.async_ensure_started()
        elif self._hap is not None:
            await self._hap._async_load_store()
            self._hap._config["enabled"] = False
            await self._hap._async_save_store()
            await self._hap.async_stop()

        if mat_en:
            mat_mgr = self.matter
            await mat_mgr._async_load_store()
            mat_overrides: dict[str, Any] = {}
            for k in ("listen_port", "node_label", "strip_global_ipv6"):
                if k in mat_opt and mat_opt[k] is not None:
                    mat_overrides[k] = mat_opt[k]
            changed = any(mat_mgr._config.get(k) != v for k, v in mat_overrides.items())
            if not mat_mgr._running or changed:
                await mat_mgr.async_start(mat_overrides or None)
        elif self._matter is not None:
            await self._matter._async_load_store()
            self._matter._config["enabled"] = False
            await self._matter._async_save_store()
            await self._matter.async_stop()

        if gem_en:
            await self.gemini.async_apply_module_options(gem_opt, enabled=True)
        elif self._gemini is not None:
            await self._gemini.async_apply_module_options({}, enabled=False)

    def _spawn_bg(self, coro: Any) -> bool:
        if self._stopped:
            coro.close()
            return False
        create_bg = getattr(self.hass, "async_create_background_task", None)
        if callable(create_bg):
            task = create_bg(coro, name="unihome_smartcore_init")
        elif callable(create_t := getattr(self.hass, "async_create_task", None)):
            task = create_t(coro)
        else:
            task = asyncio.create_task(coro)
        if isinstance(task, asyncio.Task):
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
        return True

    def smartcore_options(self) -> dict[str, Any]:
        opts = getattr(self.rt, "options", None)
        if callable(getattr(self.rt, "option", None)):
            raw = self.rt.option("smartcore")
        elif isinstance(opts, Mapping):
            raw = opts.get("smartcore")
        else:
            raw = None
        return dict(raw) if isinstance(raw, Mapping) else {}

    def _prune_self_ctx(self, now: float) -> None:
        if len(self._self_ctx) >= _PRUNE_SELF_CONTEXTS_AT:
            self._self_ctx = {k: v for k, v in self._self_ctx.items() if v >= now}

    def _gemini_exposed_allowlist(self) -> frozenset[str] | None:
        gem = self._gemini
        if gem is None:
            return None
        cfg_exp = getattr(gem, "_config", {}).get("exposed_entities")
        target = cfg_exp if cfg_exp is not None else getattr(gem, "_resolved_exposed", None)
        if target is None:
            return None
        return frozenset(str(e).strip() for e in target if str(e).strip())

    def _schedule_bridge_refresh(self) -> None:
        if self._bridge_refresh_pending or self._stopped:
            return
        self._bridge_refresh_pending = True

        async def _refresh() -> None:
            try:
                await asyncio.sleep(0)
                if self._stopped:
                    return
                if self._hap is not None and self._hap._running:
                    await self._hap.async_refresh_devices()
                if self._matter is not None and self._matter._running:
                    await self._matter.async_refresh_devices()
            finally:
                self._bridge_refresh_pending = False

        if not self._spawn_bg(_refresh()):
            self._bridge_refresh_pending = False

    def _admit_untracked_entity(
        self,
        eid: str,
        *,
        state_obj: Any = None,
        meta: Mapping[str, Any] | None = None,
        entry: Any = None,
    ) -> bool:
        """Dynamically admit a newly appearing entity if it matches any running bridge filter."""
        if not eid or "." not in eid:
            return False
        if entry is None:
            with suppress(Exception):
                ent_reg = self._get_entity_registry()
                entry = get_entity_entry(ent_reg, eid)
        if self._is_entry_filtered(entry):
            return False
        if meta is None:
            meta = self._entity_meta.get(eid)
        if meta is None:
            attrs = getattr(state_obj, "attributes", None) or {}
            area_names, dev_areas, _ = self._load_registries()
            unihome_did = self._unihome_did_map().get(eid, "")
            meta = self._meta_from_sources(eid, attrs, entry, area_names, dev_areas, unihome_did)
        domain = eid.split(".", 1)[0].lower()
        cand_snap = {
            "entity_id": eid,
            "domain": domain,
            "room": meta.get("room", ""),
            "area_id": meta.get("area_id", ""),
            "area_name": meta.get("area_name", ""),
            "labels": list(meta.get("labels") or ()),
            "platform": meta.get("platform", ""),
        }
        admitted = False
        need_refresh = False
        if (
            self._hap is not None
            and getattr(self._hap, "_running", False)
            and getattr(self._hap, "_bridged_eids", None) is not None
            and self._hap.matches_entity(cand_snap)
        ):
            self._hap._bridged_eids = self._hap._bridged_eids | {eid}
            admitted = True
            need_refresh = True
        if (
            self._matter is not None
            and getattr(self._matter, "_running", False)
            and getattr(self._matter, "_bridged_eids", None) is not None
            and self._matter.matches_entity(cand_snap)
        ):
            self._matter._bridged_eids = self._matter._bridged_eids | {eid}
            admitted = True
            need_refresh = True
        if admitted:
            self.recompute_tracked_entities()
            if need_refresh:
                self._schedule_bridge_refresh()
        return admitted

    @callback
    def _on_ha_state_changed(self, event: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        ctx = getattr(event, "context", None)
        ctx_id = str(getattr(ctx, "id", "") or "")
        now = time.monotonic()
        self._prune_self_ctx(now)
        if ctx_id and ctx_id in self._self_ctx:
            if self._self_ctx[ctx_id] >= now:
                return
            self._self_ctx.pop(ctx_id, None)
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid:
            return
        new_st = data.get("new_state")
        if new_st is None:
            self._entity_meta.pop(eid, None)
            self._last_pushed.pop(eid, None)
            self._invalidate_entity_index(eid)
            with suppress(Exception):
                self._switchboard.remove_device(eid)
            return
        tracked = self._tracked_eids
        if tracked is not None and eid not in tracked:
            if not self._admit_untracked_entity(eid, state_obj=new_st):
                return

        ent_reg: Any = None
        entry: Any = None
        with suppress(Exception):
            ent_reg = self._get_entity_registry()
            entry = get_entity_entry(ent_reg, eid)
        if self._is_entry_filtered(entry):
            self._last_pushed.pop(eid, None)
            if self._entity_meta.pop(eid, None) is not None:
                with suppress(Exception):
                    self._switchboard.remove_device(eid)
            return

        raw_attrs = getattr(new_st, "attributes", None) or {}
        attrs = _json_safe_dict(raw_attrs)
        state_str = str(getattr(new_st, "state", "unknown") or "unknown")
        prev = self._last_pushed.get(eid)
        if prev is not None and prev[0] == state_str and prev[1] == attrs:
            return

        meta = self._entity_meta.get(eid)
        if meta is None:
            area_names, dev_areas, _ = self._load_registries()
            unihome_did = self._unihome_did_map().get(eid, "")
            meta = self._meta_from_sources(eid, attrs, entry, area_names, dev_areas, unihome_did)
            self._entity_meta[eid] = meta
            if unihome_did and eid not in self._did_to_eids.get(unihome_did, ()):
                self._did_to_eids[unihome_did] = (*self._did_to_eids.get(unihome_did, ()), eid)

        snap = {
            "entity_id": eid,
            "did": meta["did"],
            "name": meta["name"] or str(attrs.get("friendly_name") or eid),
            "room": meta["room"] or str(attrs.get("area_name") or ""),
            "area_id": meta["area_id"],
            "area_name": meta["area_name"] or str(attrs.get("area_name") or ""),
            "domain": eid.split(".", 1)[0].lower(),
            "aliases": list(meta["aliases"]),
            "labels": list(meta["labels"]),
            "platform": meta["platform"],
            "state": state_str,
            "attributes": attrs,
            "ranges": {},
            "fast_path": bool(meta["did"]),
            "updated_at_ms": int(time.time() * 1000),
            "revision": 0,
        }
        self._push_snapshot_to_switchboard(self._switchboard, snap, "ha")
        self._last_pushed[eid] = (state_str, attrs)

    def _resolve_eids_for_did(self, did: str) -> tuple[str, ...]:
        cached = self._did_to_eids.get(did)
        if cached is not None:
            return cached
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return ()
        eids: list[str] = []
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            for ent in objs.values():
                if getattr(ent, "did", None) == did:
                    eid = getattr(ent, "entity_id", None)
                    if isinstance(eid, str) and eid:
                        eids.append(eid)
        if not eids and hasattr(mgr, "entity_rows"):
            for row in mgr.entity_rows(did):
                eid = row.get("entity_id")
                if isinstance(eid, str) and eid:
                    eids.append(eid)
        if not eids and did in (getattr(self.rt, "bridge_only", ()) or ()):
            for eid, (b_did, _desc) in self._bridge_only_desc_map.items():
                if b_did == did:
                    eids.append(eid)
            if not eids:
                ent_reg = None
                with suppress(Exception):
                    ent_reg = self._get_entity_registry()
                for desc in (getattr(mgr, "descs", None) or {}).get(did, ()) or ():
                    if getattr(desc, "disabled", False):
                        continue
                    eid = self._bridge_only_eid(did, desc, ent_reg=ent_reg)
                    if not eid:
                        continue
                    entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
                    if self._is_entry_filtered(entry):
                        continue
                    self._bridge_only_desc_map[eid] = (did, desc)
                    eids.append(eid)
        res = tuple(eids)
        if res:
            self._did_to_eids[did] = res
        return res

    def _on_unihome_prop(self, msg: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        msg_key = getattr(msg, "key", None)
        did = str(
            getattr(msg_key, "did", None)
            or getattr(msg, "did", None)
            or (msg.get("did") if isinstance(msg, Mapping) else "")
            or ""
        )
        if not did:
            return
        with suppress(Exception):
            eids = self._resolve_eids_for_did(did)
            if not eids:
                return
            tracked = self._tracked_eids
            snaps: list[dict[str, Any]] = []
            pushed_entries: list[tuple[str, str, dict[str, Any]]] = []
            now_ms = int(time.time() * 1000)
            for eid in eids:
                if tracked is not None and eid not in tracked:
                    if not self._admit_untracked_entity(eid):
                        continue
                    tracked = self._tracked_eids
                bo_entry = self._bridge_only_desc_map.get(eid)
                if bo_entry is not None:
                    bo_did, bo_desc = bo_entry
                    hub = getattr(self.rt, "hub", None)
                    bo_info = hub.device(bo_did) if hub is not None and callable(getattr(hub, "device", None)) else None
                    state_str, raw_attrs = self._bridge_only_state_attrs(bo_did, bo_info, bo_desc)
                    attrs = _json_safe_dict(raw_attrs)
                    st = None
                else:
                    st = self.hass.states.get(eid)
                    if st is None:
                        continue
                    attrs = _json_safe_dict(getattr(st, "attributes", None) or {})
                    state_str = str(getattr(st, "state", "unknown") or "unknown")
                prev = self._last_pushed.get(eid)
                if prev is not None and prev[0] == state_str and prev[1] == attrs:
                    continue
                meta = self._entity_meta.get(eid) or {}
                snaps.append({
                    "entity_id": eid,
                    "did": did,
                    "name": meta.get("name") or str((getattr(st, "name", None) if st is not None else None) or attrs.get("friendly_name") or eid),
                    "room": meta.get("room") or str(attrs.get("area_name") or ""),
                    "area_id": meta.get("area_id", ""),
                    "area_name": meta.get("area_name") or str(attrs.get("area_name") or ""),
                    "domain": eid.split(".", 1)[0].lower(),
                    "aliases": list(meta.get("aliases") or ()),
                    "labels": list(meta.get("labels") or ()),
                    "platform": meta.get("platform", ""),
                    "state": state_str,
                    "attributes": attrs,
                    "ranges": {},
                    "fast_path": True,
                    "updated_at_ms": now_ms,
                    "revision": 0,
                })
                pushed_entries.append((eid, state_str, attrs))
            if snaps:
                self._push_snapshots_to_switchboard(self._switchboard, snaps, "driver")
                for eid, state_str, attrs in pushed_entries:
                    self._last_pushed[eid] = (state_str, attrs)

    @callback
    def _on_switchboard_wakeup(self) -> None:
        if self._stopped or self._switchboard is None:
            return
        drain_w = getattr(self._switchboard, "drain_wakeup", None)
        if callable(drain_w):
            with suppress(Exception):
                drain_w()
        if self._drain_running:
            self._drain_pending = True
            return
        self._drain_running = True
        try:
            if not self._spawn_bg(self._drain_until_empty()):
                self._drain_running = False
        except BaseException:
            self._drain_running = False
            raise

    async def _drain_once(self) -> bool:
        sb = self._switchboard
        if self._stopped or sb is None:
            return False
        cmds: Any = None
        with suppress(Exception):
            drain_py = getattr(sb, "drain_driver_commands_py", None)
            if callable(drain_py):
                cmds = drain_py(128)
            else:
                raw = sb.drain_driver_commands_json(128)
                if raw and raw != "[]":
                    cmds = _json_loads(raw)
        if not cmds:
            return False
        if len(cmds) == 1:
            await self._execute_outbound_command(cmds[0])
            return True
        groups: dict[str, list[Mapping[str, Any]]] = {}
        for cmd in cmds:
            key = str(cmd.get("did") or cmd.get("entity_id") or "")
            groups.setdefault(key, []).append(cmd)

        async def _run_group(items: list[Mapping[str, Any]]) -> None:
            for item in items:
                await self._execute_outbound_command(item)

        await asyncio.gather(*(_run_group(g) for g in groups.values()), return_exceptions=True)
        return True

    async def _drain_until_empty(self) -> None:
        self._drain_running = True
        try:
            while not self._stopped and self._switchboard is not None:
                self._drain_pending = False
                if not await self._drain_once() and not self._drain_pending:
                    break
        finally:
            self._drain_running = False

    async def _drain_loop(self) -> None:
        idle_sleep = _DRAIN_INTERVAL_S
        while not self._stopped:
            if await self._drain_once():
                idle_sleep = _DRAIN_INTERVAL_S
            else:
                await asyncio.sleep(idle_sleep)
                idle_sleep = min(_DRAIN_IDLE_MAX_S, idle_sleep * 1.5)

    async def _readback_prop_bg(self, hub: Any, did: str, key: tuple[int, int]) -> None:
        from unihome.core.types import PropKey

        try:
            await hub.get_props([PropKey(did, key[0], key[1])])
        except Exception as err:
            _LOG.debug(
                "Fast-path readback failed for %s %d.%d: %s",
                did,
                key[0],
                key[1],
                type(err).__name__,
            )

    async def _try_hub_fast_path(
        self,
        did: str,
        eid: str,
        service: str,
        params: Mapping[str, Any],
        *,
        generation: int = 0,
        command_id: int = 0,
    ) -> tuple[str, tuple[int, int] | None, str]:
        """Dispatch directly through UniHome's in-memory Hub when verified in ``mgr.descs``."""
        if not did and not eid:
            return ("not_handled", None, did)
        hub = getattr(self.rt, "hub", None)
        if hub is None or not callable(getattr(hub, "set_props", None)):
            return ("not_handled", None, did)
        did, desc, ent_obj = self._resolve_ent_desc(did, eid)
        if desc is None or not did:
            return ("not_handled", None, did)
        props = getattr(desc, "props", None) or {}
        svc = service.lower()
        ref: Any = None
        val: Any = None
        if svc in ("turn_on", "turn_off"):
            if params:
                return ("not_handled", None, did)
            ref = props.get("on")
            if ref is None:
                return ("not_handled", None, did)
            inverted = bool(getattr(ent_obj, "_invert", False)) or bool(
                (getattr(desc, "options", None) or {}).get("invert", False)
            )
            val = (svc == "turn_off") if inverted else (svc == "turn_on")
        elif svc == "set_temperature":
            if "temperature" not in params or len(params) != 1:
                return ("not_handled", None, did)
            raw_t = params["temperature"]
            if isinstance(raw_t, bool) or not isinstance(raw_t, (int, float)) or not math.isfinite(raw_t):
                return ("not_handled", None, did)
            ref = props.get("target_temperature") or props.get("temperature")
            if ref is None:
                return ("not_handled", None, did)
            val = raw_t
        else:
            return ("not_handled", None, did)

        siid = getattr(ref, "siid", None)
        piid = getattr(ref, "piid", None)
        if (
            isinstance(siid, bool)
            or isinstance(piid, bool)
            or not isinstance(siid, int)
            or not isinstance(piid, int)
            or siid <= 0
            or piid <= 0
        ):
            return ("not_handled", None, did)
        spec_fn = getattr(hub, "spec_for", None)
        spec = spec_fn(did) if callable(spec_fn) else None
        if spec is not None and callable(getattr(spec, "prop", None)):
            prop = spec.prop(siid, piid)
            if prop is not None:
                fmt = str(getattr(prop, "format", None) or getattr(prop, "fmt", "") or "").lower()
                if svc in ("turn_on", "turn_off") and fmt and fmt != "bool":
                    return ("not_handled", None, did)
                if svc == "set_temperature" and fmt in ("bool", "string"):
                    return ("not_handled", None, did)

        sb = self._switchboard
        if sb is not None and (generation > 0 or command_id > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, generation):
                return ("stale", None, did)
        from unihome.core.types import PropKey, is_write_ok

        target_key = PropKey(did, siid, piid)
        try:
            res = await hub.set_props(did, {(siid, piid): val})
            if not isinstance(res, Iterable) or isinstance(res, (str, bytes)):
                _LOG.debug(
                    "Fast-path set_props returned non-iterable %s for %s (%s)",
                    type(res).__name__,
                    eid,
                    did,
                )
                return ("failed", (siid, piid), did)
            matched = [r for r in res if getattr(r, "key", None) == target_key]
            if not matched:
                _LOG.debug(
                    "Fast-path set_props returned empty/unmatched result for %s (%s %d.%d)",
                    eid,
                    did,
                    siid,
                    piid,
                )
                return ("failed", (siid, piid), did)
            rejected = [r for r in matched if not is_write_ok(getattr(r, "code", None))]
            if rejected:
                _LOG.debug(
                    "Fast-path set_props rejected for %s (%s %d.%d) code=%s",
                    eid,
                    did,
                    siid,
                    piid,
                    getattr(rejected[0], "code", None),
                )
                return ("failed", (siid, piid), did)
            return ("ok", (siid, piid), did)
        except NotImplementedError:
            return ("not_handled", None, did)
        except TimeoutError:
            _LOG.debug("Fast-path set_props timeout for %s (%s)", eid, did)
            return ("timeout", (siid, piid), did)
        except Exception as err:
            _LOG.debug("Fast-path set_props error for %s (%s): %s", eid, did, type(err).__name__)
            return ("failed", (siid, piid), did)

    async def _execute_outbound_command(self, cmd: Mapping[str, Any]) -> None:
        if self._stopped:
            return
        eid = str(cmd.get("entity_id") or "").strip()
        did = str(cmd.get("did") or "").strip()
        domain = str(cmd.get("domain") or (eid.split(".", 1)[0] if "." in eid else "")).strip().lower()
        service = str(cmd.get("service") or "").strip()
        params = dict(cmd.get("params") or {}) if isinstance(cmd.get("params"), Mapping) else {}
        if not eid or not domain or not service:
            return
        tracked = self._tracked_eids
        if tracked is not None and eid not in tracked:
            return
        cmd_id = int(cmd.get("id") or 0)
        gen = int(cmd.get("generation") or 0)
        sb = self._switchboard
        if sb is not None and (cmd_id > 0 or gen > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, gen):
                return

        origin = str(cmd.get("origin") or "").strip().lower()
        if origin == "gemini":
            allowlist = self._gemini_exposed_allowlist()
            if allowlist is not None and eid not in allowlist:
                _LOG.debug("Blocked Gemini outbound command for unexposed entity %s", eid)
                return

        status, readback_key, resolved_did = await self._try_hub_fast_path(
            did, eid, service, params, generation=gen, command_id=cmd_id
        )
        if resolved_did and not did:
            did = resolved_did
        if status == "ok":
            if readback_key is not None and did:
                sched = getattr(self.rt, "schedule_vrf_write_confirm", None)
                if callable(sched):
                    from unihome.core.types import PropKey

                    hub = getattr(self.rt, "hub", None)
                    uw = getattr(hub, "_unconfirmed_writes", None)
                    pk = PropKey(did, readback_key[0], readback_key[1])
                    if isinstance(uw, Mapping) and pk in uw:
                        sched(did, {readback_key: uw[pk][1]})
                    elif hub is not None and callable(getattr(hub, "cached", None)):
                        pv = hub.cached(pk)
                        if pv is not None:
                            sched(did, {readback_key: pv.value})
            return
        if status == "stale":
            return
        if status in ("timeout", "failed"):
            if sb is not None and cmd_id > 0:
                report_fn = getattr(sb, "report_command_outcome", None)
                if callable(report_fn):
                    with suppress(Exception):
                        report_fn(cmd_id, status, status)
            self._last_pushed.pop(eid, None)
            if status == "timeout" and readback_key is not None and did:
                hub = getattr(self.rt, "hub", None)
                if hub is not None and callable(getattr(hub, "get_props", None)):
                    self._spawn_bg(self._readback_prop_bg(hub, did, readback_key))
            return
        if eid in self._bridge_only_desc_map:
            return
        if sb is not None and (cmd_id > 0 or gen > 0):
            valid_fn = getattr(sb, "is_command_valid", None)
            if callable(valid_fn) and not valid_fn(eid, did, gen):
                return

        ctx_id = f"sc_{uuid.uuid4().hex[:20]}"
        now_m = time.monotonic()
        if len(self._self_ctx) >= _MAX_SELF_CONTEXTS:
            self._self_ctx = {k: v for k, v in self._self_ctx.items() if v >= now_m}
        self._self_ctx[ctx_id] = now_m + 2.5

        svc_data = {"entity_id": eid, **params}
        svcs = getattr(self.hass, "services", None)
        if svcs is not None and hasattr(svcs, "async_call"):
            try:
                await svcs.async_call(
                    domain,
                    service,
                    svc_data,
                    blocking=False,
                    context=Context(id=ctx_id),
                )
            except TimeoutError:
                if sb is not None and cmd_id > 0 and callable(getattr(sb, "report_command_outcome", None)):
                    with suppress(Exception):
                        sb.report_command_outcome(cmd_id, "timeout", "ha_service_timeout")
                self._last_pushed.pop(eid, None)
            except Exception:
                if sb is not None and cmd_id > 0 and callable(getattr(sb, "report_command_outcome", None)):
                    with suppress(Exception):
                        sb.report_command_outcome(cmd_id, "failed", "ha_service_error")
                self._last_pushed.pop(eid, None)

    def dispatch_command(
        self,
        entity_id: str,
        service: str,
        params: Mapping[str, Any] | None = None,
        *,
        origin: str = "ha",
    ) -> dict[str, Any]:
        if self._stopped:
            return {"dispatched": False, "error": "smartcore_stopped", "entity_id": entity_id}
        if str(origin or "").strip().lower() == "gemini":
            allowlist = self._gemini_exposed_allowlist()
            if allowlist is not None and entity_id not in allowlist:
                return {
                    "dispatched": False,
                    "blocked": True,
                    "error": "entity_not_exposed",
                    "entity_id": entity_id,
                }
        self._ensure_listeners()
        payload = {
            "id": 0,
            "entity_id": entity_id,
            "did": "",
            "domain": entity_id.split(".", 1)[0] if "." in entity_id else "",
            "service": service,
            "params": dict(params or {}),
            "origin": origin,
            "context_id": f"sc_{uuid.uuid4().hex[:12]}",
            "fast_path": False,
            "ts_ms": int(time.time() * 1000),
        }
        res_raw = self.switchboard.dispatch_command_json(_json_dumps(payload, allow_nan=False, ensure_ascii=False))
        return dict(_json_loads(res_raw))

    async def async_stop(self) -> None:
        if self._stopped and self._switchboard is None and not self._started:
            return
        self._stopped = True
        self._started = False
        if self._ha_started_unsub is not None:
            with suppress(Exception):
                self._ha_started_unsub()
            self._ha_started_unsub = None
        if self._ha_unsub is not None:
            with suppress(Exception):
                self._ha_unsub()
            self._ha_unsub = None
        for u in self._bus_unsubs:
            with suppress(Exception):
                u()
        self._bus_unsubs.clear()
        wfd, self._wakeup_fd = self._wakeup_fd, None
        if wfd is not None:
            rem_reader = getattr(getattr(self.hass, "loop", None), "remove_reader", None)
            if callable(rem_reader):
                with suppress(Exception):
                    rem_reader(wfd)
        task, self._drain_task = self._drain_task, None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        bg_tasks = list(self._bg_tasks)
        self._bg_tasks.clear()
        for bg in bg_tasks:
            if not bg.done():
                bg.cancel()
        for bg in bg_tasks:
            with suppress(asyncio.CancelledError, Exception):
                await bg
        if self._hap is not None:
            with suppress(Exception):
                await self._hap.async_stop()
        if self._matter is not None:
            with suppress(Exception):
                await self._matter.async_stop()
        if self._gemini is not None:
            with suppress(Exception):
                await self._gemini.async_stop()
        mdns, self._mdns = self._mdns, None
        if mdns is not None:
            with suppress(Exception):
                await run_blocking(self.hass, mdns.stop)
        sb, self._switchboard = self._switchboard, None
        self._native = None
        self._entity_meta.clear()
        self._did_to_eids.clear()
        self._last_pushed.clear()
        self._tracked_eids = None
        if sb is not None:
            should_shutdown = True
            with suppress(Exception):
                from unihome.net.io_hub import async_release_switchboard

                should_shutdown = await async_release_switchboard(sb)
            if should_shutdown:
                with suppress(Exception):
                    await run_blocking(self.hass, sb.shutdown)

    @staticmethod
    def _module_status(mod: Any, *, include_qr: bool) -> dict[str, Any]:
        if mod is None:
            return {"enabled": False, "running": False}
        fn = mod.status
        if include_qr:
            return dict(fn())
        if accepts_kw(fn, "include_qr"):
            return dict(fn(include_qr=False))
        res = dict(fn())
        for key in ("setup_uri", "setup_qr_svg", "qr_code", "qr_svg"):
            res.pop(key, None)
        return res

    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        sb_metrics = (
            dict(self._switchboard.metrics())
            if self._switchboard is not None
            else {
                "total_devices": 0,
                "fast_path_devices": 0,
                "total_commands": 0,
                "fast_path_commands": 0,
                "ha_fallback_commands": 0,
                "echo_suppressed": 0,
                "runtime_running": False,
            }
        )
        return {
            "runtime_running": self.is_runtime_running(),
            "switchboard": sb_metrics,
            "hap": self._module_status(self._hap, include_qr=include_qr),
            "matter": self._module_status(self._matter, include_qr=include_qr),
            "gemini": (
                self._gemini.status()
                if self._gemini is not None
                else {"enabled": False, "running": False}
            ),
        }


def _is_json_safe_scalar(val: Any) -> bool:
    if isinstance(val, float):
        return math.isfinite(val)
    return isinstance(val, (str, int, bool)) or val is None


def _json_safe_dict(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if str(k) in ("entity_picture", "icon", "access_token"):
            continue
        if _is_json_safe_scalar(v):
            out[str(k)] = v
        elif isinstance(v, (list, tuple)):
            out[str(k)] = [x for x in v if _is_json_safe_scalar(x)][:16]
    return out


__all__ = ["SmartCoreOmniManager"]
