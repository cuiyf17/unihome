from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'lan_brands' == '__init__' else _il.import_module('.lan_brands', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _hint_by_host_map(ha_hints: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], Mapping[str, Any]]:
    return {
        (str(h.get("brand") or ""), _opt_str(h.get("host")).lower()): h
        for h in ha_hints
        if h.get("host")
    }
def _annotate_discovered_rows(
    rows: Sequence[Mapping[str, Any]],
    options: Mapping[str, Any] | None,
    ha_hints: Sequence[Mapping[str, Any]],
    *,
    runtime: Any = None,
    configured_index: tuple[set[tuple[str, str, str]], set[tuple[str, str]], set[str], set[str]] | None = None,
) -> list[dict[str, Any]]:
    configured_keys, configured_hosts, configured_macs, any_hosts = (
        configured_index if configured_index is not None else _configured_brand_index(options, runtime)
    )
    hint_by_host = _hint_by_host_map(ha_hints)
    out: list[dict[str, Any]] = []
    for item in rows:
        row = dict(item)
        brand = str(row.get("brand") or "")
        hk = (brand, _opt_str(row.get("host")).lower())
        row["configured"] = _is_row_configured(
            row, configured_keys, configured_hosts, configured_macs, any_hosts
        )
        hint = hint_by_host.get(hk)
        if hint:
            row["ha_importable"] = True
            if hint.get("has_credentials"):
                row["ha_has_credentials"] = True
            else:
                row.pop("ha_has_credentials", None)
        else:
            row.pop("ha_importable", None)
            row.pop("ha_has_credentials", None)
        out.append(row)
    return out
def build_lan_brands_summary(
    hass: Any,
    options: Mapping[str, Any] | None,
    runtime: Any = None,
) -> dict[str, Any]:
    """Build the redacted multi-brand LAN direct summary for the Ecosystems panel."""
    opts = options if isinstance(options, Mapping) else {}
    tstats = _transport_brand_stats(runtime)
    brands_out: dict[str, Any] = {}
    total_configured = 0
    total_online = 0
    for brand in LAN_BRANDS:
        red = redact_lan_brand_options(brand, opts.get(brand))
        st = tstats.get(brand, {"transports": 0, "online": 0})
        red["transport_count"] = st["transports"]
        red["online_count"] = st["online"]
        brands_out[brand] = red
        total_configured += len(red["devices"])
        total_online += st["online"]

    cached_scan = getattr(runtime, "_lan_scan_cache", None) if runtime is not None else None
    cfg_index = _configured_brand_index(opts, runtime)
    configured_keys, configured_hosts, configured_macs, any_hosts = cfg_index
    raw_ha_hints = extract_ha_brand_hints(hass)
    ha_hints = [
        h
        for h in raw_ha_hints
        if h.get("brand") in (*LAN_BRANDS, "haier")
        and not _is_row_configured(h, configured_keys, configured_hosts, configured_macs, any_hosts)
    ]
    discovered = (
        [
            r
            for r in _annotate_discovered_rows(
                cached_scan, opts, raw_ha_hints, runtime=runtime, configured_index=cfg_index
            )
            if not r.get("configured") and r.get("brand") in LAN_BRANDS
        ]
        if isinstance(cached_scan, list)
        else []
    )
    return {
        "brands": brands_out,
        "ha_hints": ha_hints,
        "discovered": discovered,
        "total_configured": total_configured,
        "total_online": total_online,
    }
def _discovery_row(
    brand: str,
    host: str,
    port: Any,
    default_port: int,
    *,
    mac: str = "",
    device_id: str = "",
    name: str = "",
    model: str = "",
    ready_zero_key: bool = True,
    needs_key: str = "",
    source: str = "lan_discovery",
    **extra: Any,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "brand": brand,
        "host": host,
        "port": _valid_port(port, default_port),
        "mac": mac,
        "device_id": device_id,
        "name": name,
        "model": model,
        "ready_zero_key": ready_zero_key,
        "needs_key": needs_key,
        "source": source,
    }
    row.update(extra)
    return row
def _normalize_midea_discovery(item: Mapping[str, Any]) -> dict[str, Any]:
    ver = int(item.get("version") or 2)
    is_v3 = ver >= 3
    dtype = item.get("device_type") or item.get("type") or 0xAC
    host = _opt_str(item.get("host") or item.get("ip") or item.get("address"))
    return _discovery_row(
        "midea", host, item.get("port"), 6444,
        mac=norm_mac_colon(_opt_str(item.get("mac"))),
        device_id=_opt_str(item.get("device_id") or item.get("id")),
        name=_opt_str(item.get("name")) or f"Midea ({host})",
        model=f"midea.cc.{dtype}" if str(dtype) in ("204", "0xcc", "0xCC") else f"midea.ac.{dtype}",
        version=str(ver), device_type=dtype, sn=_opt_str(item.get("sn")), ssid=_opt_str(item.get("ssid")),
        ready_zero_key=not is_v3, needs_key="token_key" if is_v3 else "",
    )
def _normalize_brand_discovery(brand: str, item: Any) -> dict[str, Any]:
    if brand == "midea":
        return _normalize_midea_discovery(item)
    if brand == "aqara":
        return dict(item) if isinstance(item, Mapping) else {}
    host = _ga(item, "host", "ip", "address")
    raw_mac = _ga(item, "mac")
    mac = norm_mac_colon(raw_mac)
    port = _graw(item, "port")
    if brand == "gree":
        mid = _ga(item, "mid")
        cver_raw = _graw(item, "cipher_version", "cipher_ver", default=1)
        cver = int(cver_raw) if isinstance(cver_raw, (int, float, str)) and str(cver_raw).strip().isdigit() else 1
        return _discovery_row(
            brand, host, 7000 if port is None else port, 7000, mac=mac, device_id=raw_mac,
            name=_ga(item, "name") or f"Gree ({host})", model=_ga(item, "model") or mid,
            version=_ga(item, "version") or f"v{cver}", cipher_version=cver, mid=mid,
            sub_cnt=int(_graw(item, "sub_cnt", default=0) or 0),
        )
    if brand == "daikin":
        return _discovery_row(
            brand, host, 80 if port is None else port, 80, mac=mac, device_id=raw_mac or host,
            name=_ga(item, "name") or f"Daikin ({host})", model=_ga(item, "variant") or "daikin",
            use_ssl=bool(_graw(item, "use_ssl", default=False)),
        )
    if brand == "broadlink":
        devtype = int(_graw(item, "devtype", default=0x4E2A) or 0x4E2A)
        return _discovery_row(
            brand, host, 80 if port is None else port, 80, mac=mac, device_id=raw_mac or host,
            name=_ga(item, "name") or f"Broadlink/AUX ({host})", model=_ga(item, "model") or f"0x{devtype:04X}",
            devtype=devtype,
        )
    if brand == "tuya":
        gw_id, pk = _ga(item, "gw_id", "id"), _ga(item, "product_key")
        return _discovery_row(
            brand, host, 6668 if port is None else port, 6668, device_id=gw_id,
            name=_ga(item, "name") or f"Tuya ({gw_id or host})", model=pk or "tuya.switch.lan",
            product_key=pk, version=_ga(item, "version") or "3.3", ready_zero_key=False, needs_key="local_key",
        )
    if brand == "homeconnect":
        ha_id, vib = _ga(item, "ha_id"), _ga(item, "vib")
        brand_nm = _ga(item, "brand") or "Bosch"
        app_type = _ga(item, "appliance_type") or "Appliance"
        tls = bool(getattr(item, "tls", True))
        dflt = 443 if tls else 80
        return _discovery_row(
            brand, host, dflt if port is None else port, dflt, mac=mac, device_id=ha_id or mac,
            name=_ga(item, "name") or f"{brand_nm} {vib or app_type} ({host})", model=vib or app_type,
            ha_id=ha_id, brand_name=brand_nm, appliance_type=app_type, vib=vib, tls=tls,
            version="TLS-PSK" if tls else "AES", ready_zero_key=False, needs_key="psk", source="mdns",
        )
    if brand == "tplink":
        proto = _ga(item, "protocol")
        klap = "klap" in proto.lower()
        return _discovery_row(
            brand, host, 9999 if port is None else port, 9999, mac=mac, device_id=_ga(item, "device_id") or mac,
            name=_ga(item, "name") or f"TP-Link ({host})", model=_ga(item, "model") or "Kasa/Tapo",
            protocol=proto, ready_zero_key=not klap, needs_key="password" if klap else "", source="udp_9999",
        )
    if brand == "shelly":
        auth_en, gen = bool(getattr(item, "auth_en", False)), int(getattr(item, "gen", 0) or 0)
        return _discovery_row(
            brand, host, 80 if port is None else port, 80, mac=mac, device_id=_ga(item, "device_id") or mac,
            name=_ga(item, "name") or f"Shelly ({host})", model=_ga(item, "model") or _ga(item, "app") or "Shelly",
            version=f"gen{gen}" if gen else "", gen=gen, auth_en=auth_en,
            ready_zero_key=not auth_en, needs_key="password" if auth_en else "", source="mdns",
        )
    if brand == "yeelight":
        return _discovery_row(
            brand, host, 55443 if port is None else port, 55443, mac=mac, device_id=_ga(item, "device_id") or mac,
            name=_ga(item, "name") or f"Yeelight ({host})", model=_ga(item, "model") or "yeelink.light",
            version=_ga(item, "fw_ver"), source="ssdp",
        )
    if brand == "wiz":
        mod_name = _ga(item, "module_name")
        return _discovery_row(
            brand, host, 38899 if port is None else port, 38899, mac=mac, device_id=mac or host,
            name=mod_name or f"WiZ ({host})", model=_ga(item, "model") or mod_name or "WiZ",
            version=_ga(item, "fw_version"), source="udp_38899",
        )
    if brand == "panasonic":
        proto = _ga(item, "protocol") or "echonet"
        dflt_p = 57223 if proto == "taiseia" else 3610
        eoj_raw = _graw(item, "eoj")
        tid_raw = _graw(item, "type_id")
        return _discovery_row(
            brand, host, dflt_p if port is None else port, dflt_p, mac=mac,
            device_id=_ga(item, "device_id") or mac or host,
            name=_ga(item, "name") or f"Panasonic ({host})",
            model=_ga(item, "model") or "panasonic.ac.lan",
            protocol=proto, eoj=list(eoj_raw) if isinstance(eoj_raw, (list, tuple)) else None,
            type_id=int(tid_raw) if tid_raw not in (None, "") else None,
            ready_zero_key=True, needs_key="", source=proto,
        )
    bid = _ga(item, "bridge_id")
    return _discovery_row(
        brand, host, 443 if port is None else port, 443, mac=mac, bridge_id=bid, device_id=bid or mac,
        name=_ga(item, "name") or f"Philips Hue ({host})", model=_ga(item, "model_id") or "BSB002",
        use_ssl=bool(getattr(item, "use_ssl", True)), ready_zero_key=False, needs_key="app_key", source="mdns",
    )
async def async_scan_lan_brands(
    hass: Any,
    options: Mapping[str, Any] | None = None,
    *,
    brands: Sequence[str] | None = None,
    timeout: float = 1.6,
    discoverers: Mapping[str, Callable[[], Any]] | None = None,
) -> dict[str, Any]:
    """Concurrently discover LAN devices across supported ecosystems without raising."""
    t0 = time.monotonic()
    target_brands = tuple(
        b
        for b in (
            brands
            or (
                "gree",
                "midea",
                "daikin",
                "broadlink",
                "tuya",
                "homeconnect",
                "tplink",
                "shelly",
                "yeelight",
                "wiz",
                "hue",
                "panasonic",
                "aqara",
            )
        )
    )
    ipv4_broadcast_addrs()

    def _default_call(brand: str) -> Callable[[], Any] | None:
        if brand == "gree":
            from unihome.platforms.gree import async_discover_gree

            return lambda: async_discover_gree(timeout=timeout)
        if brand == "midea":
            from unihome.platforms.midea import async_discover_midea

            return lambda: async_discover_midea(timeout=timeout)
        if brand == "daikin":
            from unihome.platforms.daikin import async_discover_daikin

            return lambda: async_discover_daikin(timeout=min(timeout, 1.5))
        if brand == "broadlink":
            from unihome.platforms.broadlink import async_discover_broadlink

            return lambda: async_discover_broadlink(timeout=timeout)
        if brand == "tuya":
            from unihome.platforms.tuya import async_discover_tuya

            return lambda: async_discover_tuya(timeout=timeout)
        if brand == "homeconnect":
            from unihome.platforms.homeconnect import async_discover_homeconnect

            return lambda: async_discover_homeconnect(timeout=min(timeout, 1.5))
        if brand == "tplink":
            from unihome.platforms.tplink import async_discover_tplink

            return lambda: async_discover_tplink(timeout=min(timeout, 1.5))
        if brand == "shelly":
            from unihome.platforms.shelly import async_discover_shelly

            return lambda: async_discover_shelly(timeout=min(timeout, 1.5))
        if brand == "yeelight":
            from unihome.platforms.yeelight import async_discover_yeelight

            return lambda: async_discover_yeelight(timeout=min(timeout, 1.5))
        if brand == "wiz":
            from unihome.platforms.wiz import async_discover_wiz

            return lambda: async_discover_wiz(timeout=min(timeout, 1.4))
        if brand == "hue":
            from unihome.platforms.hue import async_discover_hue

            return lambda: async_discover_hue(timeout=min(timeout, 1.5))
        if brand == "panasonic":
            from unihome.platforms.panasonic import async_discover_panasonic

            return lambda: async_discover_panasonic(timeout=min(timeout, 1.5))
        if brand == "aqara":
            return lambda: async_discover_aqara_whois(timeout=min(timeout, 1.4))
        return None

    calls: dict[str, Callable[[], Any]] = {}
    for b in target_brands:
        if discoverers and b in discoverers:
            calls[b] = discoverers[b]
        else:
            fn = _default_call(b)
            if fn is not None:
                calls[b] = fn

    ordered = [b for b in target_brands if b in calls]
    results = await asyncio.gather(*(calls[b]() for b in ordered), return_exceptions=True)

    opts = options if isinstance(options, Mapping) else {}
    configured_keys, configured_hosts, configured_macs, any_hosts = _configured_brand_index(opts)
    ha_midea_hosts, ha_midea_macs = _ha_owned_midea_identities(hass)
    ha_hints = extract_ha_brand_hints(hass)
    hint_by_host = _hint_by_host_map(ha_hints)

    discovered: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    errors: dict[str, str] = {}

    for brand, res in zip(ordered, results, strict=True):
        if isinstance(res, BaseException):
            errors[brand] = str(res) or type(res).__name__
            continue
        for raw_item in res or ():
            row = _normalize_brand_discovery(brand, raw_item)
            if not row or not row.get("host"):
                continue
            if brand == "midea" and _is_ha_owned_midea(row, ha_midea_hosts, ha_midea_macs):
                continue
            mkey = _device_match_key(brand, row)
            if mkey in seen:
                continue
            seen.add(mkey)
            hk = (brand, _opt_str(row.get("host")).lower())
            row["configured"] = _is_row_configured(
                row, configured_keys, configured_hosts, configured_macs, any_hosts
            )
            hint = hint_by_host.get(hk)
            if hint:
                row["ha_importable"] = True
                if hint.get("has_credentials"):
                    row["ha_has_credentials"] = True
            discovered.append(_strip_device_secrets(row))

    discovered.sort(
        key=lambda r: (
            str(r.get("brand") or ""),
            str(r.get("host") or ""),
            str(r.get("device_id") or r.get("mac") or ""),
        )
    )

    return {
        "discovered": discovered,
        "ha_hints": ha_hints,
        "errors": errors,
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 1),
    }
def _find_existing_device(
    devices: Sequence[Mapping[str, Any]],
    brand: str,
    cfg: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    for dev in devices:
        if _same_brand_device(brand, dev, cfg):
            return dev
    return None
def _resolve_secret(new_val: Any, old_val: Any) -> str:
    s = _opt_str(new_val)
    if not s or s == MASK:
        return _opt_str(old_val)
    return s
def _build_stored_device(
    brand: str,
    cfg: Mapping[str, Any],
    existing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    prev = existing or {}
    cfg_host = _opt_str(cfg.get("host"))
    prev_host = _opt_str(prev.get("host"))
    if cfg_host and prev_host and _is_mdns_local_host(cfg_host) and not _is_mdns_local_host(prev_host):
        host = prev_host
    else:
        host = cfg_host or prev_host
    host = _clean_host(host, "host", allow_empty=False)
    port = _valid_port(cfg.get("port") or prev.get("port"), DEFAULT_PORTS.get(brand, 80))
    rec: dict[str, Any] = {
        "host": host,
        "port": port,
        "enabled": bool(cfg.get("enabled", prev.get("enabled", True))),
    }
    for k in ("name", "model", "device_id", "version", "mid", "sn", "ssid", "uuid", "product_key", "variant"):
        val = _opt_str(cfg.get(k) or prev.get(k))
        if val:
            rec[k] = val
    mac = norm_mac_colon(_opt_str(cfg.get("mac") or prev.get("mac")))
    if mac:
        rec["mac"] = mac
    if brand == "midea":
        _set_if(rec, "token", _resolve_secret(cfg.get("token"), prev.get("token")))
        _set_if(rec, "key", _resolve_secret(cfg.get("key"), prev.get("key")))
        if (dtype := cfg.get("device_type", prev.get("device_type"))) not in (None, ""):
            rec["device_type"] = dtype
        if "is_fe" in cfg or "is_fe" in prev:
            rec["is_fe"] = bool(cfg.get("is_fe", prev.get("is_fe", False)))
    elif brand in ("gree", "daikin"):
        _set_if(rec, "key", _resolve_secret(cfg.get("key"), prev.get("key")))
        if brand == "gree" and (cv := cfg.get("cipher_version", prev.get("cipher_version"))) not in (None, ""):
            rec["cipher_version"] = int(cv)
        if brand == "daikin" and ("use_ssl" in cfg or "use_ssl" in prev):
            rec["use_ssl"] = bool(cfg.get("use_ssl", prev.get("use_ssl", False)))
    elif brand == "broadlink":
        if (dt := cfg.get("devtype", prev.get("devtype"))) not in (None, ""):
            rec["devtype"] = dt
    elif brand == "tuya":
        dev_id = _opt_str(cfg.get("device_id") or cfg.get("gw_id") or prev.get("device_id"))
        local_key = _resolve_secret(cfg.get("local_key") or cfg.get("key"), prev.get("local_key"))
        if not dev_id:
            raise ValueError("device_id is required for tuya")
        if not local_key:
            raise ValueError("local_key is required for tuya")
        rec["device_id"] = dev_id
        rec["local_key"] = local_key
        rec["version"] = _opt_str(cfg.get("version") or prev.get("version")) or "3.3"
        rec["model"] = _opt_str(cfg.get("model") or prev.get("model")) or "tuya.switch.lan"
    elif brand == "homeconnect":
        psk = _resolve_secret(cfg.get("psk") or cfg.get("key"), prev.get("psk") or prev.get("key"))
        if not psk:
            raise ValueError("Home Connect PSK/key is required")
        iv = _resolve_secret(cfg.get("iv"), prev.get("iv"))
        tls = bool(cfg.get("tls", prev.get("tls", not bool(iv))))
        rec["key"] = rec["psk"] = psk
        rec["tls"] = tls
        _set_if(rec, "iv", iv)
        rec["port"] = _valid_port(cfg.get("port") or prev.get("port"), 443 if tls and not iv else 80)
        for hk in ("ha_id", "brand_name", "appliance_type", "vib"):
            _set_if(rec, hk, _opt_str(cfg.get(hk) or prev.get(hk)))
        if rec.get("ha_id") and not rec.get("device_id"):
            rec["device_id"] = rec["ha_id"]
        feats = cfg.get("features") if isinstance(cfg.get("features"), Mapping) else prev.get("features")
        if isinstance(feats, Mapping) and feats:
            rec["features"] = dict(feats)
    elif brand in ("tplink", "shelly"):
        _set_if(rec, "username", _opt_str(cfg.get("username") or prev.get("username")))
        _set_if(rec, "password", _resolve_secret(cfg.get("password"), prev.get("password")))
        if brand == "tplink":
            _set_if(rec, "protocol", _opt_str(cfg.get("protocol") or prev.get("protocol")))
        elif (gen := cfg.get("gen", prev.get("gen"))) not in (None, ""):
            rec["gen"] = int(gen)
    elif brand == "hue":
        key = _resolve_secret(cfg.get("key") or cfg.get("api_key") or cfg.get("username"), prev.get("key"))
        if not key:
            raise ValueError("Hue application key is required (pair bridge first)")
        rec["key"] = key
        _set_if(rec, "bridge_id", _opt_str(cfg.get("bridge_id") or prev.get("bridge_id")))
        if "use_ssl" in cfg or "use_ssl" in prev:
            rec["use_ssl"] = bool(cfg.get("use_ssl", prev.get("use_ssl", True)))
    elif brand == "panasonic":
        proto = _opt_str(cfg.get("protocol") or prev.get("protocol")).lower() or "auto"
        rec["protocol"] = proto
        rec["port"] = _valid_port(cfg.get("port") or prev.get("port"), 57223 if proto == "taiseia" else 3610)
        eoj_v = cfg.get("eoj", prev.get("eoj"))
        if isinstance(eoj_v, (list, tuple)) and len(eoj_v) == 3:
            rec["eoj"] = [int(x) & 0xFF for x in eoj_v]
        tid_v = cfg.get("type_id", prev.get("type_id"))
        if tid_v not in (None, "") and not isinstance(tid_v, bool):
            rec["type_id"] = int(tid_v)
    return rec
def _cfg_int(cfg: Mapping[str, Any], prev: Mapping[str, Any], key: str, default: int) -> int:
    raw = cfg.get(key)
    if raw in (None, ""):
        raw = prev.get(key, default)
    if isinstance(raw, bool):
        return default
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return default
        try:
            return int(s, 0)
        except ValueError:
            return default
    try:
        return int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default
def _scan_timeout(raw_val: Any) -> float:
    if raw_val in (None, ""):
        return 1.6
    if isinstance(raw_val, bool):
        raise ValueError("invalid scan timeout")
    try:
        val = float(raw_val)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid scan timeout") from exc
    if not math.isfinite(val) or val < 0.2 or val > 15.0:
        raise ValueError("scan timeout must be between 0.2 and 15.0 seconds")
    return val
