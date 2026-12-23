# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'adapter' == '__init__' else _il.import_module('.adapter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _BleAdapterSplitMixin2:
    __slots__ = ()

    def ingest_mibeacon(
        self,
        raw: bytes,
        rssi: int = -75,
        *,
        fallback_mac: str = "",
        source: TransportKind | None = None,
        source_node: str = "",
    ) -> int:
        """Handle FE95 service data. Returns the number of bus messages published."""
        if not self.settings.enabled:
            return 0
        self.stats["frames"] += 1
        raw_b = bytes(raw) if not isinstance(raw, bytes) else raw
        fb_u64 = 0
        if fallback_mac and (not raw_b or (raw_b[0] & 0x10) == 0):
            norm_fb = try_normalize_mac(fallback_mac)
            if norm_fb:
                fb_u64 = int(norm_fb.replace(":", ""), 16)
        proxy_id = self._proxy_num(source_node)
        if not self._devs and self._devs_u64:
            self._devs_u64.clear()
            self._registered_keys.clear()
            if self._clear_keys_fn is not None:
                self._clear_keys_fn()
        fast_fn = self._fast_ingest_fn if self._devs else None
        if fast_fn is not None:
            now = time.monotonic()
            fast = fast_fn(proxy_id, raw_b, fb_u64, int(rssi), int(now * 1000))
            if fast is not None:
                status, f_mac_u64, f_pdid, _f_cnt, f_objs, f_reg = fast
                if status == 2:
                    self.stats["bad_frame"] += 1
                    return 0
                fast_dev = self._devs_u64.get(f_mac_u64) if f_mac_u64 else None
                if fast_dev is not None and self._devs.get(fast_dev.mac) is fast_dev:
                    if fast_dev.did.startswith("ble_"):
                        fast_dev = self._refresh_dev_from_keys(fast_dev)
                    if f_reg:
                        self._note_registered_seen(fast_dev.mac, now)
                    if status == 0:
                        return self._record_duplicate(fast_dev, source_node, rssi, now)
                    if status == 1 and f_objs is not None:
                        if source_node:
                            self._record_proxy_obs(
                                fast_dev.mac, source_node, rssi, now=now, won_dedup=True, table=fast_dev.proxy_obs
                            )
                        self._unknown_seen.pop(fast_dev.mac, None)
                        return self._publish_object_pairs(fast_dev, f_objs, rssi, source, pdid=f_pdid)
                elif status == 1:
                    return 0
        dedup = self._extract_fe95_fn(raw_b, fb_u64)
        if dedup is None:
            self.stats["bad_frame"] += 1
            return 0
        _fctrl, _ver, _pdid, _fcnt, mac_u64, pkt_id, d_enc, d_has_obj, d_mesh, _d_reg, _d_mi = dedup
        fast_dev = self._devs_u64.get(mac_u64) if mac_u64 else None
        rust_checked = False
        if (
            d_enc
            and d_has_obj
            and fast_dev is not None
            and fast_dev.reboot_cnt is None
            and fast_dev.key
            and fast_dev.auth_payloads
            and fast_dev.max_cnt is not None
        ):
            payload_hit = any(
                (raw_b[-len(p) - 2 : -2] == p if d_mesh and len(raw_b) >= len(p) + 2 else raw_b.endswith(p))
                for p in fast_dev.auth_payloads
            )
            if payload_hit:
                rust_checked = True
                if not proxy_id or not self._ingest_and_check_new_fn(proxy_id, mac_u64, pkt_id, int(rssi)):
                    now_dup = time.monotonic()
                    if source_node:
                        self._record_proxy_obs(
                            fast_dev.mac,
                            source_node,
                            rssi,
                            now=now_dup,
                            won_dedup=False,
                            table=fast_dev.proxy_obs,
                        )
                    self.stats["duplicate"] += 1
                    return 0
        elif mac_u64 and proxy_id:
            self._observe_rssi_fn(proxy_id, mac_u64, int(rssi))
        try:
            frame = parse_frame(raw_b, fallback_mac)
        except MiBeaconError:
            self.stats["bad_frame"] += 1
            return 0
        if (
            frame.registered
            or (frame.is_mesh and frame.version == 5 and frame.has_mesh_info and frame.mesh_state == 2)
        ) and frame.mac:
            self._note_registered_seen(frame.mac, time.monotonic())
        if frame.is_mesh and frame.mesh_unprovisioned:
            self._record_unknown_frame(frame, rssi, source_node, time.monotonic(), reason="mesh_unprovisioned")
            return 0
        if not frame.has_object:
            if frame.mac not in self._devs and self.keys.lookup(frame.mac) is None:
                self._record_unknown_frame(frame, rssi, source_node, time.monotonic(), reason="beacon")
            return 0
        dev = self._resolve(frame.mac, plain=not frame.encrypted)
        if dev is None:
            self._record_unknown_frame(frame, rssi, source_node, time.monotonic(), reason="unknown_device")
            return 0
        if (frame.encrypted and not dev.key) or dev.did.startswith("ble_"):
            dev = self._refresh_dev_from_keys(dev)
        if frame.encrypted and not dev.key:
            self.stats["no_key"] += 1
            self._record_unknown_frame(frame, rssi, source_node, time.monotonic(), reason="no_key")
            return 0
        now = time.monotonic()
        pre_cnt = frame_counter(frame)
        if frame.encrypted:
            # Skip AES-CCM decrypt when an identical already-authenticated payload arrives from another proxy
            # (unless the device is currently inside a battery-swap reboot recovery window).
            if (
                pre_cnt is not None
                and dev.reboot_cnt is None
                and dev.auth_payloads is not None
                and frame.payload in dev.auth_payloads
            ):
                return self._record_duplicate(dev, source_node, rssi, now)
        elif pre_cnt is not None and pre_cnt in dev.recent:
            return self._record_duplicate(dev, source_node, rssi, now)
        try:
            plain, cnt = decrypt_payload(frame, dev.key or b"")
        except MiBeaconError:
            refreshed = self._refresh_dev_from_keys(dev, force_key=True) if frame.encrypted else dev
            if refreshed is not dev and refreshed.key:
                try:
                    plain, cnt = decrypt_payload(frame, refreshed.key)
                except MiBeaconError:
                    self.stats["decrypt_failed"] += 1
                    return 0
                dev = refreshed
            else:
                self.stats["decrypt_failed"] += 1
                return 0
        if frame.encrypted and frame.version >= 4:
            if not self._accept_v4_counter(dev, cnt, now):
                return self._record_duplicate(dev, source_node, rssi, now)
            if source_node:
                self._record_proxy_obs(dev.mac, source_node, rssi, now=now, won_dedup=True, table=dev.proxy_obs)
            self._unknown_seen.pop(dev.mac, None)
            self._note_registered_seen(dev.mac, now)
            if dev.auth_payloads is None:
                dev.auth_payloads = deque(maxlen=max(2, self.settings.dedup_window))
            dev.auth_payloads.append(frame.payload)
            if not rust_checked and mac_u64 and proxy_id:
                self._ingest_and_check_new_fn(proxy_id, mac_u64, pkt_id, int(rssi))
            if self._seed_v4_fn is not None and mac_u64:
                self._seed_v4_fn(mac_u64, cnt, int(now * 1000), frame.payload)
            return self._publish_objects(dev, parse_objects(plain), rssi, source, pdid=frame.product_id)
        if cnt in dev.recent:
            return self._record_duplicate(dev, source_node, rssi, now)
        if source_node:
            self._record_proxy_obs(dev.mac, source_node, rssi, now=now, won_dedup=True, table=dev.proxy_obs)
        self._unknown_seen.pop(dev.mac, None)
        if frame.encrypted:
            self._note_registered_seen(dev.mac, now)
        n = self._publish_objects(dev, parse_objects(plain), rssi, source, pdid=frame.product_id)
        if n > 0:
            dev.recent.append(cnt)
            if not rust_checked and mac_u64 and proxy_id:
                self._ingest_and_check_new_fn(proxy_id, mac_u64, pkt_id, int(rssi))
            if frame.encrypted:
                if dev.auth_payloads is None:
                    dev.auth_payloads = deque(maxlen=max(2, self.settings.dedup_window))
                dev.auth_payloads.append(frame.payload)
        return n
    def _decode(self, dev: _Dev, eid: int, data: bytes, pdid: int | None) -> list[Any]:
        """Per-model catalog first (by model, then product id), the generic decoder otherwise."""
        if self.settings.catalog:
            cache = dev._eid_convs
            ckey = (eid, pdid)
            convs = cache.get(ckey) if cache is not None else None
            if convs is None:
                convs = resolve_ble_convs(dev.model, pdid, eid)
                if convs or is_ble_catalog_ready():
                    if cache is None:
                        dev._eid_convs = cache = {}
                    if len(cache) < 64:
                        cache[ckey] = convs
            if convs:
                return decode_convs(convs, data)
        return decode_object(eid, data, model=dev.model or "")
    def is_device_confirmed_online(self, did: str) -> bool:
        """Return True only if *did* produced a decoded BLE packet within ``_BLE_ONLINE_TTL_S``."""
        ts = self._last_heard_did.get(did)
        return ts is not None and (time.monotonic() - ts) < _BLE_ONLINE_TTL_S
    def _emit_avail_online(self, did: str, source: TransportKind) -> None:
        if not did or source is TransportKind.ESPHOME_MESH:
            return
        now = time.monotonic()
        self._last_heard_did.pop(did, None)
        if len(self._last_heard_did) >= _MAX_DEVS:
            self._last_heard_did.popitem(last=False)
        self._last_heard_did[did] = now
        key = (did, source)
        last = self._avail_published.get(key)
        if last is not None and (now - last) < _AVAIL_REFRESH_S:
            return
        self._avail_published.pop(key, None)
        if len(self._avail_published) >= _MAX_DEVS:
            self._avail_published.popitem(last=False)
        self._avail_published[key] = now
        self.bus.publish(
            busmod.AVAILABILITY,
            busmod.AvailEvent(did, True, source, origin=self),
        )
    def _publish_object_pairs(
        self,
        dev: _Dev,
        pairs: Iterable[tuple[int, bytes]],
        rssi: int | None,
        source: TransportKind | None,
        *,
        pdid: int | None = None,
    ) -> int:
        source = source if source is not None else TransportKind.BLE
        n = 0
        for eid, data in pairs:
            for r in self._decode(dev, eid, data, pdid):
                if r.kind == "prop":
                    siid, piid = r.spec_id
                    self.bus.publish(busmod.PROP, PropValue(PropKey(dev.did, siid, piid), r.value,
                                                            source=source, origin=BLE_VIRTUAL_ORIGIN))
                else:
                    siid, eiid = r.spec_id
                    self.bus.publish(busmod.EVENT, Event(dev.did, siid, eiid,
                                                         event_args(r.value, r.key), source=source))
                    if r.key == "lock" and isinstance(r.value, dict):
                        for pkey, vkey in (
                            ("lock_action", "action"),
                            ("lock_method", "method"),
                            ("lock_key_id", "key_id"),
                        ):
                            val = r.value.get(vkey)
                            if val is not None:
                                ps, pp = PROPS[pkey]
                                self.bus.publish(
                                    busmod.PROP,
                                    PropValue(PropKey(dev.did, ps, pp), val, source=source,
                                              origin=BLE_VIRTUAL_ORIGIN),
                                )
                                n += 1
                n += 1
        if n and self.settings.publish_rssi and rssi is not None:
            siid, piid = PROPS["rssi"]
            self.bus.publish(busmod.PROP, PropValue(PropKey(dev.did, siid, piid), rssi, source=source,
                                                    origin=BLE_VIRTUAL_ORIGIN))
            n += 1
        if n > 0:
            self._emit_avail_online(dev.did, source)
        self.stats["published"] += n
        return n
    def _publish_objects(self, dev: _Dev, objs: Iterable[Any], rssi: int | None,
                         source: TransportKind | None, *, pdid: int | None = None) -> int:
        return self._publish_object_pairs(
            dev, ((o.eid, o.data) for o in objs), rssi, source, pdid=pdid
        )
    def _expects_encryption(self, frame_mac: str, adv_info: BleKeyInfo | None) -> bool:
        if adv_info is not None and adv_info.bindkey:
            return True
        dev = self._devs.get(frame_mac)
        if dev is not None:
            return bool(dev.key)
        info = self.keys.lookup(frame_mac)
        return bool(info is not None and info.bindkey)
    def ingest_bthome(
        self,
        uuid16: int,
        raw: bytes,
        rssi: int = -75,
        *,
        mac: str = "",
        name: str = "",
        source: TransportKind | None = None,
        source_node: str = "",
    ) -> int:
        """Handle BTHome v1 (0x181C/0x181E) or v2 (0xFCD2) service data."""
        if not self.settings.enabled:
            return 0
        self.stats["frames"] += 1
        raw_b = raw if type(raw) is bytes else bytes(raw)
        norm_mac = try_normalize_mac(mac) if mac else ""
        info = self.keys.lookup(norm_mac) if norm_mac else None
        try:
            frame = parse_bthome(uuid16, raw_b, mac=norm_mac, bindkey=info.bindkey if info else None)
        except BTHomeError as exc:
            msg = str(exc)
            if "bindkey" in msg:
                self.stats["no_key"] += 1
            elif "decrypt" in msg:
                self.stats["decrypt_failed"] += 1
            else:
                self.stats["bad_frame"] += 1
            return 0
        if not frame.mac:
            self.stats["bad_frame"] += 1
            return 0
        if not frame.encrypted and self._expects_encryption(frame.mac, info):
            # Devices with a bindkey only send encrypted BTHome; reject matching plaintext frames as spoofs.
            self.stats["plain_rejected"] += 1
            return 0
        dev = self._resolve(
            frame.mac,
            plain=not frame.encrypted,
            allow_plain_unknown=self.settings.accept_bthome_plain or self.settings.accept_unknown_plain,
            default_name=name,
            default_model="bthome.v2" if frame.version == 2 else "bthome.v1",
        )
        if dev is None:
            return 0
        if info is not None and (
            dev.did.startswith("ble_") or (info.bindkey and info.bindkey != dev.key)
        ):
            dev = self._refresh_dev_from_keys(
                dev,
                force_key=bool(info.bindkey and info.bindkey != dev.key),
                fresh=info,
            )
        now = time.monotonic()
        if frame.encrypted:
            if frame.counter is None or not self._accept_bthome_counter(dev, frame.counter, now):
                return self._record_duplicate(dev, source_node, rssi, now)
        else:
            cnt = frame.counter if frame.counter is not None else frame.packet_id
            if cnt is not None:
                dedup_key: Any = ("bt", cnt)
                if dedup_key in dev.recent:
                    return self._record_duplicate(dev, source_node, rssi, now)
                dev.recent.append(dedup_key)
            elif frame.trigger_based:
                dev_info = raw_b[0] if frame.version == 2 and raw_b else 0
                fp_key = (dev.mac, dev_info, raw_b)
                fps = dev.bt_plain_fps
                cutoff = now - _BTHOME_PLAIN_FP_DEDUP_S
                if fps:
                    prev_ts = fps.get(fp_key)
                    if prev_ts is not None and prev_ts > cutoff:
                        return self._record_duplicate(dev, source_node, rssi, now)
                    for k in [k for k, ts in fps.items() if ts <= cutoff]:
                        del fps[k]
                    while len(fps) >= _MAX_BTHOME_PLAIN_FPS:
                        fps.pop(next(iter(fps)))
                fps[fp_key] = now
        if source_node:
            self._record_proxy_obs(dev.mac, source_node, rssi, now=now, won_dedup=True, table=dev.proxy_obs)

        src = source if source is not None else TransportKind.BLE
        props, events = bthome_to_updates(dev.did, frame, src)
        for pv in props:
            if pv.origin is None:
                pv.origin = BLE_VIRTUAL_ORIGIN
            self.bus.publish(busmod.PROP, pv)
        for ev in events:
            self.bus.publish(busmod.EVENT, ev)
        n = len(props) + len(events)
        if n and self.settings.publish_rssi and rssi is not None:
            siid, piid = PROPS["rssi"]
            self.bus.publish(busmod.PROP, PropValue(PropKey(dev.did, siid, piid), rssi, source=src,
                                                    origin=BLE_VIRTUAL_ORIGIN))
            n += 1
        if n > 0:
            self._emit_avail_online(dev.did, src)
        self.stats["published"] += n
        return n
    def ingest_passive_ble(
        self,
        frame: PassiveBleFrame,
        rssi: int = -75,
        *,
        name: str = "",
        source: TransportKind | None = None,
        source_node: str = "",
    ) -> int:
        """Ingest one decoded multi-brand passive BLE frame (Qingping, ATC/PVVX, SwitchBot)."""
        if not self.settings.enabled:
            return 0
        self.stats["frames"] += 1
        if frame.encrypted:
            self.stats["no_key"] += 1
            return 0
        dev = self._resolve(
            frame.mac,
            plain=True,
            allow_plain_unknown=self.settings.accept_bthome_plain or self.settings.accept_unknown_plain,
            default_name=name or f"{frame.brand} {frame.mac[-5:]}",
            default_model=frame.model,
        )
        if dev is None:
            return 0
        if dev.did.startswith("ble_"):
            dev = self._refresh_dev_from_keys(dev)
        now = time.monotonic()
        if frame.frame_cnt is not None:
            dedup_key: Any = (frame.protocol, frame.frame_cnt)
            if dedup_key in dev.recent:
                return self._record_duplicate(dev, source_node, rssi, now)
            dev.recent.append(dedup_key)
        if source_node:
            self._record_proxy_obs(dev.mac, source_node, rssi, now=now, won_dedup=True, table=dev.proxy_obs)
        src = source if source is not None else TransportKind.BLE
        n = 0
        for r in frame.readings:
            siid, piid = r.spec_id
            self.bus.publish(busmod.PROP, PropValue(PropKey(dev.did, siid, piid), r.value, source=src,
                                                    origin=BLE_VIRTUAL_ORIGIN))
            n += 1
        if n and self.settings.publish_rssi and rssi is not None:
            siid, piid = PROPS["rssi"]
            self.bus.publish(busmod.PROP, PropValue(PropKey(dev.did, siid, piid), rssi, source=src,
                                                    origin=BLE_VIRTUAL_ORIGIN))
            n += 1
        if n > 0:
            self._emit_avail_online(dev.did, src)
        self.stats["published"] += n
        return n
    def ingest_advertisement(
        self,
        adv: Advertisement,
        source: TransportKind | None = None,
        *,
        source_node: str = "",
    ) -> int:
        n = 0
        snode = source_node or adv.source_node
        ble_source = TransportKind.BLE if source is TransportKind.ESPHOME_MESH else source
        raw = adv.mibeacon
        sdata = adv.service_data
        now = time.monotonic()
        has_prov_svc = bool(sdata and 0x1827 in sdata)
        has_nonempty_prov_svc = bool(has_prov_svc and sdata.get(0x1827))
        has_proxy_svc = bool(sdata and 0x1828 in sdata)
        if has_proxy_svc and adv.mac:
            self._note_registered_seen(adv.mac, now)
        fe95_prov_hint = (
            is_fe95_provisioned_raw(raw, adv.mac or "00:00:00:00:00:00")
            if raw is not None
            else None
        )
        check_unprov = bool(
            adv.mac
            and self.settings.enabled
            and not has_proxy_svc
            and fe95_prov_hint is not True
            and (has_prov_svc or adv.mesh_beacons)
        )
        unprov_recorded = False
        if raw is not None:
            before_ts: float | None = None
            nmac = ""
            if check_unprov:
                nmac = try_normalize_mac(adv.mac)
                if nmac:
                    prev_rec = self._unknown_seen.get(nmac)
                    if prev_rec is not None:
                        before_ts = prev_rec.last_seen
            n += self.ingest_mibeacon(
                raw, adv.rssi, fallback_mac=adv.mac, source=ble_source, source_node=snode
            )
            if check_unprov and nmac:
                rec = self._unknown_seen.get(nmac)
                if rec is not None and rec.unprovisioned and rec.last_seen != before_ts:
                    unprov_recorded = True
        if check_unprov and not unprov_recorded:
            unprov_beacon: bytes | None = None
            if adv.mesh_beacons:
                for b in adv.mesh_beacons:
                    if len(b) >= 17 and b[0] == 0x00:
                        unprov_beacon = b
                        break
            if (has_prov_svc or unprov_beacon is not None) and not (
                not has_nonempty_prov_svc
                and unprov_beacon is None
                and self.has_fresh_registered(adv.mac)
            ):
                pdid = 0
                if unprov_beacon is not None and len(unprov_beacon) >= 5 and unprov_beacon[1:3] == b"\x03\x8f":
                    pdid = int.from_bytes(unprov_beacon[3:5], "big")
                self._record_unprovisioned_adv(adv.mac, pdid, adv.rssi, snode, now)
        if sdata and not (raw is not None and len(sdata) == 1):
            for uuid16 in (BTHOME_V2_UUID16, BTHOME_V1_UUID16, BTHOME_V1_ENC_UUID16):
                bth_raw = sdata.get(uuid16)
                if bth_raw is not None:
                    n += self.ingest_bthome(
                        uuid16,
                        bth_raw,
                        adv.rssi,
                        mac=adv.mac,
                        name=adv.name,
                        source=ble_source,
                        source_node=snode,
                    )
        mdata = adv.manufacturer_data
        if (mdata and MFR_SWITCHBOT in mdata) or (
            sdata
            and not (len(sdata) == 1 and (raw is not None or BTHOME_V2_UUID16 in sdata))
            and (QINGPING_UUID16 in sdata or ATC_PVVX_UUID16 in sdata or SWITCHBOT_UUID16 in sdata)
        ):
            for pframe in decode_passive_adv(adv):
                n += self.ingest_passive_ble(
                    pframe,
                    adv.rssi,
                    name=adv.name,
                    source=ble_source,
                    source_node=snode,
                )
        if self._mesh is not None:
            for b in adv.mesh_beacons:
                if not b or b[0] == 0x00:
                    continue
                if self._mesh.ingest_beacon(b) is None and len(b) >= 14:
                    n += self.ingest_mesh_pdu(
                        b, source=source, source_node=snode, rssi=adv.rssi, adv_mac=adv.mac
                    )
            for p in adv.mesh_messages:
                if len(p) >= 22 and p[0] == 0x01 and p[1] <= 0x03 and self._mesh.ingest_beacon(p) is not None:
                    continue
                n += self.ingest_mesh_pdu(
                    p, source=source, source_node=snode, rssi=adv.rssi, adv_mac=adv.mac
                )
        if self._adv_listeners:
            for cb, _rel in list(self._adv_listeners):
                with contextlib.suppress(Exception):
                    cb(adv)
        return n
    def ingest_raw_adv(
        self,
        mac: str,
        rssi: int,
        raw: bytes,
        source: TransportKind | None = None,
        *,
        source_node: str = "",
    ) -> int:
        if not self.settings.enabled:
            return 0
        if self._can_prefilter_adv() and not has_relevant_ble_ad(raw):
            return 0
        return self.ingest_advertisement(
            parse_ad_structures(mac, rssi, raw, source_node=source_node),
            source,
            source_node=source_node,
        )
    def ingest_esphome_message(
        self,
        msg_type: int,
        payload: bytes,
        *,
        source_node: str = "",
    ) -> int:
        """Feed an ESPHome Bluetooth proxy advertisement message (ids 67 and 93)."""
        if not self.settings.enabled:
            return 0
        total = 0
        for a in parse_esphome_message(
            msg_type,
            payload,
            source_node=source_node,
            relevant_only=self._can_prefilter_adv(),
        ):
            total += self.ingest_advertisement(a, source_node=source_node)
        return total
    def ingest_xiaomihub_state(self, topic: str, payload: bytes | str) -> int:
        """Feed a ``<prefix>/<node>/state`` MQTT message from xiaomihub."""
        if not self.settings.enabled:
            return 0
        parsed = parse_xiaomihub_state(topic, payload, self.settings.xiaomihub_topic_prefix)
        if parsed is None:
            return 0
        node, rssi, objs = parsed
        mac = self._by_hub_node.get(node)
        dev = self._devs.get(mac) if mac else None
        if dev is None:
            self.stats["unknown_device"] += 1
            return 0
        return self._publish_objects(dev, [MiBeaconObject(e, d) for e, d in objs], rssi,
                                     TransportKind.XIAOMIHUB)
    def ingest_xiaomihub_datagram(self, data: bytes | str) -> int:
        adv = parse_xiaomihub_datagram(data)
        return self.ingest_advertisement(adv, TransportKind.XIAOMIHUB) if adv else 0
