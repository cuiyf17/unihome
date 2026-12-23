# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeMeshTransportSplitMixin2:
    __slots__ = ()

    async def _async_verify_command(self, pending: _PendingMeshVerify) -> None:
        key = (pending.did, pending.siid, pending.piid)
        rec_start = self._health_tracker.get(pending.did)
        start_gen = rec_start.generation if rec_start is not None else None

        def _still_active() -> bool:
            return not self._stopped and self._pending_cmd_verify.get(key) is pending

        retried_any = False

        def _confirm_if_matched() -> bool:
            if not pending.matched:
                return False
            self._cmd_verify_stats["confirmed"] += 1
            if retried_any:
                self._cmd_verify_stats["recovered"] += 1
            return True

        try:
            if not pending.already_waited:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(pending.event.wait(), timeout=self._verify_wait_s)
            if _confirm_if_matched():
                return

            for attempt in range(1, self.command_retries + 1):
                if _confirm_if_matched() or not _still_active():
                    return
                lock = self._write_locks.setdefault(pending.did, asyncio.Lock())
                async with lock:
                    if _confirm_if_matched() or not _still_active():
                        return
                    dev = self.state.devices.get(pending.did)
                    if dev is None or dev.pri_address <= 0 or meshmod.is_group_address(dev.pri_address):
                        return
                    dst, access, _notify = _encode_set_access(
                        dev, pending.siid, pending.piid, pending.target, self.state.next_tid()
                    )
                    pdus = await self._prepare_and_build_pdus(dst, access, count=2)
                    if not pdus:
                        break
                    retry_bearer = ""
                    if attempt % 2 == 1:
                        prev_meta = self._last_tx_meta.get(dev.did)
                        prev_b = prev_meta[1] if prev_meta is not None else ""
                        if prev_b == "gatt_proxy" and self.pool.has_adv_tx:
                            retry_bearer = "adv_0x2a"
                        elif prev_b == "adv_0x2a" and self.pool.has_active_gatt:
                            retry_bearer = "gatt"
                    pending.received_any = False
                    ok, r_bearer, _detail = await self._dispatch_pool_pdus(
                        pdus,
                        target_did=dev.did,
                        target_mac=dev.mac,
                        prefer_bearer=retry_bearer,
                        retry_attempt=attempt,
                    )
                    if ok:
                        retried_any = True
                        self._cmd_verify_stats["retries"] += 1
                        self._record_last_tx(dev.did, time.monotonic(), r_bearer)
                if _confirm_if_matched() or not _still_active():
                    return
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(pending.event.wait(), timeout=self._verify_wait_s)
                if _confirm_if_matched():
                    return

            if _confirm_if_matched() or not _still_active():
                return

            lock = self._write_locks.setdefault(pending.did, asyncio.Lock())
            async with lock:
                if _confirm_if_matched() or not _still_active():
                    return
                rec_cur = self._health_tracker.get(pending.did)
                if self._health_monitor_enabled and rec_cur is not None and rec_cur.probe_inflight:
                    return
                dev = self.state.devices.get(pending.did)
                if dev is None or dev.pri_address <= 0 or meshmod.is_group_address(dev.pri_address):
                    return
                dst, access = _encode_get_access(dev, pending.siid, pending.piid)
                get_pdus = await self._prepare_and_build_pdus(dst, access, count=2)
                if get_pdus:
                    pending.received_any = False
                    q_ok, _q_bearer, _q_detail = await self._dispatch_pool_pdus(
                        get_pdus, target_did=dev.did, target_mac=dev.mac
                    )
                    if q_ok:
                        self._cmd_verify_stats["queries"] += 1

            if _confirm_if_matched() or not _still_active():
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(pending.event.wait(), timeout=self._verify_get_wait_s)
            if not _confirm_if_matched() and pending.received_any and _still_active():
                self._cmd_verify_stats["mismatches"] += 1
                self.bus.publish(
                    PROP,
                    PropValue(
                        key=PropKey(pending.did, pending.siid, pending.piid),
                        value=pending.last_reported,
                        code=0,
                        source=self.kind,
                    ),
                )
            elif not _confirm_if_matched() and not pending.received_any and _still_active():
                self._cmd_verify_stats["unacked"] += 1
                if self._health_monitor_enabled:
                    if self._health_tracker.submit_suspect_evidence(
                        pending.did, reason="verify_unacked", generation=start_gen
                    ):
                        self._probe_scheduler.wake()
                else:
                    self.mark_device_unreachable(pending.did, emit=True)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            _LOG.debug(
                "esphome_mesh verify task failed for %s (%d,%d): %s",
                pending.did,
                pending.siid,
                pending.piid,
                exc,
            )
        finally:
            if self._pending_cmd_verify.get(key) is pending:
                self._pending_cmd_verify.pop(key, None)
            if pending.did not in self.state.devices:
                lk = self._write_locks.get(pending.did)
                if lk is not None and not lk.locked():
                    self._write_locks.pop(pending.did, None)
    def verify_stats(self) -> dict[str, Any]:
        """Return command ACK verification counters, EWMA ACK latency, and configuration."""
        return {
            "command_verify": self.command_verify,
            "command_retries": self.command_retries,
            "avg_ack_ms": round(self.avg_ack_ms, 1) if self.avg_ack_ms is not None else None,
            "command_verify_stats": dict(self._cmd_verify_stats),
            "heard_devices": len(self._heard_prop_dids),
            "keys_ready": self.state.keys_ready,
            "seq_available": self.state.seq_available,
            "seq_unavailable_reason": self.state.seq_unavailable_reason,
            "mesh_device_count": sum(1 for d in self.state.devices.values() if d.pri_address > 0),
            "channel": self.channel,
            "health": self.health_diagnostics(),
        }
    def _on_gatt_connected(self, _sess: ActiveGattSession) -> None:
        mark_connected(self)
        self._lifeguard.set_proxy_state(True, conflict=self._all_proxies_conflicted())
        self._probe_scheduler.wake()
        for d in self.state.devices.values():
            if d.pri_address > 0 and d.did not in self._reset_dids and d.did not in self._unreachable_dids:
                self.bus.publish(AVAILABILITY, AvailEvent(d.did, True, self.kind, origin=self))
    def _on_gatt_disconnected(self) -> None:
        if not self.pool.has_connected_proxy and not self.pool.has_adv_tx:
            self._lifeguard.set_proxy_state(False, conflict=False)
            for d in self.state.devices.values():
                if d.pri_address > 0:
                    self.bus.publish(AVAILABILITY, AvailEvent(d.did, False, self.kind, origin=self))
    @property
    def supports_push(self) -> bool:
        return True
    def _all_proxies_conflicted(self) -> bool:
        return bool(
            self.pool.has_connected_proxy
            and not getattr(self.pool, "has_unconflicted_proxy", True)
        )
    def has_push(self, did: str) -> bool:
        if self._all_proxies_conflicted():
            return False
        return bool(
            self.health.connected
            and self.can_reach(did)
            and (self.pool.has_connected_proxy or did in self._heard_prop_dids)
        )
    def has_verified_push(self, did: str) -> bool:
        """Return True only after receiving a live Mesh state/event message for *did*."""
        return bool(self.has_push(did) and did in self._heard_prop_dids)
    def has_pushed_key(
        self,
        did: str,
        siid: int,
        piid: int,
        *,
        max_age_s: float | None = None,
    ) -> bool:
        """Return True when live push is active and *(siid, piid)* was heard for *did*."""
        si = int(siid)
        pi = int(piid)
        if not (self.has_verified_push(did) and (si, pi) in self._heard_prop_keys.get(did, ())):
            return False
        if max_age_s is not None:
            ts = self._heard_prop_key_ts.get((did, si, pi))
            if ts is None or (time.monotonic() - ts) > float(max_age_s):
                return False
        return True
    def is_push_only_read(self, did: str) -> bool:
        """Return True when active Mesh reads for *did* cannot run on the current proxy pool."""
        dev = self.state.devices.get(did)
        if dev is None or _is_sleepy_mesh_device(dev):
            return True
        has_gatt = bool(getattr(self.pool, "has_gatt_proxy", False))
        has_adv_tx = bool(getattr(self.pool, "has_adv_tx", False))
        if not (has_gatt or has_adv_tx):
            return True
        if self._all_proxies_conflicted() and not has_gatt:
            return True
        return False
    @property
    def channel(self) -> str:
        """Current active Mesh bearer: ``'gatt_proxy'``, ``'adv_0x2a'``, or ``'passive'``."""
        if self.pool.active_session is not None:
            return "gatt_proxy"
        if self.pool.has_adv_tx:
            return "adv_0x2a"
        return "passive"
    async def start(self) -> None:
        self._stopped = False
        if self.state.path is not None and not getattr(self.state, "_loaded", False):
            await asyncio.to_thread(self.state.load)
        if self.state.proxy_health_seeds:
            self.pool.import_health_seeds(self.state.proxy_health_seeds)
        if self._key_provider is not None:
            self.sync_keys(persist=False)
        if self.state.seq_corrupted:
            mark_error(self, self.state.seq_unavailable_reason)
        else:
            if self.state.keys_ready:
                self.state.ensure_rpl_isolation(persist=False)
                self.state.apply_startup_stride(persist=False)
                self._refresh_decoder()
            if self.state.keys_ready:
                try:
                    await self.state.ensure_seq_reserved(1, fsync=True)
                except (MeshSeqUnavailableError, OSError) as exc:
                    mark_error(self, str(exc))
            if self.state._dirty:
                try:
                    await self.state.flush(fsync=True)
                except OSError as exc:
                    mark_error(self, f"mesh SEQ persist failed: {exc}")
        if self._esphome_manager is not None and self._mgr_detach is None:
            self._mgr_detach = self.pool.attach_esphome_manager(self._esphome_manager)
        if self._unsub_mesh_learn is None:
            self._unsub_mesh_learn = self.adapter.add_mesh_listener(self._learn_from_message)
        self._attach_adv_health_listener()
        self._register_health_devices()
        await self.pool.start()
        mark_connected(self)
        infos = await self.list_devices()
        self.bus.publish(DEVICES, DevicesEvent(self.kind, infos, origin=self))
        for info in infos:
            self.bus.publish(AVAILABILITY, AvailEvent(info.did, bool(info.online), self.kind, origin=self))
        if self._health_monitor_enabled:
            self._probe_scheduler.start()
    async def stop(self) -> None:
        self._stopped = True
        await self._probe_scheduler.stop()
        for pending in list(self._pending_cmd_verify.values()):
            if pending.task is not None and not pending.task.done():
                pending.task.cancel()
        self._pending_cmd_verify.clear()
        if self._cmd_verify_tasks:
            await asyncio.gather(*list(self._cmd_verify_tasks), return_exceptions=True)
            self._cmd_verify_tasks.clear()
        if self._unsub_mesh_learn is not None:
            with contextlib.suppress(Exception):
                self._unsub_mesh_learn()
            self._unsub_mesh_learn = None
        if self._unsub_adv_health is not None:
            with contextlib.suppress(Exception):
                self._unsub_adv_health()
            self._unsub_adv_health = None
        if self._mgr_detach is not None:
            with contextlib.suppress(Exception):
                self._mgr_detach()
            self._mgr_detach = None
        await self.pool.stop()
        seeds = self.pool.export_health_seeds()
        if seeds and not proxy_seeds_within_epsilon(seeds, self.state.proxy_health_seeds):
            self.state.update_proxy_health_seeds(seeds, schedule=False)
        await self.state.flush(fsync=True)
        self.health.connected = False
        self.health.state = "idle"
        self._write_locks.clear()
        self._heard_dids.clear()
        self._heard_ts.clear()
        self._unacked_streak.clear()
        self._last_adv_seen_ts.clear()
        self._health_tracker.clear()
        self._heard_prop_dids.clear()
        self._heard_prop_keys.clear()
        self._heard_prop_key_ts.clear()
        for d in self.state.devices.values():
            if d.pri_address > 0:
                self.bus.publish(AVAILABILITY, AvailEvent(d.did, False, self.kind, origin=self))
    def _device_infos(self) -> list[DeviceInfo]:
        online = self.pool.has_connected_proxy or self.channel != "passive"
        return [
            DeviceInfo(
                did=d.did,
                model=d.model,
                name=d.did,
                mac=d.mac or None,
                protocol="mesh",
                online=False if (d.did in self._reset_dids or d.did in self._unreachable_dids) else online,
            )
            for d in self.state.devices.values()
            if d.pri_address > 0
        ]
    async def list_devices(self) -> list[DeviceInfo]:
        return self._device_infos()
    def can_reach(self, did: str) -> bool:
        dev = self.state.devices.get(did)
        return (
            dev is not None
            and dev.pri_address > 0
            and self.state.keys_ready
            and self.state.seq_available
            and did not in self._reset_dids
        )
    async def _prepare_and_build_pdus(self, dst: int, access: bytes, *, count: int = 2) -> list[bytes]:
        async with self._seq_alloc_lock:
            await self._async_prepare_seq(count)
            return self._build_pdus(dst, access)
    async def _async_prepare_seq(self, count: int = 1) -> None:
        if self.state.has_reserved_seq(count):
            return
        try:
            await self.state.ensure_seq_reserved(count, fsync=True)
        except (MeshSeqUnavailableError, OSError) as exc:
            reason = self.state.seq_unavailable_reason or str(exc)
            mark_error(self, reason)
            raise TransportError(reason) from exc
    def _build_pdus(self, dst: int, access: bytes) -> list[bytes]:
        if self.decoder is None:
            return []
        dec_iv = int(getattr(self.decoder, "iv_index", 0) or 0)
        if dec_iv > self.state.iv_index:
            self.state.update_iv_index(dec_iv, persist=True)
        est_len = len(access) + 4
        seg_cnt = 1 if est_len <= 15 else (est_len + 11) // 12
        try:
            seq = self.state.next_seq(seg_cnt)
        except MeshSeqUnavailableError as exc:
            reason = self.state.seq_unavailable_reason or str(exc)
            mark_error(self, reason)
            raise TransportError(reason) from exc
        pdus, _used = self.decoder.build_access_pdus(
            dst,
            access,
            seq=seq,
            iv_index=self.state.tx_iv_index,
        )
        return pdus
    def _refresh_decoder(self) -> None:
        self.decoder = self._build_decoder()
        self.pool.decoder = self.decoder
        self._sync_mesh_to_adapter()
    def _require_ready(self) -> None:
        if not self.state.keys_ready or self.decoder is None:
            raise TransportError("mesh keys not configured")
        if not self.state.seq_available:
            reason = self.state.seq_unavailable_reason or "mesh SEQ allocation paused"
            mark_error(self, reason)
            raise TransportError(reason)
    def _require_device(self, did: str) -> MeshDeviceSpec:
        dev = self.state.devices.get(did)
        if dev is None or dev.pri_address <= 0:
            raise NotSupported(f"unknown mesh device: {did}")
        return dev
    async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
        self._require_ready()
        key_list = list(keys)
        if not key_list:
            return []
        results: list[PropValue | None] = [None] * len(key_list)
        active_items: list[tuple[int, PropKey, MeshDeviceSpec]] = []
        for idx, k in enumerate(key_list):
            dev = self._require_device(k.did)
            if meshmod.is_group_address(dev.pri_address):
                raise NotSupported(f"mesh group address does not support get_props: {k.did}")
            if _is_sleepy_mesh_device(dev):
                pkey = (k.did, int(k.siid), int(k.piid))
                cached = self._cached_props.get(pkey, _MISSING)
                ts = self._cached_prop_ts.get(pkey)
                if (
                    cached is not _MISSING
                    and not self._all_proxies_conflicted()
                    and ts is not None
                    and (time.monotonic() - ts) <= _SLEEPY_CACHE_TTL_S
                ):
                    results[idx] = PropValue(key=k, value=cached, code=0, source=self.kind)
                    continue
                if _LOG.isEnabledFor(logging.DEBUG) and cached is not _MISSING:
                    _LOG.debug(
                        "esphome_mesh sleepy cache bypass %s %d:%d (conflicted=%s age=%s)",
                        k.did,
                        k.siid,
                        k.piid,
                        self._all_proxies_conflicted(),
                        f"{time.monotonic() - ts:.1f}s" if ts is not None else "none",
                    )
                raise NotSupported(f"passive/battery mesh device does not support active get_props: {k.did}")
            active_items.append((idx, k, dev))

        if not active_items:
            return [r for r in results if r is not None]

        if self._all_proxies_conflicted() and not getattr(self.pool, "has_gatt_proxy", False):
            if _LOG.isEnabledFor(logging.DEBUG):
                _LOG.debug(
                    "esphome_mesh get_props failover: all connected proxies report subscription_conflict (%s)",
                    [k.did for _, k, _ in active_items[:6]],
                )
            raise TransportError("all ESPHome BLE proxies report advertisement subscription conflict")

        self._active_writes += 1
        try:
            return await self._get_props_inner(results, active_items)
        finally:
            self._active_writes -= 1
    async def _get_props_inner(
        self,
        results: list[PropValue | None],
        active_items: list[tuple[int, PropKey, MeshDeviceSpec]],
    ) -> list[PropValue]:
        async with self._seq_alloc_lock:
            await self._async_prepare_seq(max(1, len(active_items) * 2))

        async def _fetch_one(
            k: PropKey, dev: MeshDeviceSpec, *, mark_unreachable: bool = True
        ) -> PropValue:
            dst, access = _encode_get_access(dev, k.siid, k.piid)
            pdus = await self._prepare_and_build_pdus(dst, access, count=2)
            fut = self.correlator.register(dst, k.siid, k.piid)
            t0 = time.monotonic()
            try:
                ok, bearer, detail = await self._dispatch_pool_pdus(pdus, target_did=dev.did, target_mac=dev.mac)
                if not ok:
                    fut.cancel()
                    mark_error(self, detail)
                    raise TransportError(detail)
                try:
                    reply = await asyncio.wait_for(fut, timeout=self.ack_timeout_s)
                except TimeoutError as exc:
                    if mark_unreachable:
                        if self._health_monitor_enabled:
                            if self._health_tracker.submit_suspect_evidence(k.did, reason="get_timeout"):
                                self._probe_scheduler.wake()
                        else:
                            self.mark_device_unreachable(k.did, emit=True)
                    raise DeviceOffline(f"mesh get timeout for {k.did} {k.siid}:{k.piid}", code=-704083036) from exc
            finally:
                if not fut.done():
                    fut.cancel()
            self._mark_device_heard(dev.did)
            rtt_ms = (time.monotonic() - t0) * 1000.0
            self._record_link_rtt(rtt_ms, dev.did)
            self._record_ack_rtt(dev.did, rtt_ms, bearer=bearer)
            val = self._extract_reply_value(dev, k.siid, k.piid, reply)
            self._cache_prop_value(dev.did, k.siid, k.piid, val)
            return PropValue(key=k, value=val, code=0, source=self.kind)

        if len(active_items) == 1:
            idx, k, dev = active_items[0]
            results[idx] = await _fetch_one(k, dev)
        else:
            sem = asyncio.Semaphore(_GET_CONCURRENCY)

            async def _bounded_fetch(k: PropKey, dev: MeshDeviceSpec) -> PropValue | BaseException:
                async with sem:
                    try:
                        return await _fetch_one(k, dev, mark_unreachable=False)
                    except (DeviceOffline, NotSupported, TransportError) as exc:
                        return exc

            tasks = [asyncio.create_task(_bounded_fetch(k, dev)) for _idx, k, dev in active_items]
            try:
                fetched = await asyncio.gather(*tasks)
            except BaseException:
                for t in tasks:
                    if not t.done():
                        t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            ok_count = sum(1 for item in fetched if isinstance(item, PropValue) and item.code == 0)
            first_err: BaseException | None = None
            offline_dids: set[str] = set()
            for (idx, k, _dev), item in zip(active_items, fetched, strict=True):
                if isinstance(item, PropValue):
                    results[idx] = item
                else:
                    if first_err is None:
                        first_err = item
                    if isinstance(item, DeviceOffline):
                        offline_dids.add(k.did)
                    results[idx] = PropValue(key=k, value=None, code=-4001, source=self.kind)
            if ok_count == 0 and first_err is not None:
                for odid in offline_dids:
                    self.mark_device_unreachable(odid, emit=True)
                raise first_err
        return [r for r in results if r is not None]
    @staticmethod
    def _extract_reply_value(dev: MeshDeviceSpec, siid: int, piid: int, msg: meshmod.MeshMessage) -> Any:
        if msg.kind == "onoff":
            return bool(msg.data.get("on"))
        if msg.kind == "miot_status":
            fmt = dev.formats.get((siid, piid), "")
            return meshmod.decode_miot_value(fmt, bytes(msg.data.get("raw") or b""), miot_type=msg.data.get("miot_type"))
        pct_scale = meshmod.is_pct_sig_lightness_model(getattr(dev, "model", ""))
        if msg.kind == "lightness":
            return meshmod.sig_lightness_to_miot(
                msg.data["lightness"], dev.formats, getattr(dev, "prop_ranges", None), (2, 2), pct_scale=pct_scale
            )
        if msg.kind == "ctl_temp":
            return int(msg.data["temperature"])
        if msg.kind == "ctl":
            return (
                int(msg.data["temperature"])
                if piid == 3
                else meshmod.sig_lightness_to_miot(
                    msg.data["lightness"], dev.formats, getattr(dev, "prop_ranges", None), (2, 2), pct_scale=pct_scale
                )
            )
        if msg.kind == "light_hsl":
            return (
                meshmod.sig_lightness_to_miot(
                    msg.data["lightness"], dev.formats, getattr(dev, "prop_ranges", None), (2, 2)
                )
                if piid == 2
                else msg.data.get("rgb")
            )
        return msg.data
