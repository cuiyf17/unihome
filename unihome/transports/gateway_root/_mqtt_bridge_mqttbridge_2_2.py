# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_bridge' == '__init__' else _il.import_module('.mqtt_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MqttBridgeSplitMixin2:
    __slots__ = ()

    def _scan_zigbee_meta_and_status(
        self, raw: dict[str, Any], raw_did: str | None, cmd: Any
    ) -> bool:
        """Record Zigbee pairing metadata and handle 8.0.2102 status in one pass.

        Returns True when *raw_did* was marked offline and report decoding should stop.
        """
        is_pair_cmd = cmd in ("pair", "join", "add")

        def _apply_meta(obj: dict[str, Any]) -> None:
            if not (is_pair_cmd or "template_id" in obj or "model" in obj or "pdid" in obj):
                return
            did = obj.get("did") if isinstance(obj.get("did"), str) and obj.get("did") else raw_did
            if not isinstance(did, str) or not did or did in self._excluded:
                return
            self._touch(did)
            dev = self.devices.get(did)
            if dev is None:
                return
            model_val = obj.get("model")
            if isinstance(model_val, str) and model_val.strip() and not dev.model:
                dev.model = model_val.strip()
            tpl = obj.get("template_id")
            if tpl is None or (isinstance(tpl, str) and not tpl.strip()):
                return
            if is_strict_int(tpl):
                dev.extra["template_id"] = tpl
            elif isinstance(tpl, str):
                s = tpl.strip()
                if s.isascii() and s.isdigit() and len(s) <= 20:
                    dev.extra["template_id"] = int(s)
                else:
                    dev.extra["template_id"] = s

        _apply_meta(raw)
        data_sub = raw.get("data")
        if isinstance(data_sub, dict):
            _apply_meta(data_sub)
        check_status = isinstance(raw_did, str) and bool(raw_did)
        offline = False
        for k in ("params", "results", "res_list"):
            items = raw.get(k)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                _apply_meta(item)
                if check_status and item.get("res_name") == "8.0.2102":
                    val = str(item.get("value") or "").strip().lower()
                    if val == "offline":
                        offline = True
                    elif val == "online" and raw_did not in self._excluded:
                        assert isinstance(raw_did, str)
                        self._touch(raw_did)
        if offline:
            assert isinstance(raw_did, str)
            self._mark_offline(raw_did)
            return True
        return False
    def _process_zigbee_pairing_meta(self, raw: dict[str, Any]) -> None:
        """Record Zigbee pairing metadata cleanly, tolerating empty ``template_id``."""
        self._scan_zigbee_meta_and_status(raw, None, raw.get("cmd"))
    def _apply_parsed_zigbee_meta(self, did: str, model_val: Any, tpl: Any) -> None:
        if not did or did in self._excluded:
            return
        self._touch(did)
        dev = self.devices.get(did)
        if dev is None:
            return
        if isinstance(model_val, str) and model_val.strip() and not dev.model:
            dev.model = model_val.strip()
        if tpl is None or (isinstance(tpl, str) and not tpl.strip()):
            return
        if is_strict_int(tpl):
            dev.extra["template_id"] = tpl
        elif isinstance(tpl, str):
            s = tpl.strip()
            dev.extra["template_id"] = int(s) if (s.isascii() and s.isdigit() and len(s) <= 20) else s
    def _handle_zigbee_parsed_env(self, env: Mapping[str, Any]) -> None:
        cmd = env.get("cmd")
        is_pair_cmd = cmd in ("pair", "join", "add")
        top_did = env.get("top_did")
        top_model = env.get("top_model")
        top_tpl = env.get("top_template_id")
        if isinstance(top_did, str) and top_did and (is_pair_cmd or top_model is not None or top_tpl is not None):
            self._apply_parsed_zigbee_meta(top_did, top_model, top_tpl)
        for dev_entry in env.get("devices") or ():
            sub_did = dev_entry.get("did")
            if not isinstance(sub_did, str) or not sub_did:
                continue
            d_model = dev_entry.get("model")
            d_tpl = dev_entry.get("template_id")
            if is_pair_cmd or d_model is not None or d_tpl is not None:
                self._apply_parsed_zigbee_meta(sub_did, d_model, d_tpl)
            st_online = dev_entry.get("status_online")
            if st_online is False:
                self._mark_offline(sub_did)
                continue
            if st_online is True and sub_did not in self._excluded:
                self._touch(sub_did)
            if cmd not in ("report", "heartbeat", "read_rsp", "write_rsp", "event"):
                continue
            dev = self.devices.get(sub_did)
            model = (dev.model or None) if dev is not None else None
            props = (
                zigbee_conv.decode_parsed_device_props(
                    sub_did, dev_entry, res_map=self.config.res_map, model=model
                )
                if cmd in ("report", "heartbeat", "read_rsp", "write_rsp")
                else ()
            )
            events = (
                zigbee_conv.decode_parsed_device_events(
                    sub_did, dev_entry, res_map=self.config.res_map, model=model
                )
                if cmd in ("report", "event")
                else ()
            )
            self._fanout_zigbee_decoded(sub_did, cmd, dev, model, props, events)
    def _should_gate_heartbeat_prop(self, pv: PropValue) -> bool:
        gate = self._zigbee_gate
        if gate is None or pv.code != 0 or isinstance(pv.value, bool) or not isinstance(pv.value, (int, float)):
            return False
        db_cfg = _HEARTBEAT_NUMERIC_DEADBANDS.get((pv.key.siid, pv.key.piid))
        if db_cfg is None:
            return False
        now_ms = max(0, int(self.clock() * 1000.0))
        return not gate.should_emit_numeric(
            pv.key.did, pv.key.siid, pv.key.piid, float(pv.value), now_ms, db_cfg[0], db_cfg[1]
        )
    def _fanout_zigbee_decoded(
        self,
        raw_did: str | None,
        cmd: Any,
        dev: DeviceInfo | None,
        model: str | None,
        props: Iterable[PropValue],
        events: Iterable[Event],
    ) -> None:
        m_low = (model or "").strip().lower()
        has_urn = bool(dev is not None and dev.urn)
        motion_lumi = _LUMI_3_1_85
        illum_lumi = _LUMI_0_3_85
        batt_lumi = _LUMI_8_0_2008
        switch_lumi = _LUMI_13_1_85
        is_miot_motion, is_miot_magnet, is_miot_wleak, is_miot_smoke, switch_siid_map = (
            _zigbee_model_traits(m_low, has_urn) if dev is not None else (False, False, False, False, {})
        )
        rev_miot = zigbee_conv.lumi_miot_reverse_map(model) if has_urn else {}
        is_hb = cmd == "heartbeat"
        for pv in props:
            if pv.key.did in self._excluded:
                continue
            prev_wleak = self.cache.get((pv.key.did, 2, 1)) if is_miot_wleak else None
            skip_bus = is_hb and self._should_gate_heartbeat_prop(pv)
            self._emit_prop(pv, suppress_bus=skip_bus)
            if is_miot_motion:
                tup = (pv.key.siid, pv.key.piid)
                if tup == motion_lumi:
                    self._emit_prop(PropValue(PropKey(pv.key.did, 2, 1), bool(pv.value), source=pv.source))
                    if pv.value:
                        self._emit_event(Event(did=pv.key.did, siid=2, eiid=1, source=pv.source), channel="zigbee")
                elif tup == illum_lumi:
                    self._emit_prop(PropValue(PropKey(pv.key.did, 2, 2), pv.value, source=pv.source))
                elif tup == batt_lumi:
                    self._emit_prop(PropValue(PropKey(pv.key.did, 3, 1), pv.value, source=pv.source))
            elif is_miot_magnet and pv.value is not None:
                tup = (pv.key.siid, pv.key.piid)
                if tup == motion_lumi:
                    self._emit_prop(PropValue(PropKey(pv.key.did, 2, 1), not bool(pv.value), source=pv.source))
                elif tup == batt_lumi:
                    self._emit_prop(PropValue(PropKey(pv.key.did, 3, 1), pv.value, source=pv.source))
            if rev_miot and pv.value is not None:
                for m_siid, m_piid, mode in rev_miot.get((pv.key.siid, pv.key.piid), ()):
                    decoded_val = zigbee_conv.decode_miot_lumi_val(mode, pv.value)
                    if decoded_val is None:
                        continue
                    self._emit_prop(PropValue(
                        PropKey(pv.key.did, m_siid, m_piid),
                        decoded_val,
                        source=pv.source,
                    ))
            if is_miot_wleak and motion_lumi is not None and (pv.key.siid, pv.key.piid) == motion_lumi and pv.value is not None:
                if pv.value:
                    self._emit_event(Event(did=pv.key.did, siid=2, eiid=1, source=pv.source), channel="zigbee")
                elif cmd != "heartbeat" or prev_wleak is None or bool(prev_wleak.value):
                    self._emit_event(Event(did=pv.key.did, siid=2, eiid=2, source=pv.source), channel="zigbee")
            elif is_miot_smoke and switch_lumi is not None and (pv.key.siid, pv.key.piid) == switch_lumi and pv.value:
                self._emit_event(Event(did=pv.key.did, siid=2, eiid=1, source=pv.source), channel="zigbee")
        for ev in events:
            self._emit_event(ev, channel="zigbee")
            target_siid = switch_siid_map.get((ev.siid, ev.eiid))
            if target_siid is not None:
                a0 = ev.args[0] if ev.args and isinstance(ev.args[0], dict) else {}
                act = a0.get("action")
                act_short = (
                    act
                    if act in _BTN_EIID
                    else next((s for s in _BTN_EIID if isinstance(act, str) and act.endswith("_" + s)), None)
                )
                if act_short is not None:
                    self._emit_event(
                        Event(
                            did=ev.did,
                            siid=target_siid,
                            eiid=_BTN_EIID[act_short],
                            args=[{"value": a0.get("value"), "button_action": act_short}],
                            source=ev.source,
                        ),
                        channel="zigbee",
                    )
    def _handle_zigbee_item(self, raw: dict | None, decoded: dict | bytes) -> None:
        raw_did = raw.get("did") if isinstance(raw, dict) else None
        cmd = raw.get("cmd") if isinstance(raw, dict) else None
        if isinstance(raw, dict) and self._scan_zigbee_meta_and_status(raw, raw_did, cmd):
            return
        dev = self.devices.get(raw_did) if isinstance(raw_did, str) else None
        model = (dev.model or None) if dev is not None else None
        props = zigbee_conv.decode_report(decoded, res_map=self.config.res_map, model=model)
        want_events = cmd in ("report", "event", None) and (
            not isinstance(raw, dict)
            or "mi_spec_event" in raw
            or "mi_spec" in raw
            or (
                not self.config.res_map
                and model
                and any(k in raw for k in ("params", "results", "res_list"))
            )
        )
        events = zigbee_conv.decode_event(decoded, res_map=self.config.res_map, model=model) if want_events else ()
        self._fanout_zigbee_decoded(raw_did, cmd, dev, model, props, events)
    def _emit_event(self, ev: Event, *, channel: str) -> bool:
        if ev.did in self._excluded:
            return False
        now = self.clock()
        ekey = (ev.did, ev.siid, ev.eiid)
        prev = self._recent_events.get(ekey)
        if prev is not None and prev[1] != channel and (now - prev[0]) <= 1.0:
            self._recent_events.pop(ekey, None)
            return False
        if len(self._recent_events) >= 512:
            stale = [k for k, (ts, _ch) in self._recent_events.items() if (now - ts) > 2.0]
            for k in stale:
                self._recent_events.pop(k, None)
            if len(self._recent_events) >= 512:
                self._recent_events.clear()
        self._recent_events[ekey] = (now, channel)
        self._touch(ev.did)
        if ev.did in self.devices or len(self.devices) < 4096:
            self.prop_pushed.add(ev.did)
        if ev.origin is None:
            ev.origin = self.instance_id
        self.bus.publish(EVENT, ev)
        return True
    def _handle_miio_sync(self, data: dict[str, Any]) -> bool:
        """Handle ``_sync.ble_mesh_keep_alive``, ``_sync.ble_keep_alive``, and ``_sync.ble_mesh_offline``."""
        method = data.get("method")
        if method not in ("_sync.ble_mesh_keep_alive", "_sync.ble_keep_alive", "_sync.ble_mesh_offline"):
            return False
        raw_params = data.get("params")
        if isinstance(raw_params, list):
            items: list[Any] = raw_params
        elif isinstance(raw_params, dict):
            nested = raw_params.get("list")
            items = nested if isinstance(nested, list) else ([raw_params] if "did" in raw_params else [])
        else:
            items = []
        is_offline = method == "_sync.ble_mesh_offline"
        for entry in items:
            if isinstance(entry, dict):
                did = entry.get("did")
                rssi = entry.get("rssi")
            elif isinstance(entry, str):
                did = entry
                rssi = None
            else:
                continue
            if not isinstance(did, str) or not did or did in self._excluded:
                continue
            if is_offline:
                self._mark_offline(did)
                continue
            self._touch(did)
            if isinstance(rssi, (int, float)) and not isinstance(rssi, bool):
                dev = self.devices.get(did)
                if dev is not None:
                    dev.extra["rssi"] = rssi
        return True
    def _gateway_did(self) -> str | None:
        if self.config.gateway_did:
            return self.config.gateway_did
        if self._gw_did_dirty:
            self._gw_did_cache = next(
                (
                    d.did
                    for d in self.devices.values()
                    if mgl03_conv.is_gateway_model(d.model) or _cat_conv.model_kind(d.model) == "gateway"
                ),
                None,
            )
            self._gw_did_dirty = False
        return self._gw_did_cache
    def _has_group_payload_keys(self, obj: dict[str, Any]) -> bool:
        if "group_did" in obj or "group_id" in obj or "members" in obj or "member_dids" in obj:
            return True
        did = obj.get("did")
        return isinstance(did, str) and (
            did.startswith("group.")
            or _cat_conv.model_kind(getattr(self.devices.get(did), "model", None)) == "mesh_group"
        )
    def _observe_mesh_group_payload(self, data: dict[str, Any]) -> None:
        """Cache mesh group membership when reported on ``miio/report`` or ``central/report``."""
        relevant = self._has_group_payload_keys(data)
        sub_p = data.get("params")
        sub_r = data.get("result")
        if not relevant:
            for sub in (sub_p, sub_r):
                if isinstance(sub, dict) and self._has_group_payload_keys(sub):
                    relevant = True
                    break
                if isinstance(sub, list) and any(
                    isinstance(it, dict) and self._has_group_payload_keys(it) for it in sub
                ):
                    relevant = True
                    break
        if not relevant:
            return
        containers: list[dict[str, Any]] = [data]
        for sub in (sub_p, sub_r):
            if isinstance(sub, dict):
                containers.append(sub)
            elif isinstance(sub, list):
                containers.extend(it for it in sub if isinstance(it, dict))
        for obj in containers:
            gdid = obj.get("group_did") or obj.get("group_id")
            if is_strict_int(gdid):
                gdid = f"group.{gdid}"
            elif isinstance(gdid, str):
                gdid = gdid.strip()
                if gdid.isdigit():
                    gdid = f"group.{gdid}"
            else:
                did = obj.get("did")
                gdid = did if isinstance(did, str) and (
                    did.startswith("group.") or _cat_conv.model_kind(getattr(self.devices.get(did), "model", None)) == "mesh_group"
                ) else None
            if not isinstance(gdid, str) or not gdid:
                continue
            for mkey in ("members", "member_dids", "dids", "devices"):
                raw_members = obj.get(mkey)
                if isinstance(raw_members, (list, tuple, set)):
                    self.record_mesh_group_members(gdid, raw_members)
            member_did = obj.get("did")
            if isinstance(member_did, str) and member_did and member_did != gdid:
                self.record_mesh_group_members(gdid, (member_did,))
    def _handle_miio(self, payload: bytes, *, topic: str = "miio/report") -> None:
        gw_did = self._gateway_did()
        if topic.endswith("command_ack"):
            data = loads_object(payload)
            if isinstance(data, dict):
                if "result" in data or "error" in data:
                    self.miio_ack_seen = True
                self._observe_mesh_group_payload(data)
            req_id = data.get("id") if isinstance(data, dict) else None
            # Only honor command_ack IDs for UniHome's own RPCs; for foreign acks, drop
            # sleepy Zigbee (lumi.*) frames (default values on gateway poll), while still
            # accepting valid subdevice (e.g. BLE Mesh) result values.
            if not (is_strict_int(req_id) and req_id in self.pending_miio_ids):
                if isinstance(data, dict) and isinstance(data.get("result"), list):
                    for pv in mgl03_conv.decode_miio_props(data, default_did=gw_did):
                        if (
                            pv.code != 0
                            or pv.value is None
                            or pv.key.did in self._excluded
                            or pv.key.did.startswith("lumi.")
                            or (gw_did and pv.key.did == gw_did)
                        ):
                            continue
                        self._emit_prop(pv)
                return
            props = mgl03_conv.decode_miio_props(data, default_did=gw_did)
            seen_keys: set[tuple[str, int, int]] = set()
            for pv in props:
                if pv.key.did in self._excluded or pv.key.did.startswith("lumi."):
                    continue
                seen_keys.add((pv.key.did, pv.key.siid, pv.key.piid))
                self._emit_prop(pv, from_push=False)
            acks = mgl03_conv.decode_miio_write_acks(data, default_did=gw_did)
            raw_code: int | None = None
            if isinstance(data, dict):
                err = data.get("error")
                cand = err.get("code") if isinstance(err, dict) else data.get("code")
                if is_strict_int(cand) and cand != 0:
                    raw_code = cand
            is_read = req_id in self.pending_miio_reads
            if is_read and isinstance(data, dict) and (isinstance(data.get("result"), list) or raw_code is not None):
                miss_code = raw_code if raw_code is not None else -4004
                for tdid, tsiid, tpiid in self.pending_miio_targets.get(req_id, ()):
                    if tdid in self._excluded or tdid.startswith("lumi."):
                        continue
                    tup = (tdid, tsiid, tpiid)
                    if tup not in seen_keys:
                        self._emit_prop(PropValue(
                            key=PropKey(tdid, tsiid, tpiid),
                            value=None,
                            code=miss_code,
                            source=TransportKind.GATEWAY_ROOT,
                        ), from_push=False)
            if not acks and not is_read and raw_code is not None:
                acks = [(d, s, p, raw_code) for d, s, p in self.pending_miio_targets.get(req_id, ())]
            elif not is_read and isinstance(data, dict) and isinstance(data.get("result"), list):
                covered = {(d, s, p) for d, s, p, _ in acks} | seen_keys
                miss_code = raw_code if raw_code is not None else -4004
                for tdid, tsiid, tpiid in self.pending_miio_targets.get(req_id, ()):
                    if (tdid, tsiid, tpiid) not in covered and tdid not in self._excluded:
                        acks.append((tdid, tsiid, tpiid, miss_code))
            for did, siid, piid, code in acks:
                if did in self._excluded:
                    continue
                if code == 0:
                    self._touch(did)
                elif code in (CODE_MESH_OFFLINE, -704030013):
                    self.heard.discard(did)
                    self.prop_pushed.discard(did)
                    self.prop_pushed_keys.pop(did, None)
                if self._write_ack_cbs:
                    for cb in tuple(self._write_ack_cbs):
                        with contextlib.suppress(Exception):
                            cb(did, siid, piid, code)
            return

        raw_obj = loads_object(payload)
        if raw_obj is None:
            return
        if self._handle_miio_sync(raw_obj):
            return

        ble_did, ble_entries = ble_conv._frame(raw_obj)
        if ble_did:
            ble_dev = self.devices.get(ble_did)
            ble_model = (ble_dev.model or None) if ble_dev is not None else None
            props, events = ble_conv.decode_ble_event(raw_obj, model=ble_model, _parsed=(ble_did, ble_entries))
            for pv in props:
                if pv.key.did in self._excluded:
                    continue
                self._emit_prop(pv)
            for ev in events:
                self._emit_event(ev, channel="miio")
            return

        self._observe_mesh_group_payload(raw_obj)

        is_prop_changed = raw_obj.get("method") == "properties_changed"
        is_rpc_result = "result" in raw_obj and not is_prop_changed
        for pv in mgl03_conv.decode_miio_props(raw_obj, default_did=gw_did):
            if pv.key.did in self._excluded:
                continue
            if is_rpc_result and pv.key.did.startswith("lumi."):
                continue
            if is_rpc_result:
                self._prop_diff.invalidate_key(pv.key.did, pv.key.siid, pv.key.piid)
            self._emit_prop(pv, from_push=not is_rpc_result, dedup_scalar=is_prop_changed)
        for ev in mgl03_conv.decode_miio_events(raw_obj, default_did=gw_did, known_dids=self.devices):
            self._emit_event(ev, channel="miio")
    def _mark_offline(self, did: str) -> None:
        if did in self._excluded:
            return
        self.heard.discard(did)
        self.prop_pushed.discard(did)
        self.prop_pushed_keys.pop(did, None)
        dev = self.devices.get(did)
        if dev is None:
            if len(self.devices) >= 4096:
                return
            self.devices[did] = DeviceInfo(
                did=did, model="", parent_did=self.config.gateway_did, online=False
            )
            self._emit_avail(did, False)
        elif dev.online is not False:
            dev.online = False
            self._emit_avail(did, False)
    def _emit_prop(
        self,
        pv: PropValue,
        *,
        from_push: bool = True,
        dedup_scalar: bool = False,
        suppress_bus: bool = False,
    ) -> None:
        if pv.key.did in self._excluded:
            return
        tup = (pv.key.did, pv.key.siid, pv.key.piid)
        if pv.code == 0:
            now = self.clock()
            self.cache[tup] = pv
            self.cache_ts[tup] = now
            self.cache_from_push[tup] = bool(from_push)
            if len(self.cache) > 65536:
                ttl = self.config.cache_ttl
                stale = [k for k, ts in self.cache_ts.items() if (now - ts) >= ttl]
                for k in stale:
                    self.cache.pop(k, None)
                    self.cache_ts.pop(k, None)
                    self.cache_from_push.pop(k, None)
                if len(self.cache) > 65536:
                    for k in tuple(islice(self.cache_ts, 32768)):
                        self.cache.pop(k, None)
                        self.cache_ts.pop(k, None)
                        self.cache_from_push.pop(k, None)
        if pv.code == 0 or from_push:
            self._touch(pv.key.did)
        if from_push and pv.code == 0 and (pv.key.did in self.devices or len(self.devices) < 4096):
            self.prop_pushed.add(pv.key.did)
            keys = self.prop_pushed_keys.get(pv.key.did)
            if keys is None:
                if len(self.prop_pushed_keys) < 8192:
                    self.prop_pushed_keys[pv.key.did] = {(pv.key.siid, pv.key.piid)}
            elif len(keys) < 256:
                keys.add((pv.key.siid, pv.key.piid))
        if pv.origin is None:
            pv.origin = self.instance_id
        if self._prop_cbs:
            for cb in tuple(self._prop_cbs):
                with contextlib.suppress(Exception):
                    cb(pv)
        dev = self.devices.get(pv.key.did)
        if (
            dedup_scalar
            and from_push
            and pv.code == 0
            and not should_emit_prop(
                self._prop_diff,
                pv.key.did,
                pv.key.siid,
                pv.key.piid,
                pv.value,
                model=dev.model if dev is not None else None,
                allow_none=True,
            )
        ):
            return
        if suppress_bus:
            return
        self.bus.publish(PROP, pv)
    def _touch(self, did: str) -> None:
        """Register an unknown did and mark it online."""
        if did in self.devices or len(self.devices) < 4096:
            self.heard.add(did)
        if did not in self.devices:
            if len(self.devices) >= 4096:
                return
            self.devices[did] = DeviceInfo(
                did=did, model="", parent_did=self.config.gateway_did, online=True
            )
            self._emit_avail(did, True)
        elif self.devices[did].online is not True:
            self.devices[did].online = True
            self._emit_avail(did, True)
