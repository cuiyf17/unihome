from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'switch_as_x' == '__init__' else _il.import_module('.switch_as_x', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def async_migrate_switch_as_x(
    hass: Any,
    uh_entry: Any,
    *,
    entry_ids: Iterable[str] | None = None,
    keep_canonical_map: Mapping[str, str] | None = None,
    apply_changes: bool = True,
) -> dict[str, Any]:
    """Plan or execute safe in-place migration of ``switch_as_x`` lights into UniHome."""
    from homeassistant.helpers import entity_registry as er

    scan = await async_scan_switch_as_x(hass, uh_entry)
    selected_ids = {str(x) for x in entry_ids} if entry_ids is not None else None
    keep_map = {str(k): str(v) for k, v in (keep_canonical_map or {}).items()}

    selected_items = [
        dict(it)
        for it in scan["items"]
        if selected_ids is None or it["sax_entry_id"] in selected_ids
    ]

    by_source: dict[str, list[dict[str, Any]]] = {}
    for it in selected_items:
        by_source.setdefault(it["source_entity_id"], []).append(it)

    # Also check full scan groups if user selected only one of two active entries in a split-brain
    full_active_by_src: dict[str, list[dict[str, Any]]] = {}
    for it in scan["items"]:
        if not it["disabled"]:
            full_active_by_src.setdefault(it["source_entity_id"], []).append(it)

    winners: list[dict[str, Any]] = []
    losers: list[dict[str, Any]] = []
    ambiguous_sources: list[dict[str, Any]] = []

    for src_eid, group in by_source.items():
        uid = group[0]["unique_id"]
        full_active = full_active_by_src.get(src_eid, [])
        active_in_group = [g for g in group if not g["disabled"]]
        explicit_winner = keep_map.get(src_eid) or keep_map.get(uid)

        if len(full_active) >= 2:
            if not explicit_winner or explicit_winner not in {g["sax_entry_id"] for g in full_active}:
                ambiguous_sources.append(
                    {
                        "source_entity_id": src_eid,
                        "unique_id": uid,
                        "active_entry_ids": [g["sax_entry_id"] for g in full_active],
                    }
                )
                continue
            win = next((g for g in group if g["sax_entry_id"] == explicit_winner), None)
            if win is not None:
                winners.append(win)
            for g in group:
                if g["sax_entry_id"] != explicit_winner:
                    losers.append(g)
        elif len(group) == 1:
            winners.append(group[0])
        elif len(active_in_group) == 1 and explicit_winner is None:
            win = active_in_group[0]
            winners.append(win)
            for g in group:
                if g["sax_entry_id"] != win["sax_entry_id"]:
                    losers.append(g)
        elif explicit_winner and explicit_winner in {g["sax_entry_id"] for g in group}:
            win = next(g for g in group if g["sax_entry_id"] == explicit_winner)
            winners.append(win)
            for g in group:
                if g["sax_entry_id"] != explicit_winner:
                    losers.append(g)
        else:
            ambiguous_sources.append(
                {
                    "source_entity_id": src_eid,
                    "unique_id": uid,
                    "entry_ids": [g["sax_entry_id"] for g in group],
                }
            )

    if ambiguous_sources:
        return {
            "ok": False,
            "applied": False,
            "error": "ambiguous_active_duplicate",
            "message": "Multiple switch_as_x entries target the same source switch; specify winner in keep_canonical_map",
            "ambiguous_sources": ambiguous_sources,
            "scan": scan,
        }

    planned_switch_to_light = {
        w["source_entity_id"].strip().lower(): w["sax_light_entity_id"]
        for w in winners
        if w.get("sax_light_entity_id") and w.get("target_exists") is None
    }
    _, planned_lg_rewrites = _rewrite_light_groups(
        (getattr(uh_entry, "options", None) or {}).get("light_groups"),
        planned_switch_to_light,
    )
    planned_display_updates = {
        w["unique_id"]: {
            "expose_as_light": True,
            **({"invert": True} if w.get("invert") else {}),
        }
        for w in winners
        if w.get("sax_light_entity_id") and w.get("target_exists") is None
    }

    if not apply_changes:
        return {
            "ok": True,
            "applied": False,
            "dry_run": True,
            "plan": {
                "migrate": winners,
                "remove_duplicates": losers,
                "light_group_rewrites": planned_lg_rewrites,
                "display_updates": planned_display_updates,
            },
            "scan": scan,
        }

    if not winners and not losers:
        return {
            "ok": True,
            "applied": False,
            "migrated": [],
            "removed_duplicates": [],
            "conflicts": [],
            "light_group_rewrites": [],
            "scan": scan,
        }

    ent_reg = er.async_get(hass)
    cfg_entries = getattr(hass, "config_entries", None)
    backup_info = await run_blocking(
        hass,
        _write_storage_backups,
        _config_dir_of(hass),
        _serialize_registry_fallback(hass, ent_reg),
    )

    migrated: list[dict[str, Any]] = []
    removed_duplicates: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    affected_dids: set[str] = set()
    cur_display = disp.stored(getattr(uh_entry, "options", None))
    applied_switch_to_light: dict[str, str] = {}
    from homeassistant.helpers import entity as ha_entity

    entity_sources_fn = getattr(ha_entity, "entity_sources", None)
    winner_entries_to_remove: list[str] = []

    for w in winners:
        sax_entry_id = w["sax_entry_id"]
        sax_light_eid = w.get("sax_light_entity_id")
        target_uid = w["unique_id"]
        src_eid = w["source_entity_id"]
        if not sax_light_eid:
            conflicts.append({"sax_entry_id": sax_entry_id, "reason": "missing_wrapper_entity"})
            continue
        if ent_reg.async_get_entity_id("light", DOMAIN, target_uid) is not None:
            conflicts.append(
                {
                    "sax_entry_id": sax_entry_id,
                    "unique_id": target_uid,
                    "reason": "target_unique_id_exists",
                }
            )
            continue

        sax_entry = cfg_entries.async_get_entry(sax_entry_id) if cfg_entries and hasattr(cfg_entries, "async_get_entry") else None
        if not await _async_unload_sax_entry(cfg_entries, sax_entry):
            conflicts.append(
                {
                    "sax_entry_id": sax_entry_id,
                    "light_entity_id": sax_light_eid,
                    "reason": "unload_failed",
                }
            )
            continue
        if callable(entity_sources_fn) and sax_light_eid in (entity_sources_fn(hass) or {}):
            conflicts.append(
                {
                    "sax_entry_id": sax_entry_id,
                    "light_entity_id": sax_light_eid,
                    "reason": "entity_still_loaded",
                }
            )
            continue

        if ent_reg.async_get_entity_id("light", DOMAIN, target_uid) is not None:
            conflicts.append(
                {
                    "sax_entry_id": sax_entry_id,
                    "unique_id": target_uid,
                    "reason": "target_unique_id_exists",
                }
            )
            continue

        src_ent = get_entity_entry(ent_reg, src_eid)
        device_id = getattr(src_ent, "device_id", None) if src_ent is not None else w.get("device_id")

        try:
            ent_reg.async_update_entity_platform(
                sax_light_eid,
                DOMAIN,
                new_config_entry_id=uh_entry.entry_id,
                new_unique_id=target_uid,
                new_device_id=device_id,
            )
        except Exception as err:
            _LOG.warning(
                "Failed to update platform for switch_as_x entity %s (%s): %s",
                sax_light_eid,
                sax_entry_id,
                err,
            )
            conflicts.append(
                {
                    "sax_entry_id": sax_entry_id,
                    "unique_id": target_uid,
                    "light_entity_id": sax_light_eid,
                    "reason": "platform_update_failed",
                    "error": str(err),
                }
            )
            continue
        ent_reg.async_update_entity_options(sax_light_eid, "switch_as_x", None)
        winner_entries_to_remove.append(sax_entry_id)

        body: dict[str, Any] = {"expose_as_light": True}
        if w.get("invert"):
            body["invert"] = True
        cur_display[target_uid] = body
        applied_switch_to_light[src_eid.strip().lower()] = sax_light_eid
        affected_dids.add(w["did"])
        migrated.append(
            {
                "sax_entry_id": sax_entry_id,
                "source_entity_id": src_eid,
                "light_entity_id": sax_light_eid,
                "unique_id": target_uid,
                "did": w["did"],
                "invert": bool(w.get("invert")),
            }
        )

    opt_updates: dict[str, Any] = {}
    if migrated:
        opt_updates["display"] = cur_display
    raw_lg = (getattr(uh_entry, "options", None) or {}).get("light_groups")
    new_lg, applied_lg_rewrites = _rewrite_light_groups(raw_lg, applied_switch_to_light)
    if applied_lg_rewrites:
        opt_updates["light_groups"] = new_lg
    rt = getattr(uh_entry, "runtime_data", None)
    if opt_updates:
        if rt is not None and migrated and isinstance(getattr(rt, "applied_options", None), dict):
            # Coalesce display rebuild into the explicit per-DID _rebuild_entities loop below.
            rt.applied_options = {**rt.applied_options, "display": dict(cur_display)}
        update_entry_options(hass, uh_entry, **opt_updates)

    for sax_entry_id in winner_entries_to_remove:
        await _async_remove_sax_entry(cfg_entries, sax_entry_id)

    for loser in losers:
        loser_id = loser["sax_entry_id"]
        loser_entry = cfg_entries.async_get_entry(loser_id) if cfg_entries and hasattr(cfg_entries, "async_get_entry") else None
        if not await _async_unload_sax_entry(cfg_entries, loser_entry):
            conflicts.append(
                {
                    "sax_entry_id": loser_id,
                    "light_entity_id": loser.get("sax_light_entity_id"),
                    "reason": "unload_failed",
                }
            )
            continue
        await _async_remove_sax_entry(cfg_entries, loser_id)
        loser_light = loser.get("sax_light_entity_id")
        if loser_light:
            reg_e = get_entity_entry(ent_reg, loser_light)
            if (
                reg_e is not None
                and getattr(reg_e, "platform", None) == "switch_as_x"
                and getattr(reg_e, "config_entry_id", None) == loser_id
            ):
                ent_reg.async_remove(loser_light)
        removed_duplicates.append(
            {
                "sax_entry_id": loser_id,
                "source_entity_id": loser["source_entity_id"],
                "light_entity_id": loser_light,
            }
        )

    rebuilt_dids: list[str] = []
    if rt is not None and affected_dids:
        rebuild_fn = getattr(rt, "_rebuild_entities", None)
        if callable(rebuild_fn):
            for did in sorted(affected_dids):
                await maybe_await(rebuild_fn(did))
                rebuilt_dids.append(did)

    smartcore_refreshed = False
    sc = getattr(rt, "attached_smartcore", None) if rt is not None else None
    if sc is not None and (migrated or removed_duplicates):
        sync_fn = getattr(sc, "sync_all_to_switchboard", None)
        if callable(sync_fn):
            sync_fn("ha")
            smartcore_refreshed = True
        for attr in ("_hap", "_matter"):
            bridge = getattr(sc, attr, None)
            if bridge is not None and getattr(bridge, "_running", False):
                ref_fn = getattr(bridge, "async_refresh_devices", None)
                if callable(ref_fn):
                    await maybe_await(ref_fn())
                    smartcore_refreshed = True

    return {
        "ok": True,
        "applied": bool(migrated or removed_duplicates),
        "backup": backup_info,
        "migrated": migrated,
        "removed_duplicates": removed_duplicates,
        "conflicts": conflicts,
        "light_group_rewrites": applied_lg_rewrites,
        "rebuilt_dids": rebuilt_dids,
        "smartcore_refreshed": smartcore_refreshed,
        "scan": scan,
    }
