from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mesh_self_heal' == '__init__' else _il.import_module('.mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MeshResetSelfHealerSplitMixin2:
    __slots__ = ()

    def known_ble_macs(self) -> frozenset[str]:
        """Return cached colon-normalized MACs for known BLE/Mesh devices."""
        rt = self.runtime
        hub_devs = getattr(getattr(rt, "hub", None), "devices", None)
        acct = getattr(rt, "account", None)
        acct_data = getattr(acct, "data", None) if acct is not None else None
        raw_devs = acct_data.get("devices") if isinstance(acct_data, Mapping) else None

        use_raw = bool(raw_devs)
        hub_fp = (
            (id(hub_devs), len(hub_devs), next(reversed(hub_devs), None) if hub_devs else None)
            if isinstance(hub_devs, Mapping)
            else None
        )
        if use_raw:
            first_did = raw_devs[0].get("did") if isinstance(raw_devs[0], Mapping) else None
            last_did = raw_devs[-1].get("did") if isinstance(raw_devs[-1], Mapping) else None
            fp = (hub_fp, (id(raw_devs), len(raw_devs), first_did, last_did))
            if self._known_macs_fp == fp and self._known_macs_cache is not None:
                return self._known_macs_cache
        else:
            fp = None

        macs: set[str] = set()

        def _add_objs(objs: Iterable[Any]) -> None:
            for info in objs:
                if is_ble_or_mesh_device(info):
                    if mac := _util.norm_mac_colon(getattr(info, "mac", "") or ""):
                        macs.add(mac)

        if isinstance(hub_devs, Mapping):
            _add_objs(hub_devs.values())
        if use_raw:
            for row in raw_devs:
                if isinstance(row, Mapping) and is_ble_or_mesh_device(row):
                    if mac := _util.norm_mac_colon(str(row.get("mac") or "")):
                        macs.add(mac)
        elif acct is not None and callable(getattr(acct, "devices", None)):
            _add_objs(acct.devices() or ())

        res = frozenset(macs)
        if fp is not None:
            self._known_macs_fp = fp
            self._known_macs_cache = res
        else:
            self._known_macs_fp = None
            self._known_macs_cache = None
        return res
    def is_known_mac(self, norm_mac: str) -> bool:
        """Return True when *norm_mac* matches a known BLE/Mesh device."""
        if not norm_mac:
            return False
        macs = self.known_ble_macs()
        if norm_mac in macs or norm_mac in self._snapshots:
            return True
        canon = _util.norm_mac_colon(norm_mac)
        return bool(canon) and (canon in macs or canon in self._snapshots)
    def history_list(self) -> list[dict[str, Any]]:
        """Return recent self-heal recovery records (newest first)."""
        return list(reversed(self._history))
    def _entity_suffix(self, ent_entry: Any, did: str) -> str:
        uid = str(getattr(ent_entry, "unique_id", "") or "")
        for prefix in _did_prefixes(did):
            if uid.startswith(prefix):
                return uid[len(prefix):]
        return uid or str(getattr(ent_entry, "entity_id", "") or "")
    def refresh_known_snapshots(self) -> dict[str, KnownDeviceSnapshot]:
        """Snapshot all known BLE/Mesh devices keyed by normalized MAC address."""
        from ..runtime import find_switch_flex_prop, room_of

        rt = self.runtime
        dev_reg, area_reg, ent_reg, er_mod = _ha_registries(getattr(rt, "hass", None))
        snaps: dict[str, KnownDeviceSnapshot] = dict(self._snapshots)
        candidates = self._iter_known_objs()
        acct = getattr(rt, "account", None)
        acct_rows_by_did: dict[str, Mapping[str, Any]] = {}
        acct_bindkeys: Mapping[str, Any] = {}
        acct_mesh_keys: Mapping[str, Any] = {}
        if acct is not None:
            acct_data = getattr(acct, "data", None)
            if isinstance(acct_data, Mapping):
                for row in acct_data.get("devices") or ():
                    if isinstance(row, Mapping) and (rdid := str(row.get("did") or "")):
                        acct_rows_by_did.setdefault(rdid, row)
                if isinstance(acct_data.get("bindkeys"), Mapping):
                    acct_bindkeys = acct_data["bindkeys"]
                if isinstance(acct_data.get("ble_mesh_keys"), Mapping):
                    acct_mesh_keys = acct_data["ble_mesh_keys"]
            if callable(getattr(acct, "ble_bindkeys", None)):
                bks = acct.ble_bindkeys()
                if isinstance(bks, Mapping):
                    acct_bindkeys = bks
            if callable(getattr(acct, "ble_mesh_keys", None)):
                mks = acct.ble_mesh_keys()
                if isinstance(mks, Mapping):
                    acct_mesh_keys = mks

        auto_flex = bool(rt.option("auto_enable_switch_flex_mode", False)) if callable(getattr(rt, "option", None)) else False
        lookup_ha_dev = getattr(rt, "_lookup_ha_device", None)

        for info in candidates:
            if not is_ble_or_mesh_device(info):
                continue
            did = str(getattr(info, "did", "") or "")
            mac = _util.norm_mac_colon(getattr(info, "mac", "") or "")
            if not mac:
                continue
            prev = snaps.get(mac)
            if mac in self._pending_reset_macs and prev is not None:
                continue
            model = str(getattr(info, "model", "") or "")
            name = str(getattr(info, "name", "") or did).strip() or did
            extra = getattr(info, "extra", None)
            home = str(extra.get("home") or "") if isinstance(extra, Mapping) else ""
            home_id = str(extra.get("home_id") or "") if isinstance(extra, Mapping) else ""
            room = room_of(info) or ""
            room_id = str(extra.get("room_id") or "") if isinstance(extra, Mapping) else ""
            subclass_id = _coerce_subclass_id(extra.get("subclass_id")) if isinstance(extra, Mapping) else None
            if (subclass_id is None or not home_id or not room_id) and did in acct_rows_by_did:
                row = acct_rows_by_did[did]
                if subclass_id is None:
                    subclass_id = _coerce_subclass_id(row.get("subclass_id"))
                if not home_id and row.get("home_id"):
                    home_id = str(row.get("home_id") or "")
                if not room_id and row.get("room_id"):
                    room_id = str(row.get("room_id") or "")

            had_user_name = False
            entity_map: dict[tuple[str, str], str] = {}
            if dev_reg is not None and callable(lookup_ha_dev):
                ha_dev = lookup_ha_dev(dev_reg, did)
                if ha_dev is not None:
                    if getattr(ha_dev, "name_by_user", None):
                        user_name = str(ha_dev.name_by_user).strip()
                        if user_name:
                            name = user_name
                            had_user_name = True
                    if area_reg is not None and getattr(ha_dev, "area_id", None):
                        area = area_reg.async_get_area(ha_dev.area_id)
                        if area is not None and getattr(area, "name", None):
                            room = str(area.name).strip() or room
                    if ent_reg is not None and er_mod is not None:
                        with contextlib.suppress(Exception):
                            for e in er_mod.async_entries_for_device(ent_reg, ha_dev.id, include_disabled_entities=True):
                                entity_map[(str(e.domain), self._entity_suffix(e, did))] = str(e.entity_id)

            spec = rt.hub.spec_for(did) if hasattr(rt.hub, "spec_for") else None
            val_fn = getattr(rt, "value", None)
            had_flex_on = auto_flex
            flex_hit = find_switch_flex_prop(spec, model)
            if flex_hit is not None and callable(val_fn):
                cur_flex = val_fn(did, flex_hit[0], flex_hit[1])
                if cur_flex is not None:
                    had_flex_on = _is_flex_currently_on(cur_flex, flex_hit[2]) or auto_flex
            power_prop = _find_default_power_prop(
                spec,
                (lambda s, p, _fn=val_fn, _d=did: _fn(_d, s, p))
                if callable(val_fn)
                else (lambda _s, _p: None),
            )
            old_tok, old_bk, old_mesh_fp = _cred_snapshot(
                acct,
                did,
                info,
                dev_rows=acct_rows_by_did,
                bindkeys=acct_bindkeys,
                mesh_keys=acct_mesh_keys,
            )
            if prev is not None and prev.old_did == did:
                had_flex_on = had_flex_on or prev.had_flex_on
                had_user_name = had_user_name or prev.had_user_name
                power_prop = power_prop or prev.power_on_prop
                if not room and prev.room:
                    room = prev.room
                if not home_id and prev.home_id:
                    home_id = prev.home_id
                if not room_id and prev.room_id:
                    room_id = prev.room_id
                if not entity_map and prev.entity_map:
                    entity_map = prev.entity_map
                old_tok = old_tok or _hash_cred(prev.old_token)
                old_bk = old_bk or _hash_cred(prev.old_bindkey)
                old_mesh_fp = old_mesh_fp or _normalize_legacy_mesh_fp(prev.old_mesh_key_fp)
                if subclass_id is None:
                    subclass_id = prev.subclass_id
            snaps[mac] = KnownDeviceSnapshot(
                old_did=did,
                mac=mac,
                model=model,
                name=name,
                room=room,
                home=home,
                had_flex_on=had_flex_on,
                had_user_name=had_user_name,
                power_on_prop=power_prop,
                entity_map=entity_map,
                old_token=old_tok,
                old_bindkey=old_bk,
                old_mesh_key_fp=old_mesh_fp,
                detected_ts=prev.detected_ts if prev is not None else 0.0,
                home_id=home_id,
                room_id=room_id,
                subclass_id=subclass_id,
            )
        self._snapshots = snaps
        return snaps
    def _candidate_gateways(self) -> list[tuple[str, str, str, str]]:
        """Return ``[(did, name, ip, token), ...]`` for online Xiaomi BLE Mesh gateways."""
        rt = self.runtime
        now = time.monotonic()
        if self._neg_cache:
            for expired_did in [k for k, until in self._neg_cache.items() if until <= now]:
                self._neg_cache.pop(expired_did, None)
        by_did: dict[str, tuple[str, str, str, str]] = {}

        def _consider(raw_obj: Any) -> None:
            g = raw_obj.get if isinstance(raw_obj, Mapping) else (lambda k, d=None: getattr(raw_obj, k, d))
            did = str(g("did") or "")
            model = str(g("model") or "")
            if not did or did in by_did or not _looks_like_mesh_gateway(model) or self._neg_cache.get(did, 0.0) > now:
                return
            name = str(g("name") or did)
            ip = _valid_ipv4(g("localip") or g("ip"))
            token = _valid_token(g("token"))
            if ip and token:
                by_did[did] = (did, name, ip, token)

        for info in getattr(rt.hub, "devices", {}).values():
            _consider(info)
        acct = getattr(rt, "account", None)
        if acct is not None:
            acct_data = getattr(acct, "data", None)
            raw_devs = acct_data.get("devices") if isinstance(acct_data, Mapping) else None
            if raw_devs:
                for raw in raw_devs:
                    _consider(raw)
            elif callable(getattr(acct, "devices", None)):
                for info in acct.devices() or ():
                    _consider(info)
        return list(by_did.values())
    async def async_scan_gateways(self) -> dict[str, list[GatewayScanHit]]:
        """Poll ``miIO.miot_scan_device`` across LAN BLE Mesh gateways."""
        gateways = self._candidate_gateways()
        if not gateways:
            return {}
        sem = asyncio.Semaphore(4)
        hits_by_mac: dict[str, list[GatewayScanHit]] = {}

        async def _scan_one(did: str, name: str, ip: str, token: str) -> None:
            try:
                async with sem:
                    reply = await self._rpc_fn(
                        ip,
                        token,
                        "miIO.miot_scan_device",
                        {"connect_type": 16, "rssi_threshold": -95, "time_offset": 180, "limit_num": 16},
                        1.6,
                    )
            except Exception:
                _LOG.debug("gateway scan failed for %s (%s)", name, did, exc_info=True)
                return
            if not isinstance(reply, Mapping):
                return
            if _is_unsupported_rpc_error(reply):
                self._neg_cache[did] = time.monotonic() + _NEG_CACHE_TTL_S
                return
            rows = reply.get("result")
            if not isinstance(rows, list):
                return
            for r in rows:
                if not isinstance(r, Mapping):
                    continue
                raw_mac = str(r.get("mac") or "").strip()
                norm_mac = _util.norm_mac_colon(raw_mac)
                scan_did = str(r.get("did") or "").strip()
                try:
                    raw_pdid = r.get("pdid")
                    pdid = int(raw_pdid) if raw_pdid is not None and raw_pdid != "" else 0
                except (TypeError, ValueError):
                    pdid = 0
                if not norm_mac or not scan_did:
                    continue
                try:
                    raw_rssi = r.get("rssi")
                    rssi = int(raw_rssi) if raw_rssi is not None and raw_rssi != "" else -75
                except (TypeError, ValueError):
                    rssi = -75
                hits_by_mac.setdefault(norm_mac, []).append(
                    GatewayScanHit(
                        gw_did=did,
                        gw_name=name,
                        gw_ip=ip,
                        gw_token=token,
                        scan_did=scan_did,
                        pdid=pdid,
                        raw_mac=raw_mac,
                        norm_mac=norm_mac,
                        rssi=rssi,
                    )
                )

        await asyncio.gather(
            *(_scan_one(d, n, ip, tok) for d, n, ip, tok in gateways),
            return_exceptions=True,
        )
        for lst in hits_by_mac.values():
            lst.sort(key=lambda h: h.rssi, reverse=True)
        return hits_by_mac
    async def _provision_via_best_gateway(self, hits: list[GatewayScanHit]) -> GatewayScanHit | None:
        for hit in hits[:2]:
            reply = await self._rpc_fn(
                hit.gw_ip,
                hit.gw_token,
                "miIO.miot_bind_device",
                {
                    "connect_type": 16,
                    "list": [{"did": hit.scan_did, "mac": hit.raw_mac, "pdid": hit.pdid}],
                },
                3.0,
            )
            if "error" in reply:
                _LOG.debug(
                    "miIO.miot_bind_device via %s failed for %s: %s",
                    hit.gw_name,
                    hit.norm_mac,
                    reply.get("error"),
                )
                continue
            res = reply.get("result")
            unknown_dev = res.get("unknown_dev") if isinstance(res, Mapping) else None
            if isinstance(unknown_dev, list) and hit.scan_did in [str(x) for x in unknown_dev]:
                continue
            return hit
        return None
    def _set_pending_state(self, mac: str, *, stage: str = "", target_did: str = "", last_error: str = "") -> None:
        rec = self._pending_reset_macs.get(mac)
        if not isinstance(rec, dict):
            return
        if stage:
            rec["stage"] = stage
        if target_did:
            rec["target_did"] = target_did
        rec["last_error"] = last_error
    async def _refresh_and_find_did(
        self,
        snap: KnownDeviceSnapshot,
        *,
        extra_dids: Iterable[str] = (),
    ) -> tuple[str, Any | None]:
        rt = self.runtime
        acct = getattr(rt, "account", None)
        inc_fn = getattr(acct, "async_refresh_devices_incremental", None) if acct is not None else None
        if acct is None or not callable(inc_fn):
            return "", None

        refresh_dids = [d for d in dict.fromkeys((snap.old_did, *(str(x) for x in extra_dids))) if d]
        delays = self._poll_delays or (5.0, 6.0, 7.0, 8.0)
        for wait_s in delays:
            if getattr(rt, "_stopped", False):
                break
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            sync_res = await _call_incremental_refresh(inc_fn, refresh_dids)
            matched = None
            for d in acct.devices() or ():
                if _util.norm_mac_colon(getattr(d, "mac", "") or "") == snap.mac:
                    matched = d
                    break
            if matched is None:
                continue
            cand_did = str(getattr(matched, "did", "") or "")
            if self._has_target_join_evidence(
                snap,
                cand_did,
                matched,
                (sync_res or {}).get("added_dids") or (),
                (sync_res or {}).get("updated_key_dids") or (),
            ):
                return cand_did, matched
        return "", None
    def _has_fresh_registered_evidence(self, mac: str) -> bool:
        ble = getattr(getattr(self.runtime, "stack", None), "ble", None)
        fn = getattr(ble, "has_fresh_registered", None) if ble is not None else None
        if callable(fn):
            with contextlib.suppress(Exception):
                return bool(fn(mac))
        return False
    def _resolve_mesh_v1_params(self, snap: KnownDeviceSnapshot) -> tuple[bytes, int, int, bytes, int, int]:
        rt = self.runtime
        acct = getattr(rt, "account", None)
        bmk_fn = getattr(acct, "ble_mesh_keys", None) if acct is not None else None
        bmk: Mapping[str, Any] = (bmk_fn() if callable(bmk_fn) else None) or {}
        did_home: dict[str, str] = {}
        all_homes: set[str] = set()
        if acct is not None and callable(getattr(acct, "devices", None)):
            for dev in acct.devices() or ():
                ddid = str(getattr(dev, "did", "") or "")
                extra = getattr(dev, "extra", None)
                dhome = str(
                    getattr(dev, "home", "")
                    or (extra.get("home") if isinstance(extra, Mapping) else "")
                    or ""
                ).strip()
                if ddid:
                    did_home[ddid] = dhome
                if dhome:
                    all_homes.add(dhome)

        target_row = bmk.get(snap.old_did) if isinstance(bmk.get(snap.old_did), Mapping) else None
        if target_row is None:
            for row in bmk.values():
                if isinstance(row, Mapping) and _util.norm_mac_colon(str(row.get("mac") or "")) == snap.mac:
                    target_row = row
                    break

        snap_home = str(snap.home or did_home.get(snap.old_did) or "").strip()
        rows_to_scan: list[Mapping[str, Any]] = []
        if target_row is not None:
            rows_to_scan.append(target_row)
        for rdid, r in bmk.items():
            if not isinstance(r, Mapping) or r is target_row:
                continue
            rhome = did_home.get(str(rdid), "")
            if snap_home:
                if rhome and rhome != snap_home:
                    continue
                if not rhome and len(all_homes) > 1:
                    continue
            elif len(all_homes) > 1:
                continue
            rows_to_scan.append(r)

        net_key = app_key = b""
        nk_idx = ak_idx = iv_index = pdid = 0
        iv_found = False
        for row in rows_to_scan:
            if not net_key:
                nk, nidx, _ = _parse_key_hex_and_idx(row.get("net_key"), 0)
                if nk:
                    net_key, nk_idx = nk, nidx
            if not app_key:
                ak, aidx, bind_idx = _parse_key_hex_and_idx(row.get("app_key"), 0)
                if ak:
                    app_key, ak_idx = ak, aidx
                    if bind_idx is not None and not net_key:
                        nk_idx = bind_idx
            if not iv_found and row.get("iv_index") is not None:
                with contextlib.suppress(TypeError, ValueError):
                    iv_index = int(row["iv_index"]) & 0xFFFFFFFF
                    iv_found = True

        pool, _ = find_mesh_pool_and_transport(rt)
        state = getattr(pool, "state", None)
        allow_pool_fallback = len(all_homes) <= 1
        if state is not None and allow_pool_fallback:
            if not net_key and isinstance(getattr(state, "net_key", None), (bytes, bytearray)):
                if len(state.net_key) == 16:
                    net_key = bytes(state.net_key)
            if not app_key and isinstance(getattr(state, "app_key", None), (bytes, bytearray)):
                if len(state.app_key) == 16:
                    app_key = bytes(state.app_key)
            if not iv_found:
                raw_iv = getattr(state, "tx_iv_index", None)
                if raw_iv is None:
                    raw_iv = getattr(state, "iv_index", None)
                if isinstance(raw_iv, int) and not isinstance(raw_iv, bool):
                    iv_index = raw_iv & 0xFFFFFFFF

        if target_row is not None:
            with contextlib.suppress(TypeError, ValueError):
                pdid = int(target_row.get("pdid") or 0)
        if pdid <= 0:
            cands_fn = getattr(rt, "ble_discovered_candidates", None)
            if callable(cands_fn):
                with contextlib.suppress(Exception):
                    for cand in cands_fn() or ():
                        if (
                            isinstance(cand, Mapping)
                            and _util.norm_mac_colon(str(cand.get("mac") or "")) == snap.mac
                        ):
                            pdid = int(cand.get("product_id") or cand.get("pdid") or 0)
                            if pdid > 0:
                                break
        if pdid <= 0 and acct is not None and callable(getattr(acct, "devices", None)):
            for dev in acct.devices() or ():
                if str(getattr(dev, "did", "") or "") == snap.old_did or (
                    _util.norm_mac_colon(getattr(dev, "mac", "") or "") == snap.mac
                ):
                    raw_dev = getattr(dev, "raw", None)
                    cand_pdid = getattr(dev, "pdid", None) or (
                        raw_dev.get("pdid") if isinstance(raw_dev, Mapping) else 0
                    )
                    with contextlib.suppress(TypeError, ValueError):
                        pdid = int(cand_pdid or 0)
                    if pdid > 0:
                        break
        return net_key, nk_idx, iv_index, app_key, ak_idx, pdid
    def _iter_router_rpc_configs(self, *, preferred_room: str = "") -> list[tuple[str, dict[str, Any]]]:
        rt = self.runtime
        opt_fn = getattr(rt, "option", None)
        if not callable(opt_fn):
            return []
        default_kh = str(getattr(getattr(rt, "router_ble", None), "_known_hosts", "") or "")
        out: list[tuple[str, dict[str, Any]]] = []
        seen: set[tuple[str, int]] = set()

        def _append(label: str, row: Any, *, gate_key: str) -> None:
            if not isinstance(row, Mapping):
                return
            if gate_key == "control_enabled":
                if not bool(row.get("control_enabled", True)):
                    return
            elif not bool(row.get("enabled", True)):
                return
            host = str(row.get("host") or row.get("ssh_host") or "").strip()
            if not host:
                return
            try:
                port = int(row.get("port") or row.get("ssh_port") or 22)
            except (TypeError, ValueError):
                port = 22
            if (host, port) in seen:
                return
            seen.add((host, port))
            cfg = dict(row)
            if default_kh and not cfg.get("known_hosts"):
                cfg["known_hosts"] = default_kh
            out.append((label or host, cfg))

        proxies = opt_fn("ble_ssh_proxies")
        if isinstance(proxies, Iterable) and not isinstance(proxies, (str, bytes, Mapping)):
            for row in proxies:
                if isinstance(row, Mapping):
                    label = str(row.get("name") or row.get("proxy_id") or row.get("host") or "")
                    _append(label, row, gate_key="control_enabled")
        cssh = opt_fn("central_ssh")
        if isinstance(cssh, Mapping):
            raw_cssh = cssh.get("central_ssh") if "central_ssh" in cssh else cssh
            if isinstance(raw_cssh, Mapping) and bool(raw_cssh.get("enabled", False)):
                _append("central_ssh", raw_cssh, gate_key="enabled")
        want_room = str(preferred_room or "").strip().lower()
        if want_room and len(out) > 1:
            out.sort(
                key=lambda item: 0
                if str(item[1].get("room") or item[1].get("area") or "").strip().lower() == want_room
                else 1
            )
        return out
