from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'engine' == '__init__' else _il.import_module('.engine', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def curate_entities(
    hass: Any,
    options: CurateOptions,
    room_mapping_by_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Run the unified Layer 2 curation engine and return categorized decisions + metadata."""
    records = _collect_entity_records(hass)
    light_to_switch, switch_to_light = build_switch_as_x_maps(hass)
    clusters = _assign_clusters(records, light_to_switch)
    light_groups = _discover_light_groups(hass, records, switch_to_light)

    # First pass: hard block + cluster-level primary election
    active_by_cluster: dict[str, list[EntityRecord]] = {}
    for cid, members in clusters.items():
        # Propagate shared area_id within cross-integration merged cluster if one side lacks area
        cluster_areas = [m.area_id for m in members if m.area_id]
        cluster_ha_names = [m.ha_area_name for m in members if m.ha_area_name]
        if cluster_areas:
            for m in members:
                if not m.area_id:
                    m.area_id = cluster_areas[0]
                    m.ha_area_name = cluster_ha_names[0] if cluster_ha_names else cluster_areas[0]

        for m in members:
            blk = is_blocked_by_registry(m)
            if blk is not None:
                m.decision = "exclude"
                m.reason = blk
                continue
            active_by_cluster.setdefault(cid, []).append(m)

    # Second pass: elect primary control(s) inside each cluster
    cluster_primary_domains: dict[str, set[str]] = {}
    for cid, members in active_by_cluster.items():
        # Controllable entities first; track primary appliance domains
        controllables = [m for m in members if m.domain in CONTROLLABLE_DOMAINS]
        if not controllables:
            continue

        # Identify whether cluster has a higher-level appliance domain (>= fan/cover/climate/water_heater/humidifier/vacuum)
        high_domains = {m.domain for m in controllables if DOMAIN_PRIORITY.get(m.domain, 0) >= 75}
        has_light = any(
            m.domain == "light" and _aux is None
            for m in controllables
            if (_aux := _is_auxiliary_entity(m)) is None
        )
        cluster_primary_domains[cid] = {m.domain for m in controllables}

        # Deduplicate duplicate cross-integration switches (e.g. home_connect + unihome Bosch)
        real_switches: list[EntityRecord] = []
        for m in controllables:
            aux = _is_auxiliary_entity(m)
            if aux is not None:
                m.decision = "exclude"
                m.reason = aux
                continue

            if m.domain in SECURITY_DOMAINS and not options.include_security_domains:
                m.decision = "exclude"
                m.reason = "security_opt_in"
                m.flags.append("security_opt_in")
                m.advisory = "安全敏感实体（门锁/安防）默认不自动暴露，需手动勾选并按需走独立模式。"
                continue

            if m.domain == "camera" and not options.include_cameras:
                m.decision = "exclude"
                if options.target == "homekit":
                    m.reason = "camera_needs_accessory_mode"
                    m.advisory = "摄像头需走 HomeKit 独立 Accessory Mode（且原生 G2H 已支持 HomeKit 直连），默认不混入 Bridge。"
                else:
                    m.reason = "camera_opt_in"
                    m.advisory = "摄像头默认不自动推给语音生态，可按需手动勾选。"
                m.flags.append("needs_accessory_mode")
                continue

            if m.domain == "media_player":
                m_reason = _media_exclusion_reason(m, options.target, options)
                if m_reason is not None:
                    m.decision = "exclude"
                    m.reason = m_reason
                    continue

            if m.domain == "switch":
                if m.entity_id in switch_to_light:
                    m.decision = "exclude"
                    m.reason = "wrapped_by_switch_as_x"
                    continue
                if high_domains:
                    m.decision = "exclude"
                    m.reason = "secondary_to_primary_domain"
                    continue
                if has_light and not _PLUG_RE.search(f"{m.name} {m.device_name} {m.model}"):
                    m.decision = "exclude"
                    m.reason = "secondary_to_primary_light"
                    continue
                if (
                    _APPLIANCE_POWER_RE.search(f"{m.model} {m.device_name} {m.name}")
                    and not _PLUG_RE.search(f"{m.device_name} {m.model}")
                    and not _CRITICAL_POWER_RE.search(f"{m.name} {m.raw_name} {m.device_name} {m.entity_id}")
                ):
                    real_switches.append(m)
                    continue

            # Keep non-auxiliary primary candidate
            m.decision = "include"
            m.reason = "primary_control"

        if real_switches:
            # Elect at most 1 switch (preferring unihome) for multi-integration appliance like Bosch dishwasher
            real_switches.sort(key=lambda r: (r.platform != "unihome", r.entity_id))
            keeper = real_switches[0]
            keeper.decision = "include"
            keeper.reason = "primary_control"
            for dup in real_switches[1:]:
                dup.decision = "exclude"
                dup.reason = "cross_integration_duplicate"
                dup.flags.append("cross_integration_duplicate")
            if not options.include_appliance_switches:
                keeper.decision = "exclude"
                keeper.reason = "appliance_power_switch"
                keeper.advisory = "大型家电单电源开关默认折叠，可在下方手动勾选加入。"

    # Resolve target mappings for primary controllables & track HomeKit linked/native companion sensors
    cluster_linked_eids: dict[str, set[str]] = {}
    cluster_covered_classes: dict[str, set[str]] = {}
    for cid, members in active_by_cluster.items():
        all_members = clusters.get(cid, members)
        linked_set: set[str] = set()
        covered_cls: set[str] = set()
        for m in members:
            if m.domain not in CONTROLLABLE_DOMAINS:
                continue
            rmap = resolve_ecosystem_mapping(m, all_members, options.target)
            m.mapping = rmap
            if not rmap.get("supported", True) and m.decision == "include":
                m.decision = "exclude"
                m.reason = str(rmap.get("unsupported_reason") or "unsupported_by_target")
                if "unsupported_by_target" not in m.flags:
                    m.flags.append("unsupported_by_target")
            if options.target == "homekit" and m.decision == "include":
                linked_set.update(str(v) for v in (rmap.get("linked_sensors") or {}).values() if v)
                covered_cls.update(str(c) for c in (rmap.get("natively_covered_sensor_classes") or ()))
        cluster_linked_eids[cid] = linked_set
        cluster_covered_classes[cid] = covered_cls

    # Third pass: process sensors & binary_sensors + target capability checks & HomeKit linked folding
    safety_classes = SAFETY_BINARY_CLASSES_BY_TARGET.get(options.target, SAFETY_BINARY_CLASSES)
    climate_classes = CLIMATE_SENSOR_CLASSES_BY_TARGET.get(options.target, CLIMATE_SENSOR_CLASSES)
    for cid, members in active_by_cluster.items():
        all_members = clusters.get(cid, members)
        p_domains = cluster_primary_domains.get(cid, set())
        has_hk_linked = options.target == "homekit" and bool(p_domains & HOMEKIT_LINKED_PRIMARY_DOMAINS)
        linked_eids = cluster_linked_eids.get(cid, set())
        covered_cls = cluster_covered_classes.get(cid, set())
        for m in members:
            if m.domain in CONTROLLABLE_DOMAINS:
                continue
            rmap = resolve_ecosystem_mapping(m, all_members, options.target)
            m.mapping = rmap
            s_txt = f"{m.entity_id} {m.name} {m.raw_name} {m.device_name} {m.model}"
            if m.domain in ("sensor", "binary_sensor"):
                if m.platform in _NON_HARDWARE_SENSOR_PLATFORMS:
                    m.decision = "exclude"
                    m.reason = "non_home_hardware_platform"
                    continue
                if _APPLIANCE_INTERNAL_SENSOR_RE.search(s_txt):
                    m.decision = "exclude"
                    m.reason = "appliance_internal_sensor"
                    continue
                if (
                    _LOCK_DEVICE_RE.search(f"{m.model} {m.device_name}")
                    and m.device_class not in ("door", "lock", "battery", "battery_charging", "doorbell")
                    and m.state == "unknown"
                ):
                    m.decision = "exclude"
                    m.reason = "phantom_unreported_sensor"
                    continue
            if m.domain == "binary_sensor":
                if options.include_safety_sensors and m.device_class in safety_classes:
                    if m.device_class == "door" and _APPLIANCE_POWER_RE.search(f"{m.model} {m.device_name}"):
                        m.decision = "exclude"
                        m.reason = "appliance_internal_sensor"
                    elif options.target == "homekit" and (
                        m.entity_id in linked_eids
                        or (has_hk_linked and m.device_class in ("motion", "occupancy") and (not covered_cls or m.device_class in covered_cls))
                    ):
                        m.decision = "exclude"
                        m.reason = "folded_by_homekit_linked_sensor"
                    elif not rmap.get("supported", True):
                        m.decision = "exclude"
                        m.reason = str(rmap.get("unsupported_reason") or "unsupported_by_target")
                        if "unsupported_by_target" not in m.flags:
                            m.flags.append("unsupported_by_target")
                    else:
                        m.decision = "include"
                        m.reason = "safety_sensor_pack"
                else:
                    m.decision = "exclude"
                    m.reason = (
                        str(rmap.get("unsupported_reason") or "sensor_not_selected")
                        if (options.include_safety_sensors and not rmap.get("supported", True))
                        else "sensor_not_selected"
                    )
            elif m.domain == "sensor":
                if options.include_climate_sensors and m.device_class in climate_classes:
                    if options.target == "homekit" and (
                        m.entity_id in linked_eids
                        or (has_hk_linked and m.device_class in covered_cls)
                    ):
                        m.decision = "exclude"
                        m.reason = "folded_by_homekit_linked_sensor"
                    elif not rmap.get("supported", True):
                        m.decision = "exclude"
                        m.reason = str(rmap.get("unsupported_reason") or "unsupported_by_target")
                        if "unsupported_by_target" not in m.flags:
                            m.flags.append("unsupported_by_target")
                    else:
                        m.decision = "include"
                        m.reason = "climate_sensor_pack"
                else:
                    m.decision = "exclude"
                    m.reason = (
                        str(rmap.get("unsupported_reason") or "sensor_not_selected")
                        if (options.include_climate_sensors and not rmap.get("supported", True))
                        else "sensor_not_selected"
                    )
            else:
                m.decision = "exclude"
                m.reason = "non_primary_domain"

    # Fourth pass: light_group_policy deduplication
    if light_groups:
        policy = options.light_group_policy
        for group_eid, member_eids in sorted(light_groups.items()):
            g_rec = records.get(group_eid)
            if g_rec is None or is_blocked_by_registry(g_rec):
                continue
            if policy == "prefer_individual":
                g_rec.decision = "exclude"
                g_rec.reason = "light_group_prefer_individual"
                g_rec.flags.append("light_group_overlap")
            elif policy == "prefer_group":
                g_rec.decision = "include"
                g_rec.reason = "light_group_primary"
                for meid in member_eids:
                    mrec = records.get(meid)
                    if mrec is not None and mrec.decision == "include":
                        mrec.decision = "exclude"
                        mrec.reason = "light_group_prefer_group"
                        mrec.flags.append("light_group_overlap")
            else:  # keep_both
                g_rec.flags.append("light_group_overlap")
                for meid in member_eids:
                    mrec = records.get(meid)
                    if mrec is not None and "light_group_overlap" not in mrec.flags:
                        mrec.flags.append("light_group_overlap")

    # Fifth pass: critical_power_guard, device_class/switch_as_x advisories, room mapping & aliases
    included: list[EntityRecord] = []
    excluded: list[EntityRecord] = []
    critical_power_items: list[dict[str, Any]] = []
    device_class_warnings: list[dict[str, Any]] = []
    switch_as_x_warnings: list[dict[str, Any]] = []

    for rec in sorted(records.values(), key=lambda r: (r.domain, r.entity_id)):
        mapped_room, room_policy = resolve_target_room(
            rec.area_id, rec.ha_area_name, room_mapping_by_id, options.target
        )
        eff_policy = options.name_prefix_policy or room_policy
        rec.target_room = mapped_room
        rec.clean_name = clean_entity_name(
            rec.name,
            rec.ha_area_name,
            mapped_room,
            policy=eff_policy,
            target=options.target,
        )
        rec.aliases = generate_voice_aliases(
            rec.clean_name,
            rec.ha_area_name,
            mapped_room,
            bilingual=options.bilingual_aliases,
            existing_aliases=rec.existing_aliases,
        )

        # Critical load guard on any switch (even if excluded by another reason, surface flag when relevant)
        crit_txt = f"{rec.name} {rec.raw_name} {rec.device_name} {rec.entity_id}"
        if rec.domain == "switch" and rec.reason not in ("disabled", "hidden", "entity_category", "auxiliary_setting_switch"):
            if _CRITICAL_POWER_RE.search(crit_txt):
                rec.risk_level = "high"
                if "critical_power" not in rec.flags:
                    rec.flags.append("critical_power")
                rec.advisory = "高危常电负载保护：默认不暴露以防语音或「关闭全部」误断电。"
                critical_power_items.append({
                    "entity_id": rec.entity_id,
                    "name": rec.name,
                    "area": rec.ha_area_name,
                    "guarded": bool(options.critical_power_guard),
                })
                if options.critical_power_guard and rec.decision == "include":
                    rec.decision = "exclude"
                    rec.reason = "critical_power_guard"

        # Advisories for plug switches, general device_class fixes, & convertible switch lights
        if rec.reason not in ("disabled", "hidden", "entity_category", "auxiliary_setting_switch"):
            if not rec.mapping:
                rec.mapping = resolve_ecosystem_mapping(rec, clusters.get(rec.cluster_id, (rec,)), options.target)
            cfg_type = str(rec.mapping.get("config_type") or "").strip()
            sw_txt = f"{rec.name} {rec.raw_name} {rec.device_name} {rec.model} {rec.entity_id}"
            is_plug = rec.domain == "switch" and _PLUG_RE.search(sw_txt)
            if cfg_type:
                rec.recommended_type = cfg_type
            elif is_plug:
                rec.recommended_type = "outlet"

            dc_fix = str(rec.mapping.get("device_class_fix") or ("outlet" if is_plug else "")).strip()
            if rec.decision == "include" and dc_fix and rec.device_class != dc_fix:
                if dc_fix == "outlet":
                    rec.flags.append("missing_outlet_device_class")
                    rec.advisory = "插座实体未设置 device_class: outlet（Google Home 强依赖此属性识别为插座）。"
                else:
                    rec.flags.append(f"missing_{dc_fix}_device_class")
                    rec.advisory = f"建议补充 device_class: {dc_fix} 以获得准确生态图标与语义。"
                device_class_warnings.append({
                    "entity_id": rec.entity_id,
                    "name": rec.clean_name or rec.name,
                    "area": rec.ha_area_name,
                    "current_device_class": rec.device_class or "none",
                    "recommended_device_class": dc_fix,
                })
            elif rec.domain == "switch" and rec.decision == "include" and _LIGHT_NAME_RE.search(sw_txt) and not _NON_LIGHT_NAME_RE.search(sw_txt):
                rec.flags.append("switch_light_needs_switch_as_x")
                rec.advisory = "照明负载仍以 switch 暴露，建议在 UniHome 中开启原生「作为灯光暴露 (expose_as_light)」直接转为 light。"
                switch_as_x_warnings.append({
                    "entity_id": rec.entity_id,
                    "name": rec.clean_name or rec.name,
                    "area": rec.ha_area_name,
                })

        if rec.decision == "include" and not rec.area_id and rec.domain in CONTROLLABLE_DOMAINS:
            rec.flags.append("unassigned_area")

        if rec.decision == "include":
            included.append(rec)
        else:
            excluded.append(rec)

    by_reason: dict[str, int] = {}
    for r in excluded:
        by_reason[r.reason] = by_reason.get(r.reason, 0) + 1

    by_domain_in: dict[str, int] = {}
    for r in included:
        by_domain_in[r.domain] = by_domain_in.get(r.domain, 0) + 1

    return {
        "records": records,
        "included": included,
        "excluded": excluded,
        "critical_power_items": critical_power_items,
        "device_class_warnings": device_class_warnings,
        "switch_as_x_warnings": switch_as_x_warnings,
        "counts": {
            "total_records": len(records),
            "included": len(included),
            "excluded": len(excluded),
            "by_domain": dict(sorted(by_domain_in.items())),
            "excluded_by_reason": dict(sorted(by_reason.items())),
        },
    }
