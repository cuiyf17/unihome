from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if '__init__' == '__init__' else _il.import_module('.__init__', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def async_apply_migration(
    hass: Any,
    plan: Mapping[str, Any],
    *,
    backup: bool = True,
    disable_source_entries: bool = False,
    disable_source_entities: bool = True,
    rename_entity_ids: bool = True,
    copy_metadata: bool = True,
    dry_run: bool = False,
    tag: str | None = None,
    sources: Sequence[str] | None = None,
    snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute migration handover on live HA registries (with backup-first safety)."""
    _m("validate_plan_sources")(plan, sources)

    cfg_entries = getattr(hass, "config_entries", None)
    if cfg_entries is not None and hasattr(cfg_entries, "async_get_entry"):

        def _entry(cid: str) -> tuple[bool, Any]:
            live_ce = cfg_entries.async_get_entry(cid)
            return live_ce is not None, getattr(live_ce, "domain", None)

        _m("assert_plan_entries_current")(plan, _entry)

    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    disabler_user = _registry_disabler_user()

    _locate = functools.partial(
        _m("locate_match"),
        find=lambda eid, platform, uid, reg_id: _find_live_entity(
            ent_reg, eid, platform, uid, registry_id=reg_id
        ),
        occupant=lambda eid: get_entity_entry(ent_reg, eid),
        found=lambda e: (e.entity_id, _enum_str(getattr(e, "disabled_by", None))),
        occupant_ident=lambda e: (str(getattr(e, "platform", "")), str(getattr(e, "unique_id", ""))),
    )
    classified, already_migrated, conflicts = _m("classify_matches")(
        plan.get("matches") or [],
        sources,
        _locate,
        rename_entity_ids=rename_entity_ids,
        disable_source_entities=disable_source_entities,
    )

    if dry_run:
        return _m("build_dry_run_result")(
            plan,
            backup=backup,
            disable_source_entries=disable_source_entries,
            disable_source_entities=disable_source_entities,
            rename_entity_ids=rename_entity_ids,
            copy_metadata=copy_metadata,
            already_migrated=already_migrated,
            conflicts=conflicts,
        )

    entries_to_disable: list[str] = []
    if disable_source_entries:
        for ce in plan.get("source_entries") or []:
            cid = ce.get("entry_id")
            if not cid:
                continue
            live_ce = cfg_entries.async_get_entry(str(cid)) if cfg_entries and hasattr(cfg_entries, "async_get_entry") else None
            if live_ce is None or getattr(live_ce, "disabled_by", None) is None:
                entries_to_disable.append(str(cid))

    if not classified and not entries_to_disable:
        return _m("build_apply_result")(plan, already_migrated=already_migrated, conflicts=conflicts)

    backup_id: str | None = None
    if backup:
        bkp = await async_create_backup(hass, plan, tag=tag, snapshot=snapshot)
        backup_id = bkp["backup_id"]

    handed_over: list[dict[str, str]] = []
    disabled_entities: list[str] = []
    metadata_copied: list[str] = []
    is_parked = _m("is_parked_backup_entity_id")
    next_parked = _m("next_parked_entity_id")

    for _m_rec, src_entry, tgt_entry in classified:
        orig_src_eid = src_entry.entity_id
        orig_tgt_eid = tgt_entry.entity_id
        if is_parked(orig_src_eid):
            continue

        meta_kwargs: dict[str, Any] = {}
        src_opts: dict[str, Any] = {}
        if copy_metadata:
            if getattr(src_entry, "name", None) is not None:
                meta_kwargs["name"] = src_entry.name
            if getattr(src_entry, "icon", None) is not None:
                meta_kwargs["icon"] = src_entry.icon
            if getattr(src_entry, "area_id", None) is not None and _can_set_own_area(
                tgt_entry, meta_kwargs["name"] if "name" in meta_kwargs else _UNSET
            ):
                meta_kwargs["area_id"] = src_entry.area_id
            aliases = _merge_aliases(
                getattr(tgt_entry, "aliases", None),
                getattr(src_entry, "aliases", None),
            )
            if aliases or getattr(src_entry, "aliases", None) is not None:
                meta_kwargs["aliases"] = aliases
            labels = set(getattr(tgt_entry, "labels", None) or ()) | set(getattr(src_entry, "labels", None) or ())
            if labels or getattr(src_entry, "labels", None) is not None:
                meta_kwargs["labels"] = labels
            src_opts = dict(getattr(src_entry, "options", None) or {})
            metadata_copied.append(orig_tgt_eid)

        if rename_entity_ids and orig_src_eid != orig_tgt_eid:
            orig_src_disabled = getattr(src_entry, "disabled_by", None)
            parked = next_parked(orig_src_eid, _EntityIdPresence(ent_reg))
            src_upd: dict[str, Any] = {"new_entity_id": parked}
            if disable_source_entities:
                src_upd["disabled_by"] = disabler_user
            ent_reg.async_update_entity(orig_src_eid, **src_upd)
            try:
                ent_reg.async_update_entity(orig_tgt_eid, new_entity_id=orig_src_eid, **meta_kwargs)
            except Exception:
                rollback_kw: dict[str, Any] = {"new_entity_id": orig_src_eid}
                if disable_source_entities:
                    rollback_kw["disabled_by"] = orig_src_disabled
                with contextlib.suppress(Exception):
                    ent_reg.async_update_entity(parked, **rollback_kw)
                raise
            if disable_source_entities:
                disabled_entities.append(parked)
            final_tgt_eid = orig_src_eid
            handed_over.append({"from": orig_tgt_eid, "to": orig_src_eid, "parked_source": parked})
        else:
            if meta_kwargs:
                ent_reg.async_update_entity(orig_tgt_eid, **meta_kwargs)
            final_tgt_eid = orig_tgt_eid
            if disable_source_entities:
                ent_reg.async_update_entity(orig_src_eid, disabled_by=disabler_user)
                disabled_entities.append(orig_src_eid)
        if src_opts:
            cur_tgt = get_entity_entry(ent_reg, final_tgt_eid)
            cur_tgt_opts = getattr(cur_tgt, "options", None) or {}
            for opt_dom, opt_val in src_opts.items():
                if isinstance(opt_val, Mapping):
                    new_dom_opts = dict(opt_val)
                    if cur_tgt_opts.get(opt_dom) != new_dom_opts:
                        ent_reg.async_update_entity_options(final_tgt_eid, opt_dom, new_dom_opts)

    if copy_metadata and classified:
        for dm in plan.get("device_matches") or []:
            sd = dev_reg.async_get(dm["source_device_id"])
            td = dev_reg.async_get(dm["target_device_id"])
            if sd is None or td is None:
                continue
            dev_kw: dict[str, Any] = {}
            if getattr(sd, "area_id", None) and not getattr(td, "area_id", None):
                dev_kw["area_id"] = sd.area_id
            if getattr(sd, "name_by_user", None) and not getattr(td, "name_by_user", None):
                dev_kw["name_by_user"] = sd.name_by_user
            td_labels = set(getattr(td, "labels", None) or ())
            merged_labels = td_labels | set(getattr(sd, "labels", None) or ())
            if merged_labels != td_labels:
                dev_kw["labels"] = merged_labels
            _safe_update_device(dev_reg, td.id, **dev_kw)

    disabled_entries: list[str] = []
    if entries_to_disable:
        cfg_disabler = _config_disabler_user()
        for cid in entries_to_disable:
            await _set_config_entry_disabled_by(hass, cid, cfg_disabler)
            disabled_entries.append(cid)

    return _m("build_apply_result")(
        plan,
        already_migrated=already_migrated,
        conflicts=conflicts,
        backup_id=backup_id,
        handed_over=handed_over,
        metadata_copied=metadata_copied,
        disabled_entities=disabled_entities,
        disabled_entries=disabled_entries,
    )
