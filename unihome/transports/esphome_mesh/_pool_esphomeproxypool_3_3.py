# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'pool' == '__init__' else _il.import_module('.pool', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeProxyPoolSplitMixin3:
    __slots__ = ()

    async def _proxy_runner(self, cfg: ProxyConfig, gen: int | None = None) -> None:
        if gen is None:
            gen = self._proxy_gens.get(cfg.key) or self._next_proxy_gen(cfg.key)
        bo = ConnectionBackoff(1.5, 30.0)
        br = self._breaker_for(cfg.key)
        disc_ev = asyncio.Event()
        self._proxy_disc_events[cfg.key] = disc_ev
        try:
            while self._running and cfg.key in self._configs and self._proxy_gens.get(cfg.key) == gen:
                if not br.acquire():
                    if br.state is BreakerState.OPEN:
                        rem = max(0.25, (br._opened_at + br._cur_cooldown) - time.monotonic())
                    else:
                        rem = 0.5
                    await asyncio.sleep(min(rem, 30.0))
                    continue
                client = self._build_client(cfg)
                if self._client_factory is None:
                    client._on_raw_adv = (
                        lambda _pname, adv, k=cfg.key, cl=client, g=gen: self._on_client_raw_adv(k, cl, adv, gen=g)
                    )
                    client._on_gatt_notify = (
                        lambda _pname, addr, handle, data, k=cfg.key, cl=client, g=gen: self._on_client_gatt_notify(
                            k, cl, addr, handle, data, gen=g
                        )
                    )
                    client._on_disconnect = (
                        lambda _pname, _reason, k=cfg.key, ev=disc_ev, cl=client, g=gen: self._on_client_disconnect(
                            k, cl, ev, gen=g
                        )
                    )
                seed_rtt = self._health_seeds.get(cfg.key, {}).get("rtt_ms")
                if isinstance(seed_rtt, (int, float)):
                    client.rtt_ms = float(seed_rtt)
                self._clients[cfg.key] = client
                session_t0 = 0.0
                disc_ev.clear()
                try:
                    await client.connect(timeout=10.0)
                    await client.subscribe_bluetooth()
                    if (
                        not self._running
                        or self._configs.get(cfg.key) is not cfg
                        or self._proxy_gens.get(cfg.key) != gen
                        or self._clients.get(cfg.key) is not client
                    ):
                        break
                    session_t0 = time.monotonic()
                    br.record_success()
                    self._refresh_proxy_aliases()
                    self._remap_cached_proxy_sources()
                    self.recheck_nearby_network_matches()
                    self.elect_cluster_roles(now=session_t0)
                    self._gatt_wake.set()
                    while (
                        self._running
                        and client.connected
                        and cfg.key in self._configs
                        and self._proxy_gens.get(cfg.key) == gen
                    ):
                        disc_ev.clear()
                        if not client.connected:
                            break
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(disc_ev.wait(), timeout=30.0)
                    wait_s = bo.after_session(time.monotonic() - session_t0)
                except asyncio.CancelledError:
                    br.release()
                    return
                except Exception as exc:
                    _LOG.debug("ESPHome proxy %s error: %s", cfg.key, exc)
                    br.record_failure()
                    wait_s = bo.after_session(time.monotonic() - session_t0) if session_t0 else bo.next()
                finally:
                    is_current = (
                        self._proxy_gens.get(cfg.key) == gen and self._clients.get(cfg.key) is client
                    )
                    if is_current:
                        self._snapshot_client_rtt(cfg.key, client)
                        self._clients.pop(cfg.key, None)
                        self._clear_session(proxy_key=cfg.key, notify=True, expected_gen=gen)
                        self.elect_cluster_roles()
                    else:
                        self._clear_session(
                            proxy_key=cfg.key,
                            notify=False,
                            expected_gen=gen,
                            require_gen_match=True,
                        )
                    with contextlib.suppress(Exception):
                        await client.close()
                if not self._running or cfg.key not in self._configs or self._proxy_gens.get(cfg.key) != gen:
                    return
                await asyncio.sleep(wait_s)
        finally:
            if self._proxy_disc_events.get(cfg.key) is disc_ev:
                self._proxy_disc_events.pop(cfg.key, None)
            cur_task = asyncio.current_task()
            if cur_task is not None and self._tasks.get(cfg.key) is cur_task:
                self._tasks.pop(cfg.key, None)
    def _on_client_raw_adv(
        self,
        proxy_key: str,
        client: Any,
        adv: Advertisement,
        *,
        gen: int | None = None,
    ) -> None:
        if (gen is not None and self._proxy_gens.get(proxy_key) != gen) or self._clients.get(proxy_key) is not client:
            return
        self.ingest_advertisement(adv, proxy_key=proxy_key)
    def _on_client_gatt_notify(
        self,
        proxy_key: str,
        client: Any,
        addr: int,
        handle: int,
        data: bytes,
        *,
        gen: int | None = None,
    ) -> None:
        if (gen is not None and self._proxy_gens.get(proxy_key) != gen) or self._clients.get(proxy_key) is not client:
            return
        self._handle_gatt_notify(proxy_key, addr, handle, data)
    def _on_client_disconnect(
        self,
        proxy_key: str,
        client: Any,
        disc_ev: asyncio.Event | None = None,
        *,
        gen: int | None = None,
    ) -> None:
        if disc_ev is not None:
            disc_ev.set()
        if (gen is not None and self._proxy_gens.get(proxy_key) != gen) or self._clients.get(proxy_key) is not client:
            return
        self._handle_proxy_disconnect(proxy_key, gen=gen)
    def _handle_proxy_disconnect(self, proxy_key: str, *, gen: int | None = None) -> None:
        if gen is not None and self._proxy_gens.get(proxy_key) != gen:
            return
        self._breaker_for(proxy_key).force_open()
        ev = self._proxy_disc_events.get(proxy_key)
        if ev is not None:
            ev.set()
        self._clear_session(proxy_key=proxy_key, notify=True, expected_gen=gen)
        self.elect_cluster_roles()
    def observe_device_rssi(
        self,
        device_key: str,
        proxy_key: str,
        rssi: int,
        *,
        now: float | None = None,
    ) -> None:
        """Record smoothed per-device RSSI for proximity affinity and cluster zone selection."""
        dkey = str(device_key or "").strip()
        pkey = str(proxy_key or "").strip()
        if not dkey or not pkey or not (-127 <= int(rssi) <= 0):
            return
        t = time.monotonic() if now is None else now
        pmap = self._device_proxy_rssi.get(dkey)
        if pmap is None:
            pmap = {}
            _put_lru(self._device_proxy_rssi, dkey, pmap, _MAX_DEVICE_RSSI_DEVICES)
        else:
            self._device_proxy_rssi.move_to_end(dkey)
            if len(pmap) >= _MAX_PROXIES_PER_DEV:
                cutoff = t - _DEVICE_RSSI_TTL_S
                for stale_k in [k for k, v in pmap.items() if v.last_seen < cutoff]:
                    pmap.pop(stale_k, None)
        prev = pmap.get(pkey)
        if prev is None:
            while len(pmap) >= _MAX_PROXIES_PER_DEV:
                oldest = min(pmap.items(), key=lambda kv: kv[1].last_seen)[0]
                pmap.pop(oldest, None)
            pmap[pkey] = _DeviceProxyRssiSample(ema_rssi=float(rssi), last_seen=t)
        else:
            prev.ema_rssi = (1.0 - _RSSI_EWMA_ALPHA) * prev.ema_rssi + _RSSI_EWMA_ALPHA * float(rssi)
            prev.last_seen = t
    def ingest_advertisement(
        self,
        adv: Advertisement,
        *,
        proxy_key: str = "",
        forward_to_adapter: bool = True,
    ) -> int:
        """Process raw BLE adv from a proxy: track 0x1828 candidates & fan out to BleAdapter."""
        now = adv.rx_mono or time.monotonic()
        raw_snode = proxy_key or adv.source_node
        snode = self._resolve_proxy_key(raw_snode) if raw_snode else ""
        if (snode and self.is_excluded_source(snode)) or (
            raw_snode and raw_snode != snode and self.is_excluded_source(raw_snode)
        ):
            if forward_to_adapter:
                self._in_adapter_forward = True
                try:
                    return self.adapter.ingest_advertisement(adv, source_node=snode or raw_snode)
                finally:
                    self._in_adapter_forward = False
            return 0
        self.adv_total += 1
        if snode:
            h = self._health.get(snode)
            if h is None:
                h = self._health_for(snode)
            h.observe_rssi(adv.rssi)
            if adv.mac:
                norm_mac = adv.mac.strip().upper()
                if norm_mac in self._device_proxy_rssi or norm_mac in self._tracked_macs():
                    self.observe_device_rssi(norm_mac, snode, adv.rssi, now=now)
        mesh_proxy = adv.mesh_proxy
        nearby_entry: _NearbyProxy | None = None
        if mesh_proxy and snode and adv.mac:
            sdata = mesh_proxy if type(mesh_proxy) is bytes else bytes(mesh_proxy)
            nkey = (snode, adv.mac)
            nearby_entry = self._nearby_proxies.get(nkey)
            if nearby_entry is not None:
                nearby_entry.address_type = adv.address_type
                nearby_entry.rssi = adv.rssi
                nearby_entry.last_seen = now
                if nearby_entry.service_data != sdata:
                    nearby_entry.service_data = sdata
                    nearby_entry.cached_nid = b""
                    nearby_entry.cached_topo_key = (-1, -1)
                    nearby_entry.cached_matched = False
                    nearby_entry.cached_matched_addr = None
            else:
                nearby_entry = _NearbyProxy(
                    proxy_key=snode,
                    ble_mac=adv.mac,
                    address_type=adv.address_type,
                    rssi=adv.rssi,
                    last_seen=now,
                    service_data=sdata,
                )
                self._nearby_proxies[nkey] = nearby_entry
                if len(self._nearby_proxies) > _MAX_CANDIDATES:
                    _prune_stale_entries(self._nearby_proxies, now - self._candidate_ttl_s, cap_to=_MAX_CANDIDATES)
        dec = self.decoder
        if dec is not None and mesh_proxy:
            if nearby_entry is not None:
                dec_nid = dec.network_id
                topo_key = (getattr(self.state, "_rev", 0), len(dec.device_keys))
                if nearby_entry.cached_nid == dec_nid and nearby_entry.cached_topo_key == topo_key:
                    matched, matched_addr = nearby_entry.cached_matched, nearby_entry.cached_matched_addr
                else:
                    matched, matched_addr = dec.match_proxy_adv(nearby_entry.service_data)
                    nearby_entry.cached_nid = dec_nid
                    nearby_entry.cached_topo_key = topo_key
                    nearby_entry.cached_matched = matched
                    nearby_entry.cached_matched_addr = matched_addr
            else:
                matched, matched_addr = dec.match_proxy_adv(mesh_proxy)
            if matched and snode and adv.mac:
                key = (snode, adv.mac)
                prev = self._candidates.get(key)
                if prev is not None:
                    prev_ema = prev.ema_rssi if prev.ema_rssi is not None else float(prev.rssi)
                    prev.address_type = adv.address_type
                    prev.rssi = adv.rssi
                    prev.last_seen = now
                    prev.matched_addr = matched_addr if matched_addr is not None else prev.matched_addr
                    prev.ema_rssi = (1.0 - _RSSI_EWMA_ALPHA) * prev_ema + _RSSI_EWMA_ALPHA * float(adv.rssi)
                else:
                    self._candidates[key] = ProxyCandidate(
                        proxy_key=snode,
                        ble_mac=adv.mac,
                        address_type=adv.address_type,
                        rssi=adv.rssi,
                        last_seen=now,
                        matched_addr=matched_addr,
                        ema_rssi=float(adv.rssi),
                    )
                    if self._session is None:
                        self._gatt_wake.set()
                if (
                    live_sess := self._sessions.get(snode)
                ) is not None and live_sess.ble_mac == adv.mac:
                    live_sess.rssi = adv.rssi
                    prev_ema = live_sess.ema_rssi if live_sess.ema_rssi is not None else float(live_sess.rssi)
                    live_sess.ema_rssi = (1.0 - _RSSI_EWMA_ALPHA) * prev_ema + _RSSI_EWMA_ALPHA * float(adv.rssi)
                elif (
                    self._session is not None
                    and self._session.proxy_key == snode
                    and self._session.ble_mac == adv.mac
                ):
                    self._session.rssi = adv.rssi
                    prev_ema = self._session.ema_rssi if self._session.ema_rssi is not None else float(self._session.rssi)
                    self._session.ema_rssi = (1.0 - _RSSI_EWMA_ALPHA) * prev_ema + _RSSI_EWMA_ALPHA * float(adv.rssi)
                if matched_addr is not None:
                    hit = self.state.device_by_address(matched_addr)
                    if hit is not None:
                        self.observe_device_rssi(hit[0].did, snode, adv.rssi, now=now)
                if len(self._candidates) > _MAX_CANDIDATES:
                    _prune_stale_entries(self._candidates, now - self._candidate_ttl_s, cap_to=_MAX_CANDIDATES)
        if forward_to_adapter:
            self._in_adapter_forward = True
            try:
                count = self.adapter.ingest_advertisement(adv, source=self._source, source_node=snode)
            finally:
                self._in_adapter_forward = False
        else:
            count = 0
        if dec is not None:
            dec_iv = int(getattr(dec, "iv_index", 0) or 0)
            if dec_iv > self.state.iv_index:
                self.state.update_iv_index(dec_iv, persist=True)
            if dec.has_pending_segment_acks():
                self._schedule_pending_segment_acks()
        return count
    def _handle_gatt_notify(self, proxy_key: str, addr: int, handle: int, data: bytes) -> None:
        proxy_key = self._resolve_proxy_key(proxy_key)
        self._reconcile_sessions()
        sess = self._sessions.get(proxy_key)
        if sess is None or sess.ble_addr_int != addr:
            sess = (
                self._session
                if (self._session is not None and self._session.proxy_key == proxy_key and self._session.ble_addr_int == addr)
                else None
            )
        if sess is None:
            return
        if handle == 0 and not data:
            self._clear_session(proxy_key=proxy_key, notify=True)
            return
        if handle != sess.handle_data_out or not data:
            return
        assembled = sess.sar.feed(data)
        if assembled is None or self.decoder is None:
            return
        mtype, payload = assembled
        if mtype == meshmod.PROXY_MSG_BEACON:
            info = self.decoder.ingest_beacon(payload)
            if info is not None:
                self.state.update_iv_index(
                    int(info["iv_index"]), iv_update=bool(info.get("iv_update"))
                )
            return
        if mtype == meshmod.PROXY_MSG_NETWORK:
            self.mesh_gatt_rx_total += 1
            self.adapter.ingest_mesh_pdu(
                payload, source=self._source, source_node=proxy_key, rssi=sess.rssi, adv_mac=sess.ble_mac
            )
            self._schedule_pending_segment_acks()
    def _schedule_pending_segment_acks(self) -> None:
        dec = self.decoder
        if dec is None:
            return
        has_acks = (
            dec.has_pending_segment_acks()
            if hasattr(dec, "has_pending_segment_acks")
            else bool(getattr(dec, "_pending_seg_acks", None))
        )
        if not has_acks:
            return
        if not self.has_active_gatt and not self.has_adv_tx:
            return
        acks = dec.pop_pending_segment_acks()
        if not acks:
            return
        self._spawn_bg(self._send_segment_acks(acks), name="mesh-seg-ack")
    def _requeue_segment_acks(self, ack_pdus: list[bytes]) -> None:
        dec = self.decoder
        if dec is None or not ack_pdus:
            return
        if hasattr(dec, "requeue_pending_segment_acks"):
            dec.requeue_pending_segment_acks(ack_pdus)
            return
        q = getattr(dec, "_pending_seg_acks", None)
        if q is not None:
            for pdu in reversed(ack_pdus):
                if pdu and pdu not in q:
                    q.appendleft(pdu)
    async def _send_segment_acks(self, ack_pdus: list[bytes]) -> None:
        sent = False
        try:
            if self.has_active_gatt:
                ordered = self._select_ordered_gatt_sessions()
                if not ordered:
                    return
                sess, client = ordered[0]
                async with self._proxy_tx_lock(sess.proxy_key):
                    if (self._sessions.get(sess.proxy_key) is not sess and self._session is not sess) or not getattr(
                        client, "connected", False
                    ):
                        return
                    try:
                        chunks = (
                            meshmod.sar_encode(meshmod.PROXY_MSG_NETWORK, ack_pdus[0], mtu=sess.mtu)
                            if len(ack_pdus) == 1
                            else [
                                chunk
                                for net_pdu in ack_pdus
                                for chunk in meshmod.sar_encode(meshmod.PROXY_MSG_NETWORK, net_pdu, mtu=sess.mtu)
                            ]
                        )
                        await _write_gatt_chunks_paced(client, sess.ble_addr_int, sess.handle_data_in, chunks)
                        self.mesh_tx_total += len(ack_pdus)
                        sent = True
                    except Exception as exc:
                        _LOG.debug("Segment Ack TX failed on %s: %s", sess.ble_mac, exc)
                return
            if self.has_adv_tx:
                sent = bool(await self.send_mesh_pdus(ack_pdus, repeats=1))
        finally:
            if not sent:
                self._requeue_segment_acks(ack_pdus)
    def _record_cand_failure(self, proxy_key: str, ble_mac: str, now: float | None = None) -> float:
        ts = time.monotonic() if now is None else now
        key = (proxy_key, ble_mac)
        entry = self._cand_backoff.get(key)
        bo = entry[0] if entry is not None else Backoff(
            CAND_BACKOFF_MIN_S, CAND_BACKOFF_MAX_S, jitter="spread", spread=0.2
        )
        delay = max(CAND_BACKOFF_MIN_S, min(CAND_BACKOFF_MAX_S, bo.next()))
        self._cand_backoff[key] = (bo, ts + delay)
        if len(self._cand_backoff) > _MAX_BACKOFF_ENTRIES:
            for bk in [k for k, (_b, ra) in self._cand_backoff.items() if ra <= ts]:
                self._cand_backoff.pop(bk, None)
            while len(self._cand_backoff) > _MAX_BACKOFF_ENTRIES:
                self._cand_backoff.pop(next(iter(self._cand_backoff)), None)
        return delay
    def _clear_cand_failure(self, proxy_key: str, ble_mac: str) -> None:
        self._cand_backoff.pop((proxy_key, ble_mac), None)
    def _proxy_score(self, proxy_key: str, client: Any) -> tuple[int, float, float]:
        br = self._breakers.get(proxy_key)
        healthy = 1 if (br is None or br.healthy) else 0
        rate = self._health_for(proxy_key).success_rate
        eff_rtt = self._effective_rtt(proxy_key, client)
        rtt = float(eff_rtt if eff_rtt is not None else 20.0)
        return healthy, rate, -rtt
    def _candidate_score(self, cand: ProxyCandidate, client: Any) -> tuple[int, float, float, float]:
        healthy, rate, neg_rtt = self._proxy_score(cand.proxy_key, client)
        rssi_val = cand.ema_rssi if cand.ema_rssi is not None else float(cand.rssi)
        return (healthy, rssi_val, rate, neg_rtt)
    def select_best_candidate(
        self,
        now: float | None = None,
        *,
        ignore_backoff: bool = False,
        exclude: tuple[str, str] | None = None,
        prefer_mac: str = "",
    ) -> ProxyCandidate | None:
        """Select strongest-RSSI fresh ``0x1828`` candidate on a connected proxy with free slots."""
        t = time.monotonic() if now is None else now
        cluster_pri, _ = self.elect_cluster_roles(now=t)
        cutoff = t - self._candidate_ttl_s
        pref = prefer_mac.strip().upper()
        expired: list[tuple[str, str]] = []
        best_score: tuple[int, int, float, float, float] | None = None
        best_cand: ProxyCandidate | None = None
        best_bo_key: tuple[float, int] | None = None
        best_bo_cand: ProxyCandidate | None = None
        for k, cand in self._candidates.items():
            if cand.last_seen < cutoff:
                expired.append(k)
                continue
            if exclude is not None and k == exclude:
                continue
            client = self._clients.get(cand.proxy_key)
            if client is None or not getattr(client, "connected", False) or int(getattr(client, "connections_free", 0)) <= 0:
                continue
            br = self._breakers.get(cand.proxy_key)
            if br is not None and br.state is BreakerState.OPEN and not ignore_backoff:
                continue
            bo = self._cand_backoff.get(k)
            if bo is not None and bo[1] > t:
                if ignore_backoff and best_cand is None:
                    bo_key = (bo[1], -cand.rssi)
                    if best_bo_key is None or bo_key < best_bo_key:
                        best_bo_key = bo_key
                        best_bo_cand = cand
                continue
            healthy, rssi_val, rate, neg_rtt = self._candidate_score(cand, client)
            if cluster_pri and cand.proxy_key == cluster_pri:
                rssi_val += 2.0
            pref_hit = 1 if (pref and cand.ble_mac == pref) else 0
            score = (healthy, pref_hit, rssi_val, rate, neg_rtt)
            if best_score is None or score > best_score:
                best_score = score
                best_cand = cand
        for k in expired:
            self._candidates.pop(k, None)
        if best_cand is not None:
            return best_cand
        return best_bo_cand if ignore_backoff else None
    def select_secondary_candidate(self, now: float | None = None) -> ProxyCandidate | None:
        """Select a distinct-proxy, distinct-node ``0x1828`` candidate with ``>= 2`` free BLE slots."""
        self._reconcile_sessions()
        if len(self._sessions) >= self._max_gatt_sessions:
            return None
        t = time.monotonic() if now is None else now
        _pri, cluster_sec = self.elect_cluster_roles(now=t)
        cutoff = t - self._candidate_ttl_s
        sessions = self.active_sessions
        used_proxies = {s.proxy_key for s in sessions}
        used_macs = {s.ble_mac for s in sessions}
        best_score: tuple[int, float, float, float] | None = None
        best_cand: ProxyCandidate | None = None
        for k, cand in list(self._candidates.items()):
            if cand.last_seen < cutoff:
                self._candidates.pop(k, None)
                continue
            if cand.proxy_key in used_proxies or cand.ble_mac in used_macs:
                continue
            client = self._clients.get(cand.proxy_key)
            if client is None or not getattr(client, "connected", False):
                continue
            if int(getattr(client, "connections_free", 0) or 0) < _SECONDARY_GATT_MIN_FREE_SLOTS:
                continue
            br = self._breakers.get(cand.proxy_key)
            if br is not None and not br.healthy:
                continue
            bo = self._cand_backoff.get(k)
            if bo is not None and bo[1] > t:
                continue
            healthy, rssi_val, rate, neg_rtt = self._candidate_score(cand, client)
            if cluster_sec and cand.proxy_key == cluster_sec:
                rssi_val += 6.0
            score = (healthy, rssi_val, rate, neg_rtt)
            if best_score is None or score > best_score:
                best_score = score
                best_cand = cand
        return best_cand
    def should_roam(self, best: ProxyCandidate, now: float | None = None) -> bool:
        """Return True when *best* significantly outperforms the active GATT session without thrashing."""
        sess = self._session
        if sess is None:
            return True
        if best.proxy_key == sess.proxy_key and best.ble_mac == sess.ble_mac:
            return False
        t = time.monotonic() if now is None else now
        if (t - sess.connected_at) < self._roam_cooldown_s:
            return False
        if sess.last_tx_at > 0.0 and (t - sess.last_tx_at) < _ROAM_IDLE_TX_S:
            return False
        for other in self.active_sessions:
            if other is not sess and other.ble_mac == best.ble_mac:
                return False
        best_rssi = best.ema_rssi if best.ema_rssi is not None else float(best.rssi)
        sess_rssi = sess.ema_rssi if sess.ema_rssi is not None else float(sess.rssi)
        return best_rssi >= sess_rssi + self._roam_delta_db
    def _notify_gatt_disconnected(self) -> None:
        self._gatt_wake.set()
        if self._on_gatt_disconnected is not None:
            with contextlib.suppress(Exception):
                self._on_gatt_disconnected()
    async def _disconnect_session(self, *, proxy_key: str | None = None) -> None:
        self._reconcile_sessions()
        target_pk = proxy_key if proxy_key is not None else (self._session.proxy_key if self._session is not None else None)
        if target_pk is None:
            return
        sess = self._clear_session(proxy_key=target_pk, notify=True)
        if sess is None:
            return
        client = self._clients.get(sess.proxy_key)
        if client is not None and getattr(client, "connected", False):
            with contextlib.suppress(Exception):
                await client.ble_disconnect(sess.ble_addr_int)
    def _gatt_loop_timeout(self, now: float | None = None) -> float:
        t = time.monotonic() if now is None else now
        if not self.state.keys_ready or self.external_gatt_active():
            return 15.0
        if self._session is not None:
            rem_roam = max(1.5, self._roam_cooldown_s - (t - self._session.connected_at))
            return min(15.0, rem_roam)
        if self._candidates:
            waits = [
                max(0.5, bo[1] - t)
                for k in self._candidates
                if (bo := self._cand_backoff.get(k)) is not None and bo[1] > t
            ]
            return min(15.0, min(waits)) if len(waits) == len(self._candidates) and waits else 1.5
        return 15.0
