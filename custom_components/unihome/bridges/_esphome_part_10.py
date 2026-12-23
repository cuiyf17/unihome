from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _collect_official_esphome_entries(
    hass: Any,
    ent_reg: Any,
    mac: str,
    spec: Any,
    *,
    disabled_only: bool,
    extra_names: tuple[Any, ...] = (),
) -> list[Any]:
    ha_entry_id = str(getattr(spec, "ha_entry_id", "") or "").strip() if spec is not None else ""
    spec_host = _util.norm_host(getattr(spec, "host", "")) if spec is not None else ""
    spec_names = _entry_name_variants(
        getattr(spec, "node_id", "") if spec is not None else "",
        getattr(spec, "name", "") if spec is not None else "",
        getattr(spec, "friendly_name", "") if spec is not None else "",
        *extra_names,
    )
    hex_mac = _clean_hex_mac(mac)
    active_official_cids = _active_official_esphome_cids(hass) if disabled_only else set()
    matched_entry_ids: set[str] = {ha_entry_id} if ha_entry_id else set()
    ce = getattr(hass, "config_entries", None)
    entries_fn = getattr(ce, "async_entries", None)
    if callable(entries_fn):
        try:
            esp_entries = entries_fn("esphome") or ()
        except Exception:
            esp_entries = ()
        for entry in esp_entries:
            eid = str(getattr(entry, "entry_id", "") or "").strip()
            if eid and _official_entry_matches(entry, spec_host, hex_mac, spec_names):
                matched_entry_ids.add(eid)
    dev_ids: set[str] = set()
    if hex_mac or matched_entry_ids:
        try:
            from homeassistant.helpers import device_registry as dr

            dev_reg = dr.async_get(hass)
            entries_for_ce = getattr(dr, "async_entries_for_config_entry", None)
            has_lookup = callable(getattr(dev_reg, "async_get_devices", None)) or callable(
                getattr(dev_reg, "async_get_device", None)
            )
            if callable(entries_for_ce) and (not hex_mac or has_lookup):
                for cid in matched_entry_ids:
                    for dev in entries_for_ce(dev_reg, cid):
                        if did := getattr(dev, "id", None):
                            dev_ids.add(did)
                if hex_mac and has_lookup:
                    colon_mac = ":".join(hex_mac[i : i + 2] for i in range(0, 12, 2))
                    for conns in ({("mac", colon_mac)}, {("bluetooth", colon_mac)}):
                        if (dev := _util.get_device(dev_reg, connections=conns)) is not None and (
                            did := getattr(dev, "id", None)
                        ):
                            dev_ids.add(did)
                    for ident in (
                        ("esphome", hex_mac),
                        ("esphome", colon_mac),
                        ("esphome", colon_mac.upper()),
                    ):
                        if (dev := _util.get_device(dev_reg, identifiers={ident})) is not None and (
                            did := getattr(dev, "id", None)
                        ):
                            dev_ids.add(did)
            else:
                for dev in _util.iter_device_entries(dev_reg):
                    conns = getattr(dev, "connections", None) or ()
                    idents = getattr(dev, "identifiers", None) or ()
                    mac_hit = bool(hex_mac) and any(
                        isinstance(c, (tuple, list))
                        and len(c) >= 2
                        and c[0] == "mac"
                        and _util.norm_mac_hex(str(c[1])) == hex_mac
                        for c in conns
                    )
                    ident_hit = bool(hex_mac) and any(
                        isinstance(i, (tuple, list))
                        and len(i) >= 2
                        and i[0] == "esphome"
                        and _util.norm_mac_hex(str(i[1])) == hex_mac
                        for i in idents
                    )
                    entry_hit = bool(
                        matched_entry_ids
                        and any(cid in matched_entry_ids for cid in _util.device_config_entry_ids(dev))
                    )
                    if mac_hit or ident_hit or entry_hit:
                        did = getattr(dev, "id", None)
                        if did:
                            dev_ids.add(did)
        except Exception:
            pass
    if not matched_entry_ids and not dev_ids:
        return []
    ent_items = getattr(ent_reg, "entities", None)
    if (
        ent_items is not None
        and hasattr(ent_items, "get_entries_for_config_entry_id")
        and hasattr(ent_items, "get_entries_for_device_id")
    ):
        from homeassistant.helpers import entity_registry as er

        seen_eids: set[str] = set()
        candidates: list[Any] = []
        for cid in matched_entry_ids:
            for ent in er.async_entries_for_config_entry(ent_reg, cid):
                eid = str(getattr(ent, "entity_id", "") or "")
                if eid and eid not in seen_eids:
                    seen_eids.add(eid)
                    candidates.append(ent)
        for did in dev_ids:
            for ent in er.async_entries_for_device(ent_reg, did, include_disabled_entities=True):
                eid = str(getattr(ent, "entity_id", "") or "")
                if eid and eid not in seen_eids:
                    seen_eids.add(eid)
                    candidates.append(ent)
    else:
        candidates = list(_util.iter_entity_entries(ent_reg))

    out: list[Any] = []
    for ent in candidates:
        if getattr(ent, "platform", None) != "esphome":
            continue
        if disabled_only and not _is_inactive_official_esphome_entity(ent, active_official_cids):
            continue
        match_entry = bool(matched_entry_ids and getattr(ent, "config_entry_id", None) in matched_entry_ids)
        match_dev = bool(dev_ids and getattr(ent, "device_id", None) in dev_ids)
        if match_entry or match_dev:
            out.append(ent)
    return out
