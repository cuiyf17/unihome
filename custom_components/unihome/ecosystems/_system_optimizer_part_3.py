from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'system_optimizer' == '__init__' else _il.import_module('.system_optimizer', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def async_scan_ha_system(hass: Any, rt: Any) -> dict[str, Any]:
    """Scan Home Assistant memory, registries, integrations, and config bloat."""
    entries = _entry_list(hass)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    all_entry_ids: set[str] = {
        str(getattr(e, "entry_id", "") or "")
        for e in entries
        if getattr(e, "entry_id", None)
    }

    entry_active_entities: dict[str, int] = {}
    entry_total_entities: dict[str, int] = {}
    entry_entity_ids: dict[str, list[str]] = {}
    for ent in iter_entity_entries(ent_reg):
        ceid = str(getattr(ent, "config_entry_id", "") or "")
        if not ceid:
            continue
        entry_total_entities[ceid] = entry_total_entities.get(ceid, 0) + 1
        if getattr(ent, "disabled_by", None) is None:
            entry_active_entities[ceid] = entry_active_entities.get(ceid, 0) + 1
        eid = str(getattr(ent, "entity_id", "") or "")
        if eid:
            entry_entity_ids.setdefault(ceid, []).append(eid)

    entry_devices: dict[str, int] = {}
    for dev in iter_device_entries(dev_reg):
        for ceid in getattr(dev, "config_entries", ()) or ():
            ceid_s = str(ceid or "")
            if ceid_s:
                entry_devices[ceid_s] = entry_devices.get(ceid_s, 0) + 1

    deleted_entities = getattr(ent_reg, "deleted_entities", None) or {}
    deleted_entities_total = len(deleted_entities)
    del_ent_iter: Iterable[Any] = (
        deleted_entities.values() if isinstance(deleted_entities, Mapping) else deleted_entities
    )
    deleted_entities_orphan = sum(
        1 for item in del_ent_iter if _is_orphaned_deleted_entity(item, all_entry_ids)
    )

    deleted_devices = getattr(dev_reg, "_deleted_devices", None)
    if deleted_devices is None:
        deleted_devices = getattr(dev_reg, "deleted_devices", None)
    if deleted_devices is None:
        deleted_devices = {}
    deleted_devices_total = len(deleted_devices)
    del_dev_iter: Iterable[Any] = (
        deleted_devices.values() if isinstance(deleted_devices, Mapping) else deleted_devices
    )
    deleted_devices_orphan = sum(
        1 for item in del_dev_iter if _is_orphaned_deleted_device(item, all_entry_ids)
    )

    candidate_domains = tuple(sorted({
        *(str(getattr(e, "domain", "") or "") for e in entries if getattr(e, "domain", None)),
        *_REDUNDANT_WITH_UNIHOME,
        *_IDLE_CANDIDATES,
    }))
    candidate_entity_ids: dict[str, tuple[str, ...]] = {
        eid: tuple(entry_entity_ids.get(eid, ()))
        for eid in all_entry_ids
    }

    config_dir = ha_config_dir(hass)
    disk = await run_blocking(
        hass,
        _collect_disk_and_mem_telemetry,
        config_dir,
        candidate_domains,
        candidate_entity_ids,
    )
    mem = disk["memory"]
    hacsfiles_count = int(disk.get("hacsfiles_count") or 0)
    domain_refs: dict[str, int] = disk.get("domain_refs") or {}
    entry_entity_refs: dict[str, int] = disk.get("entry_entity_refs") or {}
    assist_joined = "\n".join(disk.get("assist_engines") or ()).lower()

    redundant_entries: list[dict[str, Any]] = []
    idle_entries: list[dict[str, Any]] = []
    protected_entries: list[dict[str, Any]] = []
    disabled_entries: list[dict[str, Any]] = []
    ignored_esphome_count = 0
    active_esphome_count = 0
    ignored_hkc_count = 0
    active_hkc_count = 0
    active_domains: set[str] = set(disk.get("config_yaml_domains") or ())

    for entry in entries:
        entry_id = str(getattr(entry, "entry_id", "") or "")
        domain = str(getattr(entry, "domain", "") or "")
        title = str(getattr(entry, "title", "") or domain)
        disabled_by = getattr(entry, "disabled_by", None)
        ignored = _is_entry_ignored(entry)
        entity_count = entry_active_entities.get(entry_id, 0)
        total_entity_count = entry_total_entities.get(entry_id, 0)
        device_count = entry_devices.get(entry_id, 0)

        if domain == "esphome":
            if ignored or disabled_by is not None:
                ignored_esphome_count += 1
            else:
                active_esphome_count += 1
        elif domain == "homekit_controller":
            if ignored or disabled_by is not None:
                ignored_hkc_count += 1
            else:
                active_hkc_count += 1

        if ignored:
            continue

        if disabled_by is not None:
            dis_str = str(getattr(disabled_by, "value", disabled_by)).lower()
            if domain != DOMAIN and dis_str == "user":
                disabled_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "disabled_by": dis_str,
                    "entity_count": total_entity_count,
                })
            continue

        active_domains.add(domain)
        refs = int(domain_refs.get(domain, 0)) + int(entry_entity_refs.get(entry_id, 0))
        in_assist = bool(domain and domain.lower() in assist_joined)
        has_refs = refs > 0 or in_assist

        if domain in _PROTECTED_DOMAINS:
            reason = (
                "UniHome core integration"
                if domain == DOMAIN
                else ("Used by active Assist pipeline" if in_assist else "Protected core / media / voice integration")
            )
            protected_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "has_refs": has_refs,
                "reason": reason,
            })
            continue

        if domain in _REDUNDANT_WITH_UNIHOME:
            safe = entity_count == 0 and not has_refs
            reason = (
                "Superseded by UniHome (0 active entities, 0 YAML/Lovelace refs)"
                if safe
                else "Has active entities or YAML/Lovelace refs — migrate or clean up first"
            )
            redundant_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "device_count": device_count,
                "has_refs": has_refs,
                "safe": safe,
                "reason": reason,
            })
            continue

        if domain in _IDLE_CANDIDATES:
            used_by_hacs = domain in ("hacs", "marketplace") and hacsfiles_count > 0
            if used_by_hacs or has_refs or entity_count > 0:
                if used_by_hacs:
                    reason = f"Referenced by {hacsfiles_count} Lovelace /hacsfiles/ resource(s)"
                elif in_assist:
                    reason = "Used in active Assist pipeline"
                elif has_refs:
                    reason = "Referenced in YAML / Lovelace config"
                else:
                    reason = f"Has {entity_count} active entity/entities"
                protected_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "entity_count": entity_count,
                    "has_refs": has_refs or used_by_hacs,
                    "reason": reason,
                })
            else:
                idle_entries.append({
                    "entry_id": entry_id,
                    "domain": domain,
                    "title": title,
                    "entity_count": entity_count,
                    "has_refs": False,
                    "safe": True,
                    "reason": "0 active entities, 0 YAML/Lovelace/Assist refs",
                })
            continue

        if entity_count > 0 or has_refs:
            protected_entries.append({
                "entry_id": entry_id,
                "domain": domain,
                "title": title,
                "entity_count": entity_count,
                "has_refs": has_refs,
                "reason": f"{entity_count} active entity/entities" if entity_count > 0 else "Referenced in YAML/Lovelace",
            })

    yaml_domains = set(disk.get("config_yaml_domains") or ())
    override_stubs, unused_custom_components = await run_blocking(
        hass,
        _scan_override_stubs_and_unused_cc,
        config_dir,
        active_domains,
        yaml_domains,
        hacsfiles_count,
    )
    stub_by_domain = {s["domain"]: s for s in override_stubs}
    rust_io_hub = _read_rust_io_hub_stats(rt)

    takeover_plan: list[dict[str, Any]] = []
    xiaomi_active = [d for d in _XIAOMI_MIGRATE_DOMAINS if d in active_domains]
    if xiaomi_active:
        takeover_plan.append({
            "id": "migrate_xiaomi_ecosystems",
            "title": "Migrate Xiaomi / Aqara Integrations to UniHome",
            "title_zh": "迁移米家 / Aqara 旧版集成至 UniHome",
            "description": f"Detected active legacy integrations ({', '.join(xiaomi_active)}). Use Migration Assistant to hand over entity IDs safely.",
            "description_zh": f"检测到已启用的旧版集成（{', '.join(xiaomi_active)}），建议先使用切换助理无损保留 entity_id 移交至 UniHome。",
            "count": len(xiaomi_active),
            "domains": xiaomi_active,
            "safe": False,
            "action_kind": "navigate",
            "target_view": "migrate",
            "target_subtab": "migrate",
            "estimated_mb": 12.0,
        })

    if "switch_as_x" in active_domains:
        sw_count = sum(1 for e in entries if getattr(e, "domain", None) == "switch_as_x" and getattr(e, "disabled_by", None) is None and not _is_entry_ignored(e))
        takeover_plan.append({
            "id": "adopt_switch_as_x",
            "title": "Adopt switch_as_x Helpers into UniHome Lights",
            "title_zh": "一键接管 switch_as_x 灯光转换辅助实体",
            "description": f"Found {sw_count or 1} active switch_as_x helper(s) that UniHome can expose natively as light entities.",
            "description_zh": f"检测到 {sw_count or 1} 个 switch_as_x 辅助实体，可由 UniHome 直接以 light 实体接管并保留原 entity_id。",
            "count": sw_count or 1,
            "domains": ["switch_as_x"],
            "safe": True,
            "action_kind": "apply",
            "apply_payload": {"adopt_switch_as_x": True},
            "estimated_mb": 3.0,
        })

    if "upnp" in active_domains:
        takeover_plan.append({
            "id": "adopt_router_wan",
            "title": "Adopt UPnP Router WAN Entities into UniHome",
            "title_zh": "接管 UPnP 路由器外网状态与 IP 实体",
            "description": "Adopt existing UPnP WAN status / external IP sensors into UniHome so upnp / ssdp can be disabled.",
            "description_zh": "将现存 UPnP 路由器 WAN 状态与外网 IP 实体无缝移交给 UniHome，随后可停用 upnp / ssdp。",
            "count": 1,
            "domains": ["upnp"],
            "safe": True,
            "action_kind": "apply",
            "apply_payload": {"adopt_router_wan": True},
            "estimated_mb": 4.0,
        })

    if active_esphome_count > 0:
        takeover_plan.append({
            "id": "takeover_esphome_proxies",
            "title": "Hand Over ESPHome Nodes to UniHome Native Rust Kernel",
            "title_zh": "将 ESPHome 节点收口至 UniHome 原生 Rust 内核",
            "description": f"{active_esphome_count} active ESPHome entry/entries can run directly inside UniHome SmartCoreIoHub.",
            "description_zh": f"当前有 {active_esphome_count} 个启用中的 ESPHome 条目，可交由 UniHome 原生 Tokio 内核直连。",
            "count": active_esphome_count,
            "domains": ["esphome"],
            "safe": False,
            "action_kind": "navigate",
            "target_view": "ecosystems",
            "estimated_mb": 12.0,
        })

    esp_stub = stub_by_domain.get("esphome") or {}
    if (ignored_esphome_count > 0 or "aioesphomeapi" in sys.modules) and active_esphome_count == 0 and not esp_stub.get("installed") and not esp_stub.get("conflict_custom"):
        takeover_plan.append({
            "id": "install_esphome_stub",
            "title": "Install Zero-Dep ESPHome Override Stub (~11 MB)",
            "title_zh": "安装 ESPHome 空覆盖桩（卸载 aioesphomeapi / dbus_fast，省 ~11 MB）",
            "description": "Ignored ESPHome entries still import aioesphomeapi & dbus_fast via mDNS. Install the empty override stub and restart HA.",
            "description_zh": "已忽略的 ESPHome 条目仍会在 mDNS 发现时拖入 aioesphomeapi 与 dbus_fast，一键安装空覆盖桩后重启即可彻底卸载。",
            "count": max(1, ignored_esphome_count),
            "domains": ["esphome"],
            "safe": True,
            "action_kind": "apply",
            "apply_payload": {"install_stub_domains": ["esphome"]},
            "estimated_mb": 11.0,
        })

    hkc_stub = stub_by_domain.get("homekit_controller") or {}
    if (ignored_hkc_count > 0 or "aiohomekit" in sys.modules) and active_hkc_count == 0 and not hkc_stub.get("installed") and not hkc_stub.get("conflict_custom"):
        takeover_plan.append({
            "id": "install_homekit_controller_stub",
            "title": "Install Zero-Dep HomeKit Device Override Stub (~8 MB)",
            "title_zh": "安装 HomeKit Device 空覆盖桩（阻止 aiohomekit 发现加载，省 ~8 MB）",
            "description": "Ignored homekit_controller entries still pull aiohomekit on mDNS discovery. Install the empty override stub.",
            "description_zh": "已忽略的 homekit_controller 条目仍可能在 mDNS 发现时拉起 aiohomekit，安装空覆盖桩后重启即可释放。",
            "count": max(1, ignored_hkc_count),
            "domains": ["homekit_controller"],
            "safe": True,
            "action_kind": "apply",
            "apply_payload": {"install_stub_domains": ["homekit_controller"]},
            "estimated_mb": 8.0,
        })

    if "homekit" in active_domains:
        takeover_plan.append({
            "id": "takeover_homekit_hap",
            "title": "Take Over Apple HomeKit Bridge in Rust SmartCore",
            "title_zh": "由 SmartCore Rust 原生无损接管 HomeKit Bridge",
            "description": "Detected HA built-in homekit integration. Use SmartCore HomeKit lossless takeover to keep pairings & rooms.",
            "description_zh": "检测到内置 homekit 集成，可在「生态 / SmartCore」一键无损夺舍并保留所有苹果家庭配对与房间。",
            "count": 1,
            "domains": ["homekit"],
            "safe": False,
            "action_kind": "navigate",
            "target_view": "ecosystems",
            "estimated_mb": 10.0,
        })

    if "matter" in active_domains:
        takeover_plan.append({
            "id": "takeover_matter_bridge",
            "title": "Replace External Matter Hub with SmartCore Matter Bridge",
            "title_zh": "由 SmartCore 原生 Matter Bridge 接管内置 Matter",
            "description": "Detected built-in matter integration. Manage local multi-fabric Matter bridging inside UniHome SmartCore.",
            "description_zh": "检测到内置 matter 集成，可迁移至 UniHome SmartCore 内置原生 Matter 网关以减少外部进程。",
            "count": 1,
            "domains": ["matter"],
            "safe": False,
            "action_kind": "navigate",
            "target_view": "ecosystems",
            "estimated_mb": 8.0,
        })

    safe_disable_items = [
        *[x for x in redundant_entries if x.get("safe")],
        *[x for x in idle_entries if x.get("safe") and x.get("domain") not in _SAFE_IDLE_AUTO_EXCLUDE],
    ]
    if safe_disable_items:
        takeover_plan.append({
            "id": "disable_redundant_and_idle",
            "title": f"Disable {len(safe_disable_items)} Safe Redundant / Idle Integration(s)",
            "title_zh": f"停用 {len(safe_disable_items)} 个零引用冗余 / 闲置集成",
            "description": "All listed integrations have 0 active entities and 0 YAML/Lovelace/Assist references.",
            "description_zh": "以下集成当前均无活跃实体且未被 YAML / 看板 / Assist 引用，可安全停用。",
            "count": len(safe_disable_items),
            "domains": sorted({str(x.get("domain") or "") for x in safe_disable_items if x.get("domain")}),
            "safe": True,
            "action_kind": "apply",
            "apply_payload": {"disable_entry_ids": [str(x["entry_id"]) for x in safe_disable_items]},
            "estimated_mb": float(len(safe_disable_items) * 3),
        })

    if unused_custom_components:
        takeover_plan.append({
            "id": "archive_unused_custom_components",
            "title": f"Archive {len(unused_custom_components)} Unused custom_components Dir(s)",
            "title_zh": f"归档 {len(unused_custom_components)} 个未使用的 custom_components 目录",
            "description": "Unused custom integration folders generate startup loader warnings; archiving moves them into .unihome_backups/.",
            "description_zh": "未启用的第三方集成目录会在每次启动刷 loader 警告；归档后安全移入 .unihome_backups/。",
            "count": len(unused_custom_components),
            "domains": [c["domain"] for c in unused_custom_components],
            "safe": False,
            "action_kind": "apply",
            "apply_payload": {"archive_custom_components": [c["domain"] for c in unused_custom_components]},
            "estimated_mb": 0.5,
        })

    voice_found = sorted(active_domains & _VOICE_DOMAINS)
    if voice_found:
        takeover_plan.append({
            "id": "voice_pipeline_slim",
            "title": "Optional: Slim HA Assist / Voice Pipeline (~27 MB)",
            "title_zh": "可选瘦身：卸载 HA Assist 语音管线与本地意图库（省 ~27 MB）",
            "description": f"Active voice/pipeline modules: {', '.join(voice_found)}. On HA 2026.12+, also exclude voice platforms from bootstrap.py DEFAULT_INTEGRATIONS.",
            "description_zh": f"当前启用语音/对话模块：{', '.join(voice_found)}。HA 2026.12+ 需同时从 bootstrap.py DEFAULT_INTEGRATIONS 排除语音平台方可完全释放 ~21+ MB。",
            "count": len(voice_found),
            "domains": voice_found,
            "safe": False,
            "action_kind": "navigate",
            "target_view": "migrate",
            "target_subtab": "optimizer",
            "target_guide": "voice_pipeline_slim",
            "estimated_mb": 27.0,
        })

    if "mcp_server" in active_domains or "mcp" in sys.modules:
        takeover_plan.append({
            "id": "mcp_sidecar_offload",
            "title": "Optional: Offload Built-in mcp_server to Sidecar (~26 MB)",
            "title_zh": "可选瘦身：用轻量 sidecar 替代内置 mcp_server（省 ~26 MB）",
            "description": "Built-in mcp_server loads the heavy mcp Python SDK. Proxy /api/mcp & /mcp_server/* to a lightweight sidecar.",
            "description_zh": "内置 mcp_server 常驻占用 ~26–29 MB（mcp SDK + jsonschema）；改由独立轻量 sidecar 转发后可停用内置条目。",
            "count": 1,
            "domains": ["mcp_server"],
            "safe": False,
            "action_kind": "navigate",
            "target_view": "migrate",
            "target_subtab": "optimizer",
            "target_guide": "mcp_sidecar",
            "estimated_mb": 26.0,
        })

    recommended_safe_count = sum(1 for item in takeover_plan if item.get("safe"))
    estimated_savings_mb = round(sum(float(item.get("estimated_mb") or 0.0) for item in takeover_plan if item.get("safe")), 1)

    esphome_mdns_warning = bool(ignored_esphome_count > 0 and "aioesphomeapi" in sys.modules)
    guides = _build_guides(
        mem=mem,
        disk=disk,
        active_domains=active_domains,
        esphome_mdns_warning=esphome_mdns_warning,
    )

    opt_fn = getattr(rt, "option", None)
    raw_cfg = opt_fn("system_optimizer") if callable(opt_fn) else None
    default_cfg = DEFAULT_OPTIONS["system_optimizer"]
    cfg = dict(default_cfg)
    if isinstance(raw_cfg, Mapping):
        cfg["auto_trim_enabled"] = bool(raw_cfg.get("auto_trim_enabled", cfg["auto_trim_enabled"]))
        with contextlib.suppress(TypeError, ValueError):
            cfg["trim_interval_hours"] = max(1, min(168, int(raw_cfg.get("trim_interval_hours", cfg["trim_interval_hours"]))))

    return {
        "memory": mem,
        "storage": {
            "entity_registry_mb": disk.get("entity_registry_mb"),
            "recorder_db_mb": disk.get("recorder_db_mb"),
            "hacsfiles_count": hacsfiles_count,
            "assist_engines": disk.get("assist_engines") or [],
            "deleted_entities_total": deleted_entities_total,
            "deleted_entities_orphan": deleted_entities_orphan,
            "deleted_devices_total": deleted_devices_total,
            "deleted_devices_orphan": deleted_devices_orphan,
        },
        "esphome_mdns_warning": esphome_mdns_warning,
        "esphome_mdns_detail": {
            "ignored_esphome_count": ignored_esphome_count,
            "aioesphomeapi_loaded": "aioesphomeapi" in sys.modules,
        },
        "redundant_entries": redundant_entries,
        "idle_entries": idle_entries,
        "protected_entries": protected_entries,
        "disabled_entries": disabled_entries,
        "guides": guides,
        "auto_trim": cfg,
        "override_stubs": override_stubs,
        "unused_custom_components": unused_custom_components,
        "rust_io_hub": rust_io_hub,
        "takeover_plan": takeover_plan,
        "recommended_safe_count": recommended_safe_count,
        "estimated_savings_mb": estimated_savings_mb,
    }
