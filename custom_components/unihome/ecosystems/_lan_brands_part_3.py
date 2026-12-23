from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'lan_brands' == '__init__' else _il.import_module('.lan_brands', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def _probe_single_brand_device(
    brand: str,
    cfg: Mapping[str, Any],
    stored: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    prev = stored or {}

    def op(k: str, d: str = "") -> str:
        return _opt_str(cfg.get(k) or prev.get(k)) or d

    def sec(k: str) -> str:
        return _resolve_secret(cfg.get(k), prev.get(k))
    host = _clean_host(op("host"), "host", allow_empty=False)
    port = _valid_port(cfg.get("port") or prev.get("port"), DEFAULT_PORTS.get(brand, 80))

    if brand in ("gree", "yeelight", "wiz"):
        if brand == "gree":
            from unihome.platforms.gree import probe_gree_lan as _probe_fn
        elif brand == "yeelight":
            from unihome.platforms.yeelight import probe_yeelight_lan as _probe_fn
        else:
            from unihome.platforms.wiz import probe_wiz_lan as _probe_fn
        res = await _probe_fn(host=host, port=port, timeout=2.5)
    elif brand == "midea":
        from unihome.platforms.midea import probe_midea_lan

        res = await probe_midea_lan(
            host=host, port=port, device_id=_cfg_int(cfg, prev, "device_id", 0),
            token=sec("token"), key=sec("key"), device_type=_cfg_int(cfg, prev, "device_type", 0xAC), timeout=2.5,
        )
    elif brand == "daikin":
        from unihome.platforms.daikin import probe_daikin_lan

        res = await probe_daikin_lan(
            host=host, port=port, timeout=2.5, uuid=op("uuid"), key=sec("key"),
            use_ssl=bool(cfg.get("use_ssl", prev.get("use_ssl", False))),
            variant=_opt_str(cfg.get("variant") or cfg.get("model") or prev.get("variant")) or None,
        )
    elif brand == "broadlink":
        from unihome.platforms.broadlink import probe_broadlink_lan

        res = await probe_broadlink_lan(host=host, port=port, mac=op("mac"), devtype=_cfg_int(cfg, prev, "devtype", 0x4E2A), timeout=2.5)
    elif brand == "tuya":
        from unihome.platforms.tuya import probe_tuya_lan

        dev_id, local_key = op("device_id"), _resolve_secret(cfg.get("local_key") or cfg.get("key"), prev.get("local_key"))
        if not dev_id or not local_key:
            raise ValueError("device_id and local_key are required for tuya probe")
        res = await probe_tuya_lan(host=host, device_id=dev_id, local_key=local_key, version=op("version", "3.3"), port=port, timeout=2.5)
    elif brand == "homeconnect":
        from unihome.platforms.homeconnect import probe_homeconnect_lan

        psk = _resolve_secret(cfg.get("psk") or cfg.get("key"), prev.get("psk") or prev.get("key"))
        iv = sec("iv")
        res = await probe_homeconnect_lan(host=host, port=port, psk=psk, iv=iv, tls=bool(cfg.get("tls", prev.get("tls", not bool(iv)))), timeout=2.5)
    elif brand == "tplink":
        from unihome.platforms.tplink import probe_tplink_lan

        res = await probe_tplink_lan(host=host, port=port, username=op("username"), password=sec("password"), protocol=op("protocol"), timeout=2.5)
    elif brand == "shelly":
        from unihome.platforms.shelly import probe_shelly_lan

        res = await probe_shelly_lan(host=host, port=port, username=op("username", "admin"), password=sec("password"), timeout=2.5)
    elif brand == "hue":
        from unihome.platforms.hue import probe_hue_lan

        res = await probe_hue_lan(
            host=host, port=port,
            key=_resolve_secret(cfg.get("key") or cfg.get("api_key") or cfg.get("username"), prev.get("key")),
            timeout=2.5, use_ssl=cfg.get("use_ssl", prev.get("use_ssl")),
        )
    elif brand == "haier":
        from unihome.platforms.haier import probe_haier_lan

        res = await probe_haier_lan(host=host, port=port, mac=op("mac"), key=sec("key"), model=op("model", "LHPA200-1.0HU1"))
    elif brand == "panasonic":
        from unihome.platforms.panasonic import probe_panasonic_lan

        raw_p = cfg.get("port") if cfg.get("port") not in (None, "") else prev.get("port")
        pana_port = (_valid_port(raw_p, 0) or None) if raw_p not in (None, "") else None
        res = await probe_panasonic_lan(
            host=host,
            port=pana_port,
            protocol=op("protocol", "auto"),
            timeout=2.5,
        )
    elif brand == "aqara":
        from . import _aqara_udp_whois

        ok, rtt_ms = await _aqara_udp_whois(host, 1.5)
        res = {"reachable": ok, "rtt_ms": rtt_ms, "host": host, "port": 9898}
    else:
        raise ValueError(f"unsupported brand {brand!r}")

    return _strip_device_secrets(res)
