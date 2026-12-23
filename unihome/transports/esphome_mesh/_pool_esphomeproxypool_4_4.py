# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'pool' == '__init__' else _il.import_module('.pool', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeProxyPoolSplitMixin4:
    __slots__ = ()

    async def _gatt_manager_loop(self) -> None:
        while self._running:
            try:
                self._gatt_wake.clear()
                if self.state.keys_ready and not self.external_gatt_active():
                    now = time.monotonic()
                    self._reconcile_sessions()
                    self.elect_cluster_roles(now=now)
                    for pk in list(self._sessions):
                        cl = self._clients.get(pk)
                        if cl is None or not getattr(cl, "connected", False):
                            self._clear_session(proxy_key=pk, notify=True)
                    if self._session is not None:
                        client = self._clients.get(self._session.proxy_key)
                        if client is None or not getattr(client, "connected", False):
                            self._clear_session(proxy_key=self._session.proxy_key, notify=True)
                        else:
                            self._schedule_pending_segment_acks()
                            best = self.select_best_candidate(now=now)
                            if best is not None and self.should_roam(best, now=now):
                                old_sess = self._session
                                if best.proxy_key != old_sess.proxy_key:
                                    # Make-before-break for cross-proxy roam
                                    roamed = await self.connect_gatt_candidate(best, replace_primary=True)
                                    if roamed:
                                        old_cl = self._clients.get(old_sess.proxy_key)
                                        if old_cl is not None and getattr(old_cl, "connected", False):
                                            with contextlib.suppress(Exception):
                                                await asyncio.wait_for(old_cl.ble_disconnect(old_sess.ble_addr_int), timeout=2.0)
                                else:
                                    old = self._clear_session(
                                        proxy_key=old_sess.proxy_key,
                                        notify=False,
                                        promote=False,
                                    )
                                    if old is not None:
                                        old_cl = self._clients.get(old.proxy_key)
                                        if old_cl is not None and getattr(old_cl, "connected", False):
                                            with contextlib.suppress(Exception):
                                                await asyncio.wait_for(old_cl.ble_disconnect(old.ble_addr_int), timeout=2.0)
                                    roamed = await self.connect_gatt_candidate(best)
                                    if not roamed and self._session is None:
                                        if self._promote_primary_session() is None and old is not None:
                                            self._notify_gatt_disconnected()
                    elif self.has_adv_tx:
                        self._schedule_pending_segment_acks()
                    if self._session is None:
                        cand = self.select_best_candidate(now=now)
                        if cand is not None:
                            await self.connect_gatt_candidate(cand)
                    if self._session is not None and len(self._sessions) < self._max_gatt_sessions:
                        sec = self.select_secondary_candidate(now=time.monotonic())
                        if sec is not None:
                            await self.connect_gatt_candidate(sec, timeout=12.0, as_secondary=True)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._gatt_wake.wait(), timeout=self._gatt_loop_timeout())
            except asyncio.CancelledError:
                return
            except Exception as exc:
                _LOG.debug("GATT manager loop error: %s", exc)
                await asyncio.sleep(1.5)
    async def _setup_gatt_session(
        self,
        client: Any,
        cand: ProxyCandidate,
        addr_int: int,
        *,
        use_cache: bool,
        cached_handles: tuple[int, int, int] | None,
        deadline: float,
    ) -> ActiveGattSession | None:
        def _budget(cap: float) -> float:
            rem = deadline - time.monotonic()
            if rem <= 0.05:
                raise TimeoutError("GATT setup budget exhausted")
            return min(cap, rem)

        ble_connected = False
        try:
            mtu = await client.ble_connect(
                addr_int,
                address_type=cand.address_type,
                use_cache=use_cache,
                timeout=_budget(15.0),
            )
            ble_connected = True
            h_in = h_out = cccd_out = 0
            if use_cache and cached_handles is not None:
                h_in, h_out, cccd_out = cached_handles
            else:
                services = await client.ble_get_services(addr_int, timeout=_budget(10.0))
                for svc in services:
                    if str(getattr(svc, "uuid", "")).lower() == GATT_PROXY_SERVICE_UUID:
                        for ch in getattr(svc, "characteristics", ()):
                            cu = str(getattr(ch, "uuid", "")).lower()
                            if cu == GATT_PROXY_DATA_IN_UUID:
                                h_in = int(getattr(ch, "handle", 0))
                            elif cu == GATT_PROXY_DATA_OUT_UUID:
                                h_out = int(getattr(ch, "handle", 0))
                                cccd_out = _find_cccd_handle(ch)
            if not h_in or not h_out:
                self.last_gatt_error = f"{cand.ble_mac} missing 0x1828/0x2ADD/0x2ADE"
                with contextlib.suppress(Exception):
                    await client.ble_disconnect(addr_int)
                return None
            self._gatt_handle_cache[cand.ble_mac] = (h_in, h_out, cccd_out)
            self._gatt_handle_cache.move_to_end(cand.ble_mac)
            if len(self._gatt_handle_cache) > _MAX_GATT_HANDLE_CACHE:
                self._gatt_handle_cache.popitem(last=False)
            sess = ActiveGattSession(
                proxy_key=cand.proxy_key,
                ble_mac=cand.ble_mac,
                ble_addr_int=addr_int,
                mtu=max(23, int(mtu or 23)),
                handle_data_in=h_in,
                handle_data_out=h_out,
                connected_at=time.monotonic(),
                rssi=cand.rssi,
                ema_rssi=cand.ema_rssi if cand.ema_rssi is not None else float(cand.rssi),
            )
            await client.ble_start_notify(addr_int, h_out, enable=True, timeout=_budget(6.0))
            if cccd_out and getattr(client, "supports_remote_caching", True):
                try:
                    await client.ble_write_descriptor(addr_int, cccd_out, b"\x01\x00", timeout=_budget(4.0))
                except Exception as exc:
                    ble_addrs = getattr(client, "ble_connected_addrs", None)
                    if ble_addrs is not None and addr_int not in ble_addrs:
                        raise
                    _LOG.debug("Ignoring CCCD 0x2902 write error on %s handle %d: %s", cand.ble_mac, cccd_out, exc)
            elif not cccd_out:
                _LOG.debug("GATT Proxy 0x2ADE on %s has no CCCD 0x2902 descriptor; continuing", cand.ble_mac)

            if self.state.keys_ready:
                async with self._proxy_tx_lock(cand.proxy_key):
                    try:
                        await self.state.ensure_seq_reserved(1, fsync=True)
                        chunks = meshmod.build_proxy_config_blacklist(
                            net_key=self.state.net_key,
                            iv_index=self.state.tx_iv_index,
                            seq=self.state.next_seq(),
                            src=self.state.unicast_address,
                            mtu=sess.mtu,
                        )
                        await _write_gatt_chunks_paced(
                            client, addr_int, h_in, chunks, timeout=_budget(4.0)
                        )
                    except Exception as exc:
                        _LOG.debug("Proxy Config Blacklist filter write ignored on %s: %s", cand.ble_mac, exc)
            return sess
        except asyncio.CancelledError:
            if ble_connected:
                with contextlib.suppress(BaseException):
                    await asyncio.shield(client.ble_disconnect(addr_int))
            raise
        except Exception:
            if ble_connected:
                with contextlib.suppress(Exception):
                    await client.ble_disconnect(addr_int)
            raise
    async def connect_gatt_candidate(
        self,
        cand: ProxyCandidate,
        *,
        timeout: float = 20.0,
        as_secondary: bool = False,
        replace_primary: bool = False,
    ) -> bool:
        """Establish a ``0x1828`` GATT Proxy session through *cand* and install Blacklist filter."""
        if self._external_gatt_active is not None and self._external_gatt_active():
            return False
        async with self._connect_lock:
            self._reconcile_sessions()
            if as_secondary:
                existing = self._sessions.get(cand.proxy_key)
                if existing is not None:
                    ex_cl = self._clients.get(existing.proxy_key)
                    if ex_cl is not None and getattr(ex_cl, "connected", False):
                        return True
                    self._clear_session(proxy_key=cand.proxy_key, notify=False)
                if len(self._sessions) >= self._max_gatt_sessions:
                    return False
                if any(s.ble_mac == cand.ble_mac for s in self.active_sessions):
                    return False
            elif self._session is not None and not replace_primary:
                cur = self._clients.get(self._session.proxy_key)
                if cur is not None and getattr(cur, "connected", False):
                    return True
                self._clear_session(proxy_key=self._session.proxy_key, notify=True)
            client = self._clients.get(cand.proxy_key)
            if client is None or not getattr(client, "connected", False) or int(getattr(client, "connections_free", 0)) <= 0:
                return False
            start_gen = self._proxy_gens.get(cand.proxy_key, 0)
            addr_int = _mac_to_int(cand.ble_mac)
            deadline = time.monotonic() + max(5.0, float(timeout))
            health = self._health_for(cand.proxy_key)
            cached = self._gatt_handle_cache.get(cand.ble_mac)
            can_use_cache = bool(
                cached is not None and getattr(client, "supports_remote_caching", False) and cached[2] > 0
            )
            try:
                async def _retry_stale(exc: EspHomeApiError) -> bool:
                    if (
                        _is_stale_gatt_connect_error(exc, client)
                        and (deadline - time.monotonic()) > (_STALE_GATT_RETRY_DELAY_S + 0.25)
                    ):
                        _LOG.debug(
                            "Stale GATT connect error on %s -> %s (%s); disconnecting and retrying",
                            cand.proxy_key,
                            cand.ble_mac,
                            exc,
                        )
                        with contextlib.suppress(Exception):
                            await client.ble_disconnect(addr_int)
                        await asyncio.sleep(_STALE_GATT_RETRY_DELAY_S)
                        return True
                    return False

                sess: ActiveGattSession | None = None
                try:
                    sess = await self._setup_gatt_session(
                        client,
                        cand,
                        addr_int,
                        use_cache=can_use_cache,
                        cached_handles=cached if can_use_cache else None,
                        deadline=deadline,
                    )
                except EspHomeApiError as exc:
                    if can_use_cache:
                        self._gatt_handle_cache.pop(cand.ble_mac, None)
                        await _retry_stale(exc)
                    elif not await _retry_stale(exc):
                        raise
                    sess = await self._setup_gatt_session(
                        client, cand, addr_int, use_cache=False, cached_handles=None, deadline=deadline
                    )

                if sess is None:
                    self._record_cand_failure(cand.proxy_key, cand.ble_mac)
                    health.record_outcome(False)
                    return False
                ble_addrs = getattr(client, "ble_connected_addrs", None)
                if not getattr(client, "connected", False) or (ble_addrs is not None and addr_int not in ble_addrs):
                    if getattr(client, "connected", False) and hasattr(client, "ble_disconnect"):
                        with contextlib.suppress(Exception):
                            await asyncio.wait_for(client.ble_disconnect(addr_int), timeout=2.0)
                    self._record_cand_failure(cand.proxy_key, cand.ble_mac)
                    health.record_outcome(False)
                    self._breaker_for(cand.proxy_key).record_failure()
                    return False
                if self._clients.get(cand.proxy_key) is not client or (
                    start_gen != 0 and self._proxy_gens.get(cand.proxy_key) != start_gen
                ):
                    if getattr(client, "connected", False) and hasattr(client, "ble_disconnect"):
                        with contextlib.suppress(Exception):
                            await asyncio.wait_for(client.ble_disconnect(addr_int), timeout=2.0)
                    return False
                sess.generation = start_gen
                sess.rssi = cand.rssi
                sess.ema_rssi = cand.ema_rssi if cand.ema_rssi is not None else float(cand.rssi)
                prev_sess = self._sessions.get(cand.proxy_key)
                if (
                    prev_sess is not None
                    and prev_sess.ble_addr_int != sess.ble_addr_int
                    and getattr(client, "connected", False)
                    and hasattr(client, "ble_disconnect")
                ):
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(client.ble_disconnect(prev_sess.ble_addr_int), timeout=2.0)
                prev_primary = self._session
                if replace_primary and prev_primary is not None and prev_primary.proxy_key != cand.proxy_key:
                    self._sessions.pop(prev_primary.proxy_key, None)
                self._sessions[cand.proxy_key] = sess
                became_primary = prev_primary is None
                if became_primary or replace_primary:
                    self._session = sess
                    self._primary_key = sess.proxy_key
                self._clear_cand_failure(cand.proxy_key, cand.ble_mac)
                self._breaker_for(cand.proxy_key).record_success()
                health.record_outcome(True)
                self.last_gatt_error = ""
                if became_primary and self._on_gatt_connected is not None:
                    with contextlib.suppress(Exception):
                        self._on_gatt_connected(sess)
                return True
            except asyncio.CancelledError:
                if not replace_primary:
                    stale = self._clients.get(cand.proxy_key) is not client
                    self._clear_session(
                        proxy_key=cand.proxy_key,
                        notify=False,
                        expected_gen=start_gen if start_gen else None,
                        require_gen_match=stale,
                    )
                if (
                    getattr(client, "connected", False)
                    and hasattr(client, "ble_disconnect")
                    and addr_int in (getattr(client, "ble_connected_addrs", None) or ())
                ):
                    _spawn_bg_task(self._bg_tasks, client.ble_disconnect(addr_int), name=f"gatt-cancel-disc:{cand.proxy_key}")
                raise
            except Exception as exc:
                self.last_gatt_error = f"{cand.proxy_key} -> {cand.ble_mac}: {exc}"
                if not replace_primary:
                    stale = self._clients.get(cand.proxy_key) is not client
                    self._clear_session(
                        proxy_key=cand.proxy_key,
                        notify=False,
                        expected_gen=start_gen if start_gen else None,
                        require_gen_match=stale,
                    )
                if (
                    getattr(client, "connected", False)
                    and hasattr(client, "ble_disconnect")
                    and addr_int in (getattr(client, "ble_connected_addrs", None) or ())
                ):
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(client.ble_disconnect(addr_int), timeout=1.5)
                self._record_cand_failure(cand.proxy_key, cand.ble_mac)
                health.record_outcome(False)
                self._breaker_for(cand.proxy_key).record_failure()
                return False
    def _resolve_device_rssi_map(
        self,
        *,
        target_did: str = "",
        target_mac: str = "",
    ) -> dict[str, _DeviceProxyRssiSample] | None:
        tdid = target_did.strip()
        if tdid:
            pmap = self._device_proxy_rssi.get(tdid)
            if pmap:
                return pmap
        tmac = target_mac.strip().upper()
        if not tmac and tdid:
            dev = self.state.devices.get(tdid)
            if dev is not None and dev.mac:
                tmac = dev.mac.strip().upper()
        if tmac:
            pmap = self._device_proxy_rssi.get(tmac)
            if pmap:
                return pmap
        return None
    def _proxy_link_penalty(self, proxy_key: str, client: Any) -> tuple[float, float]:
        health = self._health.get(proxy_key)
        sr = health.success_rate if health is not None else 0.75
        rtt = self._effective_rtt(proxy_key, client)
        rtt_pen = min(float(rtt), 200.0) * 0.05 if isinstance(rtt, (int, float)) else 0.0
        ack_ms = health.ema_ack_ms if health is not None else None
        ack_pen = min(float(ack_ms), 2500.0) * 0.004 if isinstance(ack_ms, (int, float)) else 0.0
        return sr, rtt_pen + ack_pen
    def resolve_device_proxy_assignment(
        self,
        *,
        target_did: str = "",
        target_mac: str = "",
        require_adv_tx: bool = False,
        now: float | None = None,
    ) -> tuple[str, str]:
        """Compute hysteresis-stabilized ``(owner_proxy, backup_proxy)`` with soft-cap load balancing."""
        akey = target_did.strip() or target_mac.strip().upper()
        dev_rssi_map = self._resolve_device_rssi_map(target_did=target_did, target_mac=target_mac)
        if not akey or not dev_rssi_map:
            return ("", "")

        t = time.monotonic() if now is None else now
        assign_counts: dict[str, int] = {}
        for dkey, prev_aff in self._device_affinity.items():
            if dkey != akey and prev_aff.owner_proxy:
                assign_counts[prev_aff.owner_proxy] = assign_counts.get(prev_aff.owner_proxy, 0) + 1

        scored: list[tuple[int, float, float, str]] = []
        by_proxy: dict[str, tuple[int, float, float]] = {}
        for k, cl in self._clients.items():
            if not getattr(cl, "connected", False):
                continue
            if require_adv_tx and not getattr(cl, "supports_adv_tx", False):
                continue
            sample = dev_rssi_map.get(k)
            if sample is None or (t - sample.last_seen) > _AFFINITY_STALE_S:
                continue
            br = self._breakers.get(k)
            br_tier = 2 if (br is None or br.healthy) else (1 if br.state is BreakerState.HALF_OPEN else 0)
            sr, link_pen = self._proxy_link_penalty(k, cl)
            extra_assigned = max(0, assign_counts.get(k, 0) - _LOAD_BALANCE_SOFT_CAP)
            load_pen = min(_LOAD_BALANCE_MAX_PENALTY_DB, extra_assigned * _LOAD_BALANCE_PENALTY_DB)
            comp = float(sample.ema_rssi) + (sr - 0.5) * 10.0 - link_pen - load_pen
            scored.append((br_tier, comp, float(sample.ema_rssi), k))
            by_proxy[k] = (br_tier, comp, float(sample.ema_rssi))

        if not scored:
            return ("", "")
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        top_tier, top_comp, top_rssi, top_pk = scored[0]

        prev = self._device_affinity.get(akey)
        owner = top_pk
        owner_rssi = top_rssi
        assigned_at = t
        if prev is not None and prev.owner_proxy in by_proxy:
            o_tier, o_comp, o_rssi = by_proxy[prev.owner_proxy]
            if (
                prev.owner_proxy == top_pk
                or (
                    o_tier >= top_tier
                    and o_tier >= 2
                    and (
                        (t - prev.assigned_at) < _AFFINITY_COOLDOWN_S
                        or top_comp < (o_comp + _AFFINITY_HYSTERESIS_DB)
                    )
                )
            ):
                owner = prev.owner_proxy
                owner_rssi = o_rssi
                assigned_at = prev.assigned_at

        backup = next((pk for _tier, _c, _r, pk in scored if pk != owner), "")
        if require_adv_tx and prev is not None and prev.owner_proxy != owner:
            prev_cl = self._clients.get(prev.owner_proxy)
            if prev_cl is not None and getattr(prev_cl, "connected", False) and not getattr(prev_cl, "supports_adv_tx", False):
                return (owner, backup)
        if prev is not None and prev.owner_proxy == owner:
            prev.backup_proxy = backup
            prev.owner_rssi = owner_rssi
            prev.assigned_at = assigned_at
            self._device_affinity.move_to_end(akey)
        else:
            _put_lru(
                self._device_affinity,
                akey,
                DeviceProxyAffinity(
                    owner_proxy=owner,
                    backup_proxy=backup,
                    owner_rssi=owner_rssi,
                    assigned_at=assigned_at,
                    preferred_bearer=prev.preferred_bearer if prev is not None else "",
                    ema_ack_ms=prev.ema_ack_ms if prev is not None else None,
                ),
                _MAX_AFFINITY_ENTRIES,
            )
        return (owner, backup)
    def record_device_ack(
        self,
        target_did: str,
        latency_ms: float,
        *,
        proxy_key: str = "",
        bearer: str = "",
    ) -> None:
        """Record real end-to-end command ACK RTT onto proxy health and device affinity."""
        if not math.isfinite(latency_ms):
            return
        val = max(1.0, min(10000.0, float(latency_ms)))
        akey = target_did.strip()
        pk = proxy_key.strip()
        eff_bearer = bearer
        if not pk and akey:
            last_tx = self._last_tx_proxy.pop(akey, None)
            if last_tx is not None:
                pk = last_tx[0]
                if not eff_bearer:
                    eff_bearer = last_tx[1]
        if pk and pk not in self._configs and pk not in self._clients:
            matched_pk = ""
            for ck, cl in self._clients.items():
                if getattr(cl, "name", None) == pk:
                    matched_pk = ck
                    break
            if not matched_pk:
                pk_upper = pk.upper()
                for s in self.active_sessions:
                    if s.ble_mac.upper() == pk_upper:
                        matched_pk = s.proxy_key
                        break
            if not matched_pk and akey:
                existing_aff = self._device_affinity.get(akey)
                if existing_aff is not None and existing_aff.owner_proxy:
                    matched_pk = existing_aff.owner_proxy
            pk = matched_pk
        if pk and (pk in self._configs or pk in self._clients):
            self._health_for(pk).record_ack_latency(val)
        if not akey:
            return
        aff = self._device_affinity.get(akey)
        if aff is None:
            if not pk:
                return
            aff = DeviceProxyAffinity(owner_proxy=pk, assigned_at=time.monotonic())
            _put_lru(self._device_affinity, akey, aff, _MAX_AFFINITY_ENTRIES)
        else:
            self._device_affinity.move_to_end(akey)
        aff.ema_ack_ms = (
            val if aff.ema_ack_ms is None else (1.0 - _RSSI_EWMA_ALPHA) * aff.ema_ack_ms + _RSSI_EWMA_ALPHA * val
        )
        aff.last_ack_at = time.monotonic()
        if eff_bearer:
            aff.preferred_bearer = eff_bearer
    def device_assignments_snapshot(self, now: float | None = None) -> dict[str, dict[str, Any]]:
        t = time.monotonic() if now is None else now
        return {
            akey: {
                "owner_proxy": aff.owner_proxy,
                "backup_proxy": aff.backup_proxy,
                "owner_rssi": round(aff.owner_rssi, 1),
                "preferred_bearer": aff.preferred_bearer,
                "ema_ack_ms": round(aff.ema_ack_ms, 1) if aff.ema_ack_ms is not None else None,
                "age_s": round(max(0.0, t - aff.assigned_at), 1) if aff.assigned_at > 0 else None,
            }
            for akey, aff in self._device_affinity.items()
        }
    def _select_ordered_gatt_sessions(
        self,
        *,
        target_did: str = "",
        target_mac: str = "",
    ) -> list[tuple[ActiveGattSession, Any]]:
        """Rank live GATT sessions by direct MAC hit, assigned owner proxy, and per-device RSSI."""
        sessions = self.active_sessions
        if not sessions:
            return []
        norm_mac = target_mac.strip().upper()
        if not norm_mac and target_did:
            dev = self.state.devices.get(target_did.strip())
            if dev is not None and dev.mac:
                norm_mac = dev.mac.strip().upper()
        owner_proxy, _backup = self.resolve_device_proxy_assignment(target_did=target_did, target_mac=norm_mac)
        dev_rssi_map = self._resolve_device_rssi_map(target_did=target_did, target_mac=norm_mac)
        now = time.monotonic()
        ranked: list[tuple[int, int, float, ActiveGattSession, Any]] = []
        for sess in sessions:
            cl = self._clients.get(sess.proxy_key)
            if cl is None or not getattr(cl, "connected", False):
                continue
            direct_hit = 1 if (norm_mac and sess.ble_mac == norm_mac) else 0
            owner_hit = 1 if (owner_proxy and sess.proxy_key == owner_proxy) else 0
            sr, link_pen = self._proxy_link_penalty(sess.proxy_key, cl)
            target_rssi = sess.ema_rssi if sess.ema_rssi is not None else float(sess.rssi)
            if dev_rssi_map is not None:
                sample = dev_rssi_map.get(sess.proxy_key)
                if sample is not None and (now - sample.last_seen) <= _DEVICE_RSSI_TTL_S:
                    target_rssi = float(sample.ema_rssi)
            score = target_rssi + (sr - 0.5) * 16.0 - link_pen
            ranked.append((direct_hit, owner_hit, score, sess, cl))
        ranked.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return [(s, cl) for _d, _o, _sc, s, cl in ranked]
    def _select_adv_tx_clients(
        self,
        *,
        target_did: str = "",
        target_mac: str = "",
        retry_attempt: int = 0,
    ) -> list[tuple[str, Any]]:
        now = time.monotonic()
        cluster_pri, cluster_sec = self.elect_cluster_roles(now=now)
        dev_rssi_map = self._resolve_device_rssi_map(target_did=target_did, target_mac=target_mac)
        owner_proxy, backup_proxy = self.resolve_device_proxy_assignment(
            target_did=target_did, target_mac=target_mac, require_adv_tx=True, now=now
        )
        untargeted = (not target_did and not target_mac) or dev_rssi_map is None
        ranked: list[tuple[int, float, str, Any]] = []
        for key, client in list(self._clients.items()):
            if not (getattr(client, "connected", False) and getattr(client, "supports_adv_tx", False)):
                continue
            br = self._breakers.get(key)
            if br is not None and br.state is BreakerState.OPEN and retry_attempt <= 0:
                continue
            br_tier = 2 if (br is None or br.healthy) else (1 if br.state is BreakerState.HALF_OPEN else 0)
            sr, link_pen = self._proxy_link_penalty(key, client)
            score = sr * 20.0 - link_pen
            if dev_rssi_map is not None:
                sample = dev_rssi_map.get(key)
                target_rssi = (
                    float(sample.ema_rssi)
                    if (sample is not None and (now - sample.last_seen) <= _DEVICE_RSSI_TTL_S)
                    else -105.0
                )
                score += target_rssi
            if untargeted:
                if key == cluster_pri:
                    score += 14.0 if retry_attempt == 0 else 4.0
                elif key == cluster_sec:
                    score += 14.0 if retry_attempt > 0 else 10.0
            elif retry_attempt == 0 and owner_proxy and key == owner_proxy:
                score += 4.0
            elif retry_attempt > 0 and backup_proxy and key == backup_proxy:
                score += 10.0
            ranked.append((br_tier, score, key, client))
        if len(ranked) <= 1:
            return [(k, cl) for _, _, k, cl in ranked]
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [(k, cl) for _, _, k, cl in ranked[:_MAX_CONCURRENT_ADV_PROXIES]]
