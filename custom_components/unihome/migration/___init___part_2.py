from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if '__init__' == '__init__' else _il.import_module('.__init__', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _plain_json(v: Any) -> Any:
    """Convert nested Mapping/Sequence containers (e.g. MappingProxyType) to plain JSON-able types."""
    if isinstance(v, Mapping):
        return {str(k): _plain_json(val) for k, val in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain_json(item) for item in v]
    return v
def _config_dir_of(hass_or_dir: Any) -> Path:
    resolved = ha_config_dir(hass_or_dir)
    if resolved is not None:
        return resolved
    raise _m("MigrationError")("Unable to determine Home Assistant config directory")
def _enum_str(val: Any) -> str | None:
    return None if val is None else enum_str(val)
def _merge_aliases(*alias_lists: Any) -> list[Any]:
    """Merge entity aliases into a deduplicated list, preserving ``COMPUTED_NAME`` if present."""
    from homeassistant.helpers import entity_registry as er

    computed = getattr(er, "COMPUTED_NAME", None)
    out: list[Any] = []
    seen_str: set[str] = set()
    seen_computed = False
    for seq in alias_lists:
        if not seq:
            continue
        items = (
            sorted(seq, key=lambda x: (0, "") if (computed is not None and x is computed) else (1, str(x)))
            if isinstance(seq, (set, frozenset))
            else seq
        )
        for item in items:
            if computed is not None and item is computed:
                if not seen_computed:
                    out.append(computed)
                    seen_computed = True
            elif isinstance(item, str) and item not in seen_str:
                seen_str.add(item)
                out.append(item)
    return out
_UNSET = object()
def _can_set_own_area(entry: Any, pending_name: Any = _UNSET) -> bool:
    """Return True if HA 2026.12 allows setting ``area_id`` on ``entry``."""
    if getattr(entry, "device_id", None) is None:
        return True
    eff_name = pending_name if pending_name is not _UNSET else getattr(entry, "name", None)
    if eff_name is not None:
        return bool(eff_name)
    if pending_name is _UNSET:
        ent_name = getattr(entry, "entity_name", None)
        if ent_name is not None:
            return bool(ent_name)
    orig_unprefixed = getattr(entry, "original_name_unprefixed", None)
    if orig_unprefixed is not None:
        return bool(orig_unprefixed)
    return bool(getattr(entry, "original_name", None))
def _registry_disabler_user() -> Any:
    return RegistryEntryDisabler.USER
def _config_disabler_user() -> Any:
    return ConfigEntryDisabler.USER
def _coerce_enum_cls(cls: type[Any], val: Any) -> Any:
    """Turn a snapshot string (``"user"``) back into HA's enum; HA rejects plain strings.

    Unknown values fall back to the enum's ``USER`` member so a restore never fails half way."""
    if val is None:
        return None
    if isinstance(val, cls):
        return val
    try:
        return cls(str(getattr(val, "value", val)))
    except ValueError:
        return cls.USER
def _entity_disabler(val: Any) -> Any:
    return _coerce_enum_cls(RegistryEntryDisabler, val)
def _entity_hider(val: Any) -> Any:
    return _coerce_enum_cls(RegistryEntryHider, val)
def _entry_disabler(val: Any) -> Any:
    return _coerce_enum_cls(ConfigEntryDisabler, val)
def _registry_name_map(hass: Any, mod: Any, attr_plural: str, id_attr: str) -> dict[str, str]:
    try:
        reg = mod.async_get(hass)
        container = getattr(reg, attr_plural, None)
        if isinstance(container, Mapping):
            return {
                str(getattr(item, id_attr, k)): str(getattr(item, "name", "") or "")
                for k, item in container.items()
            }
    except Exception:
        pass
    return {}
def _label_registry_map(hass: Any) -> dict[str, str]:
    from homeassistant.helpers import label_registry as lr

    return _registry_name_map(hass, lr, "labels", "label_id")
def _floor_registry_map(hass: Any) -> dict[str, str]:
    from homeassistant.helpers import floor_registry as fr

    return _registry_name_map(hass, fr, "floors", "floor_id")
def _runtime_hints(hass: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Collect optional live UniHomeRuntime device & EntityDesc metadata."""
    dev_by_did: dict[str, Any] = {}
    ent_by_uid: dict[str, Any] = {}
    target_domain = _m("TARGET_DOMAIN")
    cfg_entries = getattr(hass, "config_entries", None)
    entries = cfg_entries.async_entries(target_domain) if cfg_entries else []
    ents_map = getattr(cfg_entries, "entities", None)
    ents_is_mapping = isinstance(ents_map, Mapping)
    for entry in entries:
        rt = getattr(entry, "runtime_data", None)
        if rt is not None and getattr(rt, "hub", None) is not None:
            try:
                devs = getattr(rt.hub, "devices", None)
                items = devs() if callable(devs) else (devs.values() if isinstance(devs, Mapping) else devs or ())
                for info in items:
                    dev_by_did[str(info.did)] = info
            except Exception:
                pass
        mgr = getattr(rt, "manager", None) if rt is not None else None
        objs = getattr(mgr, "objects", None) if mgr is not None else None
        if isinstance(objs, Mapping):
            for uid, ent in objs.items():
                if uid:
                    ent_by_uid[str(uid)] = ent
        if ents_is_mapping:
            for ent in ents_map.get(entry.entry_id, []):
                uid = getattr(ent, "unique_id", None)
                if uid:
                    ent_by_uid.setdefault(str(uid), ent)
    return dev_by_did, ent_by_uid
def _snapshot_hass_state(
    hass: Any,
    sources: Sequence[str] | None = None,
) -> dict[str, Any]:
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    active_sources = tuple(sources) if sources else _m("SUPPORTED_SOURCES")
    config_dir = _config_dir_of(hass)

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)

    buckets = _m("SnapshotBuckets")(frozenset(active_sources))
    if getattr(hass, "config_entries", None) is not None:
        cfg_snap_cls = _m("ConfigEntrySnapshot")
        for entry in hass.config_entries.async_entries():
            snap = cfg_snap_cls(
                entry_id=str(entry.entry_id),
                domain=str(entry.domain),
                title=str(getattr(entry, "title", "") or ""),
                disabled_by=_enum_str(getattr(entry, "disabled_by", None)),
            )
            buckets.add_entry(snap)

    rt_devs, rt_ents = _runtime_hints(hass)
    target_domain = _m("TARGET_DOMAIN")
    dev_snap_cls = _m("DeviceSnapshot")
    ent_snap_cls = _m("EntitySnapshot")

    for dev in iter_device_entries(dev_reg):
        idents = list(iter_pairs(getattr(dev, "identifiers", None)))
        conns = list(iter_pairs(getattr(dev, "connections", None)))
        cfg_ids = device_config_entry_ids(dev)
        extra_dids: list[str] = []
        extra_macs: list[str] = []
        if rt_devs:
            for dom, val in idents:
                if dom == target_domain and (info := rt_devs.get(val)) is not None:
                    extra_dids.append(str(info.did))
                    if getattr(info, "mac", None):
                        extra_macs.append(str(info.mac))
                    ble_mac = (getattr(info, "extra", None) or {}).get("ble_mac")
                    if ble_mac:
                        extra_macs.append(str(ble_mac))
        snap = dev_snap_cls(
            id=str(dev.id),
            identifiers=idents,
            connections=conns,
            config_entries=cfg_ids,
            area_id=getattr(dev, "area_id", None),
            name=getattr(dev, "name", None),
            name_by_user=getattr(dev, "name_by_user", None),
            model=getattr(dev, "model", None),
            manufacturer=getattr(dev, "manufacturer", None),
            labels=sorted(str(x) for x in (getattr(dev, "labels", None) or ())),
            disabled_by=_enum_str(getattr(dev, "disabled_by", None)),
            extra_dids=extra_dids,
            extra_macs=extra_macs,
        )
        buckets.add_device(snap)

    for ent in iter_entity_entries(ent_reg):
        claimed_props: list[tuple[int, int]] = []
        claimed_actions: list[tuple[int, int]] = []
        claimed_events: list[tuple[int, int]] = []
        siid: int | None = None
        orig_dc = getattr(ent, "original_device_class", None)
        dc = getattr(ent, "device_class", None)
        if ent.platform == target_domain and ent.unique_id in rt_ents:
            live = rt_ents[ent.unique_id]
            desc = getattr(live, "desc", None)
            if desc is not None:
                siid = getattr(desc, "siid", None)
                orig_dc = orig_dc or getattr(desc, "device_class", None)
                claimed_props.extend(
                    (int(ref.siid), int(ref.piid)) for ref in (getattr(desc, "props", None) or {}).values()
                )
                claimed_actions.extend(
                    (int(ref.siid), int(ref.aiid)) for ref in (getattr(desc, "actions", None) or {}).values()
                )
                claimed_events.extend(
                    (int(ref.siid), int(ref.eiid)) for ref in (getattr(desc, "events", None) or {}).values()
                )

        ent_reg_id = getattr(ent, "id", None)
        snap = ent_snap_cls(
            entity_id=str(ent.entity_id),
            unique_id=str(ent.unique_id),
            platform=str(ent.platform),
            registry_id=str(ent_reg_id) if ent_reg_id else None,
            config_entry_id=getattr(ent, "config_entry_id", None),
            device_id=getattr(ent, "device_id", None),
            name=getattr(ent, "name", None),
            original_name=getattr(ent, "original_name", None),
            icon=getattr(ent, "icon", None),
            original_icon=getattr(ent, "original_icon", None),
            area_id=getattr(ent, "area_id", None),
            labels=sorted(str(x) for x in (getattr(ent, "labels", None) or ())),
            aliases=sorted({x for x in (getattr(ent, "aliases", None) or ()) if isinstance(x, str)}),
            disabled_by=_enum_str(getattr(ent, "disabled_by", None)),
            hidden_by=_enum_str(getattr(ent, "hidden_by", None)),
            options=_plain_json(getattr(ent, "options", None) or {}),
            device_class=dc,
            original_device_class=orig_dc,
            entity_category=_enum_str(getattr(ent, "entity_category", None)),
            claimed_props=claimed_props,
            claimed_actions=claimed_actions,
            claimed_events=claimed_events,
            siid=siid,
        )
        buckets.add_entity(snap)

    areas = {
        str(a.id): str(a.name)
        for a in iter_area_entries(area_reg)
    }
    labels = _label_registry_map(hass)
    floors = _floor_registry_map(hass)

    return {
        "config_dir": config_dir,
        "sources": active_sources,
        **buckets.as_dict(),
        "areas": areas,
        "labels": labels,
        "floors": floors,
    }
async def _async_scan_migration_with_snapshot(
    hass: Any,
    sources: Sequence[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Scan HA registries and YAML/dashboard configs, returning ``(plan, snapshot)``."""
    snap = _snapshot_hass_state(hass, sources)
    plan = await _run_blocking(
        hass,
        _m("assemble_migration_plan"),
        config_dir=snap["config_dir"],
        sources=snap["sources"],
        source_entries=snap["source_entries"],
        target_entries=snap["target_entries"],
        source_devices=snap["source_devices"],
        target_devices=snap["target_devices"],
        source_entities=snap["source_entities"],
        target_entities=snap["target_entities"],
        areas=snap["areas"],
        labels=snap["labels"],
        floors=snap["floors"],
    )
    return plan, snap
async def async_scan_migration(
    hass: Any,
    sources: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Scan HA registries and YAML/dashboard configs to build a migration plan."""
    plan, _ = await _async_scan_migration_with_snapshot(hass, sources)
    return plan
async def async_create_backup(
    hass: Any,
    plan: Mapping[str, Any],
    tag: str | None = None,
    *,
    snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Create and persist a SHA-256 verified snapshot of affected HA state."""
    sources = tuple(plan.get("sources") or _m("SUPPORTED_SOURCES"))
    snap = snapshot if snapshot is not None else _snapshot_hass_state(hass, sources)
    ents, devs, cfgs = _m("_collect_affected_snapshots")(
        plan,
        snap["all_entities_by_id"],
        snap["devices_by_id"],
        snap["entries_by_id"],
    )
    payload = _m("build_backup_payload")(
        sources=sources,
        entity_snapshots=ents,
        device_snapshots=devs,
        entry_snapshots=cfgs,
        plan=plan,
        tag=tag,
    )
    save_fn = _m("save_backup_file")
    # Freshly built payload already contains its canonical SHA-256 checksum; skip redundant re-hash when safe.
    if getattr(save_fn, "__module__", "") == "unihome.cli.migrate_backup":
        await _run_blocking(hass, lambda: save_fn(snap["config_dir"], payload, verify=False))
    else:
        await _run_blocking(hass, save_fn, snap["config_dir"], payload)
    return payload
def _find_live_entity(
    ent_reg: Any,
    entity_id: str,
    platform: str | None = None,
    unique_id: str | None = None,
    *,
    registry_id: str | None = None,
) -> Any | None:
    """Strictly locate a live entity by ``(platform, unique_id)`` (and ``registry_id`` when recorded)."""
    if not platform or not unique_id:
        return None
    domain = entity_id.split(".", 1)[0] if "." in str(entity_id) else ""
    entry = None
    get_eid = getattr(ent_reg, "async_get_entity_id", None)
    if domain and callable(get_eid):
        eid = get_eid(domain, platform, unique_id)
        if eid is not None:
            entry = get_entity_entry(ent_reg, eid)
    else:
        for cand in iter_entity_entries(ent_reg):
            cand_dom = getattr(cand, "domain", None) or str(cand.entity_id).split(".", 1)[0]
            if (
                getattr(cand, "platform", None) == platform
                and getattr(cand, "unique_id", None) == unique_id
                and (not domain or cand_dom == domain)
            ):
                entry = cand
                break
    if entry is None:
        return None
    if registry_id is not None and getattr(entry, "id", None) != registry_id:
        return None
    return entry
def _sync_entity_options(ent_reg: Any, entity_id: str, target_options: Mapping[str, Any]) -> None:
    cur_entry = get_entity_entry(ent_reg, entity_id)
    cur_opts = dict(getattr(cur_entry, "options", None) or {})
    all_domains = set(cur_opts) | set(target_options)
    for opt_dom in sorted(all_domains):
        if opt_dom in target_options and isinstance(target_options[opt_dom], Mapping):
            new_dom_opts = dict(target_options[opt_dom])
            if cur_opts.get(opt_dom) != new_dom_opts:
                ent_reg.async_update_entity_options(entity_id, opt_dom, new_dom_opts)
        elif opt_dom in cur_opts:
            ent_reg.async_update_entity_options(entity_id, opt_dom, None)
def _safe_update_device(dev_reg: Any, device_id: str, **kwargs: Any) -> None:
    if dev_reg.async_get(device_id) is None or not kwargs:
        return
    try:
        dev_reg.async_update_device(device_id, **kwargs)
    except TypeError:
        # Fallback if a minimal registry implementation lacks newer optional kwargs
        for key in ("area_id", "name_by_user"):
            if key in kwargs:
                with contextlib.suppress(TypeError):
                    dev_reg.async_update_device(device_id, **{key: kwargs[key]})
async def _set_config_entry_disabled_by(hass: Any, entry_id: str, disabled_by: Any) -> None:
    cfg_entries = getattr(hass, "config_entries", None)
    if cfg_entries is None:
        return
    fn = getattr(cfg_entries, "async_set_disabled_by", None)
    if fn is None:
        entry = cfg_entries.async_get_entry(entry_id) if hasattr(cfg_entries, "async_get_entry") else None
        if entry is not None:
            entry.disabled_by = disabled_by
        return
    res = fn(entry_id, disabled_by)
    if inspect.isawaitable(res):
        await res
