# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_bridge' == '__init__' else _il.import_module('.mqtt_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _GatewayRootTransportSplitMixin1:
    __slots__ = ()

    def _cancel_ping_probe(self) -> None:
        task, self._ping_probe_task = self._ping_probe_task, None
        if task is not None and not task.done():
            task.cancel()
    def _on_ping_rtt(self, rtt_ms: float) -> None:
        self._ping_cb_count += 1
        ms = max(0.0, float(rtt_ms))
        if self._rtt_from_op:
            # Drop the initial op-level RTT estimate once real broker PINGRESP arrives.
            self._rtt_from_op = False
            self._rtt_spike_pending = False
            self.health.rtt_ms_ewma = None
            self._has_ping_rtt = True
            self._record_rtt(ms, clock=None)
            return
        cur = self.health.rtt_ms_ewma
        if cur is not None and cur >= 40.0 and ms < cur * 0.4:
            # Recover immediately from a cold-start event-loop stall once normal low-latency pings arrive.
            self._rtt_spike_pending = False
            self.health.rtt_ms_ewma = None
            self._has_ping_rtt = True
            self._record_rtt(ms, clock=None)
            return
        if self._has_ping_rtt and cur is not None and ms > max(cur * 5.0, 50.0) and not self._rtt_spike_pending:
            self._rtt_spike_pending = True
            self._record_rtt(min(ms, max(cur * 2.5, 25.0)), clock=None)
            return
        self._rtt_spike_pending = False
        self._has_ping_rtt = True
        self._record_rtt(ms, clock=None)
    async def _warm_ping_before_ready(self) -> None:
        ping_fn = getattr(getattr(self.bridge, "client", None), "ping", None)
        if not callable(ping_fn):
            return
        with contextlib.suppress(Exception):
            before = self._ping_cb_count
            rtt = float(await ping_fn(timeout=0.5))
            if self._ping_cb_count == before:
                self._on_ping_rtt(rtt)
        if self._has_ping_rtt and (self.health.rtt_ms_ewma or 0.0) >= 40.0:
            await asyncio.sleep(0)
            with contextlib.suppress(Exception):
                before = self._ping_cb_count
                rtt2 = float(await ping_fn(timeout=0.5))
                if self._ping_cb_count == before:
                    self._on_ping_rtt(rtt2)
    async def ping(self, did: str | None = None, *, timeout: float = 5.0) -> float:
        """Measure MQTT broker link RTT via PINGREQ/PINGRESP (optionally verifying *did* reachability)."""
        self._require_connected()
        if did is not None and not self.can_reach(did):
            raise NotSupported(f"gateway_root cannot reach {did}")
        fn = getattr(getattr(self.bridge, "client", None), "ping", None)
        if callable(fn):
            before = self._ping_cb_count
            try:
                rtt = float(await fn(timeout=timeout))
            except (MqttError, OSError, TimeoutError) as exc:
                raise TransportError(f"gateway_root ping failed: {exc}") from exc
            if self._ping_cb_count == before:
                self._on_ping_rtt(rtt)
            return rtt
        return float(self.health.rtt_ms_ewma or 0.0)
    def _schedule_ping_probe(self) -> None:
        if not callable(getattr(getattr(self.bridge, "client", None), "ping", None)):
            return
        if (
            self._has_ping_rtt
            and self.health.rtt_ms_ewma is not None
            and self.health.rtt_ms_ewma < 40.0
        ):
            return
        self._cancel_ping_probe()
        with contextlib.suppress(RuntimeError):
            loop = asyncio.get_running_loop()

            async def _probe() -> None:
                ok = False
                for delay in (0.0, 0.5, 1.5, 3.0):
                    if delay > 0.0:
                        await asyncio.sleep(delay)
                    if not self.bridge.connected:
                        return
                    try:
                        await self.ping(timeout=2.0)
                        ok = True
                        break
                    except Exception:
                        continue
                if not ok:
                    return
                for _ in range(2):
                    if not self.bridge.connected or (self.health.rtt_ms_ewma or 0.0) < 40.0:
                        return
                    await asyncio.sleep(0.25)
                    if not self.bridge.connected:
                        return
                    with contextlib.suppress(Exception):
                        await self.ping(timeout=2.0)

            task = loop.create_task(_probe(), name="gwroot-ping-probe")
            self._ping_probe_task = task
            bg_tasks = getattr(self.bridge, "_bg_tasks", None)
            if isinstance(bg_tasks, set):
                bg_tasks.add(task)
                task.add_done_callback(bg_tasks.discard)

            def _clear_task(done_t: asyncio.Task[None]) -> None:
                if self._ping_probe_task is done_t:
                    self._ping_probe_task = None

            task.add_done_callback(_clear_task)
    def _on_bridge_error(self, exc: BaseException) -> None:
        mark_error(self, exc, count=True, disconnect=True)
        self.health.state = "connecting"
        self._has_ping_rtt = False
        self._rtt_spike_pending = False
        self._cancel_ping_probe()
    def set_peers(self, peers: Iterable[GatewayRootTransport]) -> None:
        """Register sibling ``GatewayRootTransport`` instances for multi-gateway Mesh failover."""
        self._peers = tuple(p for p in peers if p is not self)
    def _clear_active_mesh_state(self) -> None:
        self._active_mesh_read_ok.clear()
        self._mesh_read_backoff_until.clear()
        self._miio_rpc_dead_until = 0.0
        self._miio_rpc_warned = False
    def _on_bridge_state(self, connected: bool) -> None:
        if connected:
            mark_connected(self, state="connected", clock=None)
            self._schedule_ping_probe()
        else:
            mark_error(self, "broker connection lost", count=False, disconnect=False)
            self.health.connected = False
            self.health.state = "connecting"
            self._has_ping_rtt = False
            self._rtt_spike_pending = False
            self._cancel_ping_probe()
            self._clear_active_mesh_state()
        gw_did = self.bridge._gateway_did()
        if gw_did:
            self.bridge._emit_avail(gw_did, connected)
    # -- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        await self.bridge.start()
        self.health.connected = self.bridge.connected
    async def stop(self) -> None:
        self._cancel_ping_probe()
        await self.bridge.stop()
        self._last_op_rtt_ms.clear()
        self._clear_active_mesh_state()
        self._has_ping_rtt = False
        self._rtt_spike_pending = False
        self.health.connected = False
        self.health.state = "idle"
    def _recovery_device(self) -> DeviceInfo:
        gw_did_fn = getattr(self.bridge, "_gateway_did", None)
        gw_did = self.config.gateway_did or (gw_did_fn() if callable(gw_did_fn) else None) or ""
        gw_dev = self.bridge.devices.get(gw_did) if gw_did else None
        if gw_dev is None and self.config.host:
            ip_matches = [d for d in self.bridge.devices.values() if d.ip == self.config.host]
            gw_dev = next(
                (d for d in ip_matches if ".gateway." in (d.model or "").lower()),
                ip_matches[0] if ip_matches else None,
            )
        token = (gw_dev.token if gw_dev is not None and gw_dev.token else None) or self.config.gateway_token
        model = gw_dev.model if gw_dev is not None and gw_dev.model else ""
        did = gw_dev.did if gw_dev is not None and gw_dev.did else (gw_did or f"gwroot:{self.config.host}")
        mac = gw_dev.mac if gw_dev is not None and gw_dev.mac else None
        extra = dict(gw_dev.extra) if gw_dev is not None and isinstance(gw_dev.extra, dict) else {}
        return DeviceInfo(did=did, model=model, ip=self.config.host, mac=mac, token=token, extra=extra)
    async def _default_mqtt_recover(
        self,
        *,
        runner: Any = None,
        host_runner: Any = None,
    ) -> Any:
        from .root import RootManager

        dev = self._recovery_device()
        return await RootManager().recover_mqtt_service(
            dev,
            port=self.config.port,
            model_class=self.config.model_class or None,
            runner=runner,
            host_runner=host_runner,
        )
    def recovery_snapshot(self) -> dict[str, Any]:
        fn = getattr(self.bridge, "recovery_snapshot", None)
        if callable(fn):
            return fn()
        return {"enabled": bool(self.config.auto_recover_mqtt), "status": "idle"}
    def set_auto_recover_mqtt(self, enabled: bool) -> None:
        self.config.auto_recover_mqtt = bool(enabled)
        fn = getattr(self.bridge, "set_auto_recover_mqtt", None)
        if callable(fn):
            fn(bool(enabled))
    async def recover_mqtt(
        self,
        *,
        force: bool = True,
        runner: Any = None,
        host_runner: Any = None,
    ) -> Any:
        trigger = getattr(self.bridge, "trigger_mqtt_recovery", None)
        if not callable(trigger):
            raise TransportError("bridge does not support MQTT recovery")
        fn = (
            (lambda: self._default_mqtt_recover(runner=runner, host_runner=host_runner))
            if (runner is not None or host_runner is not None)
            else None
        )
        return await trigger(force=force, recover_fn=fn)
    # -- gateway control ---------------------------------------------------
    async def control(self, action: str, *, did: str | None = None, seconds: int = 60,
                      dry_run: bool = True, confirm: str | None = None, root_word: str | None = None,
                      shell: Any = None) -> dict[str, Any]:
        """Pair / force pair / parent scan / stop / remove / reboot; a plan unless confirmed."""
        children = [
            d
            for d in self.bridge.devices
            if d.startswith("lumi.") and d != _ctl.GATEWAY_DID and d != self.config.gateway_did
        ]
        p = _ctl.plan(action, self.config.host, did=did, seconds=seconds,
                      zigbee_send_topic=self.config.zigbee_send_topic, children=children)
        publish = self.bridge.publish if self.bridge.connected else None
        res = await _ctl.execute(p, dry_run=dry_run, confirm=confirm, root_word=root_word,
                                 publish=publish, shell=shell)
        if res.get("ran"):
            if action == "force_pair":
                self.bridge.arm_force_pair(seconds)
            elif action == "pair_stop":
                self.bridge.disarm_force_pair()
        return res
    def set_excluded(self, excluded: Iterable[str]) -> None:
        """Skip excluded DIDs in reachability checks and bridge push decoding."""
        self._excluded = normalize_excluded(excluded)
        fn = getattr(self.bridge, "set_excluded", None)
        if callable(fn):
            fn(self._excluded)
    def is_device_offline_authoritative(self, did: str) -> bool:
        """Return True only while connected and *did* is actively owned and non-sleepy."""
        if did.startswith(("blt.", "proxy.")):
            return False
        if not (self.health.connected and self.bridge.connected):
            return False
        if self._is_foreign_unheard_mesh(did):
            return False
        dev = self.bridge.devices.get(did)
        if dev is not None and is_sleepy_device_info(dev):
            return False
        return True
    # -- discovery ---------------------------------------------------------
    def add_devices(self, devices: Iterable[DeviceInfo], *, gateway_did: str | None = None) -> int:
        return self.bridge.add_devices(devices, gateway_did=gateway_did)
    async def list_devices(self) -> list[DeviceInfo]:
        return list(self.bridge.devices.values())
    def _set_op_rtt(self, did: str, rtt_ms: float) -> None:
        if did not in self._last_op_rtt_ms and len(self._last_op_rtt_ms) >= 4096:
            self._last_op_rtt_ms.pop(next(iter(self._last_op_rtt_ms)), None)
        self._last_op_rtt_ms[did] = rtt_ms
    def pop_op_rtt_ms(self, did: str) -> float | None:
        """Return and clear the measured local RTT (ms) for ``did`` on this transport."""
        return self._last_op_rtt_ms.pop(did, None)
    def _is_foreign_unheard_mesh(self, did: str) -> bool:
        if did in self.bridge.heard or not self._is_mesh_subdevice(did):
            return False
        dev = self.bridge.devices.get(did)
        gw_did = self.bridge._gateway_did()
        if dev is None or not gw_did or did == gw_did:
            return False
        if dev.parent_did not in (None, "", "0", gw_did):
            return True
        return any(p.bridge.connected and did in p.bridge.heard for p in self._peers)
    def is_standby_for(self, did: str) -> bool:
        """True when *did* is a BLE Mesh subdevice currently backed by a sibling gateway."""
        return self._is_foreign_unheard_mesh(did)
    def can_reach(self, did: str) -> bool:
        if not (self.bridge.connected and did not in self._excluded and did in self.bridge.devices):
            return False
        if self._is_mesh_group(did):
            return did in self.bridge.heard or bool(self.bridge.mesh_group_members.get(did))
        if self._is_foreign_unheard_mesh(did):
            dev = self.bridge.devices.get(did)
            gw_did = self.bridge._gateway_did()
            return bool(self._peers) or bool(dev is not None and gw_did and dev.parent_did == gw_did)
        return True
    def has_push(self, did: str) -> bool:
        """Per-device push check: Zigbee/gateway push immediately; BLE/Mesh only once a live prop/event pushed."""
        if not self.can_reach(did) or self.is_standby_for(did):
            return False
        if self._is_mesh_subdevice(did) or self._is_ble(did) or self._is_mesh_group(did):
            return did in self.bridge.prop_pushed
        return True
    def is_push_only_read(self, did: str) -> bool:
        """Return True when reads for *did* only consult local push cache."""
        if did in self._active_mesh_read_ok:
            return False
        return self._is_push_only_read(did)
    def has_pushed_key(self, did: str, siid: int, piid: int) -> bool:
        """Return True when *(siid, piid)* has actually been pushed for *did*."""
        if not self.can_reach(did) or self.is_standby_for(did):
            return False
        if self._is_mesh_subdevice(did) or self._is_ble(did) or self._is_mesh_group(did):
            return (siid, piid) in self.bridge.prop_pushed_keys.get(did, ())
        return True
    def prefer_local_active_mesh(self, did: str) -> bool:
        """Return True once this gateway has answered at least one active BLE Mesh get_properties RPC."""
        return bool(self._active_mesh_read_ok)
    # -- control -----------------------------------------------------------
    async def get_props(
        self,
        keys: Iterable[PropKey],
        *,
        allow_active_mesh: bool = False,
    ) -> list[PropValue]:
        keys = list(keys)
        if not keys:
            return []
        self._require_connected()
        for k in keys:
            self._last_op_rtt_ms.pop(k.did, None)
        if self.bridge.miio_ack_seen:
            self._miio_rpc_dead_until = 0.0
        now = self.bridge.clock()
        pending = [k for k in keys if not self.bridge.fresh((k.did, k.siid, k.piid))]
        active_mesh_dids: set[str] = set()
        if pending:
            rpc_dead = (not self.bridge.miio_ack_seen) and now < self._miio_rpc_dead_until
            if not rpc_dead:
                for k in pending:
                    did = k.did
                    if (
                        (allow_active_mesh or did in self._active_mesh_read_ok)
                        and self._is_mains_mesh_subdevice(did)
                        and now >= self._mesh_read_backoff_until.get(did, 0.0)
                    ):
                        active_mesh_dids.add(did)
        non_skipped = [
            k for k in pending if not self._is_push_only_read(k.did) or k.did in active_mesh_dids
        ]
        if non_skipped and all(k.did in active_mesh_dids for k in non_skipped):
            req_timeout = min(self.config.get_timeout, self.config.mesh_get_timeout)
        else:
            req_timeout = self.config.get_timeout
        t0 = time.monotonic()
        hit_ts: dict[tuple[str, int, int], float] = {}
        collected = (
            await self._request_and_collect(
                pending,
                req_timeout,
                hit_ts=hit_ts,
                active_mesh_dids=active_mesh_dids,
            )
            if non_skipped
            else {}
        )
        ok_collected = {k: pv for k, pv in collected.items() if pv.code == 0}
        if ok_collected:
            self._record_arrival_rtt(ok_collected, hit_ts, t0)
        if active_mesh_dids:
            ack_now = self.bridge.clock()
            for did in active_mesh_dids:
                did_got = [pv for (d, _s, _p), pv in collected.items() if d == did]
                if any(pv.code == 0 for pv in did_got):
                    self._active_mesh_read_ok.add(did)
                    self._mesh_read_backoff_until.pop(did, None)
                    self._miio_rpc_dead_until = 0.0
                elif did_got:
                    self._miio_rpc_dead_until = 0.0
                elif not self.bridge.miio_ack_seen:
                    self._miio_rpc_dead_until = ack_now + _MIIO_RPC_DEAD_COOLDOWN_S
                    if not self._miio_rpc_warned:
                        self._miio_rpc_warned = True
                        _LOG.warning(
                            "gateway_root %s:%s did not reply on miio/command_ack for BLE Mesh read "
                            "(%s); confirm openmiio_agent is running on the gateway (stock mosquitto only bridges Zigbee)",
                            self.config.host,
                            self.config.port,
                            did,
                        )
                else:
                    if did not in self._mesh_read_backoff_until and len(self._mesh_read_backoff_until) >= 4096:
                        self._mesh_read_backoff_until.pop(next(iter(self._mesh_read_backoff_until)), None)
                    self._mesh_read_backoff_until[did] = ack_now + _MESH_READ_BACKOFF_S
        out: list[PropValue] = []
        for k in keys:
            tup = (k.did, k.siid, k.piid)
            pv = collected.get(tup)
            if pv is None:
                cached = self.bridge.cache.get(tup)
                if cached is not None and (not self._is_mesh_subdevice(k.did) or self.bridge.fresh(tup)):
                    pv = cached
            if pv is None:
                push_only = (self._is_push_only_read(k.did) and k.did not in self._active_mesh_read_ok) or (
                    k.did in active_mesh_dids
                )
                code = CODE_NO_VALUE if push_only else -1
                pv = PropValue(key=k, value=None, code=code, source=self.kind)
            elif pv.code == 0 and tup not in collected and k.did not in self._last_op_rtt_ms and self.bridge.fresh(tup):
                self._set_op_rtt(k.did, 0.2)
            out.append(pv)
        return out
    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        values = list(values)
        if not values:
            return []
        self._require_connected()
        by_did: dict[str, list[PropValue]] = {}
        for v in values:
            self._last_op_rtt_ms.pop(v.key.did, None)
            self.bridge._prop_diff.invalidate_key(v.key.did, v.key.siid, v.key.piid)
            if self._is_ble(v.key.did):
                raise NotSupported(f"{v.key.did} is a BLE sensor; not writable via gateway")
            by_did.setdefault(v.key.did, []).append(v)
        want = {(v.key.did, v.key.siid, v.key.piid): v for v in values}
        # listen before publishing so an echo during publish() is not lost
        t0 = time.monotonic()

        def _encode_zigbee_set(did: str, items: list[Any]) -> bytes:
            return zigbee_conv.encode_set(did, items, model=self._device_model(did))

        hit_ts: dict[tuple[str, int, int], float] = {}
        echoes = await self._publish_and_collect(
            set(want),
            self.config.set_timeout,
            by_did,
            mgl03_conv.encode_miio_set,
            _encode_zigbee_set,
            write_values=want,
            hit_ts=hit_ts,
        )
        if echoes:
            self._record_arrival_rtt(echoes, hit_ts, t0)
        out: list[PropValue] = []
        fallback_items: list[tuple[int, PropValue, list[str]]] = []
        for idx, v in enumerate(values):
            tup = (v.key.did, v.key.siid, v.key.piid)
            echo = echoes.get(tup)
            res = echo if echo is not None else PropValue(
                key=v.key, value=v.value, code=CODE_TIMEOUT, source=self.kind
            )
            if res.code in _GROUP_FALLBACK_CODES and self._is_mesh_group(v.key.did):
                members = [
                    m for m in self.bridge.mesh_group_members_for(v.key.did)
                    if m not in self._excluded and not self._is_mesh_group(m)
                ]
                if members:
                    fallback_items.append((idx, v, members))
            out.append(res)

        if fallback_items:
            member_by_did: dict[str, list[PropValue]] = {}
            member_want: dict[tuple[str, int, int], PropValue] = {}
            for _idx, v, members in fallback_items:
                for m_did in members:
                    pv = PropValue(
                        key=PropKey(m_did, v.key.siid, v.key.piid),
                        value=v.value,
                        source=self.kind,
                    )
                    member_by_did.setdefault(m_did, []).append(pv)
                    member_want[(m_did, v.key.siid, v.key.piid)] = pv
            if member_want:
                fb_t0 = time.monotonic()
                m_echoes = await self._publish_and_collect(
                    set(member_want),
                    self.config.set_timeout,
                    member_by_did,
                    mgl03_conv.encode_miio_set,
                    _encode_zigbee_set,
                    write_values=member_want,
                    pace_every=4,
                    pace_delay=0.02,
                )
                fb_ms = max(0.0, (time.monotonic() - fb_t0) * 1000.0)
                link_ms = (
                    float(self.health.rtt_ms_ewma)
                    if self._has_ping_rtt and self.health.rtt_ms_ewma is not None
                    else None
                )
                for idx, v, members in fallback_items:
                    ok_any = any(
                        (e := m_echoes.get((m_did, v.key.siid, v.key.piid))) is not None and e.code in (0, 1)
                        for m_did in members
                    )
                    if ok_any:
                        ok_pv = PropValue(key=v.key, value=v.value, code=0, source=self.kind)
                        out[idx] = ok_pv
                        self.bridge._emit_prop(ok_pv)
                        self._set_op_rtt(v.key.did, min(fb_ms, link_ms) if link_ms is not None else fb_ms)
        return out
    async def call_action(self, call: ActionCall) -> dict:
        self._require_connected()
        if self._is_ble(call.did):
            raise NotSupported(f"{call.did} is a BLE device; actions not supported via gateway")
        if self._is_gateway_miio(call.did):
            self._miio_req_id = (self._miio_req_id + 1) % 2_000_000_000 or 1
            topic = self.config.miio_send_topic
            payload = dumps_bytes({
                "id": int(self._miio_req_id),
                "method": "action",
                "params": {"did": call.did, "siid": call.siid, "aiid": call.aiid, "in": list(call.params)},
            })
        else:
            miot_map = zigbee_conv.lumi_miot_prop_map(self._device_model(call.did))
            mapped = miot_map.get((call.siid, 1)) if call.aiid == 1 else None
            if mapped is not None and mapped[0] in ("4.1.85", "4.2.85", "4.3.85") and mapped[1] == "bool":
                pv = self.bridge.cache.get((call.did, call.siid, 1))
                if pv is None:
                    lk = _cat_conv.lumi_key(mapped[0])
                    if lk is not None:
                        pv = self.bridge.cache.get((call.did, lk[0], lk[1]))
                cur_val = pv.value if pv is not None else None
                if cur_val is None:
                    got = await self.get_props([PropKey(call.did, call.siid, 1)])
                    if got and got[0].code == 0:
                        cur_val = got[0].value
                target = not (cur_val is True or cur_val == 1)
                res = await self.set_props([PropValue(PropKey(call.did, call.siid, 1), target)])
                if not res or res[0].code != 0:
                    raise TransportError(f"gateway_root zigbee toggle failed: {res[0].code if res else -1}")
                return {"code": 0, "did": call.did, "siid": call.siid, "aiid": call.aiid}
            topic = self.config.zigbee_send_topic
            payload = zigbee_conv.encode_action(call)
        t0 = time.monotonic()
        try:
            await self.bridge.publish(topic, payload)
        except TimeoutError as exc:
            raise AmbiguousTransportError(f"gateway_root action timed out: {exc}") from exc
        except (NotSupported, AmbiguousTransportError, TransportError):
            raise
        except (MqttError, OSError) as exc:
            if "not connected" in str(exc).lower():
                raise TransportError(str(exc)) from exc
            if "timeout" in str(exc).lower() or isinstance(exc.__cause__, TimeoutError):
                raise AmbiguousTransportError(f"gateway_root action timed out: {exc}") from exc
            raise TransportError(str(exc)) from exc
        if self._has_ping_rtt and self.health.rtt_ms_ewma is not None:
            act_ms = max(0.0, (time.monotonic() - t0) * 1000.0)
            self._set_op_rtt(call.did, min(act_ms, float(self.health.rtt_ms_ewma)))
        return {"code": 0, "did": call.did, "siid": call.siid, "aiid": call.aiid}
    @property
    def supports_push(self) -> bool:
        return True
    # -- internals ---------------------------------------------------------
    def _require_connected(self) -> None:
        if not self.bridge.connected:
            raise TransportError("gateway_root bridge is not connected")
    def _device_model(self, did: str) -> str | None:
        dev = self.bridge.devices.get(did)
        return (dev.model or None) if dev is not None else None
    def _is_ble(self, did: str) -> bool:
        dev = self.bridge.devices.get(did)
        if dev is None:
            return False
        proto = (dev.protocol or "").strip().lower()
        if proto in ("ble", "bt") or did.startswith("blt."):
            return True
        if proto in ("mesh", "ble_mesh"):
            return False
        return _cat_conv.model_kind(dev.model) == "ble"
    def _is_mesh_subdevice(self, did: str) -> bool:
        if self._is_mesh_group(did):
            return False
        dev = self.bridge.devices.get(did)
        if dev is None or mgl03_conv.is_gateway_model(dev.model) or _cat_conv.model_kind(dev.model) == "gateway":
            return False
        if (dev.protocol or "").strip().lower() in ("mesh", "ble_mesh"):
            return True
        if is_mesh_urn((dev.urn or "").strip().lower()):
            return True
        return _cat_conv.model_kind(dev.model) == "mesh"
    def _record_arrival_rtt(
        self,
        items: Mapping[tuple[str, int, int], Any],
        hit_ts: Mapping[tuple[str, int, int], float],
        t0: float,
    ) -> None:
        now = time.monotonic()
        op_rtts: list[float] = []
        link_ms = (
            float(self.health.rtt_ms_ewma)
            if self._has_ping_rtt and self.health.rtt_ms_ewma is not None
            else None
        )
        min_ts_by_did: dict[str, float | None] = {}
        for k in items:
            did_hit = k[0]
            ts = hit_ts.get(k)
            cur = min_ts_by_did.get(did_hit)
            if ts is not None and (cur is None or ts < cur):
                min_ts_by_did[did_hit] = ts
            elif did_hit not in min_ts_by_did:
                min_ts_by_did[did_hit] = None
        for did_hit, min_ts in min_ts_by_did.items():
            did_rtt = max(0.0, ((min_ts if min_ts is not None else now) - t0) * 1000.0)
            self._set_op_rtt(did_hit, min(did_rtt, link_ms) if link_ms is not None else did_rtt)
            op_rtts.append(did_rtt)
        if op_rtts and not self._has_ping_rtt:
            self._rtt_from_op = True
            self._record_rtt(min(op_rtts), clock=None)
