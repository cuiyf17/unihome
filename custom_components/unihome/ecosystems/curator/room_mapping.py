# ruff: noqa: E402, F401, F811, F821, F822
"""HA area hygiene audit and cross-ecosystem bilingual room mapping."""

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


from collections.abc import Mapping, Sequence
import re
from typing import Any

from ..._util import enum_str, iter_area_entries, iter_device_entries, iter_entity_entries
_load_split_part('_room_mapping_part_1', globals())
for _cn, _ens in BILINGUAL_ROOM_DICT:
    for _en in _ens:
        _ntok = _norm_room_token(_en)
        _EN_ALIAS_TO_CN.setdefault(_ntok, _cn)
        _EN_ALIAS_CANONICAL.setdefault(_ntok, _en)
_load_split_part('_room_mapping_part_2', globals())
_load_split_part('_room_mapping_part_3', globals())


async def async_assign_ha_area(
    hass: Any,
    _store: Any,
    area_id: str,
    *,
    entity_ids: tuple[str, ...] | list[str] = (),
    device_ids: tuple[str, ...] | list[str] = (),
    sync_device: bool = True,
) -> dict[str, Any]:
    """Assign *entity_ids* and/or *device_ids* to *area_id* (empty clears assignment)."""
    aid = str(area_id or "").strip()
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

    area_reg = ar.async_get(hass)
    if aid and area_reg.async_get_area(aid) is None:
        raise ValueError(f"Unknown area_id: {aid}")
    target_val: str | None = aid or None
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    updated_entities: list[str] = []
    devs_to_update: set[str] = {str(d).strip() for d in device_ids if str(d).strip()}
    for raw_eid in entity_ids:
        eid = str(raw_eid or "").strip()
        if not eid:
            continue
        ent = ent_reg.async_get(eid) if hasattr(ent_reg, "async_get") else None
        if ent is None:
            for item in iter_entity_entries(ent_reg):
                if getattr(item, "entity_id", None) == eid:
                    ent = item
                    break
        if ent is None:
            continue
        ent_reg.async_update_entity(eid, area_id=target_val)
        updated_entities.append(eid)
        if sync_device and getattr(ent, "device_id", None):
            devs_to_update.add(str(ent.device_id))

    updated_devices: list[str] = []
    for did in sorted(devs_to_update):
        dev = dev_reg.async_get(did) if hasattr(dev_reg, "async_get") else None
        if dev is None:
            continue
        dev_reg.async_update_device(did, area_id=target_val)
        updated_devices.append(did)

    return {
        "area_id": aid,
        "updated_entities": updated_entities,
        "updated_devices": updated_devices,
    }


async def async_batch_assign_ha_areas(
    hass: Any,
    store: Any,
    assignments: Sequence[Mapping[str, Any]],
    *,
    sync_device: bool = True,
) -> dict[str, Any]:
    """Batch-assign multiple entities/devices to target HA areas in a single call."""
    grouped: dict[str, list[str]] = {}
    for item in assignments:
        if not isinstance(item, Mapping):
            continue
        aid = str(item.get("area_id") or "").strip()
        if not aid:
            continue
        raw_eids = item.get("entity_ids")
        if raw_eids is None and item.get("entity_id"):
            raw_eids = [item.get("entity_id")]
        bucket = grouped.setdefault(aid, [])
        for raw in raw_eids or ():
            eid = str(raw or "").strip()
            if eid and eid not in bucket:
                bucket.append(eid)

    all_entities: list[str] = []
    all_devices: list[str] = []
    for aid, eids in grouped.items():
        if not eids:
            continue
        res = await async_assign_ha_area(hass, store, aid, entity_ids=eids, sync_device=sync_device)
        all_entities.extend(res["updated_entities"])
        all_devices.extend(res["updated_devices"])

    return {
        "updated_entities": sorted(set(all_entities)),
        "updated_devices": sorted(set(all_devices)),
        "assigned_count": len(set(all_entities)),
    }


def resolve_target_room(
    area_id: str,
    ha_area_name: str,
    room_mapping_by_id: Mapping[str, Mapping[str, Any]],
    target: str,
) -> tuple[str, str]:
    """Return ``(mapped_room_name, name_prefix_policy)`` for *area_id* and *target*."""
    row = room_mapping_by_id.get(area_id) if area_id else None
    tkey = str(target or "").strip().lower()
    if isinstance(row, Mapping):
        if tkey == "google_assistant":
            room = str(row.get("google_room") or row.get("ha_name") or ha_area_name).strip()
        elif tkey == "matter_bridge":
            room = str(row.get("matter_room") or row.get("ha_name") or ha_area_name).strip()
        else:
            room = str(row.get("homekit_room") or row.get("ha_name") or ha_area_name).strip()
        policy = str(row.get("name_prefix_policy") or "strip_for_hk_keep_for_voice").strip()
        return room, policy
    return str(ha_area_name or "").strip(), "strip_for_hk_keep_for_voice"
