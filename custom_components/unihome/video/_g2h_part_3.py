from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'g2h' == '__init__' else _il.import_module('.g2h', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def async_scan_lan_video_candidates(
    hass: Any = None,
    *,
    timeout: float = 1.6,
) -> list[dict[str, Any]]:
    """Browse mDNS (Aqara / HomeKit / RTSP) and probe TCP :23/:554/:8554 across discovered hosts."""
    zc = None
    own_zc = False
    if hass is not None:
        with contextlib.suppress(Exception):
            from homeassistant.components import zeroconf as ha_zc

            zc = await ha_zc.async_get_instance(hass)
    if zc is None:
        try:
            from zeroconf import Zeroconf

            zc = await asyncio.to_thread(Zeroconf)
            own_zc = True
        except Exception:
            return []

    try:
        records = await asyncio.to_thread(
            _collect_mdns_sync,
            zc,
            ("_aqara-setup._tcp.local.", "_hap._tcp.local.", "_rtsp._tcp.local.", "_ezviz._tcp.local."),
            max(0.4, min(float(timeout), 4.0)),
        )
    except Exception:
        records = []
    finally:
        if own_zc and zc is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(zc.close)

    by_host: dict[str, dict[str, Any]] = {}
    for rec in records:
        host = _norm_host(rec["host"])
        if not host:
            continue
        stype = rec["service_type"]
        inst = rec["name"]
        props = rec["props"]
        inst_low = inst.lower()
        md_raw = str(props.get("md") or props.get("model") or "").strip()
        md_low = md_raw.lower()
        is_pro = (
            md_low in _G2H_PRO_MODELS
            or "g2hpro" in inst_low.replace("-", "").replace(" ", "")
            or "g2h pro" in inst_low
            or "g3" in md_low
        )
        is_g2h = not is_pro and (md_low in _G2H_MODELS or "g2h" in inst_low)
        is_ezviz = (
            stype == "_ezviz._tcp.local."
            or any(t in inst_low or t in md_low for t in ("ezviz", "hikvision", "cs-c", "ds-2cd"))
        )
        is_rtsp = stype == "_rtsp._tcp.local." or is_ezviz
        if not (is_pro or is_g2h or is_rtsp):
            continue

        cur = by_host.setdefault(host, {"host": host, "homekit_paired": False})
        mac = _mac_from_aqara_id(props.get("id", "")) or _norm_mac_colon(str(props.get("mac") or ""))
        if mac and not cur.get("mac"):
            cur["mac"] = mac
        if stype == "_hap._tcp.local.":
            if props.get("sf") == "0":
                cur["homekit_paired"] = True
        if is_pro:
            cur["kind"] = "aqara_rtsp"
            cur["port"] = 8554
            cur["path"] = "/1080p"
            cur["sub_path"] = "/720p"
            cur["brand"] = "Aqara"
            cur["model"] = (
                G2H_PRO_DEFAULT_MODEL
                if md_low in ("", "znsxj15lm")
                else md_raw
            )
            cur["raw_name"] = inst
        elif is_g2h:
            if cur.get("kind") != "aqara_rtsp":
                cur["kind"] = "g2h_ram"
                cur["port"] = 554
                cur["path"] = "/14"
                cur["sub_path"] = "/15"
                cur["brand"] = "Aqara"
                cur["model"] = G2H_DEFAULT_MODEL if md_low in ("", "znsxj12lm") else md_raw
                cur["raw_name"] = inst
                cur["telnet_user"] = "root"
                cur["auto_ram_rtsp"] = False
        elif is_rtsp and not cur.get("kind"):
            cur["kind"] = "rtsp"
            cur["port"] = int(rec["port"] or 554)
            is_hik = "hikvision" in inst_low or "ds-2cd" in md_low
            r_brand = "Hikvision" if is_hik else ("EZVIZ" if is_ezviz else "RTSP")
            default_p = "/Streaming/Channels/101" if is_ezviz else "/stream1"
            cur["path"] = str(props.get("path") or default_p)
            cur["sub_path"] = infer_rtsp_sub_path(cur["path"], r_brand)
            cur["brand"] = r_brand
            if is_ezviz and not cur.get("username"):
                cur["username"] = "admin"
            cur["model"] = md_raw or inst
            cur["raw_name"] = inst

    if not by_host:
        return []

    probe_sem = asyncio.Semaphore(16)

    async def _probe_host(h: str, row: Mapping[str, Any]) -> set[int]:
        kind = str(row.get("kind") or "rtsp")
        r_port = int(row.get("port") or (8554 if kind == "aqara_rtsp" else 554))
        ports = (23, r_port) if kind in ("g2h_ram", "aqara_rtsp") else (r_port,)
        async with probe_sem:
            return await async_probe_host_ports(h, ports, timeout=0.45)

    port_tasks = {
        h: asyncio.create_task(_probe_host(h, row))
        for h, row in by_host.items()
        if not (
            is_battery_p2p_model(str(row.get("model") or ""))
            or is_battery_p2p_model(str(row.get("raw_name") or ""))
        )
    }
    port_results = await asyncio.gather(*port_tasks.values(), return_exceptions=True) if port_tasks else []
    ports_by_host: dict[str, set[int]] = {}
    for host, open_ports in zip(port_tasks.keys(), port_results, strict=True):
        ports_by_host[host] = open_ports if isinstance(open_ports, set) else set()
    for host, row in by_host.items():
        ports_set = ports_by_host.get(host, set())
        kind = row["kind"]
        r_port = int(row.get("port") or (8554 if kind == "aqara_rtsp" else 554))
        row["telnet_open"] = 23 in ports_set
        row["rtsp_open"] = r_port in ports_set

    out: list[dict[str, Any]] = []
    for host, row in by_host.items():
        kind = row["kind"]
        mac = str(row.get("mac") or "")
        model = str(row.get("model") or "")
        raw_name = str(row.get("raw_name") or "")
        prefix = "g2h" if kind == "g2h_ram" else ("aqara_rtsp" if kind == "aqara_rtsp" else ("ezviz" if row.get("brand") == "EZVIZ" else "rtsp"))
        sid = f"{prefix}_{slug_source_id(mac or host)}"
        out.append({
            "id": sid,
            "kind": kind,
            "name": clean_camera_name(raw_name, kind=kind, mac=mac, model=model),
            "brand": row.get("brand") or "Aqara",
            "model": model,
            "host": host,
            "port": int(row.get("port") or 554),
            "path": str(row.get("path") or "/14"),
            "sub_path": str(row.get("sub_path") or ""),
            "username": str(row.get("username") or ""),
            "mac": mac,
            "telnet_user": str(row.get("telnet_user") or "root"),
            "auto_ram_rtsp": bool(row.get("auto_ram_rtsp", False)),
            "telnet_open": bool(row.get("telnet_open")),
            "rtsp_open": bool(row.get("rtsp_open")),
            "homekit_paired": bool(row.get("homekit_paired")),
            "discovery": "mdns",
        })
    return out
