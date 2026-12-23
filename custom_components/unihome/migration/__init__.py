# ruff: noqa: E402, F401, F811, F821, F822
"""UniHome Seamless Migration & Rollback Assistant ("切换助理") for Home Assistant.

Provides live Home Assistant discovery, planning, SHA-256 verified backup,
atomic entity/device handover, and lossless one-click rollback across supported
Xiaomi / Aqara integrations.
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


import contextlib
import functools
import inspect
import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers.entity_registry import RegistryEntryDisabler, RegistryEntryHider

from .._bootstrap import ensure_core_importable
from .._util import (
    device_config_entry_ids,
    enum_str,
    get_entity_entry,
    ha_config_dir,
    iter_area_entries,
    iter_device_entries,
    iter_entity_entries,
    iter_pairs,
    run_blocking as _run_blocking,
)
_load_split_part('___init___part_1', globals())

__all__ = [
    "SUPPORTED_SOURCES",
    "MigrationError",
    "MigrationIntegrityError",
    "MigrationStalePlanError",
    "async_apply_migration",
    "async_create_backup",
    "async_list_backups",
    "async_restore_backup",
    "async_scan_migration",
    "delete_backup",
    "export_backup",
    "import_backup",
    "list_backups",
]
_load_split_part('___init___part_2', globals())
_load_split_part('___init___part_3', globals())


async def async_restore_backup(hass: Any, backup_id: str) -> dict[str, Any]:
    """Losslessly roll back HA registries and config entries from a verified backup."""
    config_dir = _config_dir_of(hass)
    payload = await _run_blocking(hass, _m("load_backup_file"), config_dir, backup_id, False)
    snap_data = payload["snapshot"]
    ent_snaps = snap_data.get("entity_registry") or []
    dev_snaps = snap_data.get("device_registry") or []
    cfg_snaps = snap_data.get("config_entries") or []

    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    disabler_user = _registry_disabler_user()
    snapshot_identities = _m("build_snapshot_identities")(ent_snaps)
    target_domain = _m("TARGET_DOMAIN")
    occ_conflict_fn = _m("occupied_conflict")
    next_parked_fn = _m("next_parked_entity_id")

    restored_entities: list[str] = []
    conflicts: list[dict[str, Any]] = []

    # UniHome entities first, so their restore frees the source entity ids
    for s in _m("restore_order")(ent_snaps):
        orig_eid = str(s["entity_id"])
        entry = _find_live_entity(
            ent_reg,
            orig_eid,
            s.get("platform"),
            s.get("unique_id"),
            registry_id=s.get("registry_id"),
        )
        if entry is None:
            continue
        cur_eid = entry.entity_id
        upd: dict[str, Any] = {}
        for fld in ("name", "icon", "area_id"):
            tgt_val = s.get(fld)
            if getattr(entry, fld, None) != tgt_val:
                upd[fld] = tgt_val
        pending_name = upd["name"] if "name" in upd else _UNSET
        if not _can_set_own_area(entry, pending_name):
            if getattr(entry, "area_id", None) is not None:
                upd["area_id"] = None
            else:
                upd.pop("area_id", None)
        tgt_labels = set(s.get("labels") or ())
        if set(getattr(entry, "labels", None) or ()) != tgt_labels:
            upd["labels"] = tgt_labels
        tgt_aliases = _merge_aliases(s.get("aliases"))
        cur_aliases = getattr(entry, "aliases", None) or ()
        aliases_differ = (
            set(cur_aliases) != set(tgt_aliases)
            if isinstance(cur_aliases, (set, frozenset))
            else list(cur_aliases) != tgt_aliases
        )
        if aliases_differ:
            upd["aliases"] = tgt_aliases
        tgt_dis = _entity_disabler(s.get("disabled_by"))
        if _enum_str(getattr(entry, "disabled_by", None)) != _enum_str(tgt_dis):
            upd["disabled_by"] = tgt_dis
        tgt_hid = _entity_hider(s.get("hidden_by"))
        if _enum_str(getattr(entry, "hidden_by", None)) != _enum_str(tgt_hid):
            upd["hidden_by"] = tgt_hid
        if cur_eid != orig_eid:
            occupant = get_entity_entry(ent_reg, orig_eid)
            if occupant is not None and occupant is not entry:
                occ_ident = (str(getattr(occupant, "platform", "")), str(getattr(occupant, "unique_id", "")))
                if occ_ident not in snapshot_identities:
                    conflicts.append(occ_conflict_fn(s, orig_eid, occ_ident))
                    continue
                parked = next_parked_fn(orig_eid, _EntityIdPresence(ent_reg))
                occ_upd: dict[str, Any] = {"new_entity_id": parked}
                if getattr(occupant, "platform", "") == target_domain:
                    occ_upd["disabled_by"] = disabler_user
                ent_reg.async_update_entity(orig_eid, **occ_upd)
            upd["new_entity_id"] = orig_eid
        if upd:
            ent_reg.async_update_entity(cur_eid, **upd)
        _sync_entity_options(ent_reg, orig_eid, s.get("options") or {})
        restored_entities.append(orig_eid)

    restored_devices: list[str] = []
    for ds in dev_snaps:
        did = str(ds.get("id") or "")
        dev = dev_reg.async_get(did) if did else None
        if dev is None:
            continue
        dev_upd: dict[str, Any] = {}
        if getattr(dev, "area_id", None) != ds.get("area_id"):
            dev_upd["area_id"] = ds.get("area_id")
        if getattr(dev, "name_by_user", None) != ds.get("name_by_user"):
            dev_upd["name_by_user"] = ds.get("name_by_user")
        tgt_labels = set(ds.get("labels") or ())
        if set(getattr(dev, "labels", None) or ()) != tgt_labels:
            dev_upd["labels"] = tgt_labels
        if dev_upd:
            _safe_update_device(dev_reg, did, **dev_upd)
        restored_devices.append(did)

    restored_entries: list[str] = []
    cfg_entries = getattr(hass, "config_entries", None)
    get_entry = getattr(cfg_entries, "async_get_entry", None) if cfg_entries is not None else None
    for cs in cfg_snaps:
        cid = str(cs.get("entry_id") or "")
        if not cid:
            continue
        tgt_ce_dis = _entry_disabler(cs.get("disabled_by"))
        if callable(get_entry):
            live_ce = get_entry(cid)
            if live_ce is None:
                _LOG.warning("Skipping config_entry restore for deleted entry %s", cid)
                continue
            if _enum_str(getattr(live_ce, "disabled_by", None)) != _enum_str(tgt_ce_dis):
                await _set_config_entry_disabled_by(hass, cid, tgt_ce_dis)
        else:
            await _set_config_entry_disabled_by(hass, cid, tgt_ce_dis)
        restored_entries.append(cid)

    return _m("build_restore_result")(
        backup_id=payload["backup_id"],
        conflicts=conflicts,
        restored_entities=restored_entities,
        restored_devices=restored_devices,
        restored_entries=restored_entries,
    )


def list_backups(hass_or_dir: Any) -> list[dict[str, Any]]:
    """List migration backups sorted newest-first with SHA-256 validity flags."""
    return _m("list_backup_files")(_config_dir_of(hass_or_dir))


async def async_list_backups(hass: Any) -> list[dict[str, Any]]:
    """List migration backups off the HA event loop."""
    return await _run_blocking(hass, _m("list_backup_files"), _config_dir_of(hass))


def delete_backup(hass_or_dir: Any, backup_id: str) -> bool:
    """Delete a migration backup by id."""
    return _m("delete_backup_file")(_config_dir_of(hass_or_dir), backup_id)


def export_backup(
    hass_or_dir: Any,
    backup_id: str,
    dest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Verify and export a backup JSON payload (optionally writing to ``dest_path``)."""
    return _m("export_backup_file")(_config_dir_of(hass_or_dir), backup_id, dest_path)


def import_backup(
    hass_or_dir: Any,
    data_or_path: dict[str, Any] | str | Path,
) -> dict[str, Any]:
    """Validate SHA-256 and store an imported backup JSON payload."""
    return _m("import_backup_file")(_config_dir_of(hass_or_dir), data_or_path)
