"""Unified Multi-Ecosystem Curator facade (HomeKit / Google·Gemini Home / Matter)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .engine import CurateOptions, curate_entities
from .google_adapter import async_apply_google, async_plan_google, async_rollback_google
from .homekit_adapter import _find_homekit_entry, _stale_in_homekit_filter, async_apply_homekit, async_plan_homekit, async_rollback_homekit
from .matter_adapter import async_apply_matter, async_plan_matter, async_rollback_matter, detect_three_way_overlaps, resolve_matter_exposed_eids
from .room_mapping import (
    async_assign_ha_area,
    async_batch_assign_ha_areas,
    async_create_ha_area,
    async_delete_ha_area,
    async_rename_ha_area,
    audit_ha_rooms,
    build_room_mapping,
    build_room_mapping_with_prefs,
)
from .store import CuratorStore, get_curator_store


async def async_get_room_mapping(hass: Any) -> dict[str, Any]:
    """Return Step 0 HA room hygiene audit, unified room mapping table, and saved snapshots."""
    store = get_curator_store(hass)
    saved = await store.async_get_room_mapping()
    prefs = await store.async_get_prefs()
    rm = build_room_mapping_with_prefs(hass, saved, prefs)
    return {
        "ok": True,
        "rooms": rm["rooms"],
        "by_area_id": rm["by_area_id"],
        "audit": rm["audit"],
        "google_room_lang": rm["google_room_lang"],
        "homekit_room_lang": rm["homekit_room_lang"],
        "matter_room_lang": rm["matter_room_lang"],
        "ecosystem_room_modes": rm["ecosystem_room_modes"],
        "prefs": prefs,
        "snapshots": await store.async_list_snapshots(),
    }


async def async_set_room_mapping(
    hass: Any,
    mapping: Mapping[str, Mapping[str, Any]],
    *,
    google_room_lang: str | None = None,
    homekit_room_lang: str | None = None,
    matter_room_lang: str | None = None,
    scope: str = "all",
) -> dict[str, Any]:
    """Persist cross-ecosystem room mapping overrides (all or scoped per ecosystem) and return refreshed table."""
    store = get_curator_store(hass)
    if google_room_lang in ("detected", "zh", "en"):
        await store.async_set_pref("google_room_lang", google_room_lang)
    if homekit_room_lang in ("zh", "en"):
        await store.async_set_pref("homekit_room_lang", homekit_room_lang)
    if matter_room_lang in ("ha", "google", "en"):
        await store.async_set_pref("matter_room_lang", matter_room_lang)
    await store.async_merge_room_mapping(mapping, scope=scope)
    return await async_get_room_mapping(hass)


async def async_manage_room(
    hass: Any,
    action: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """Create, rename, delete, or assign HA areas and return refreshed room mapping."""
    store = get_curator_store(hass)
    act = str(action or "").strip().lower()
    if act == "create_area":
        extra = await async_create_ha_area(
            hass,
            store,
            name=str(kwargs.get("name") or ""),
            aliases=kwargs.get("aliases") or (),
            icon=str(kwargs.get("icon") or ""),
            homekit_room=str(kwargs.get("homekit_room") or ""),
            google_room=str(kwargs.get("google_room") or ""),
            matter_room=str(kwargs.get("matter_room") or ""),
            floor_id=str(kwargs.get("floor_id") or ""),
        )
    elif act == "rename_area":
        extra = await async_rename_ha_area(
            hass,
            store,
            area_id=str(kwargs.get("area_id") or ""),
            name=str(kwargs.get("name") or ""),
            aliases=kwargs.get("aliases"),
            icon=kwargs.get("icon"),
        )
    elif act == "delete_area":
        extra = await async_delete_ha_area(
            hass,
            store,
            area_id=str(kwargs.get("area_id") or ""),
            force=bool(kwargs.get("force", False)),
        )
    elif act == "assign_area":
        extra = await async_assign_ha_area(
            hass,
            store,
            area_id=str(kwargs.get("area_id") or ""),
            entity_ids=kwargs.get("entity_ids") or (),
            device_ids=kwargs.get("device_ids") or (),
            sync_device=bool(kwargs.get("sync_device", True)),
        )
    elif act == "batch_assign":
        extra = await async_batch_assign_ha_areas(
            hass,
            store,
            assignments=kwargs.get("assignments") or (),
            sync_device=bool(kwargs.get("sync_device", True)),
        )
    else:
        raise ValueError(f"Unsupported room management action: {action!r}")

    refreshed = await async_get_room_mapping(hass)
    refreshed["action"] = act
    refreshed["action_result"] = extra
    return refreshed


async def async_curate_plan(
    hass: Any,
    target: str = "homekit",
    *,
    entry: Any = None,
    options: Mapping[str, Any] | None = None,
    include_multi_bridge_plan: bool = False,
) -> dict[str, Any]:
    """Compute a non-mutating curation plan for ``homekit``, ``google_assistant``, or ``matter_bridge``."""
    store = get_curator_store(hass)
    opts = CurateOptions.from_mapping(options, default_target=target)
    if opts.target == "google_assistant":
        return await async_plan_google(hass, opts, store)
    if opts.target == "matter_bridge":
        return await async_plan_matter(hass, opts, store, entry=entry)
    return await async_plan_homekit(
        hass, opts, store, include_multi_bridge_plan=include_multi_bridge_plan
    )


async def async_curate_apply(
    hass: Any,
    target: str = "homekit",
    *,
    entry: Any = None,
    options: Mapping[str, Any] | None = None,
    dry_run: bool = True,
    overrides: Mapping[str, Any] | None = None,
    sync_aliases: bool = False,
    auto_request_sync: bool = False,
) -> dict[str, Any]:
    """Execute or dry-run a curation plan for the requested ecosystem target."""
    store = get_curator_store(hass)
    opts = CurateOptions.from_mapping(options, default_target=target)
    if not dry_run:
        clean_overrides = {
            str(k).strip(): bool(v.get("include") if isinstance(v, Mapping) else v)
            for k, v in (overrides or {}).items()
            if str(k).strip()
        }
        await store.async_set_target_prefs(opts.target, {
            "light_group_policy": opts.light_group_policy,
            "include_safety_sensors": opts.include_safety_sensors,
            "include_climate_sensors": opts.include_climate_sensors,
            "include_security_domains": opts.include_security_domains,
            "include_cameras": opts.include_cameras,
            "include_media_players": opts.include_media_players,
            "include_appliance_switches": opts.include_appliance_switches,
            "critical_power_guard": opts.critical_power_guard,
            "bilingual_aliases": opts.bilingual_aliases,
            "name_prefix_policy": opts.name_prefix_policy,
            "overrides": clean_overrides,
        })
    if opts.target == "google_assistant":
        return await async_apply_google(
            hass,
            opts,
            store,
            dry_run=dry_run,
            overrides=overrides,
            sync_aliases=sync_aliases,
            auto_request_sync=auto_request_sync,
        )
    if opts.target == "matter_bridge":
        return await async_apply_matter(
            hass,
            opts,
            store,
            entry=entry,
            dry_run=dry_run,
            overrides=overrides,
        )
    return await async_apply_homekit(
        hass,
        opts,
        store,
        dry_run=dry_run,
        overrides=overrides,
    )


async def async_curate_rollback(
    hass: Any,
    snapshot_id: str,
    *,
    entry: Any = None,
) -> dict[str, Any]:
    """Restore a previously saved HomeKit / Google Exposure / Matter filter snapshot."""
    store = get_curator_store(hass)
    snap = await store.async_get_snapshot(snapshot_id)
    if snap is None:
        return {"ok": False, "reason": "snapshot_not_found", "snapshot_id": snapshot_id}
    target = str(snap.get("target") or "").strip().lower()
    if target == "homekit":
        return await async_rollback_homekit(hass, snap)
    if target == "google_assistant":
        return await async_rollback_google(hass, snap)
    if target == "matter_bridge":
        return await async_rollback_matter(hass, snap, entry=entry)
    return {"ok": False, "reason": f"unsupported_snapshot_target:{target}", "snapshot_id": snapshot_id}


def compute_bridge_drift(
    hass: Any,
    homekit_bridges: list[dict[str, Any]],
    *,
    entry: Any = None,
) -> dict[str, Any]:
    """Compute synchronous bridge drift (`stale_in_filter` & `new_recommended`) for overview."""
    rm = build_room_mapping(hass)
    curated = curate_entities(hass, CurateOptions(target="homekit"), rm["by_area_id"])
    records = curated["records"]
    rec_eids = {r.entity_id for r in curated["included"]}

    stale_in_filter: list[dict[str, str]] = []
    hk_exposed: set[str] = set()
    for br in homekit_bridges:
        for eid in br.get("entity_ids") or ():
            hk_exposed.add(str(eid))
        hk_entry = _find_homekit_entry(hass, str(br.get("entry_id") or ""))
        stale_in_filter.extend(_stale_in_homekit_filter(hk_entry, records))

    new_recommended = sorted(
        [
            {"entity_id": eid, "name": records[eid].clean_name or records[eid].name, "domain": records[eid].domain}
            for eid in (rec_eids - hk_exposed)
            if eid in records
        ],
        key=lambda x: x["entity_id"],
    )
    audit = rm["audit"]
    return {
        "stale_in_filter": stale_in_filter,
        "new_recommended": new_recommended,
        "room_hygiene_counts": audit["counts"],
    }


__all__ = [
    "CurateOptions",
    "CuratorStore",
    "async_assign_ha_area",
    "async_create_ha_area",
    "async_curate_apply",
    "async_curate_plan",
    "async_curate_rollback",
    "async_delete_ha_area",
    "async_get_room_mapping",
    "async_manage_room",
    "async_rename_ha_area",
    "async_set_room_mapping",
    "audit_ha_rooms",
    "build_room_mapping",
    "compute_bridge_drift",
    "detect_three_way_overlaps",
    "get_curator_store",
    "resolve_matter_exposed_eids",
]
