from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'lan_brands' == '__init__' else _il.import_module('.lan_brands', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_MAX_SCAN_CACHE = 64
LAN_BRANDS: tuple[str, ...] = (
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
)
ALL_ECOSYSTEM_BRANDS: tuple[str, ...] = (*LAN_BRANDS, "aqara", "haier")
DEFAULT_PORTS: dict[str, int] = {
    "gree": 7000,
    "midea": 6444,
    "daikin": 80,
    "broadlink": 80,
    "tuya": 6668,
    "homeconnect": 443,
    "tplink": 9999,
    "shelly": 80,
    "yeelight": 55443,
    "wiz": 38899,
    "hue": 443,
    "panasonic": 3610,
    "aqara": 9898,
    "haier": 56800,
}
SECRET_DEVICE_FIELDS: frozenset[str] = frozenset({"key", "token", "local_key", "password", "psk", "iv", "code_verifier"})
_HA_DOMAIN_MAP: dict[str, str] = {
    "gree": "gree",
    "midea_ac_lan": "midea",
    "midea_ac": "midea",
    "daikin": "daikin",
    "broadlink": "broadlink",
    "tuya_local": "tuya",
    "localtuya": "tuya",
    "homeconnect_ws": "homeconnect",
    "homeconnect_local": "homeconnect",
    "tplink": "tplink",
    "kasa": "tplink",
    "tapo": "tplink",
    "shelly": "shelly",
    "yeelight": "yeelight",
    "wiz": "wiz",
    "hue": "hue",
    "aqara_gateway": "aqara",
    "xiaomi_aqara": "aqara",
    "haier": "haier",
    "panasonic_smart_china": "panasonic",
    "panasonic_cc": "panasonic",
    "echonetlite": "panasonic",
}
def _opt_str(val: Any) -> str:
    return str(val or "").strip()
_valid_port = valid_port
_norm_mac_hex = norm_mac_hex
def _is_mdns_local_host(host: str) -> bool:
    return host.strip().lower().rstrip(".").endswith(".local")
def _strong_device_identity(brand: str, item: Mapping[str, Any]) -> tuple[str, str]:
    raw_uid = _opt_str(
        item.get("ha_id")
        or item.get("device_id")
        or item.get("did")
        or item.get("sid")
        or item.get("bridge_id")
    ).lower()
    mac_hex = _norm_mac_hex(item.get("mac"))
    uid_mac_hex = _norm_mac_hex(raw_uid) if (":" in raw_uid or "-" in raw_uid or len(raw_uid) == 12) else ""
    if uid_mac_hex and (not mac_hex or uid_mac_hex == mac_hex):
        mac_hex = mac_hex or uid_mac_hex
        if not _opt_str(item.get("ha_id")) and brand != "tuya":
            raw_uid = ""
    return raw_uid, mac_hex
def _same_brand_device(brand: str, a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    uid_a, mac_a = _strong_device_identity(brand, a)
    uid_b, mac_b = _strong_device_identity(brand, b)
    if uid_a and uid_b:
        return uid_a == uid_b
    if mac_a and mac_b:
        return mac_a == mac_b
    host_a = _opt_str(a.get("host") or a.get("ip")).lower()
    host_b = _opt_str(b.get("host") or b.get("ip")).lower()
    if brand != "tuya" and host_a and host_b and host_a == host_b:
        return True
    return False
def _device_match_key(brand: str, item: Mapping[str, Any]) -> tuple[str, str, str]:
    host = _opt_str(item.get("host") or item.get("ip")).lower()
    uid = _opt_str(item.get("ha_id") or item.get("device_id") or item.get("did") or item.get("sid")).lower()
    mac = norm_mac_colon(_opt_str(item.get("mac"))).lower()
    return (brand, host, uid or mac)
def _needs_key_for(brand: str, item: Mapping[str, Any]) -> str:
    """Return missing credential kind (``""`` if zero-key or key is already stored)."""
    if brand == "tuya":
        return "" if (item.get("has_local_key") or item.get("local_key")) else "local_key"
    if brand == "homeconnect":
        return "" if (item.get("has_key") or item.get("key") or item.get("psk")) else "psk"
    if brand == "hue":
        return "" if (item.get("has_key") or item.get("key") or item.get("api_key") or item.get("username")) else "app_key"
    if brand in ("tplink", "shelly"):
        needs_pw = bool(item.get("auth_required") or item.get("auth_en") or item.get("klap"))
        if needs_pw and not (item.get("has_password") or item.get("password")):
            return "password"
    if brand == "midea":
        ver = str(item.get("version") or "").strip()
        is_v3 = ver in ("3", "v3", "0x8370") or bool(item.get("is_v3"))
        if is_v3 and not (
            (item.get("has_token") or item.get("token"))
            and (item.get("has_key") or item.get("key"))
        ):
            return "token_key"
    return ""
async def async_discover_aqara_whois(
    timeout: float = 1.4,
    *,
    create_datagram_endpoint: Callable[..., Any] | None = None,
) -> list[dict[str, Any]]:
    """Actively probe local network for Aqara/Lumi gateways via UDP 4321 ``whois``."""
    found: dict[str, dict[str, Any]] = {}
    loop = asyncio.get_running_loop()
    endpoint_factory = create_datagram_endpoint or loop.create_datagram_endpoint

    class _WhoisProto(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple[Any, ...]) -> None:
            try:
                msg = json.loads(data.decode("utf-8", errors="replace"))
            except Exception:
                return
            if not isinstance(msg, Mapping):
                return
            cmd = str(msg.get("cmd") or "").lower()
            if cmd not in ("iam", "report", "read_ack"):
                return
            ip = _opt_str(msg.get("ip")) or (str(addr[0]) if addr else "")
            if not ip:
                return
            sid = _opt_str(msg.get("sid"))
            model = _opt_str(msg.get("model"))
            key = sid or ip
            found[key] = {
                "brand": "aqara",
                "host": ip,
                "port": _valid_port(msg.get("port"), 9898),
                "mac": norm_mac_colon(sid) if len(sid) == 12 else "",
                "device_id": sid,
                "model": model,
                "proto_version": _opt_str(msg.get("proto_version")),
                "name": _opt_str(msg.get("name")) or model or f"Aqara Gateway ({ip})",
                "ready_zero_key": True,
                "needs_key": "",
                "source": "udp_whois",
            }

    transport = None
    try:
        transport, _ = await endpoint_factory(_WhoisProto, local_addr=("0.0.0.0", 0), allow_broadcast=True)
        payload = b'{"cmd":"whois"}'
        targets: list[str] = ["224.0.0.50"]
        for bcast in ipv4_broadcast_addrs():
            if bcast not in targets:
                targets.append(bcast)
        for target in targets:
            with contextlib.suppress(OSError):
                transport.sendto(payload, (target, 4321))
        await asyncio.sleep(max(0.05, float(timeout)))
    except OSError:
        return []
    finally:
        if transport is not None:
            transport.close()
    return sorted(
        found.values(),
        key=lambda d: (str(d.get("host") or ""), str(d.get("device_id") or "")),
    )
def _graw(item: Any, *attrs: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        for attr in attrs:
            val = item.get(attr)
            if val not in (None, ""):
                return val
        return default
    for attr in attrs:
        val = getattr(item, attr, None)
        if val not in (None, ""):
            return val
    return default
def _ga(item: Any, *attrs: str, default: Any = "") -> str:
    for attr in attrs:
        raw = item.get(attr) if isinstance(item, Mapping) else getattr(item, attr, None)
        s = _opt_str(raw)
        if s:
            return s
    return _opt_str(default)
def _set_if(rec: dict[str, Any], key: str, val: Any) -> None:
    if val:
        rec[key] = val
def _ha_owned_midea_identities(hass: Any) -> tuple[set[str], set[str]]:
    """Collect lowercase hosts and 12-hex MACs owned by active HA midea config entries."""
    owned_hosts: set[str] = set()
    owned_macs: set[str] = set()
    cfg_entries = getattr(hass, "config_entries", None) if hass is not None else None
    async_entries = getattr(cfg_entries, "async_entries", None)
    if not callable(async_entries):
        return owned_hosts, owned_macs

    for domain in ("midea_ac_lan", "midea_ac"):
        try:
            entries = async_entries(domain)
        except Exception:
            continue
        for entry in entries or ():
            if getattr(entry, "source", None) == "ignore":
                continue
            if getattr(entry, "disabled_by", None) is not None:
                continue
            for src in (getattr(entry, "data", None), getattr(entry, "options", None)):
                if not isinstance(src, Mapping):
                    continue
                for hkey in ("host", "ip_address", "ip"):
                    host = _opt_str(src.get(hkey)).lower()
                    if host:
                        owned_hosts.add(host)
                mac = _norm_mac_hex(src.get("mac"))
                if mac:
                    owned_macs.add(mac)
                raw_did = _opt_str(src.get("device_id")).lower()
                if raw_did and (":" in raw_did or "-" in raw_did or len(raw_did) == 12):
                    did_mac = _norm_mac_hex(raw_did)
                    if did_mac:
                        owned_macs.add(did_mac)
    return owned_hosts, owned_macs
def _is_ha_owned_midea(
    item: Mapping[str, Any],
    owned_hosts: set[str],
    owned_macs: set[str],
) -> bool:
    if not owned_hosts and not owned_macs:
        return False
    for hkey in ("host", "ip_address", "ip"):
        host = _opt_str(item.get(hkey)).lower()
        if host and host in owned_hosts:
            return True
    mac = _norm_mac_hex(item.get("mac"))
    if mac and mac in owned_macs:
        return True
    raw_did = _opt_str(item.get("device_id")).lower()
    if raw_did and (":" in raw_did or "-" in raw_did or len(raw_did) == 12):
        did_mac = _norm_mac_hex(raw_did)
        if did_mac and did_mac in owned_macs:
            return True
    return False
def _extract_ha_brand_raw(hass: Any) -> list[dict[str, Any]]:
    """Inspect in-memory HA config entries for LAN devices (server-side only)."""
    if hass is None or getattr(hass, "config_entries", None) is None:
        return []

    raw_records: list[dict[str, Any]] = []
    for domain, brand in _HA_DOMAIN_MAP.items():
        try:
            entries = hass.config_entries.async_entries(domain)
        except Exception:
            entries = ()
        for entry in entries:
            if getattr(entry, "source", None) == "ignore":
                continue
            data = dict(getattr(entry, "data", None) or {})
            opts = dict(getattr(entry, "options", None) or {})
            merged = {**data, **opts}
            entry_id = _opt_str(getattr(entry, "entry_id", ""))
            title = _opt_str(getattr(entry, "title", ""))

            # localtuya stores a mapping under data["devices"] or options["devices"]
            nested_devs = merged.get("devices")
            if domain == "localtuya" and isinstance(nested_devs, Mapping):
                for dev_id, cfg in nested_devs.items():
                    if not isinstance(cfg, Mapping):
                        continue
                    host = _opt_str(cfg.get("host") or cfg.get("ip_address"))
                    if not host:
                        continue
                    raw_records.append({
                        "brand": "tuya",
                        "entry_id": entry_id,
                        "ha_domain": domain,
                        "title": title,
                        "host": host,
                        "port": _valid_port(cfg.get("port"), 6668),
                        "device_id": _opt_str(cfg.get("device_id") or dev_id),
                        "local_key": _opt_str(cfg.get("local_key")),
                        "version": _opt_str(cfg.get("protocol_version") or cfg.get("version")) or "3.3",
                        "model": _opt_str(cfg.get("model") or cfg.get("product_name")),
                        "name": _opt_str(cfg.get("friendly_name") or cfg.get("name")) or title or host,
                    })
                continue

            host = _opt_str(
                merged.get("host")
                or merged.get("ip_address")
                or merged.get("ip")
            )
            if not host:
                continue
            raw_mac = _opt_str(merged.get("mac"))
            if not raw_mac:
                uid_hex = _norm_mac_hex(getattr(entry, "unique_id", ""))
                if uid_hex:
                    raw_mac = uid_hex
            rec: dict[str, Any] = {
                "brand": brand,
                "entry_id": entry_id,
                "ha_domain": domain,
                "title": title,
                "host": host,
                "port": _valid_port(merged.get("port"), DEFAULT_PORTS.get(brand, 80)),
                "mac": norm_mac_colon(raw_mac),
                "device_id": _opt_str(
                    merged.get("device_id") or merged.get("gwId") or merged.get("sid")
                ),
                "model": _opt_str(merged.get("model") or merged.get("type")),
                "name": _opt_str(merged.get("name") or merged.get("friendly_name")) or title or host,
                "version": _opt_str(merged.get("protocol_version") or merged.get("version")),
            }
            if brand == "midea":
                _set_if(rec, "token", _opt_str(merged.get("token")))
                _set_if(rec, "key", _opt_str(merged.get("key")))
                if merged.get("protocol") is not None:
                    rec["version"] = _opt_str(merged.get("protocol"))
                if merged.get("type") not in (None, ""):
                    rec["device_type"] = merged.get("type")
            elif brand == "tuya":
                _set_if(rec, "local_key", _opt_str(merged.get("local_key") or merged.get("key")))
            elif brand == "broadlink" and merged.get("type") not in (None, ""):
                rec["devtype"] = merged.get("type")
            elif brand == "haier":
                _set_if(rec, "key", _opt_str(merged.get("key")))
            elif brand == "daikin":
                _set_if(rec, "key", _opt_str(merged.get("api_key") or merged.get("key")))
                _set_if(rec, "uuid", _opt_str(merged.get("uuid")))
            elif brand == "hue":
                _set_if(rec, "key", _opt_str(merged.get("api_key") or merged.get("username") or merged.get("key")))
                if "use_ssl" in merged:
                    rec["use_ssl"] = bool(merged.get("use_ssl"))
            elif brand in ("tplink", "shelly"):
                _set_if(rec, "username", _opt_str(merged.get("username")))
                _set_if(rec, "password", _opt_str(merged.get("password")))
                if brand == "shelly" and merged.get("gen") not in (None, ""):
                    rec["gen"] = int(merged.get("gen"))
            elif brand == "homeconnect":
                psk = _opt_str(merged.get("psk") or merged.get("psk64") or merged.get("key"))
                iv = _opt_str(merged.get("aes_iv") or merged.get("iv") or merged.get("iv64"))
                info = merged.get("info") if isinstance(merged.get("info"), Mapping) else {}
                ha_id = _opt_str(merged.get("ha_id") or info.get("haId") or rec.get("device_id"))
                if psk:
                    rec["key"] = rec["psk"] = psk
                if iv:
                    rec["iv"] = iv
                    rec["tls"] = False
                else:
                    rec["tls"] = bool(merged.get("tls", True))
                if ha_id:
                    rec["ha_id"] = rec["device_id"] = ha_id
                for ik, rk in (("brand", "brand_name"), ("type", "appliance_type"), ("vib", "vib")):
                    _set_if(rec, rk, _opt_str(info.get(ik)))
            raw_records.append(rec)
    return raw_records
def _strip_device_secrets(item: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if k not in SECRET_DEVICE_FIELDS and k != "features"}
    if isinstance(item.get("features"), Mapping) and item.get("features"):
        out["features_count"] = len(item["features"])
    if item.get("key") or item.get("psk"):
        out["has_key"] = True
    elif "has_key" not in out:
        out["has_key"] = False
    if item.get("iv"):
        out["has_iv"] = True
    if item.get("token"):
        out["has_token"] = True
    elif "has_token" not in out:
        out["has_token"] = False
    if item.get("local_key"):
        out["has_local_key"] = True
    elif "has_local_key" not in out:
        out["has_local_key"] = False
    if item.get("password"):
        out["has_password"] = True
    elif "has_password" not in out:
        out["has_password"] = False
    return out
def extract_ha_brand_hints(hass: Any) -> list[dict[str, Any]]:
    """Return redacted HA config entry hints for supported LAN brands (zero secrets)."""
    hints: list[dict[str, Any]] = []
    for raw in _extract_ha_brand_raw(hass):
        item = _strip_device_secrets(raw)
        has_creds = bool(item.get("has_key") or item.get("has_token") or item.get("has_local_key"))
        brand = str(item.get("brand") or "")
        item["has_credentials"] = has_creds
        item["needs_key"] = _needs_key_for(brand, item)
        item["ready_zero_key"] = not item["needs_key"]
        hints.append(item)
    return hints
def redact_lan_brand_options(brand: str, raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return a single brand's config with all device secret keys stripped."""
    cfg = raw if isinstance(raw, Mapping) else {}
    default_port = DEFAULT_PORTS.get(brand, 80)
    devs_out: list[dict[str, Any]] = []
    raw_devs = cfg.get("devices")
    if isinstance(raw_devs, Sequence) and not isinstance(raw_devs, (str, bytes)):
        for d in dedup_stored_brand_devices(brand, [x for x in raw_devs if isinstance(x, Mapping)]):
            item = _strip_device_secrets(d)
            item["brand"] = brand
            item["host"] = _opt_str(d.get("host"))
            item["port"] = _valid_port(d.get("port"), default_port)
            item["enabled"] = bool(d.get("enabled", True))
            devs_out.append(item)
    out_res: dict[str, Any] = {
        "enabled": bool(cfg.get("enabled", False)),
        "devices": devs_out,
    }
    raw_cloud = cfg.get("cloud_devices")
    if brand == "panasonic" and isinstance(raw_cloud, Sequence) and not isinstance(raw_cloud, (str, bytes)):
        out_res["cloud_devices"] = [_strip_device_secrets(d) for d in raw_cloud if isinstance(d, Mapping)]
    return out_res
def _transport_brand_stats(runtime: Any) -> dict[str, dict[str, int]]:
    stats: dict[str, dict[str, int]] = {}
    stack = getattr(runtime, "stack", None) if runtime is not None else None
    transports = getattr(stack, "transports", None)
    t_iter = transports.values() if isinstance(transports, Mapping) else (transports or ())
    brand_map = {
        "GreeTransport": "gree",
        "MideaTransport": "midea",
        "DaikinTransport": "daikin",
        "BroadlinkTransport": "broadlink",
        "TuyaTransport": "tuya",
        "HomeConnectTransport": "homeconnect",
        "TpLinkTransport": "tplink",
        "ShellyTransport": "shelly",
        "YeelightTransport": "yeelight",
        "WizTransport": "wiz",
        "HueTransport": "hue",
        "PanasonicLanTransport": "panasonic",
        "PanasonicChinaCloudTransport": "panasonic",
        "HaierLanTransport": "haier",
        "AqaraLanTransport": "aqara",
    }
    for tr in t_iter:
        brand = brand_map.get(type(tr).__name__, "")
        if not brand:
            continue
        row = stats.setdefault(brand, {"transports": 0, "online": 0})
        row["transports"] += 1
        health = getattr(tr, "health", None)
        if getattr(tr, "connected", False) or getattr(health, "online", False) or getattr(health, "ok", False):
            row["online"] += 1
    return stats
def _configured_brand_index(
    options: Mapping[str, Any] | None,
    runtime: Any = None,
) -> tuple[set[tuple[str, str, str]], set[tuple[str, str]], set[str], set[str]]:
    opts = options if isinstance(options, Mapping) else {}
    configured_keys: set[tuple[str, str, str]] = set()
    configured_hosts: set[tuple[str, str]] = set()
    configured_macs: set[str] = set()
    any_hosts: set[str] = set()

    def _add_mac(raw: Any) -> None:
        m = _norm_mac_hex(raw)
        if m:
            configured_macs.add(m)

    for b in ALL_ECOSYSTEM_BRANDS:
        bcfg = opts.get(b)
        if isinstance(bcfg, Mapping):
            for dev in bcfg.get("devices") or ():
                if not isinstance(dev, Mapping):
                    continue
                _add_mac(dev.get("mac"))
                host = _opt_str(dev.get("host")).lower()
                uid, _ = _strong_device_identity(b, dev)
                if uid:
                    configured_keys.add((b, "", uid))
                if host:
                    configured_keys.add(_device_match_key(b, dev))
                    configured_hosts.add((b, host))
                    any_hosts.add(host)
    for aq_hub in opts.get("aqara_hubs") or ():
        if isinstance(aq_hub, Mapping):
            _add_mac(aq_hub.get("mac"))
            host = _opt_str(aq_hub.get("host")).lower()
            if host:
                configured_hosts.add(("aqara", host))
                any_hosts.add(host)
    aq_cfg = opts.get("aqara")
    if isinstance(aq_cfg, Mapping):
        for host_raw in aq_cfg.get("hosts") or ():
            host = _opt_str(host_raw).lower()
            if host:
                configured_hosts.add(("aqara", host))
                any_hosts.add(host)
    vid_cfg = opts.get("video")
    if isinstance(vid_cfg, Mapping):
        raw_sources = vid_cfg.get("sources")
        src_iter = raw_sources.values() if isinstance(raw_sources, Mapping) else (raw_sources or ())
        for src in src_iter:
            if not isinstance(src, Mapping):
                continue
            _add_mac(src.get("mac"))
            host = _opt_str(src.get("host")).lower()
            if host:
                any_hosts.add(host)
                kind = _opt_str(src.get("kind")).lower()
                model = _opt_str(src.get("model")).lower()
                if kind in ("g2h_ram", "aqara_rtsp") or "aqara" in model or "g2h" in model:
                    configured_hosts.add(("aqara", host))
                if kind == "tapo" or "tapo" in model or "tplink" in model:
                    configured_hosts.add(("tplink", host))
    for root_rec in opts.get("roots") or ():
        if isinstance(root_rec, Mapping):
            _add_mac(root_rec.get("mac"))
            host = _opt_str(root_rec.get("host")).lower()
            if host:
                any_hosts.add(host)
    if runtime is not None:
        excluded = getattr(runtime, "excluded", ()) or ()
        hub_devs = getattr(getattr(runtime, "hub", None), "devices", None)
        if isinstance(hub_devs, Mapping):
            for did, dev in hub_devs.items():
                if did in excluded:
                    continue
                _add_mac(getattr(dev, "mac", None))
                ip = _opt_str(getattr(dev, "ip", None)).lower()
                if ip:
                    any_hosts.add(ip)
    return configured_keys, configured_hosts, configured_macs, any_hosts
def _is_row_configured(
    item: Mapping[str, Any],
    configured_keys: set[tuple[str, str, str]],
    configured_hosts: set[tuple[str, str]],
    configured_macs: set[str],
    any_hosts: set[str],
) -> bool:
    brand = str(item.get("brand") or "")
    mkey = _device_match_key(brand, item)
    uid, _ = _strong_device_identity(brand, item)
    host = _opt_str(item.get("host")).lower()
    mac = _norm_mac_hex(item.get("mac"))
    return bool(
        mkey in configured_keys
        or (uid and (brand, "", uid) in configured_keys)
        or (host and (brand, host) in configured_hosts)
        or (mac and mac in configured_macs)
        or (brand == "aqara" and host and host in any_hosts)
    )
