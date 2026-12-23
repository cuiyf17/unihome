from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'stack_adapter' == '__init__' else _il.import_module('.stack_adapter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _preload_sync_resources(options: Mapping[str, Any] | None = None) -> None:
    """Warm shipped JSON data files and enabled ecosystem modules off the HA event loop."""
    import importlib

    core_mods = [
        "unihome.router",
        "unihome.core.hub",
        "unihome.ble",
        "unihome.platforms",
        "unihome.core.customizes.apply",
        "unihome.core.customizes.converters",
        "unihome.core.customizes.hints",
        "unihome.core.customizes.spec_patch",
        "unihome.core.customizes.store",
    ]
    if options is None:
        core_mods.extend((
            "unihome.core.customizes.miio2miot",
            "unihome.transports.gateway_root.converters.catalog",
            "unihome.transports.gateway_root",
            "unihome.transports.xiaomihub",
            "unihome.transports.xiaomihub.link",
            "unihome.transports.central_mips",
            "unihome.transports.miio_lan",
            "unihome.transports.cloud",
            "unihome.platforms.aqara",
            "unihome.platforms.esphome",
            "unihome.platforms.haier",
            "unihome.platforms.matter_bridge",
            "unihome.platforms.sgcc",
            "unihome.platforms.zhonghong",
            "unihome.transports.esphome_mesh",
        ))
        load_esphome_api = True
        gw_on = True
        miio_on = True
    else:
        esp = options.get("esphome")
        esp_on = True if esp is None else (isinstance(esp, Mapping) and bool(esp.get("enabled", True)))
        tr = options.get("transports") if isinstance(options.get("transports"), Mapping) else {}

        def _tr_enabled(kind: str) -> Any:
            row = tr.get(kind) if isinstance(tr, Mapping) else None
            return row.get("enabled") if isinstance(row, Mapping) else None

        if _tr_enabled("xiaomihub") is not False:
            core_mods.extend(("unihome.transports.xiaomihub", "unihome.transports.xiaomihub.link"))
        if _tr_enabled("central_mips") is not False:
            core_mods.append("unihome.transports.central_mips")
        miio_exp = _tr_enabled("miio_lan")
        if miio_exp is not False:
            core_mods.append("unihome.transports.miio_lan")
        if not (_tr_enabled("cloud_http") is False and _tr_enabled("cloud_mqtt") is False):
            core_mods.append("unihome.transports.cloud")

        gw_exp = _tr_enabled("gateway_root")
        has_gw = any(isinstance(g, Mapping) and g.get("host") for g in (options.get("gateways") or ()))
        gw_on = (gw_exp is True) or (gw_exp is not False and has_gw)
        miio_on = (miio_exp is True) or (miio_exp is not False and bool(options.get("miio_devices")))
        aq = options.get("aqara")
        aq_on = bool(options.get("aqara_hubs")) or (
            isinstance(aq, Mapping) and (aq.get("enabled") is True or bool(aq.get("hosts") or aq.get("lan_password")))
        )
        haier = options.get("haier")
        haier_on = isinstance(haier, Mapping) and (bool(haier.get("enabled")) or bool(haier.get("devices")))
        pana = options.get("panasonic")
        pana_on = isinstance(pana, Mapping) and (
            bool(pana.get("enabled")) or bool(pana.get("devices")) or bool(pana.get("cloud_devices"))
        )
        zh = options.get("zhonghong")
        zh_on = isinstance(zh, Mapping) and bool(zh.get("enabled") or zh.get("host"))
        sgcc = options.get("sgcc")
        sgcc_on = isinstance(sgcc, Mapping) and bool(sgcc.get("enabled") or sgcc.get("account"))
        eco = options.get("ecosystems")
        mb = eco.get("matter_bridge") if isinstance(eco, Mapping) else None
        mb_on = isinstance(mb, Mapping) and bool(mb.get("enabled"))
        mesh_exp = _tr_enabled("esphome_mesh")
        mesh_on = esp_on and (
            (isinstance(esp, Mapping) and bool(esp.get("proxies") or esp.get("nodes") or esp.get("yaml_dir")))
            or mesh_exp is True
        )
        if miio_on:
            core_mods.append("unihome.core.customizes.miio2miot")
        if gw_on:
            core_mods.extend(("unihome.transports.gateway_root.converters.catalog", "unihome.transports.gateway_root"))
        if aq_on:
            core_mods.append("unihome.platforms.aqara")
        if esp_on:
            core_mods.append("unihome.platforms.esphome")
        if mesh_on:
            core_mods.append("unihome.transports.esphome_mesh")
        if options.get("ble_ssh_proxies"):
            core_mods.append("unihome.ble.router_ssh_proxy")
        if haier_on:
            core_mods.append("unihome.platforms.haier")
        if pana_on:
            core_mods.append("unihome.platforms.panasonic")
        if mb_on:
            core_mods.append("unihome.platforms.matter_bridge")
        if sgcc_on:
            core_mods.append("unihome.platforms.sgcc")
        if zh_on:
            core_mods.append("unihome.platforms.zhonghong")
        lb_cfg = (eco.get("lan_brands") if isinstance(eco, Mapping) else None) or options.get("lan_brands")
        if isinstance(lb_cfg, Mapping):
            for brand_key, item in lb_cfg.items():
                brand = str(item.get("brand") if isinstance(item, Mapping) else brand_key).strip().lower()
                if brand.isidentifier() and (not isinstance(item, Mapping) or item.get("enabled", True)):
                    core_mods.append(f"unihome.platforms.{brand}")
        elif isinstance(lb_cfg, list):
            for item in lb_cfg:
                if isinstance(item, Mapping) and item.get("enabled", True):
                    brand = str(item.get("brand") or "").strip().lower()
                    if brand.isidentifier():
                        core_mods.append(f"unihome.platforms.{brand}")
        load_esphome_api = esp_on

    for mod in core_mods:
        with contextlib.suppress(Exception):
            loaded = importlib.import_module(mod)
            lazy = getattr(loaded, "_LAZY_EXPORTS", None)
            if isinstance(lazy, Mapping):
                seen_subs: set[str] = set()
                for target in lazy.values():
                    sub = target[0] if isinstance(target, tuple) else target
                    if isinstance(sub, str) and sub not in seen_subs:
                        seen_subs.add(sub)
                        with contextlib.suppress(Exception):
                            importlib.import_module(sub, mod)
                for exp_name in lazy:
                    with contextlib.suppress(Exception):
                        getattr(loaded, exp_name)
    if load_esphome_api:
        with contextlib.suppress(ImportError):
            importlib.import_module("unihome.platforms.esphome.native_client")
        with contextlib.suppress(Exception):
            importlib.import_module("custom_components.unihome.bridges.esphome")
    try:
        from unihome.core.spec_store import get_spec_store

        spec_store = get_spec_store()
        if spec_store.available:
            spec_store.stats()
    except Exception:
        pass
    try:
        from unihome.core.customizes.store import _use_rodata as _cust_use_rodata, load_customizes

        if not _cust_use_rodata():
            load_customizes()
    except Exception:
        pass
    if miio_on:
        try:
            from unihome.core.customizes.miio2miot import _use_rodata as _miio_use_rodata, for_model

            if not _miio_use_rodata():
                for_model("_preload_")
        except Exception:
            pass
    try:
        from unihome.core.customizes.product_names import (
            _use_rodata_product_names,
            load_product_names,
        )

        if not _use_rodata_product_names():
            load_product_names()
    except Exception:
        pass
    if gw_on:
        try:
            from unihome.transports.gateway_root.converters import catalog as xg3_catalog

            if not xg3_catalog._use_rodata():
                xg3_catalog.load()
        except Exception:
            pass
    try:
        from ..runtime import integration_version
        integration_version()
    except Exception:
        pass
