# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeMeshTransportSplitMixin3:
    __slots__ = ()

    def build_group_command_pdus(
        self,
        group_addr: int,
        *,
        siid: int = 2,
        piid: int = 1,
        value: Any = True,
        props: list[tuple[int, int, Any]] | None = None,
        onoff: bool | None = None,
        brightness_pct: int | None = None,
        color_temp_k: int | None = None,
        rgb_u32: int | None = None,
        color_piid: int | None = None,
        sig_hsl: bool = False,
        pct_scale: bool = False,
    ) -> list[bytes]:
        """Build unacknowledged AppKey-encrypted Mesh Network PDUs for a group address (``0xC000..0xFEFF``)."""
        if self.decoder is None or not self.state.keys_ready or not meshmod.is_group_address(group_addr):
            return []
        pdus: list[bytes] = []
        used_explicit = False
        if onoff is not None:
            used_explicit = True
            access = meshmod.OP_ONOFF_SET_UNACK + bytes([1 if bool(onoff) else 0, self.state.next_tid()])
            pdus.extend(self._build_pdus(group_addr, access))
        if brightness_pct is not None and color_temp_k is not None:
            used_explicit = True
            lightness_u16 = _pct_to_lightness(int(brightness_pct), pct_scale=pct_scale)
            kelvin = max(800, min(20000, int(color_temp_k)))
            access = meshmod.OP_CTL_SET_UNACK + _ST_HHhB_LE.pack(lightness_u16, kelvin, 0, self.state.next_tid())
            pdus.extend(self._build_pdus(group_addr, access))
        elif brightness_pct is not None:
            used_explicit = True
            lightness_u16 = _pct_to_lightness(int(brightness_pct), pct_scale=pct_scale)
            access = meshmod.OP_LIGHTNESS_SET_UNACK + _ST_HB_LE.pack(lightness_u16, self.state.next_tid())
            pdus.extend(self._build_pdus(group_addr, access))
        elif color_temp_k is not None:
            used_explicit = True
            kelvin = max(800, min(20000, int(color_temp_k)))
            access = meshmod.OP_CTL_TEMP_SET_UNACK + _ST_HhB_LE.pack(kelvin, 0, self.state.next_tid())
            pdus.extend(self._build_pdus(group_addr, access))
        if rgb_u32 is not None and not isinstance(rgb_u32, bool):
            used_explicit = True
            try:
                rgb_val = int(rgb_u32)
            except (TypeError, ValueError):
                rgb_val = -1
            if 0 <= rgb_val <= 0xFFFFFF:
                c_piid = int(color_piid or 4)
                val_bytes, miot_type = meshmod.encode_miot_typed_value("uint32", rgb_val)
                access = meshmod.encode_miot_set(
                    int(siid), c_piid, val_bytes, ack=False, tid=self.state.next_tid(), miot_type=miot_type
                )
                pdus.extend(self._build_pdus(group_addr, access))
                if sig_hsl:
                    hue16, sat16, light16 = meshmod.rgb24_to_hsl16(rgb_val)
                    hsl_access = meshmod.encode_hsl_set(
                        light16, hue16, sat16, self.state.next_tid(), ack=False
                    )
                    pdus.extend(self._build_pdus(group_addr, hsl_access))
        miot_items: list[tuple[int, int, Any]] = []
        if props is not None:
            used_explicit = True
            miot_items.extend(props)
        elif not used_explicit:
            miot_items.append((siid, piid, value))
        for p_siid, p_piid, p_val in miot_items:
            fmt = "bool" if isinstance(p_val, bool) else ("uint8" if isinstance(p_val, int) else "string")
            val_bytes, miot_type = meshmod.encode_miot_typed_value(fmt, p_val)
            access = meshmod.encode_miot_set(
                int(p_siid), int(p_piid), val_bytes, ack=False, tid=self.state.next_tid(), miot_type=miot_type
            )
            pdus.extend(self._build_pdus(group_addr, access))
        return pdus
    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        self._require_ready()
        values_list = list(values)
        if not values_list:
            return []

        self._active_writes += 1
        try:
            return await self._set_props_inner(values_list)
        finally:
            self._active_writes -= 1
    async def _set_props_inner(self, values_list: list[PropValue]) -> list[PropValue]:
        prepared: list[dict[str, Any]] = []
        async with self._seq_alloc_lock:
            await self._async_prepare_seq(max(1, len(values_list) * 4))
            for pv in values_list:
                dev = self._require_device(pv.key.did)
                if dev.did in self._reset_dids:
                    raise DeviceOffline(f"mesh device reset: {dev.did}", code=-704083036)
                is_grp = meshmod.is_group_address(dev.pri_address)
                dst, access, _notify = _encode_set_access(
                    dev, pv.key.siid, pv.key.piid, pv.value, self.state.next_tid()
                )
                await self._async_prepare_seq(4)
                pdus = self._build_pdus(dst, access)
                prepared.append(
                    {
                        "pv": pv,
                        "dev": dev,
                        "is_grp": is_grp,
                        "dst": dst,
                        "pdus": pdus,
                        "fut": None,
                        "vkey": (dev.did, pv.key.siid, pv.key.piid),
                        "pending": None,
                        "handoff": False,
                        "t0": 0.0,
                        "reply_ts": 0.0,
                        "bearer": "",
                    }
                )

        unicast_items = [item for item in prepared if not item["is_grp"]]
        for item in unicast_items:
            pv = item["pv"]
            dev = item["dev"]
            fut = self.correlator.register(item["dst"], pv.key.siid, pv.key.piid)

            def _on_fut_done(_f: asyncio.Future[meshmod.MeshMessage], _it: dict[str, Any] = item) -> None:
                _it["reply_ts"] = time.monotonic()

            fut.add_done_callback(_on_fut_done)
            item["fut"] = fut
            vkey = item["vkey"]
            self._cancel_pending_verify(vkey)
            if self.command_verify:
                pending = _PendingMeshVerify(
                    did=dev.did,
                    siid=pv.key.siid,
                    piid=pv.key.piid,
                    target=pv.value,
                    category=dev.category,
                    already_waited=True,
                )
                self._pending_cmd_verify[vkey] = pending
                item["pending"] = pending

        try:
            for item in prepared:
                dev = item["dev"]
                t0 = time.monotonic()
                item["t0"] = t0
                ok, bearer, detail = await self._dispatch_pool_pdus(
                    item["pdus"], target_did=dev.did, target_mac=dev.mac
                )
                if not ok:
                    if item["fut"] is not None and not item["fut"].done():
                        item["fut"].cancel()
                    mark_error(self, detail)
                    raise TransportError(detail)
                item["bearer"] = bearer
                if not item["is_grp"]:
                    self._record_last_tx(dev.did, t0, bearer)

            if unicast_items:
                batch_timeout = (
                    self.ack_timeout_s
                    if len(unicast_items) <= 1
                    else min(self.ack_timeout_s, _BATCH_ACK_TIMEOUT_CAP_S)
                )
                pending_futs = [item["fut"] for item in unicast_items if not item["fut"].done()]
                if pending_futs:
                    await asyncio.wait(pending_futs, timeout=batch_timeout)

            out: list[PropValue] = []
            unacked_dids_this_call: set[str] = set()
            for item in prepared:
                pv = item["pv"]
                dev = item["dev"]
                t0 = item["t0"]
                if item["is_grp"]:
                    self._record_link_rtt((time.monotonic() - t0) * 1000.0, dev.did)
                    out.append(PropValue(key=pv.key, value=pv.value, code=0, source=self.kind))
                    continue

                fut = item["fut"]
                pending = item["pending"]
                bearer = item["bearer"]
                code = 1
                if fut.done() and not fut.cancelled():
                    reply = fut.result()
                    code = 0
                    done_ts = item["reply_ts"] or time.monotonic()
                    self._mark_device_heard(dev.did)
                    self._record_ack_rtt(dev.did, (done_ts - t0) * 1000.0, bearer=bearer)
                    rep_val = self._extract_reply_value(dev, pv.key.siid, pv.key.piid, reply)
                    self._cache_prop_value(dev.did, pv.key.siid, pv.key.piid, rep_val)
                    if pending is not None and not pending.matched:
                        pending.received_any = True
                        pending.last_reported = rep_val
                        if meshmod.mesh_values_match(
                            rep_val, pv.value, category=dev.category, piid=pv.key.piid
                        ):
                            pending.matched = True
                else:
                    if dev.did not in unacked_dids_this_call:
                        unacked_dids_this_call.add(dev.did)
                        self._unacked_streak[dev.did] = self._unacked_streak.get(dev.did, 0) + 1
                    streak = self._unacked_streak.get(dev.did, 0)
                    if self._device_power_source(dev) not in (
                        PowerSource.BATTERY,
                        PowerSource.SLEEPY,
                        PowerSource.EVENT_ONLY,
                    ):
                        if self._health_tracker.submit_suspect_evidence(dev.did, reason="set_timeout"):
                            self._probe_scheduler.wake()
                    if dev.did in self._unreachable_dids or (not self._health_monitor_enabled and streak >= 2):
                        if not self._health_monitor_enabled:
                            self.mark_device_unreachable(dev.did, emit=True)
                        raise DeviceOffline(
                            f"mesh set timeout for {dev.did} {pv.key.siid}:{pv.key.piid}",
                            code=-704083036,
                        )
                    code = 1  # Accepted asynchronously over Mesh bearer

                if pending is not None:
                    if pending.matched:
                        self._cmd_verify_stats["confirmed"] += 1
                        self._last_tx_meta.pop(dev.did, None)
                    else:
                        pending.already_waited = True
                        vtask = spawn_bg_task(
                            self._cmd_verify_tasks,
                            self._async_verify_command(pending),
                            name=f"unihome_mesh_verify_{dev.did}_{pv.key.siid}_{pv.key.piid}",
                            log=_LOG,
                            label="esphome_mesh verify",
                        )
                        pending.task = vtask
                        item["handoff"] = True

                if code == 0:
                    rtt_ms = ((item["reply_ts"] or time.monotonic()) - t0) * 1000.0
                    self._record_link_rtt(rtt_ms, dev.did)
                out.append(PropValue(key=pv.key, value=pv.value, code=code, source=self.kind))
            return out
        finally:
            for item in unicast_items:
                if not item["handoff"]:
                    fut = item["fut"]
                    if fut is not None and not fut.done():
                        fut.cancel()
                    pending = item["pending"]
                    vkey = item["vkey"]
                    if pending is not None and self._pending_cmd_verify.get(vkey) is pending:
                        self._pending_cmd_verify.pop(vkey, None)
    async def call_action(self, call: ActionCall) -> dict:
        self._require_ready()
        dev = self._require_device(call.did)
        parts: list[bytes] = []
        for param in call.params:
            if isinstance(param, (bytes, bytearray)):
                parts.append(bytes(param))
            elif isinstance(param, bool):
                parts.append(b"\x01" if param else b"\x00")
            elif isinstance(param, int):
                parts.append(meshmod.encode_miot_value("uint8" if 0 <= param <= 255 else "uint16", param))
            else:
                parts.append(meshmod.encode_miot_value("string", param))
        in_bytes = b"".join(parts)
        access = meshmod.encode_miot_action(call.siid, call.aiid, self.state.next_tid(), in_bytes)
        pdus = await self._prepare_and_build_pdus(dev.pri_address, access, count=4)
        fut = self.correlator.register(dev.pri_address, call.siid, call.aiid)
        t0 = time.monotonic()
        ack_data: dict[str, Any] = {}
        code = 1
        try:
            ok, bearer, detail = await self._dispatch_pool_pdus(pdus, target_did=dev.did, target_mac=dev.mac)
            if not ok:
                mark_error(self, detail)
                raise TransportError(detail)
            try:
                reply = await asyncio.wait_for(fut, timeout=self.ack_timeout_s)
                ack_data = dict(reply.data)
                code = 0
                self._mark_device_heard(dev.did)
                self._record_ack_rtt(dev.did, (time.monotonic() - t0) * 1000.0, bearer=bearer)
            except TimeoutError:
                code = 1
        finally:
            if not fut.done():
                fut.cancel()
        if code == 0:
            rtt_ms = (time.monotonic() - t0) * 1000.0
            self._record_link_rtt(rtt_ms, dev.did)
        return {
            "code": code,
            "did": call.did,
            "siid": call.siid,
            "aiid": call.aiid,
            "bearer": bearer,
            "ack": ack_data,
        }
    async def ping(self, did: str | None = None) -> float:
        if did is not None:
            self._require_device(did)
            await self.get_props([PropKey(did, 2, 1)])
            return float(self.health.rtt_ms_ewma or 0.0)
        if not self.pool.has_connected_proxy:
            raise TransportError("no connected ESPHome proxy")
        best = self.pool.best_proxy_rtt_ms()
        if best is not None:
            return self._record_rtt(best, update_state=True)
        if self.health.rtt_ms_ewma is not None:
            return float(self.health.rtt_ms_ewma)
        return 0.0
    def rotate_src_addr(self) -> dict[str, Any]:
        """Rotate controller source unicast address for RPL isolation and rebuild decoder."""
        new_addr = self.state.ensure_rpl_isolation(force_rotate=True, persist=False)
        if self.state._seq_dirty and not self.state.seq_corrupted:
            self.state._schedule_urgent_save()
        if self.state.keys_ready:
            self._refresh_decoder()
        return {"unicast_address": f"0x{new_addr:04X}", "seq": self.state.seq}
    def _ingest_key_provider(self, *, persist: bool = True) -> bool:
        prov = self._key_provider
        if prov is None:
            return False
        raw_fn = getattr(prov, "ble_mesh_keys", None)
        if callable(raw_fn):
            raw_keys = raw_fn()
        elif callable(prov):
            raw_keys = prov()
        elif isinstance(prov, Mapping):
            raw_keys = prov
        else:
            return False
        if not isinstance(raw_keys, Mapping) or not raw_keys:
            return False

        devs_by_did: dict[str, DeviceInfo] = {}
        dev_fn = getattr(prov, "devices", None)
        if callable(dev_fn):
            with contextlib.suppress(Exception):
                for d in dev_fn() or ():
                    if isinstance(d, DeviceInfo) and d.did:
                        devs_by_did[d.did] = d

        changed = False
        for did_raw, rec in raw_keys.items():
            if not isinstance(rec, Mapping):
                continue
            did = str(did_raw or "").strip()
            nk = _parse_key16(rec.get("net_key"))
            if nk is not None and nk != self.state.net_key:
                self.state.net_key = nk
                changed = True
            ak = _parse_key16(rec.get("app_key"))
            if ak is not None and ak != self.state.app_key:
                self.state.app_key = ak
                changed = True
            raw_iv = rec.get("iv_index")
            if isinstance(raw_iv, int) and not isinstance(raw_iv, bool) and raw_iv > self.state.iv_index:
                prev_iv = self.state.iv_index
                self.state.update_iv_index(raw_iv, persist=persist)
                if self.state.iv_index != prev_iv:
                    changed = True

            if not did or did.startswith("__"):
                continue
            dinfo = devs_by_did.get(did)
            addr_raw = rec.get("unicast_addr") or rec.get("mesh_addr") or rec.get("pri_address")
            pri_addr = meshmod.parse_mesh_address(addr_raw, allow_group=True)
            dkey = _parse_key16(rec.get("dev_key"))
            raw_mac = str(rec.get("mac") or (dinfo.mac if dinfo else "") or "").strip()
            norm_mac = ""
            if raw_mac:
                with contextlib.suppress(ValueError):
                    norm_mac = normalize_mac(raw_mac)
            model = str(rec.get("model") or (dinfo.model if dinfo else "") or "").strip()
            raw_pdid = rec.get("pdid") or (dinfo.extra.get("pdid") if dinfo and isinstance(dinfo.extra, Mapping) else 0)
            try:
                pdid = int(raw_pdid or 0)
            except (TypeError, ValueError):
                pdid = 0
            try:
                ele_num = max(1, min(16, int(rec.get("ele_num") or 1)))
            except (TypeError, ValueError):
                ele_num = 1
            raw_cat = str(rec.get("category") or "").strip()

            existing = self.state.devices.get(did)
            if existing is not None:
                if pri_addr > 0 and existing.pri_address != pri_addr:
                    existing.pri_address = pri_addr
                    changed = True
                if dkey is not None and existing.dev_key != dkey:
                    existing.dev_key = dkey
                    changed = True
                if rec.get("ele_num") is not None and existing.ele_num != ele_num:
                    existing.ele_num = ele_num
                    changed = True
                if pdid and existing.pdid != pdid:
                    existing.pdid = pdid
                    changed = True
                if norm_mac and existing.mac != norm_mac:
                    existing.mac = norm_mac
                    changed = True
                if model and existing.model != model:
                    existing.model = model
                    changed = True
                cat = raw_cat or _infer_mesh_category(existing.model, existing.category)
                if cat and existing.category != cat:
                    existing.category = cat
                    changed = True
                if normalize_single_light_sig_rules(existing):
                    changed = True
                if changed:
                    self.state._meta_dirty = True
                    self.state._dirty = True
            elif pri_addr > 0 or dkey is not None:
                cat = raw_cat or _infer_mesh_category(model)
                self.state.register_device(
                    MeshDeviceSpec(
                        did=did,
                        mac=norm_mac,
                        pri_address=pri_addr,
                        ele_num=ele_num,
                        pdid=pdid,
                        model=model,
                        category=cat,
                        dev_key=dkey,
                    )
                )
                changed = True
        return changed
    def sync_keys(
        self,
        *,
        net_key: bytes | None = None,
        app_key: bytes | None = None,
        iv_index: int | None = None,
        persist: bool = True,
    ) -> bool:
        """Update Mesh network/app keys from explicit args or key_provider and refresh decoder."""
        prev_keys_ready = self.state.keys_ready
        prev_net_key = self.state.net_key
        prev_app_key = self.state.app_key
        prev_iv = self.state.iv_index
        prev_upd = self.state.iv_update_in_progress
        prev_addr = self.state.unicast_address
        prev_dev_keys = {
            d.pri_address: d.dev_key
            for d in self.state.devices.values()
            if d.pri_address > 0 and d.dev_key and len(d.dev_key) == 16
        }
        prev_nodes_fp = tuple(
            sorted(
                (d.did, d.pri_address, d.ele_num, d.mac, d.category)
                for d in self.state.devices.values()
                if d.pri_address > 0
            )
        )

        changed = False
        if self._ingest_key_provider(persist=False):
            changed = True
        if net_key is not None:
            nk = net_key if type(net_key) is bytes else bytes(net_key)
            if nk != self.state.net_key:
                self.state.net_key = nk
                changed = True
        if app_key is not None:
            ak = app_key if type(app_key) is bytes else bytes(app_key)
            if ak != self.state.app_key:
                self.state.app_key = ak
                changed = True
        if iv_index is not None:
            prev_local_iv = self.state.iv_index
            prev_local_upd = self.state.iv_update_in_progress
            self.state.update_iv_index(iv_index, persist=False)
            if self.state.iv_index != prev_local_iv or self.state.iv_update_in_progress != prev_local_upd:
                changed = True

        self._prune_write_locks()
        keys_ready = self.state.keys_ready
        if keys_ready:
            self.state.ensure_rpl_isolation(persist=False)

        urgent_changed = (
            self.state.net_key != prev_net_key
            or self.state.app_key != prev_app_key
            or self.state.iv_index != prev_iv
            or self.state.iv_update_in_progress != prev_upd
            or self.state.unicast_address != prev_addr
        )
        if changed or urgent_changed or self.state._dirty:
            if changed and not self.state.seq_corrupted:
                self.state._meta_dirty = True
            if persist and not self.state.seq_corrupted:
                if urgent_changed:
                    self.state._schedule_urgent_save()
                else:
                    self.state._schedule_debounced_save()
            elif not self.state.seq_corrupted:
                self.state._dirty = True

        if keys_ready:
            cur_dev_keys = {
                d.pri_address: d.dev_key
                for d in self.state.devices.values()
                if d.pri_address > 0 and d.dev_key and len(d.dev_key) == 16
            }
            cur_nodes_fp = tuple(
                sorted(
                    (d.did, d.pri_address, d.ele_num, d.mac, d.category)
                    for d in self.state.devices.values()
                    if d.pri_address > 0
                )
            )
            if self.decoder is None or urgent_changed or cur_dev_keys != prev_dev_keys:
                self._refresh_decoder()
            elif cur_nodes_fp != prev_nodes_fp:
                self._sync_mesh_to_adapter()
            nodes_changed = changed or urgent_changed or not prev_keys_ready or cur_nodes_fp != prev_nodes_fp
            if nodes_changed:
                for d in self.state.devices.values():
                    self._unreachable_dids.discard(d.did)
            self.pool.recheck_nearby_network_matches()
            if self.pool._candidates and not self.pool.has_active_gatt:
                self.pool._gatt_wake.set()
            if nodes_changed and not self._stopped and self.health.connected:
                self.bus.publish(DEVICES, DevicesEvent(self.kind, self._device_infos(), origin=self))
                if self.pool.has_active_gatt or self.pool.has_adv_tx:
                    for d in self.state.devices.values():
                        if d.pri_address > 0 and d.did not in self._reset_dids and d.did not in self._unreachable_dids:
                            self.bus.publish(AVAILABILITY, AvailEvent(d.did, True, self.kind, origin=self))
            return True
        return False
