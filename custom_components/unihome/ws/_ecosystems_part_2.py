from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'ecosystems' == '__init__' else _il.import_module('.ecosystems', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def _scan_esphome_nodes(hass: Any, rt: Any) -> list[dict[str, Any]]:
    """Collect ESPHome module candidates from Zeroconf cache/mDNS, HA entries, and UniHome nodes."""
    from ..ecosystems.config import _clean_host

    esp_opt = dict(rt.option("esphome") or {})
    configured_keys: set[str] = set()
    configured_hosts: set[str] = set()
    for n in esp_opt.get("nodes") or ():
        if not isinstance(n, dict):
            continue
        if n.get("node_id"):
            configured_keys.add(str(n["node_id"]).strip().lower())
        if n.get("host"):
            configured_hosts.add(str(n["host"]).strip().lower())
    by_host: dict[str, dict[str, Any]] = {}

    def _add_cand(row: dict[str, Any]) -> None:
        host = str(row.get("host") or "").strip()
        nid = str(row.get("node_id") or row.get("name") or host).strip()
        if not host and not nid:
            return
        key = host.lower() or nid.lower()
        prev = by_host.get(key)
        if prev is None:
            by_host[key] = row
            return
        for k, v in row.items():
            if v not in (None, "", False):
                prev[k] = v

    for node in rt.esphome.snapshot_all():
        nid = str(node.get("node_id") or "")
        host = str(node.get("host") or "").strip()
        _add_cand({
            "node_id": nid,
            "name": str(node.get("friendly_name") or node.get("name") or nid),
            "host": host,
            "port": int(node.get("port") or 6053),
            "mac": str(node.get("mac") or ""),
            "project": str(node.get("project") or ""),
            "connected": bool(node.get("connected")),
            "ble_proxy_capable": int(node.get("bluetooth_proxy_feature_flags") or 0) > 0,
            "supports_mesh_service": bool(node.get("supports_mesh_service")),
            "already_added": True,
            "removable": (
                nid.lower() in configured_keys
                or host.lower() in configured_hosts
                or (bool(node.get("yaml_path")) and not bool(node.get("ha_entry_id")))
            ),
            "source": "unihome",
        })

    existing_node_ids = set(rt.esphome.node_ids())
    for _entry_id, title, nid, host, port, mac in _iter_ha_esphome_entries(hass):
        if not host and not nid:
            continue
        _add_cand({
            "node_id": nid,
            "name": title or nid,
            "host": host,
            "port": port,
            "mac": mac,
            "already_added": nid in existing_node_ids or host.lower() in configured_hosts,
            "source": "ha_esphome",
        })

    zc = getattr(rt.esphome, "_zeroconf_instance", None)
    if zc is not None:
        with contextlib.suppress(Exception):
            from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

            found_names: list[str] = []

            def _on_state_change(*_args: Any, **kwargs: Any) -> None:
                name = kwargs.get("name") or (_args[2] if len(_args) > 2 else "")
                if name and name not in found_names:
                    found_names.append(str(name))

            browser = AsyncServiceBrowser(zc, "_esphomelib._tcp.local.", handlers=[_on_state_change])
            try:
                await asyncio.sleep(0.35)
            finally:
                with contextlib.suppress(Exception):
                    await maybe_await(browser.async_cancel())
            async def _resolve_mdns_one(svc_name: str) -> tuple[str, Any, bool]:
                info = AsyncServiceInfo("_esphomelib._tcp.local.", svc_name)
                loaded = await maybe_await(info.async_request(zc, 350))
                return svc_name, info, bool(loaded)

            resolved_mdns = await asyncio.gather(
                *(_resolve_mdns_one(svc_name) for svc_name in found_names[:20]),
                return_exceptions=True,
            )
            for item in resolved_mdns:
                if isinstance(item, BaseException):
                    continue
                svc_name, info, loaded = item
                if not loaded:
                    continue
                addrs = info.parsed_addresses() if hasattr(info, "parsed_addresses") else []
                host_raw = str(addrs[0] if addrs else (getattr(info, "server", "") or "").rstrip(".")).strip()
                with contextlib.suppress(ValueError):
                    host = _clean_host(host_raw, "esphome host")
                    props = {
                        (k.decode() if isinstance(k, bytes) else str(k)): (
                            v.decode(errors="ignore") if isinstance(v, bytes) else str(v or "")
                        )
                        for k, v in (getattr(info, "properties", None) or {}).items()
                    }
                    raw_nid = svc_name.split("._esphomelib", 1)[0]
                    mac = str(props.get("mac") or "").strip().upper()
                    if len(mac) == 12 and ":" not in mac:
                        mac = ":".join(mac[i : i + 2] for i in range(0, 12, 2))
                    _add_cand({
                        "node_id": raw_nid,
                        "name": str(props.get("friendly_name") or raw_nid),
                        "host": host,
                        "port": int(getattr(info, "port", 6053) or 6053),
                        "mac": mac,
                        "project": str(props.get("project_name") or props.get("board") or ""),
                        "already_added": raw_nid.lower() in configured_keys or host.lower() in configured_hosts,
                        "source": "mdns",
                    })

    return list(by_host.values())
def _collect_proxies(hass: HomeAssistant, rt: Any) -> list[dict[str, Any]]:
    """Collect known ESPHome Bluetooth proxy entries without returning secrets."""
    esp_opt = dict(rt.option("esphome") or {})
    by_key: dict[str, dict[str, Any]] = {}

    for raw in esp_opt.get("proxies") or ():
        if not isinstance(raw, dict):
            continue
        host = str(raw.get("host") or "").strip()
        pid = str(raw.get("proxy_id") or raw.get("node_id") or host).strip()
        if not pid:
            continue
        by_key[pid] = {
            **_redact_proxy_row(raw),
            "proxy_id": pid,
            "node_id": str(raw.get("node_id") or pid),
            "host": host,
            "port": int(raw.get("port") or 6053),
            "source": "configured",
        }

    for node in rt.esphome.snapshot_all():
        nid = str(node.get("node_id") or "")
        if not nid:
            continue
        ble_capable = int(node.get("bluetooth_proxy_feature_flags") or 0) > 0 or bool(
            node.get("supports_mesh_service")
        )
        if not ble_capable and nid not in by_key:
            continue
        row = {
            "proxy_id": nid,
            "node_id": nid,
            "name": str(node.get("friendly_name") or node.get("name") or nid),
            "host": str(node.get("host") or ""),
            "port": int(node.get("port") or 6053),
            "mac": str(node.get("mac") or ""),
            "connected": bool(node.get("connected")),
            "supports_adv_tx": bool(node.get("supports_mesh_service")),
            "connections_free": node.get("ble_slots_free"),
            "connections_limit": node.get("ble_slots_limit"),
            "source": "esphome",
        }
        if nid in by_key:
            by_key[nid] = {**by_key[nid], **row}
        else:
            by_key[nid] = row

    pool, _ = _find_mesh_pool_and_transport(rt)
    if pool is not None:
        raw_pool_proxies = getattr(pool, "proxies", None)
        iter_p = raw_pool_proxies.values() if isinstance(raw_pool_proxies, dict) else (raw_pool_proxies or ())
        for p in iter_p:
            if isinstance(p, Mapping):
                pid = str(p.get("proxy_id") or p.get("node_id") or p.get("host") or "").strip()
                if not pid:
                    continue
                prev = by_key.get(pid, {})
                row = {
                    **prev,
                    "proxy_id": pid,
                    "node_id": str(p.get("node_id") or pid),
                    "name": str(p.get("name") or prev.get("name") or pid),
                    "host": str(p.get("host") or prev.get("host") or ""),
                    "port": int(p.get("port") or prev.get("port") or 6053),
                    "connected": bool(p.get("connected", False)),
                    "source": "mesh_pool",
                }
                for opt_k in (
                    "role",
                    "supports_adv_tx",
                    "connections_free",
                    "connections_limit",
                    "rssi",
                    "ema_rssi",
                    "ema_ack_ms",
                    "assigned_devices",
                    "subscription_conflict",
                    "subscription_confirmed",
                    "scanner_state",
                    "scanner_mode",
                    "breaker",
                ):
                    if p.get(opt_k) is not None:
                        row[opt_k] = p[opt_k]
                if row.get("rssi") is None and row.get("ema_rssi") is not None:
                    row["rssi"] = row["ema_rssi"]
                by_key[pid] = row
            else:
                pid = str(getattr(p, "proxy_id", None) or getattr(p, "node_id", None) or getattr(p, "host", "") or "")
                if not pid:
                    continue
                by_key[pid] = {
                    **by_key.get(pid, {}),
                    "proxy_id": pid,
                    "node_id": str(getattr(p, "node_id", pid) or pid),
                    "host": str(getattr(p, "host", "") or by_key.get(pid, {}).get("host", "")),
                    "port": int(getattr(p, "port", 6053) or 6053),
                    "connected": bool(getattr(p, "connected", False)),
                    "source": "mesh_pool",
                }

    for entry_id, title, nid, host, port, mac in _iter_ha_esphome_entries(hass):
        if not nid or nid in by_key:
            continue
        by_key[nid] = {
            "proxy_id": nid,
            "node_id": nid,
            "name": title or nid,
            "host": host,
            "port": port,
            "mac": mac,
            "ha_entry_id": entry_id,
            "source": "ha_esphome",
        }

    return list(by_key.values())
async def _handle_esphome_proxy_or_mesh(
    hass: HomeAssistant,
    connection: Any,
    msg: dict,
    rt: Any,
    action: str,
) -> bool:
    """Handle proxy CRUD/testing and BLE Mesh pool maintenance actions."""
    from ..ecosystems.config import _clean_host

    raw_cfg = msg.get("config") or {}
    pool, mesh_tr = _find_mesh_pool_and_transport(rt)

    if action == "scan_proxies":
        if (scan_fn := _first_callable(pool, "scan_proxies", "async_scan_proxies")) is not None:
            try:
                await maybe_await(scan_fn())
            except Exception as err:
                _LOG.debug("mesh_pool scan_proxies skipped: %s", err)
        proxies = _collect_proxies(hass, rt)
        connection.send_result(msg["id"], {"ok": True, "proxies": proxies, "count": len(proxies)})
        return True

    if action in ("add_proxy", "update_proxy", "enable_proxy", "remove_proxy"):
        esp_opt = dict(rt.option("esphome") or {})
        proxies_cfg = [dict(p) for p in (esp_opt.get("proxies") or ()) if isinstance(p, dict)]
        try:
            host, port = _parse_esphome_host_port(
                msg,
                raw_cfg,
                "proxy host",
                allow_empty_host=(action in ("update_proxy", "enable_proxy", "remove_proxy")),
            )
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_args", _scrub_err_msg(err))
            return True
        pid = str(
            msg.get("proxy_id")
            or raw_cfg.get("proxy_id")
            or msg.get("node_id")
            or raw_cfg.get("node_id")
            or host
        ).strip()
        enable_hit: dict[str, Any] | None = None
        if action == "enable_proxy" and pid:
            enable_hit = next(
                (p for p in _collect_proxies(hass, rt) if p.get("proxy_id") == pid or p.get("node_id") == pid),
                None,
            )
            if enable_hit is not None and not host:
                host = str(enable_hit.get("host") or "").strip()
                port = int(enable_hit.get("port") or port or 6053)

        if action == "remove_proxy":
            if not pid and not host:
                connection.send_error(msg["id"], "invalid_args", "proxy_id or host is required")
                return True
            next_proxies = [
                p
                for p in proxies_cfg
                if str(p.get("proxy_id") or p.get("node_id") or p.get("host") or "") != pid
                and (not host or str(p.get("host") or "") != host)
            ]
            if len(next_proxies) != len(proxies_cfg):
                esp_opt["proxies"] = next_proxies
                update_entry_options(hass, rt.entry, esphome=esp_opt)
            if (rm_fn := _first_callable(pool, "remove_proxy", "async_remove_proxy")) is not None:
                with_id = pid or host
                try:
                    await maybe_await(rm_fn(with_id))
                except Exception as err:
                    _LOG.debug("mesh_pool remove_proxy skipped: %s", err)
            connection.send_result(
                msg["id"],
                {"ok": True, "removed": pid or host, "proxies": [_redact_proxy_row(p) for p in next_proxies]},
            )
            return True

        if not pid:
            connection.send_error(msg["id"], "invalid_args", "proxy_id or host is required")
            return True

        existing = next(
            (
                p
                for p in proxies_cfg
                if str(p.get("proxy_id") or p.get("node_id") or p.get("host") or "") == pid
                or (host and str(p.get("host") or "") == host)
            ),
            None,
        )
        if action == "update_proxy" and existing is None:
            connection.send_error(msg["id"], "not_found", f"unknown proxy {pid}")
            return True

        row = dict(existing or {})
        row["proxy_id"] = pid
        row["node_id"] = str(msg.get("node_id") or raw_cfg.get("node_id") or row.get("node_id") or pid)
        if host:
            row["host"] = host
        row["port"] = port
        row["enabled"] = True
        name_val = str(msg.get("friendly_name") or msg.get("name") or raw_cfg.get("name") or row.get("name") or pid)
        row["name"] = name_val
        mac_val = str(
            msg.get("mac")
            or raw_cfg.get("mac")
            or row.get("mac")
            or (enable_hit.get("mac") if enable_hit is not None else "")
            or ""
        ).strip().upper()
        if mac_val:
            row["mac"] = mac_val
        _apply_esphome_secrets(row, msg, raw_cfg)
        if action == "enable_proxy" and (not row.get("noise_psk") or not row.get("password")):
            for sk, sv in _ha_esphome_secrets_for(hass, pid, row.get("host", host)).items():
                row.setdefault(sk, sv)
        if existing is None:
            proxies_cfg.append(row)
        else:
            existing.update(row)
        esp_opt["proxies"] = proxies_cfg
        update_entry_options(hass, rt.entry, esphome=esp_opt)
        ensure_fn = getattr(rt, "async_ensure_esphome_mesh_ready", None)
        if callable(ensure_fn):
            try:
                await ensure_fn(sync_keys=True, replay_bt=True)
            except Exception as err:
                _LOG.debug("ensure esphome mesh ready on %s skipped: %s", action, err)
        _ensure_mesh_pool_attached(rt)

        pool, mesh_tr = _find_mesh_pool_and_transport(rt)
        pool_fn = (
            _first_callable(pool, "add_proxy", "async_add_proxy")
            if action in ("add_proxy", "enable_proxy")
            else _first_callable(pool, "update_proxy", "async_update_proxy")
        )
        if pool_fn is not None:
            try:
                await maybe_await(pool_fn(dict(row)))
            except Exception as err:
                _LOG.debug("mesh_pool %s skipped: %s", action, err)
        if action == "enable_proxy" and pool is not None and not getattr(pool, "connected", False):
            start_fn = _first_callable(pool, "start", "async_start")
            if start_fn is not None:
                try:
                    await maybe_await(start_fn())
                except Exception as err:
                    _LOG.debug("mesh_pool start skipped: %s", err)

        from ..ecosystems.payload import _mesh_pool_status

        connection.send_result(
            msg["id"],
            {
                "ok": True,
                "proxy": _redact_proxy_row(row),
                "proxies": _collect_proxies(hass, rt),
                "mesh_pool": _mesh_pool_status(hass, runtime=rt),
            },
        )
        return True

    if action == "test_proxy":
        from unihome.net.engine import tcp_probe

        host_raw = msg.get("host") or raw_cfg.get("host") or ""
        port = msg.get("port") if msg.get("port") is not None else raw_cfg.get("port", 6053)
        pid = str(msg.get("proxy_id") or msg.get("node_id") or raw_cfg.get("proxy_id") or "").strip()
        if not str(host_raw).strip() and pid:
            hit = next((p for p in _collect_proxies(hass, rt) if p["proxy_id"] == pid), None)
            if hit is not None:
                host_raw = hit.get("host") or ""
                port = hit.get("port") or port
        try:
            host = _clean_host(host_raw, "proxy host")
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_args", _scrub_err_msg(err))
            return True
        if not host:
            connection.send_error(msg["id"], "invalid_args", "host or known proxy_id is required")
            return True
        if not _is_valid_port(port):
            connection.send_error(msg["id"], "invalid_args", "port must be 1..65535")
            return True
        if (test_fn := _first_callable(pool, "test_proxy", "async_test_proxy")) is not None:
            try:
                res = await maybe_await(test_fn(host, int(port)))
                if isinstance(res, dict):
                    connection.send_result(msg["id"], {"ok": bool(res.get("reachable", True)), **res})
                    return True
            except Exception as err:
                _LOG.debug("mesh_pool test_proxy fallback: %s", err)
        rtt = await tcp_probe(host, int(port), timeout=2.0)
        connection.send_result(
            msg["id"],
            {
                "ok": rtt is not None,
                "reachable": rtt is not None,
                "host": host,
                "port": int(port),
                "rtt_ms": round(float(rtt), 1) if rtt is not None else None,
            },
        )
        return True

    if action == "mesh_sync_keys":
        key_count = 0
        cloud_synced = False
        sync_reason = ""
        acct = getattr(rt, "account", None)
        sync_fn = getattr(acct, "async_sync_ble_mesh_keys", None)
        if callable(sync_fn):
            try:
                res = await sync_fn()
                if isinstance(res, dict):
                    cloud_synced = bool(res.get("ok"))
                    key_count = int(res.get("count") or 0)
                    sync_reason = str(res.get("reason") or "")
            except Exception as err:
                _LOG.debug("cloud mesh key sync skipped: %s", err)
        ensured_sync = False
        ensure_fn = getattr(rt, "async_ensure_esphome_mesh_ready", None)
        if callable(ensure_fn):
            try:
                pool, mesh_tr = await ensure_fn(sync_keys=True, replay_bt=True)
                ensured_sync = mesh_tr is not None
            except Exception as err:
                _LOG.debug("ensure esphome mesh ready failed: %s", err)
        targets: list[Any] = []
        if mesh_tr is not None and not ensured_sync:
            targets.append(mesh_tr)
        if pool is not None and pool is not mesh_tr:
            targets.append(pool)
        pool_synced = bool(ensured_sync)
        for target in targets:
            if (fn := _first_callable(target, "sync_keys", "async_sync_keys", "refresh_keys")) is not None:
                try:
                    await maybe_await(fn())
                    pool_synced = True
                except Exception as err:
                    _LOG.debug("mesh_sync_keys %s skipped: %s", type(target).__name__, err)
        from ..ecosystems.payload import _mesh_pool_status

        status_snap = _mesh_pool_status(hass, runtime=rt)
        keys_ready = bool(status_snap.get("keys_ready"))
        acct_data = getattr(acct, "data", None)
        auth_style = str(
            (acct_data.get("auth_style") if isinstance(acct_data, Mapping) else "")
            or getattr(getattr(acct, "api", None), "style", "")
            or ""
        ).lower()
        reason = ""
        if not keys_ready:
            has_stored_mesh_keys = False
            bmk_fn = getattr(acct, "ble_mesh_keys", None) if acct is not None else None
            if callable(bmk_fn):
                try:
                    has_stored_mesh_keys = any(
                        isinstance(v, Mapping) and v.get("net_key") and v.get("app_key")
                        for v in (bmk_fn() or {}).values()
                    )
                except Exception:
                    has_stored_mesh_keys = False
            if sync_reason:
                reason = sync_reason
            elif acct is None or getattr(acct, "api", None) is None:
                reason = "not_logged_in"
            elif auth_style == "oauth":
                reason = "oauth_requires_qr"
            elif mesh_tr is None and has_stored_mesh_keys:
                reason = "transport_disabled"
            else:
                reason = "no_mesh_keys"
        connection.send_result(
            msg["id"],
            {
                "ok": True,
                "cloud_synced": cloud_synced,
                "pool_synced": pool_synced,
                "key_count": key_count,
                "keys_ready": keys_ready,
                "reason": reason,
                "auth_style": auth_style,
                "mesh_device_count": int(status_snap.get("mesh_device_count") or 0),
                "channel": str(status_snap.get("channel") or "passive"),
                "connected": bool(status_snap.get("connected")),
                "candidate_count": int(status_snap.get("candidate_count") or 0),
                "nearby_1828_count": int(status_snap.get("nearby_1828_count") or 0),
                "mesh_pool": status_snap,
            },
        )
        return True

    if action in ("ble_discover_join", "ble_discover"):
        try:
            fn = getattr(rt, "async_discover_and_join_ble_mesh", None)
            res = await fn(force=True) if callable(fn) else {
                "ok": True,
                "cloud_synced": False,
                "joined_count": 0,
                "joined_dids": [],
                "updated_keys": 0,
                "assigned_rooms": 0,
                "candidates": [],
            }
            connection.send_result(msg["id"], {"ok": True, **(res if isinstance(res, dict) else {})})
        except Exception as err:
            _fail(connection, msg, err)
        return True

    if action == "ble_self_heal":
        try:
            connection.send_result(msg["id"], await _ble_self_heal_result(rt))
        except Exception as err:
            _fail(connection, msg, err)
        return True

    if action == "mesh_rotate_addr":
        fn = _first_callable(pool or mesh_tr, "rotate_src_addr", "rotate_addr", "async_rotate_src_addr", "async_rotate_addr")
        if fn is None:
            connection.send_result(msg["id"], {"ok": True, "rotated": False, "reason": "mesh_pool_unavailable"})
            return True
        res = await maybe_await(fn())
        out = dict(res) if isinstance(res, dict) else {"result": res}
        connection.send_result(msg["id"], {"ok": True, "rotated": True, **out})
        return True

    if action == "mesh_reconnect_gatt":
        fn = _first_callable(pool or mesh_tr, "reconnect_gatt", "async_reconnect_gatt", "reconnect")
        if fn is None:
            connection.send_result(msg["id"], {"ok": True, "reconnected": False, "reason": "mesh_pool_unavailable"})
            return True
        kw: dict[str, Any] = {}
        did = str(msg.get("did") or raw_cfg.get("did") or "").strip()
        mac = str(msg.get("mac") or raw_cfg.get("mac") or "").strip()
        if did and accepts_kw(fn, "did"):
            kw["did"] = did
        if mac and accepts_kw(fn, "mac"):
            kw["mac"] = mac
        res = await maybe_await(fn(**kw))
        out = dict(res) if isinstance(res, dict) else {"result": res}
        connection.send_result(msg["id"], {"ok": True, "reconnected": True, **out})
        return True

    if action in ("probe_router_ble", "save_router_ble", "remove_router_ble", "restore_router_ble"):
        return await _handle_router_ble_action(hass, connection, msg, rt, action)

    return False
