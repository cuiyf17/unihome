# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeMeshTransportSplitMixin1:
    __slots__ = ()

    def is_device_confirmed_online(self, did: str) -> bool:
        if did not in self._heard_dids or did in self._unreachable_dids or did in self._reset_dids:
            return False
        ts = self._heard_ts.get(did)
        if ts is not None and (self._clock() - ts) >= _CONFIRMED_ONLINE_TTL_S:
            return False
        return True
    def is_device_offline_authoritative(self, did: str) -> bool:
        """Return True only when a proxy/TX path is active and *did* was confirmed unreachable/reset."""
        if self._stopped or not self.can_reach(did):
            return False
        if not (self.pool.has_connected_proxy or self.channel != "passive"):
            return False
        return did in self._unreachable_dids or did in self._reset_dids
    def _mark_device_heard(self, did: str) -> bool:
        was_confirmed = self.is_device_confirmed_online(did)
        self._heard_dids.add(did)
        self._heard_ts[did] = self._clock()
        self._unacked_streak.pop(did, None)
        self._unreachable_dids.discard(did)
        self._reset_dids.discard(did)
        return not was_confirmed
    def _device_power_source(self, dev: MeshDeviceSpec) -> PowerSource:
        return classify_power_source(getattr(dev, "model", None), getattr(dev, "category", None))
    def _register_health_devices(self) -> None:
        mac_map: dict[str, str] = {}
        active_dids: set[str] = set()
        now = self._clock()
        for d in self.state.devices.values():
            if d.pri_address <= 0 or meshmod.is_group_address(d.pri_address):
                continue
            active_dids.add(d.did)
            if d.mac:
                mac_map[normalize_mac(d.mac)] = d.did
            if self._health_tracker.get(d.did) is None:
                ps = self._device_power_source(d)
                self._health_tracker.register(
                    d.did,
                    ps,
                    now=now,
                    initial_online=d.did not in self._unreachable_dids and d.did not in self._reset_dids,
                )
            if self._device_power_source(d) not in (PowerSource.BATTERY, PowerSource.SLEEPY, PowerSource.EVENT_ONLY):
                # Seed probe candidates from learned rules first, then formats.
                for (si, pi) in sorted(getattr(d, "learned_rules", None) or {}):
                    self._health_tracker.register_probe_candidate(d.did, si, pi, verified=True)
                for (si, pi) in sorted(getattr(d, "formats", None) or {}):
                    if pi == 1 and si >= 2:
                        self._health_tracker.register_probe_candidate(d.did, si, pi, verified=False)
                if d.category in ("light", "switch", "plug", "outlet", "relay", "curtain", "cover"):
                    self._health_tracker.register_probe_candidate(d.did, 2, 1, verified=False)
        for existing_did in [k for k in list(self._health_tracker._records) if k not in active_dids]:
            self._health_tracker.unregister(existing_did)
        self._mac_to_did = mac_map
    def _attach_adv_health_listener(self) -> None:
        if self._unsub_adv_health is not None:
            return
        add_adv = getattr(self.adapter, "add_adv_listener", None)
        if callable(add_adv):
            self._unsub_adv_health = add_adv(self._on_adv_seen)
    def _on_adv_seen(self, adv: Any) -> None:
        if self._stopped or not self._mac_to_did:
            return
        raw_mac = getattr(adv, "mac", "")
        if not raw_mac:
            return
        did = self._mac_to_did.get(normalize_mac(raw_mac))
        if not did:
            return
        now = self._clock()
        self._lifeguard.record_rx(now)
        prev = self._last_adv_seen_ts.get(did)
        if prev is not None and (now - prev) < _ADV_SEEN_THROTTLE_S:
            return
        self._last_adv_seen_ts[did] = now
        self._record_passive_beacon(did, now=now)
    def _record_passive_beacon(self, did: str, *, now: float | None = None) -> None:
        woke = self._health_tracker.record_seen(did, source=TrafficSource.PASSIVE_BEACON, now=now)
        rec = self._health_tracker.get(did)
        if rec is not None and rec.state.value == "suspect":
            self._probe_scheduler.wake()
        if woke and self._mark_device_heard(did):
            self.bus.publish(AVAILABILITY, AvailEvent(did, True, self.kind, origin=self))
    def _on_health_offline(self, did: str) -> None:
        if not self._stopped:
            self.mark_device_unreachable(did, emit=True)
    def _on_health_online(self, did: str) -> None:
        if not self._stopped and self._mark_device_heard(did):
            self.bus.publish(AVAILABILITY, AvailEvent(did, True, self.kind, origin=self))
    def set_fresh_online_checker(self, checker: Callable[[str], bool] | None) -> None:
        """Install or clear a cross-path fresh-online predicate used before active probing."""
        self._fresh_online_checker = checker
        sched = getattr(self, "_probe_scheduler", None)
        if sched is not None:
            sched._is_fresh_on_other_path = checker
    def health_diagnostics(self) -> dict[str, Any]:
        """Return bounded diagnostics for the BLE Mesh health monitor and Lifeguard observer."""
        self._lifeguard.set_proxy_state(
            bool(self.pool.has_connected_proxy or self.pool.has_adv_tx),
            conflict=self._all_proxies_conflicted(),
        )
        return self._health_tracker.diagnostics(observer=self._lifeguard)
    async def _probe_device(
        self,
        did: str,
        timeout_s: float,
        *,
        attempt: int = 0,
        last_proxy: str = "",
        last_bearer: str = "",
        cmd: ProbeCommand | None = None,
    ) -> tuple[ProbeOutcome, str, str, float | None]:
        if self._stopped or not self.state.keys_ready or self.decoder is None or not self.state.seq_available:
            return ProbeOutcome.PROXY_DISCONNECTED, "", "", None
        dev = self.state.devices.get(did)
        if dev is None or dev.pri_address <= 0 or meshmod.is_group_address(dev.pri_address):
            return ProbeOutcome.UNVERIFIED_COMMAND, "", "", None
        if self._device_power_source(dev) in (PowerSource.BATTERY, PowerSource.SLEEPY, PowerSource.EVENT_ONLY):
            return ProbeOutcome.UNVERIFIED_COMMAND, "", "", None
        has_gatt = bool(getattr(self.pool, "has_active_gatt", False))
        has_adv_tx = bool(getattr(self.pool, "has_adv_tx", False))
        if not (self.pool.has_connected_proxy or has_adv_tx):
            self._lifeguard.set_proxy_state(False, conflict=False)
            return ProbeOutcome.PROXY_DISCONNECTED, "", "", None
        if self._all_proxies_conflicted() and not has_gatt:
            self._lifeguard.set_proxy_state(True, conflict=True)
            return ProbeOutcome.SCANNER_UNHEALTHY, "", "", None
        self._lifeguard.set_proxy_state(True, conflict=False)
        eff_cmd = cmd or self._health_tracker.select_probe_command(did)
        if eff_cmd is None:
            return ProbeOutcome.UNVERIFIED_COMMAND, "", "", None
        prefer_bearer = ""
        if attempt >= 1:
            if last_bearer == "gatt_proxy" and has_adv_tx:
                prefer_bearer = "adv_0x2a"
            elif last_bearer == "adv_0x2a" and has_gatt:
                prefer_bearer = "gatt"
        t0 = self._clock()
        dst, access = _encode_get_access(dev, eff_cmd.siid, eff_cmd.piid)
        try:
            pdus = await self._prepare_and_build_pdus(dst, access, count=1)
        except Exception as exc:
            _LOG.debug("esphome_mesh health probe build failed for %s: %s", did, exc)
            return ProbeOutcome.TX_FAILED, "", "", None
        if not pdus:
            return ProbeOutcome.TX_FAILED, "", "", None
        fut = self.correlator.register(dst, eff_cmd.siid, eff_cmd.piid)
        try:
            ok, bearer, detail = await self._dispatch_pool_pdus(
                pdus,
                target_did=dev.did,
                target_mac=dev.mac,
                prefer_bearer=prefer_bearer,
                retry_attempt=attempt,
            )
            if not ok:
                low = (detail or "").lower()
                if "busy" in low or "congest" in low or "queue" in low:
                    return ProbeOutcome.CONGESTED, "", bearer, None
                return ProbeOutcome.TX_FAILED, "", bearer, None
            try:
                await asyncio.wait_for(fut, timeout=max(0.05, float(timeout_s)))
                rtt_ms = max(0.0, (self._clock() - t0) * 1000.0)
                return ProbeOutcome.RESPONDED, last_proxy, bearer, rtt_ms
            except TimeoutError:
                rec = self._health_tracker.get(did)
                if rec is not None and rec.last_trusted_ts > t0:
                    rtt_ms = max(0.0, (self._clock() - t0) * 1000.0)
                    return ProbeOutcome.RESPONDED, rec.best_proxy, bearer, rtt_ms
                if not self._lifeguard.is_rx_healthy(
                    self._clock(),
                    stale_timeout_s=self._health_tracker.config.scanner_stale_timeout_s,
                    has_active_devices=self._health_tracker.has_active_devices(),
                ):
                    return ProbeOutcome.SCANNER_UNHEALTHY, "", bearer, None
                if not eff_cmd.verified:
                    return ProbeOutcome.UNVERIFIED_COMMAND, "", bearer, None
                return ProbeOutcome.NO_RESPONSE, "", bearer, None
        finally:
            if not fut.done():
                fut.cancel()
    def _cache_prop_value(self, did: str, siid: int, piid: int, value: Any) -> None:
        pkey = (did, int(siid), int(piid))
        if pkey in self._cached_props:
            self._cached_props.move_to_end(pkey)
        self._cached_props[pkey] = value
        self._cached_prop_ts[pkey] = time.monotonic()
        while len(self._cached_props) > _MAX_CACHED_PROPS:
            evicted_k, _ = self._cached_props.popitem(last=False)
            self._cached_prop_ts.pop(evicted_k, None)
    def _prune_write_locks(self) -> None:
        for did in [d for d, lk in self._write_locks.items() if d not in self.state.devices and not lk.locked()]:
            self._write_locks.pop(did, None)
    def remove_device(self, did: str) -> None:
        """Remove one Mesh device and prune its per-device locks and caches."""
        self.state.devices.pop(did, None)
        lk = self._write_locks.get(did)
        if lk is not None and not lk.locked():
            self._write_locks.pop(did, None)
        self._heard_dids.discard(did)
        self._heard_ts.pop(did, None)
        self._unacked_streak.pop(did, None)
        self._last_adv_seen_ts.pop(did, None)
        self._health_tracker.unregister(did)
        self._heard_prop_dids.discard(did)
        self._heard_prop_keys.pop(did, None)
        for hk in [k for k in self._heard_prop_key_ts if k[0] == did]:
            self._heard_prop_key_ts.pop(hk, None)
        self._unreachable_dids.discard(did)
        self._reset_dids.discard(did)
        self._last_tx_meta.pop(did, None)
        for pk in [k for k in self._cached_props if k[0] == did]:
            self._cached_props.pop(pk, None)
            self._cached_prop_ts.pop(pk, None)
        for vk in [k for k in self._pending_cmd_verify if k[0] == did]:
            self._cancel_pending_verify(vk)
        self._sync_mesh_to_adapter()
    def mark_device_unreachable(self, did: str, *, emit: bool = False) -> None:
        if did and (emit or did not in self._heard_dids):
            self._heard_dids.discard(did)
            self._heard_ts.pop(did, None)
            self._heard_prop_dids.discard(did)
            self._heard_prop_keys.pop(did, None)
            for hk in [k for k in self._heard_prop_key_ts if k[0] == did]:
                self._heard_prop_key_ts.pop(hk, None)
            self._unreachable_dids.add(did)
            self._health_tracker.mark_offline_external(did)
            if emit:
                self.bus.publish(AVAILABILITY, AvailEvent(did, False, self.kind, origin=self))
    def mark_device_reset(self, did: str) -> None:
        if did:
            self._reset_dids.add(did)
            self._heard_dids.discard(did)
            self._heard_ts.pop(did, None)
            self._unacked_streak.pop(did, None)
            self._heard_prop_dids.discard(did)
            self._heard_prop_keys.pop(did, None)
            for hk in [k for k in self._heard_prop_key_ts if k[0] == did]:
                self._heard_prop_key_ts.pop(hk, None)
            for pk in [k for k in self._cached_props if k[0] == did]:
                self._cached_props.pop(pk, None)
                self._cached_prop_ts.pop(pk, None)
            self.bus.publish(AVAILABILITY, AvailEvent(did, False, self.kind, origin=self))
    def clear_device_reset(self, did: str) -> None:
        self._reset_dids.discard(did)
        self._unreachable_dids.discard(did)
        self._unacked_streak.pop(did, None)
    def _build_decoder(self) -> meshmod.MeshDecoder:
        dev_keys = {
            d.pri_address: d.dev_key
            for d in self.state.devices.values()
            if d.pri_address > 0 and d.dev_key and len(d.dev_key) == 16
        }
        return meshmod.MeshDecoder(
            self.state.net_key,
            self.state.app_key,
            iv_index=self.state.iv_index,
            device_keys=dev_keys,
            own_address=self.state.unicast_address,
            controller_addr=self.state.unicast_address,
            next_seq=self.state.next_seq,
            ack_indications=lambda: not self.pool.external_gatt_active(),
        )
    def _sync_mesh_to_adapter(self) -> None:
        self._register_health_devices()
        if self.decoder is None:
            return
        nodes = [
            MeshNode(
                did=d.did,
                address=d.pri_address,
                formats=dict(d.formats),
                ele_num=d.ele_num,
                category=d.category,
                mac=d.mac,
                model=getattr(d, "model", ""),
                prop_ranges=dict(getattr(d, "prop_ranges", None) or {}),
            )
            for d in self.state.devices.values()
            if d.pri_address > 0
        ]
        self.adapter.set_mesh(self.decoder, nodes)
    def set_adapter(self, adapter: BleAdapter) -> None:
        """Re-bind transport and proxy pool to *adapter* without leaking old listeners."""
        if self.adapter is adapter and self.pool.adapter is adapter:
            if self._unsub_mesh_learn is None:
                self._unsub_mesh_learn = self.adapter.add_mesh_listener(self._learn_from_message)
            self._attach_adv_health_listener()
            self._sync_mesh_to_adapter()
            return
        if self._unsub_mesh_learn is not None:
            with contextlib.suppress(Exception):
                self._unsub_mesh_learn()
            self._unsub_mesh_learn = None
        if self._unsub_adv_health is not None:
            with contextlib.suppress(Exception):
                self._unsub_adv_health()
            self._unsub_adv_health = None
        self.adapter = adapter
        self.pool.set_adapter(adapter)
        self._unsub_mesh_learn = self.adapter.add_mesh_listener(self._learn_from_message)
        self._attach_adv_health_listener()
        self._sync_mesh_to_adapter()
    def _record_last_tx(self, did: str, ts_mono: float, bearer: str) -> None:
        if did in self._last_tx_meta:
            self._last_tx_meta.move_to_end(did)
        self._last_tx_meta[did] = (ts_mono, bearer)
        while len(self._last_tx_meta) > 256:
            self._last_tx_meta.popitem(last=False)
    def pop_op_rtt_ms(self, did: str) -> float | None:
        store = getattr(self, "_last_op_rtt_ms", None)
        if not store:
            return None
        return store.pop(did, None)
    def _record_link_rtt(self, wire_ms: float, did: str = "") -> float:
        best = self.pool.best_proxy_rtt_ms()
        sample = float(best) if (isinstance(best, (int, float)) and best > 0.0) else max(0.0, float(wire_ms))
        if did:
            store = getattr(self, "_last_op_rtt_ms", None)
            if store is None:
                store = {}
                self._last_op_rtt_ms = store
            if len(store) >= 512 and did not in store:
                store.pop(next(iter(store)), None)
            store[did] = min(max(0.0, float(wire_ms)), sample)
        return self._record_rtt(sample, update_state=True)
    def _record_ack_rtt(self, did: str, ack_ms: float, *, bearer: str = "") -> None:
        if not math.isfinite(ack_ms):
            return
        val = max(1.0, min(10000.0, float(ack_ms)))
        self.avg_ack_ms = val if self.avg_ack_ms is None else (0.75 * self.avg_ack_ms + 0.25 * val)
        self.pool.record_device_ack(did, val, bearer=bearer)
    async def _dispatch_pool_pdus(
        self,
        pdus: list[bytes],
        *,
        target_did: str = "",
        target_mac: str = "",
        prefer_bearer: str = "",
        retry_attempt: int = 0,
    ) -> tuple[bool, str, str]:
        try:
            return await self.pool.send_mesh_pdus_detailed(
                pdus,
                target_did=target_did,
                target_mac=target_mac,
                prefer_bearer=prefer_bearer,
                retry_attempt=retry_attempt,
            )
        except TypeError:
            return await self.pool.send_mesh_pdus_detailed(pdus)
    def _learn_from_message(self, msg: meshmod.MeshMessage, _source_node: str) -> None:
        resolved = self.correlator.resolve(msg)
        hit = self.state.device_by_address(msg.src)
        if hit is None:
            return
        dev, elem_idx = hit

        def _ensure_sig_rule(siid: int, piid: int, fmt: str, index: int, notify: str) -> None:
            existing_rule = dev.learned_rules.get((siid, piid))
            if (
                existing_rule is None
                or existing_rule.fmt != fmt
                or existing_rule.index != index
                or existing_rule.notify != notify
                or dev.learned_proto != "sig"
            ):
                self.state.record_learned_rule(
                    dev.did,
                    MeshRule(siid=siid, piid=piid, fmt=fmt, index=index, notify=notify),
                    learned_proto="sig",
                )

        bri_fmt = (
            "uint16"
            if meshmod.sig_lightness_uses_raw_u16(dev.formats, getattr(dev, "prop_ranges", None), (2, 2))
            else (dev.formats.get((2, 2)) or "uint8")
        )
        if msg.kind == "miot_status":
            siid = int(msg.data["siid"])
            piid = int(msg.data["piid"])
            rkey = (siid, piid)
            existing_rule = dev.learned_rules.get(rkey)
            if (
                existing_rule is None
                or existing_rule.notify != "C5"
                or existing_rule.index != 0
                or dev.learned_proto != "miot"
            ):
                raw = bytes(msg.data.get("raw") or b"")
                fmt = dev.formats.get(rkey, "")
                if not fmt:
                    m_type = msg.data.get("miot_type")
                    if m_type == meshmod.MIOT_TYPE_BOOL:
                        fmt = "bool"
                    elif m_type == meshmod.MIOT_TYPE_FLOAT:
                        fmt = "float"
                    elif m_type == meshmod.MIOT_TYPE_NUMBER and len(raw) == 4:
                        fmt = "int32" if (raw[3] & 0x80) and raw != b"\xff\xff\xff\xff" else "uint32"
                    elif dev.category in ("curtain", "cover"):
                        fmt = "uint8" if len(raw) == 1 else ("uint16" if len(raw) == 2 else ("uint32" if len(raw) == 4 else "uint8"))
                    else:
                        fmt = "bool" if len(raw) == 1 and piid == 1 else ("uint16" if len(raw) == 2 else ("uint32" if len(raw) == 4 else "uint8"))
                self.state.record_learned_rule(
                    dev.did,
                    MeshRule(siid=siid, piid=piid, fmt=fmt, index=0, notify="C5"),
                    learned_proto="miot",
                )
        elif msg.kind == "onoff":
            _ensure_sig_rule(2 + elem_idx, 1, "bool", elem_idx, "8204")
        elif msg.kind == "lightness":
            _ensure_sig_rule(2, 2, bri_fmt, elem_idx, "824E")
        elif msg.kind == "ctl_temp":
            _ensure_sig_rule(2, 3, "uint16", elem_idx, "8266")
        elif msg.kind == "ctl":
            r_bri = dev.learned_rules.get((2, 2))
            if (
                r_bri is None
                or r_bri.notify != "824E"
                or (r_bri.fmt != bri_fmt and bri_fmt == "uint16")
                or (elem_idx > 0 and r_bri.index != elem_idx)
            ):
                self.state.record_learned_rule(
                    dev.did,
                    MeshRule(siid=2, piid=2, fmt=bri_fmt, index=elem_idx, notify="824E"),
                    learned_proto="sig",
                )
            r_ct = dev.learned_rules.get((2, 3))
            eff_ct_idx = (
                r_ct.index
                if (elem_idx == 0 and r_ct is not None and r_ct.notify in ("8260", "8266") and r_ct.index > 0)
                else elem_idx
            )
            if r_ct is None or r_ct.notify != "8266" or r_ct.index != eff_ct_idx or dev.learned_proto != "sig":
                self.state.record_learned_rule(
                    dev.did,
                    MeshRule(siid=2, piid=3, fmt="uint16", index=eff_ct_idx, notify="8266"),
                    learned_proto="sig",
                )
        elif msg.kind == "light_hsl":
            _ensure_sig_rule(2, 4, "uint32", elem_idx, "8278")
        self._record_verify_message(dev, elem_idx, msg, unsolicited=not bool(resolved))
        if msg.kind in ("miot_status", "miot_event", "onoff", "lightness", "ctl", "ctl_temp", "light_hsl"):
            self._heard_prop_dids.add(dev.did)
        now = self._clock()
        self._lifeguard.record_rx(now)
        learned_si: int | None = None
        learned_pi: int | None = None
        if msg.kind == "miot_status":
            learned_si = int(msg.data["siid"])
            learned_pi = int(msg.data["piid"])
        elif msg.kind == "onoff":
            learned_si, learned_pi = 2 + elem_idx, 1
        elif msg.kind == "lightness":
            learned_si, learned_pi = 2, 2
        elif msg.kind == "ctl_temp":
            learned_si, learned_pi = 2, 3
        woke = self._health_tracker.record_seen(
            dev.did,
            source=TrafficSource.PROBE_REPLY if resolved else TrafficSource.PASSIVE_PROP_EVENT,
            now=now,
            proxy=_source_node,
            siid=learned_si,
            piid=learned_pi,
        )
        if self._mark_device_heard(dev.did) or woke:
            self.bus.publish(AVAILABILITY, AvailEvent(dev.did, True, self.kind, origin=self))
    def _check_verify_prop(
        self, dev: MeshDeviceSpec, siid: int, piid: int, val: Any, *, unsolicited: bool = True
    ) -> None:
        if _LOG.isEnabledFor(logging.DEBUG):
            _LOG.debug("esphome_mesh prop %s %d:%d=%r unsolicited=%s", dev.did, siid, piid, val, unsolicited)
        if unsolicited:
            sk = (int(siid), int(piid))
            keys = self._heard_prop_keys.get(dev.did)
            if keys is None:
                if len(self._heard_prop_keys) < 8192:
                    self._heard_prop_keys[dev.did] = {sk}
                    keys = self._heard_prop_keys[dev.did]
            elif len(keys) < 256:
                keys.add(sk)
            if keys is not None and sk in keys:
                ts_key = (dev.did, sk[0], sk[1])
                if len(self._heard_prop_key_ts) < 65536 or ts_key in self._heard_prop_key_ts:
                    self._heard_prop_key_ts[ts_key] = time.monotonic()
        self._cache_prop_value(dev.did, siid, piid, val)
        pending = self._pending_cmd_verify.get((dev.did, siid, piid))
        if pending is None:
            return
        pending.received_any = True
        pending.last_reported = val
        if meshmod.mesh_values_match(
            val,
            pending.target,
            category=pending.category,
            piid=pending.piid,
        ):
            pending.matched = True
            pending.event.set()
            tx_meta = self._last_tx_meta.pop(dev.did, None)
            if tx_meta is not None:
                self._record_ack_rtt(dev.did, (time.monotonic() - tx_meta[0]) * 1000.0, bearer=tx_meta[1])
    def _record_verify_message(
        self, dev: MeshDeviceSpec, elem_idx: int, msg: meshmod.MeshMessage, *, unsolicited: bool = True
    ) -> None:
        d = msg.data
        kind = msg.kind
        if kind == "onoff":
            self._check_verify_prop(dev, 2 + elem_idx, 1, bool(d.get("on")), unsolicited=unsolicited)
        elif kind == "miot_status":
            siid = int(d["siid"])
            piid = int(d["piid"])
            fmt = dev.formats.get((siid, piid), "")
            val = meshmod.decode_miot_value(fmt, bytes(d.get("raw") or b""), miot_type=d.get("miot_type"))
            if val is not None:
                self._check_verify_prop(dev, siid, piid, val, unsolicited=unsolicited)
        elif kind in ("lightness", "ctl"):
            pct_scale = meshmod.is_pct_sig_lightness_model(getattr(dev, "model", ""))
            raw_l = int(d["lightness"])
            u16_seen = getattr(self, "_sig_u16_seen", None)
            if u16_seen is None:
                u16_seen = set()
                self._sig_u16_seen = u16_seen
            raw_u16_spec = meshmod.sig_lightness_uses_raw_u16(
                dev.formats, getattr(dev, "prop_ranges", None), (2, 2)
            )
            suppress_bri = False
            if not pct_scale and not raw_u16_spec:
                if raw_l > 100:
                    u16_seen.add(dev.did)
                elif "target_lightness" not in d and 1 <= raw_l <= 100 and dev.did in u16_seen:
                    prev_bri = getattr(self, "_cached_props", {}).get((dev.did, 2, 2))
                    if isinstance(prev_bri, (int, float)) and not isinstance(prev_bri, bool) and prev_bri > 1:
                        suppress_bri = True
            elif raw_l > 100:
                pct_scale = False
            if not suppress_bri:
                bri = meshmod.sig_lightness_to_miot(
                    raw_l, dev.formats, getattr(dev, "prop_ranges", None), (2, 2), pct_scale=pct_scale
                )
                self._check_verify_prop(dev, 2, 2, bri, unsolicited=unsolicited)
            if kind == "ctl":
                self._check_verify_prop(dev, 2, 3, d["temperature"], unsolicited=unsolicited)
        elif kind == "ctl_temp":
            self._check_verify_prop(dev, 2, 3, d["temperature"], unsolicited=unsolicited)
        elif kind == "light_hsl":
            bri = meshmod.sig_lightness_to_miot(
                d["lightness"], dev.formats, getattr(dev, "prop_ranges", None), (2, 2)
            )
            self._check_verify_prop(dev, 2, 2, bri, unsolicited=unsolicited)
            self._check_verify_prop(dev, 2, 4, d["rgb"], unsolicited=unsolicited)
    def _cancel_pending_verify(self, key: tuple[str, int, int]) -> None:
        prev = self._pending_cmd_verify.pop(key, None)
        if prev is not None and prev.task is not None and not prev.task.done():
            prev.task.cancel()
