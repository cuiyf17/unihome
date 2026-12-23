from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'appliances' == '__init__' else _il.import_module('.appliances', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _merge_ha_into_native(
    matched_native: dict[str, Any],
    dev: Any,
    dom: str,
    ha_room: str,
    raw_dev_ents: Iterable[Any],
    states: Any,
    *,
    include_entities: bool = True,
    lang: str = "zh",
) -> None:
    if ha_room and not matched_native.get("room"):
        matched_native["room"] = ha_room
    want_ents = include_entities and isinstance(matched_native.get("entities"), list)
    if want_ents:
        sorted_ext, any_avail = _extract_ha_device_entities(raw_dev_ents, states, source_domain=dom)
        ext_avail = any_avail or bool(sorted_ext)
    else:
        sorted_ext = []
        ext_avail = False
        for _ent in raw_dev_ents:
            ext_avail = True
            break
    is_local = dom in _LOCAL_HA_DOMAINS
    ext_kind = dom if is_local else "cloud_http"
    if "paths" in matched_native or "path" in matched_native:
        paths = matched_native.setdefault("paths", [])
        if not any(isinstance(p, Mapping) and p.get("name") == dom for p in paths):
            paths.append({
                "name": dom,
                "kind": ext_kind,
                "p50_ms": None,
                "available": ext_avail,
                "routable": False,
                "bridged_ha": True,
            })
        fallbacks = matched_native.setdefault("fallbacks", [])
        if matched_native.get("path") != dom and dom not in fallbacks:
            fallbacks.append(dom)
        if not matched_native.get("path") and ext_avail:
            matched_native["path"] = dom
            matched_native["kind"] = ext_kind
            matched_native["online"] = True
        try:
            from ..core import badge as bdg

            matched_native["badge"] = bdg.route_badge(matched_native, lang=lang)
        except Exception:
            pass
    if want_ents and sorted_ext:
        nat_ents: list[dict[str, Any]] = matched_native["entities"]
        seen_eids = {str(e.get("entity_id") or "") for e in nat_ents if e.get("entity_id")}
        seen_slots = {sl for e in nat_ents if (sl := _canon_ent_slot(e)) is not None}
        added = 0
        for ext_e in sorted_ext:
            eeid = str(ext_e.get("entity_id") or "")
            if eeid and eeid in seen_eids:
                continue
            slot = _canon_ent_slot(ext_e)
            if slot is not None and slot in seen_slots:
                continue
            if eeid:
                seen_eids.add(eeid)
            if slot is not None:
                seen_slots.add(slot)
            nat_ents.append(ext_e)
            added += 1
        if added:
            grp = matched_native.setdefault("entity_groups", {"control": 0, "sensor": 0, "config": 0, "diagnostic": 0})
            tally_entity_groups(nat_ents[-added:], grp)
            matched_native["entity_count"] = len(nat_ents)
    if "merged_ha_domains" in matched_native:
        if dom not in matched_native["merged_ha_domains"]:
            matched_native["merged_ha_domains"].append(dom)
    else:
        matched_native["merged_ha_domains"] = [dom]
