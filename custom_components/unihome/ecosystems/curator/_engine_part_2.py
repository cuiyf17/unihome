from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'engine' == '__init__' else _il.import_module('.engine', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _collect_entity_records(hass: Any) -> dict[str, EntityRecord]:
    areas: dict[str, str] = {}
    devs: dict[str, Any] = {}
    ents: list[Any] = []
    if hass is not None:
        try:
            from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

            for a in iter_area_entries(ar.async_get(hass)):
                aid = str(getattr(a, "id", "") or "").strip()
                aname = str(getattr(a, "name", "") or "").strip()
                if aid and aname:
                    areas[aid] = aname
            for d in iter_device_entries(dr.async_get(hass)):
                did = str(getattr(d, "id", "") or "").strip()
                if did:
                    devs[did] = d
            ents = list(iter_entity_entries(er.async_get(hass)))
        except Exception:
            pass

    states_mgr = getattr(hass, "states", None) if hass is not None else None
    records: dict[str, EntityRecord] = {}

    for ent in ents:
        eid = str(getattr(ent, "entity_id", "") or "").strip()
        if not eid or "." not in eid:
            continue
        dom = eid.split(".", 1)[0].lower()
        dev_id = str(getattr(ent, "device_id", "") or "").strip()
        dev = devs.get(dev_id)
        via_did = str(getattr(dev, "via_device_id", "") or "").strip() if dev is not None else ""
        # Never collapse devices through a gateway/hub/router parent
        if via_did and via_did in devs:
            p_dev = devs[via_did]
            p_txt = f"{getattr(p_dev, 'model', '') or ''} {getattr(p_dev, 'name', '') or ''} {getattr(p_dev, 'entry_type', '') or ''}"
            if _HUB_DEVICE_RE.search(p_txt) or str(getattr(p_dev, "entry_type", "") or "").lower() == "service":
                via_did = ""

        e_area = str(getattr(ent, "area_id", "") or "").strip()
        d_area = str(getattr(dev, "area_id", "") or "").strip() if dev is not None else ""
        area_id = e_area or d_area
        ha_area_name = areas.get(area_id, area_id) if area_id else ""

        dev_name = str(getattr(dev, "name_by_user", None) or getattr(dev, "name", None) or "").strip() if dev is not None else ""
        mfr = str(getattr(dev, "manufacturer", None) or "").strip() if dev is not None else ""
        model = str(getattr(dev, "model", None) or "").strip() if dev is not None else ""
        st = states_mgr.get(eid) if states_mgr is not None and hasattr(states_mgr, "get") else None
        caps = dict(getattr(ent, "capabilities", None) or {}) if isinstance(getattr(ent, "capabilities", None), Mapping) else {}
        ent_sf = getattr(ent, "supported_features", None)
        attrs: dict[str, Any] = dict(caps)
        if ent_sf is not None:
            attrs.setdefault("supported_features", ent_sf)
        if st is not None and isinstance(getattr(st, "attributes", None), Mapping):
            attrs.update(st.attributes)
        raw_name = str(getattr(ent, "name", None) or getattr(ent, "original_name", None) or "").strip()
        display_name = _display_name_for_entity(eid, raw_name, dev_name, attrs)

        dc = str(
            getattr(ent, "device_class", None)
            or getattr(ent, "original_device_class", None)
            or attrs.get("device_class")
            or ""
        ).strip().lower()
        ec = enum_str(getattr(ent, "entity_category", None))
        dis = enum_str(getattr(ent, "disabled_by", None))
        hid = enum_str(getattr(ent, "hidden_by", None))
        mac, strong_ids = _extract_strong_ids(dev)
        ex_aliases = tuple(str(a).strip() for a in (getattr(ent, "aliases", None) or ()) if str(a).strip())
        st_val = str(getattr(st, "state", "") or "").strip().lower() if st is not None else ""

        records[eid] = EntityRecord(
            entity_id=eid,
            domain=dom,
            platform=str(getattr(ent, "platform", "") or "").strip().lower(),
            name=display_name,
            raw_name=raw_name,
            device_id=dev_id,
            via_device_id=via_did,
            device_name=dev_name,
            manufacturer=mfr,
            model=model,
            area_id=area_id,
            ha_area_name=ha_area_name,
            device_class=dc,
            entity_category=ec,
            disabled_by=dis,
            hidden_by=hid,
            mac=mac,
            strong_ids=strong_ids,
            unique_id=str(getattr(ent, "unique_id", "") or ""),
            capabilities=caps,
            attributes=attrs,
            existing_aliases=ex_aliases,
            state=st_val,
        )

    # Also include state-only entities (tests / YAML groups; mark restored/dead orphans)
    if states_mgr is not None and hasattr(states_mgr, "async_all"):
        for st in states_mgr.async_all():
            eid = str(getattr(st, "entity_id", "") or "").strip()
            if not eid or "." not in eid or eid in records:
                continue
            dom = eid.split(".", 1)[0].lower()
            attrs = dict(getattr(st, "attributes", None) or {}) if isinstance(getattr(st, "attributes", None), Mapping) else {}
            fname = str(attrs.get("friendly_name") or eid).strip()
            st_val = str(getattr(st, "state", "") or "").strip().lower()
            is_orphan = bool(attrs.get("restored") or st_val in ("unavailable", "unknown"))
            records[eid] = EntityRecord(
                entity_id=eid,
                domain=dom,
                platform=str(attrs.get("platform") or "").strip().lower(),
                name=fname,
                raw_name=fname,
                device_id="",
                via_device_id="",
                device_name="",
                manufacturer="",
                model="",
                area_id=str(attrs.get("area_id") or "").strip(),
                ha_area_name=str(attrs.get("area_name") or "").strip(),
                device_class=str(attrs.get("device_class") or "").strip().lower(),
                entity_category=enum_str(attrs.get("entity_category")),
                disabled_by="",
                hidden_by="",
                mac="",
                strong_ids=(),
                unique_id="",
                capabilities={},
                attributes=attrs,
                state=st_val,
                orphaned_restored=is_orphan,
            )
    return records
_NATIVE_CURATOR_CLUSTERS: Any = False
def _assign_clusters(
    records: Mapping[str, EntityRecord],
    light_to_switch: Mapping[str, str],
) -> dict[str, list[EntityRecord]]:
    """Dual-level clustering: device_id + switch_as_x + MAC / strong_id / area+model via Rust DSU."""
    global _NATIVE_CURATOR_CLUSTERS
    if not records:
        return {}
    if _NATIVE_CURATOR_CLUSTERS is False:
        try:
            from ...native import get_native_core

            _NATIVE_CURATOR_CLUSTERS = getattr(get_native_core(), "curator_assign_clusters_py", None)
        except Exception:
            _NATIVE_CURATOR_CLUSTERS = None
        if not callable(_NATIVE_CURATOR_CLUSTERS):
            _NATIVE_CURATOR_CLUSTERS = None
    if _NATIVE_CURATOR_CLUSTERS is not None:
        inputs = [
            (
                eid,
                rec.platform,
                rec.device_id,
                rec.via_device_id,
                rec.mac,
                list(rec.strong_ids),
                rec.area_id,
                rec.model,
                rec.manufacturer,
                rec.device_name,
                bool(rec.disabled_by or rec.hidden_by),
            )
            for eid, rec in records.items()
        ]
        pairs = _NATIVE_CURATOR_CLUSTERS(inputs, list(light_to_switch.items()))
        clusters_out: dict[str, list[EntityRecord]] = {}
        for eid, root in pairs:
            rec = records[eid]
            rec.cluster_id = root
            clusters_out.setdefault(root, []).append(rec)
        return clusters_out
    # Disjoint-set union by entity_id
    parent: dict[str, str] = {eid: eid for eid in records}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Map device_id -> effective root device_id (single-level parent collapse only for non-hub parents)
    dev_owner: dict[str, str] = {}
    mac_owner: dict[str, str] = {}
    sid_owner: dict[str, str] = {}
    model_area_cands: dict[tuple[str, str], list[tuple[str, EntityRecord]]] = {}
    name_mfr_area_cands: dict[tuple[str, str, str], list[tuple[str, EntityRecord]]] = {}

    for eid, rec in records.items():
        if rec.disabled_by or rec.hidden_by:
            continue
        eff_dev = rec.via_device_id or rec.device_id
        if eff_dev:
            if eff_dev in dev_owner:
                union(dev_owner[eff_dev], eid)
            else:
                dev_owner[eff_dev] = eid
        if rec.mac:
            if rec.mac in mac_owner:
                union(mac_owner[rec.mac], eid)
            else:
                mac_owner[rec.mac] = eid
        for sid in rec.strong_ids:
            if sid in sid_owner:
                union(sid_owner[sid], eid)
            else:
                sid_owner[sid] = eid
        if rec.area_id and rec.model:
            for tok in _LONG_MODEL_TOK_RE.findall(rec.model.lower()):
                if tok in ("sensor", "switch", "xiaomi", "yeelink", "espressif", "esp12e", "gwagl02"):
                    continue
                model_area_cands.setdefault((rec.area_id, tok), []).append((eid, rec))
        if rec.area_id and rec.manufacturer and rec.device_name:
            mkey = (rec.area_id, rec.manufacturer.lower(), rec.device_name.lower())
            name_mfr_area_cands.setdefault(mkey, []).append((eid, rec))

    def _union_cross_integration(buckets: Mapping[Any, list[tuple[str, EntityRecord]]]) -> None:
        for group in buckets.values():
            if len(group) < 2:
                continue
            for idx, (eid_a, rec_a) in enumerate(group):
                if not rec_a.platform or rec_a.platform == "switch_as_x":
                    continue
                for eid_b, rec_b in group[idx + 1 :]:
                    if not rec_b.platform or rec_b.platform == "switch_as_x":
                        continue
                    # Strictly cross-integration dedup; never merge distinct same-platform devices
                    if rec_a.platform == rec_b.platform:
                        continue
                    if rec_a.mac and rec_b.mac and rec_a.mac != rec_b.mac:
                        continue
                    if rec_a.strong_ids and rec_b.strong_ids and set(rec_a.strong_ids).isdisjoint(rec_b.strong_ids):
                        continue
                    union(eid_a, eid_b)

    _union_cross_integration(model_area_cands)
    _union_cross_integration(name_mfr_area_cands)

    # Bind switch_as_x light wrapper to underlying switch
    for light_eid, src_eid in light_to_switch.items():
        if light_eid in records and src_eid in records:
            union(light_eid, src_eid)

    clusters: dict[str, list[EntityRecord]] = {}
    for eid, rec in records.items():
        root = find(eid)
        rec.cluster_id = root
        clusters.setdefault(root, []).append(rec)
    return clusters
def _is_auxiliary_entity(rec: EntityRecord) -> str | None:
    """Return auxiliary exclusion reason if entity is a non-primary helper/fake light/noise."""
    txt = f"{rec.name} {rec.raw_name} {rec.entity_id}"
    if rec.domain == "remote":
        return "auxiliary_remote"
    if rec.domain == "light":
        if _INDICATOR_LIGHT_RE.search(txt):
            return "auxiliary_indicator_light"
        if _OCCUPANCY_LIGHT_RE.search(f"{rec.model} {rec.device_name} {rec.name} {rec.entity_id}"):
            return "occupancy_fake_light"
    if rec.domain == "switch":
        if _AUX_SWITCH_RE.search(txt):
            return "auxiliary_setting_switch"
        if rec.model and "camera" in rec.model.lower():
            return "auxiliary_camera_switch"
    return None
def _media_exclusion_reason(rec: EntityRecord, target: str, options: CurateOptions) -> str | None:
    if rec.domain != "media_player":
        return None
    if rec.platform == "music_assistant":
        return "duplicate_music_assistant_player"
    mfr = rec.manufacturer.lower()
    if rec.platform == "apple_tv" or mfr == "apple":
        if target == "homekit":
            return "native_homekit_media"
        return None if options.include_media_players else "redundant_media_player"
    if rec.platform == "cast":
        if target == "google_assistant":
            return "native_google_media"
        return None if (options.include_media_players and rec.area_id) else "unassigned_or_redundant_media"
    return None if options.include_media_players else "media_player_opt_in"
