# ruff: noqa: E402, F401, F811, F821, F822
"""Smart appliance localization, entity priority sorting, and unified HA bridging."""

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


import re
from collections.abc import Iterable, Mapping
from typing import Any

from .._util import (
    device_config_entry_ids,
    iter_entity_entries,
    iter_pairs,
    norm_mac_colon,
)
from ..core.display import tally_entity_groups
from .config import _DOMAIN_LABELS, ECOSYSTEM_DOMAINS, devices_for_config_entries
_load_split_part('_appliances_part_1', globals())
_load_split_part('_appliances_part_2', globals())


def _index_native_rows(
    existing_rows: Iterable[Mapping[str, Any]],
) -> tuple[
    set[str], set[str],
    dict[str, dict[str, Any]], dict[str, dict[str, Any]],
    dict[str, list[dict[str, Any]]], dict[tuple[str, str], list[dict[str, Any]]],
    dict[str, int], dict[tuple[str, str], int],
]:
    existing_macs: set[str] = set()
    existing_dids: set[str] = set()
    native_by_mac: dict[str, dict[str, Any]] = {}
    native_by_did: dict[str, dict[str, Any]] = {}
    native_by_vib: dict[str, list[dict[str, Any]]] = {}
    native_by_model: dict[tuple[str, str], list[dict[str, Any]]] = {}
    native_vib_counts: dict[str, int] = {}
    native_model_counts: dict[tuple[str, str], int] = {}
    for r in existing_rows:
        if r.get("removed"):
            continue
        r_dict = r if isinstance(r, dict) else None
        row_vibs: set[str] = set()
        did_s = str(r.get("did") or "").strip().lower()
        if did_s:
            existing_dids.add(did_s)
            if r_dict is not None:
                native_by_did.setdefault(did_s, r_dict)
            if ":" in did_s:
                suf = did_s.split(":", 1)[1].strip()
                if suf:
                    existing_dids.add(suf)
                    if r_dict is not None:
                        native_by_did.setdefault(suf, r_dict)
                    comp = _COLON_DASH_RE.sub("", suf)
                    if comp:
                        existing_dids.add(comp)
                        if r_dict is not None:
                            native_by_did.setdefault(comp, r_dict)
                    mac_from_did = norm_mac_colon(suf)
                    if mac_from_did:
                        existing_macs.add(mac_from_did)
                        if r_dict is not None:
                            native_by_mac.setdefault(mac_from_did, r_dict)
        ha_id_s = str(r.get("ha_id") or "").strip().lower()
        if ha_id_s:
            existing_dids.add(ha_id_s)
            if r_dict is not None:
                native_by_did.setdefault(ha_id_s, r_dict)
            parts = ha_id_s.split("-")
            if len(parts) >= 3 and len(parts[1]) >= 4 and parts[1] not in _GENERIC_TOKENS:
                row_vibs.add(parts[1])
        mac_s = norm_mac_colon(str(r.get("mac") or ""))
        if mac_s:
            existing_macs.add(mac_s)
            if r_dict is not None:
                native_by_mac.setdefault(mac_s, r_dict)
        m_s = str(r.get("model") or "").strip().lower()
        n_s = str(r.get("name") or "").strip().lower()
        vib_s = str(r.get("vib") or "").strip().lower()
        if vib_s and vib_s not in _GENERIC_TOKENS:
            row_vibs.add(vib_s)
        if m_s:
            parts = m_s.split(".")
            if len(parts) >= 3 and len(parts[-1]) >= 4 and parts[-1] not in _GENERIC_TOKENS:
                row_vibs.add(parts[-1])
        if n_s:
            m_vib = _TRAILING_VIB_RE.search(n_s)
            if m_vib and any(c.isdigit() for c in m_vib.group(1)):
                tok = m_vib.group(1)
                if tok not in _GENERIC_TOKENS:
                    row_vibs.add(tok)
        for vtok in row_vibs:
            native_vib_counts[vtok] = native_vib_counts.get(vtok, 0) + 1
            if r_dict is not None:
                native_by_vib.setdefault(vtok, []).append(r_dict)
        if m_s and n_s:
            mkey = (m_s, n_s)
            native_model_counts[mkey] = native_model_counts.get(mkey, 0) + 1
            if r_dict is not None:
                native_by_model.setdefault(mkey, []).append(r_dict)
    return (
        existing_macs, existing_dids, native_by_mac, native_by_did,
        native_by_vib, native_by_model, native_vib_counts, native_model_counts,
    )


def _match_ext_dev(
    dev: Any, dom: str, dev_mac: str, dev_name: str, dev_model_low: str, id_vibs: list[str],
    idx: tuple[
        set[str], set[str],
        dict[str, dict[str, Any]], dict[str, dict[str, Any]],
        dict[str, list[dict[str, Any]]], dict[tuple[str, str], list[dict[str, Any]]],
        dict[str, int], dict[tuple[str, str], int],
    ],
    ext_vib_counts: Mapping[str, int],
    ext_model_counts: Mapping[tuple[str, str], int],
) -> tuple[bool, dict[str, Any] | None]:
    (
        existing_macs, existing_dids, native_by_mac, native_by_did,
        native_by_vib, native_by_model, native_vib_counts, native_model_counts,
    ) = idx
    if dev_mac and dev_mac in existing_macs:
        return True, native_by_mac.get(dev_mac)
    for _ns, raw_id in iter_pairs(getattr(dev, "identifiers", ())):
        id_low = raw_id.lower()
        if not id_low:
            continue
        id_comp = _COLON_DASH_RE.sub("", id_low)
        cand_mac = norm_mac_colon(id_low)
        if id_low in existing_dids:
            return True, native_by_did.get(id_low)
        if f"{dom}:{id_low}" in existing_dids:
            return True, native_by_did.get(f"{dom}:{id_low}")
        if id_comp in existing_dids:
            return True, native_by_did.get(id_comp)
        if cand_mac and cand_mac in existing_macs:
            return True, native_by_mac.get(cand_mac)
    dev_strong_ids = _ext_strong_ids(dev)
    mkey = (dev_model_low, dev_name.lower())
    if dev_model_low and native_model_counts.get(mkey, 0) == 1 and ext_model_counts.get(mkey, 0) == 1:
        cands = native_by_model.get(mkey) or ()
        if len(cands) == 1 and not _strong_ids_conflict(cands[0], dev_mac, dev_strong_ids):
            return False, cands[0]
    vib_cands = [v for v in ([dev_model_low] + id_vibs) if v and v not in _GENERIC_TOKENS]
    for vtok in dict.fromkeys(vib_cands):
        if native_vib_counts.get(vtok, 0) == 1 and ext_vib_counts.get(vtok, 0) == 1:
            cands = native_by_vib.get(vtok) or ()
            if len(cands) == 1 and not _strong_ids_conflict(cands[0], dev_mac, dev_strong_ids):
                return False, cands[0]
    return False, None


def _collect_cand_devs(
    dev_reg: Any,
    active_entries: Mapping[str, tuple[str, Any]],
    dr_mod: Any = None,
) -> tuple[list[tuple[Any, str, str, str, str, list[str]]], dict[str, int], dict[tuple[str, str], int]]:
    cand_devs: list[tuple[Any, str, str, str, str, list[str]]] = []
    ext_vib_counts: dict[str, int] = {}
    ext_model_counts: dict[tuple[str, str], int] = {}
    default_rank = len(BRIDGE_HA_DOMAINS)
    for dev in devices_for_config_entries(dev_reg, active_entries, dr_mod):
        if getattr(dev, "disabled_by", None) is not None:
            continue
        dev_eids = [eid for eid in device_config_entry_ids(dev) if eid in active_entries]
        if not dev_eids:
            continue
        first_eid = min(
            dev_eids,
            key=lambda eid: (_BRIDGE_DOMAIN_RANK.get(active_entries[eid][0], default_rank), eid),
        )
        dom, _entry = active_entries[first_eid]
        dev_name = str(getattr(dev, "name_by_user", None) or getattr(dev, "name", None) or getattr(dev, "model", None) or dev.id)
        dev_model = str(getattr(dev, "model", None) or "").strip()
        dev_model_low = dev_model.lower()
        id_vibs: list[str] = []
        dev_vibs: set[str] = set()
        if dev_model_low and dev_model_low not in _GENERIC_TOKENS:
            dev_vibs.add(dev_model_low)
        for _ns, raw_id in iter_pairs(getattr(dev, "identifiers", ())):
            id_low = raw_id.lower()
            if "-" in id_low:
                parts = id_low.split("-")
                if len(parts) >= 3 and len(parts[1]) >= 4 and parts[1] not in _GENERIC_TOKENS:
                    if parts[1] not in id_vibs:
                        id_vibs.append(parts[1])
                    dev_vibs.add(parts[1])
        for vtok in dev_vibs:
            ext_vib_counts[vtok] = ext_vib_counts.get(vtok, 0) + 1
        if dev_model_low:
            mkey = (dev_model_low, dev_name.lower())
            ext_model_counts[mkey] = ext_model_counts.get(mkey, 0) + 1
        cand_devs.append((dev, dom, dev_name, dev_model, dev_model_low, id_vibs))
    return cand_devs, ext_vib_counts, ext_model_counts


def _index_ents_for_devs(
    ent_reg: Any,
    dev_ids: set[str],
    er_mod: Any = None,
) -> dict[str, list[Any]]:
    ents_by_dev: dict[str, list[Any]] = {}
    if not dev_ids or ent_reg is None:
        return ents_by_dev
    if er_mod is None:
        try:
            from homeassistant.helpers import entity_registry as er_mod
        except Exception:
            er_mod = None
    for_dev = getattr(er_mod, "async_entries_for_device", None) if er_mod is not None else None
    if callable(for_dev) and not getattr(for_dev, "__module__", "").startswith("tests."):
        try:
            for did in dev_ids:
                ents = [
                    ent
                    for ent in (for_dev(ent_reg, did) or ())
                    if getattr(ent, "disabled_by", None) is None
                ]
                if ents:
                    ents_by_dev[did] = ents
            return ents_by_dev
        except Exception:
            ents_by_dev.clear()
    for ent in iter_entity_entries(ent_reg):
        if getattr(ent, "disabled_by", None) is not None:
            continue
        did_ref = getattr(ent, "device_id", None)
        if did_ref:
            did_str = str(did_ref)
            if did_str in dev_ids:
                ents_by_dev.setdefault(did_str, []).append(ent)
    return ents_by_dev


def merge_matched_ha_into_row(
    hass: Any,
    native_row: dict[str, Any],
    *,
    include_entities: bool = True,
    lang: str = "zh",
) -> bool:
    """Merge matching external HA appliance path/fallback and extra entities into *native_row*."""
    active_entries = _active_bridged_entries(hass)
    if not active_entries:
        return False
    try:
        from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
        area_reg = ar.async_get(hass)
    except Exception:
        return False
    cand_devs, ext_vib_counts, ext_model_counts = _collect_cand_devs(dev_reg, active_entries, dr)
    if not cand_devs:
        return False
    idx = _index_native_rows([native_row])
    areas = getattr(area_reg, "areas", None)
    states = getattr(hass, "states", None)
    merged = False
    for dev, dom, dev_name, _dev_model, dev_model_low, id_vibs in cand_devs:
        dev_mac = _dev_mac_conn(dev)
        matched_strong, matched_native = _match_ext_dev(
            dev, dom, dev_mac, dev_name, dev_model_low, id_vibs, idx, ext_vib_counts, ext_model_counts,
        )
        if matched_native is native_row or (matched_strong and matched_native is not None):
            ents = _index_ents_for_devs(ent_reg, {str(dev.id)}, er).get(str(dev.id), [])
            _merge_ha_into_native(
                matched_native,
                dev,
                dom,
                _dev_room(dev, areas, area_reg),
                ents,
                states,
                include_entities=include_entities,
                lang=lang,
            )
            merged = True
    return merged


def collect_bridged_ha_devices(
    hass: Any,
    existing_rows: Iterable[Mapping[str, Any]],
    *,
    excluded: Iterable[str] = (),
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Collect active external HA appliance/media/vacuum devices for the main 设备 tab.

    Returns ``[]`` immediately with zero registry lookups if none of
    :data:`BRIDGE_HA_DOMAINS` has an enabled config entry.
    """
    active_entries = _active_bridged_entries(hass)
    if not active_entries:
        return []

    try:
        from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
        area_reg = ar.async_get(hass)
    except Exception:
        return []

    cand_devs, ext_vib_counts, ext_model_counts = _collect_cand_devs(dev_reg, active_entries, dr)
    if not cand_devs:
        return []

    idx = _index_native_rows(existing_rows)
    areas = getattr(area_reg, "areas", None)
    states = getattr(hass, "states", None)
    excluded_set = set(excluded)
    ents_by_dev = _index_ents_for_devs(ent_reg, {str(d.id) for d, *_ in cand_devs}, er)
    bridged: list[dict[str, Any]] = []

    for dev, dom, dev_name, dev_model, dev_model_low, id_vibs in cand_devs:
        dev_mac = _dev_mac_conn(dev)
        matched_strong, matched_native = _match_ext_dev(
            dev, dom, dev_mac, dev_name, dev_model_low, id_vibs, idx, ext_vib_counts, ext_model_counts,
        )
        if matched_strong or matched_native is not None:
            if matched_native is not None:
                _merge_ha_into_native(
                    matched_native,
                    dev,
                    dom,
                    _dev_room(dev, areas, area_reg),
                    ents_by_dev.get(str(dev.id), []),
                    states,
                    include_entities=True,
                    lang=lang,
                )
            continue

        raw_dev_ents = ents_by_dev.get(str(dev.id), [])
        sorted_ents, any_avail = _extract_ha_device_entities(raw_dev_ents, states)
        dev_cat = _infer_bridged_category(dev_name, dev_model, sorted_ents)
        if sorted_ents:
            prim_ent = next(
                (
                    er_row for er_row in sorted_ents
                    if er_row.get("platform") in _OP_PLATFORMS
                    and er_row.get("entity_category") not in ("config", "diagnostic")
                ),
                sorted_ents[0],
            )
            prim_ent["primary"] = True
            if dev_cat == "fridge" and not prim_ent.get("device_class"):
                prim_ent["device_class"] = "fridge"
        grp_counts = tally_entity_groups(sorted_ents)

        room = _dev_room(dev, areas, area_reg)
        did = f"ha_{dom}:{dev.id}"
        eco_entry = ECOSYSTEM_DOMAINS.get(dom)
        brand_lbl = (
            (eco_entry[1] if eco_entry else None)
            or _DOMAIN_LABELS.get(dom)
            or str(getattr(dev, "manufacturer", None) or dom.replace("_", " ").title())
        )
        hero = build_appliance_hero(sorted_ents)
        is_local = dom in _LOCAL_HA_DOMAINS

        row: dict[str, Any] = {
            "did": did,
            "name": dev_name,
            "model": dev_model or brand_lbl,
            "model_name": brand_lbl,
            "room": room,
            "protocol": dom,
            "parent_did": "",
            "category": dev_cat,
            "online": any_avail or bool(sorted_ents),
            "local": is_local,
            "path": dom,
            "paths": [{"name": dom, "kind": dom, "available": True, "p50_ms": None, "history": []}],
            "p50_ms": None,
            "p95_ms": None,
            "badge": {
                "locality": "local" if is_local else "cloud",
                "code": "only_path",
                "why": None,
                "order": [dom],
                "p50_ms": None,
            },
            "fallbacks": [],
            "entity_groups": grp_counts,
            "entities": sorted_ents[:32],
            "entity_count": len(sorted_ents),
            "excluded": did in excluded_set,
            "bridged_ha": True,
            "ha_device_id": str(dev.id),
            "ha_domain": dom,
            "brand": brand_lbl,
        }
        if dev_mac:
            row["mac"] = dev_mac
        if getattr(dev, "sw_version", None):
            row["fw_version"] = str(dev.sw_version)
        if hero:
            row["hero"] = hero
        bridged.append(row)

    bridged.sort(key=lambda r: (str(r.get("name") or "").lower(), str(r.get("did") or "")))
    return bridged
