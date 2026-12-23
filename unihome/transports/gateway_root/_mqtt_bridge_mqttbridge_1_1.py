# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_bridge' == '__init__' else _il.import_module('.mqtt_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MqttBridgeSplitMixin1:
    __slots__ = ()

    def on_write_ack(self, cb: Callable[[str, int, int, int], None]) -> Callable[[], None]:
        """Register a listener for ``miio/command_ack`` write confirmations."""
        self._write_ack_cbs.append(cb)

        def _unsub() -> None:
            with contextlib.suppress(ValueError):
                self._write_ack_cbs.remove(cb)

        return _unsub
    def on_prop(self, cb: Callable[[PropValue], None]) -> Callable[[], None]:
        """Register a listener for ``PropValue`` updates decoded by this bridge."""
        self._prop_cbs.append(cb)

        def _unsub() -> None:
            with contextlib.suppress(ValueError):
                self._prop_cbs.remove(cb)

        return _unsub
    def recovery_snapshot(self) -> dict[str, Any]:
        """Return secret-free status of optional local MQTT broker recovery."""
        return {
            "enabled": bool(self.config.auto_recover_mqtt),
            "status": self.recovery_status,
            "reason": self.recovery_reason,
            "hint": self.recovery_hint,
            "attempts": int(self.recovery_attempts),
            "max_attempts": int(self.config.recover_max_attempts),
            "cooldown_s": float(self.config.recover_cooldown_s),
            "last_attempt_ts": float(self.recovery_last_attempt_ts),
            "last_ok_ts": float(self.recovery_last_ok_ts),
        }
    def set_auto_recover_mqtt(self, enabled: bool) -> None:
        """Toggle automatic local MQTT recovery live; re-enabling clears backoff/terminal state."""
        on = bool(enabled)
        self.config.auto_recover_mqtt = on
        if on:
            self.recovery_attempts = 0
            self._recovery_last_mono = 0.0
            if self.recovery_status not in ("idle", "recovering", "recovered", "already_listening"):
                self.recovery_status = "idle"
                self.recovery_reason = ""
                self.recovery_hint = ""
    def _clear_recovery_error(self) -> None:
        self._refused_streak = 0
        self.recovery_attempts = 0
        self._recovery_last_mono = 0.0
        if self.recovery_status not in ("idle", "recovered", "already_listening"):
            self.recovery_status = "idle"
            self.recovery_reason = ""
            self.recovery_hint = ""
    def _restore_devices_online(self, restore: Iterable[str] | None = None) -> None:
        gw_did = self._gateway_did()
        target_dids = list(restore) if restore is not None else [
            did for did, dev in self.devices.items() if dev.online is False
        ]
        for did in target_dids:
            dev = self.devices.get(did)
            if dev is None or dev.online is True:
                continue
            if not (
                not gw_did
                or did == gw_did
                or did.startswith("lumi.")
                or (
                    dev.parent_did == gw_did
                    if self._is_mesh_dev(dev)
                    else dev.parent_did in (None, "", "0", gw_did)
                )
            ):
                continue
            dev.online = True
            self._emit_avail(did, True)
    async def trigger_mqtt_recovery(
        self,
        *,
        force: bool = False,
        recover_fn: Callable[[], Awaitable[Any]] | None = None,
    ) -> Any:
        """Run one serialized local MQTT recovery attempt and optionally reconnect immediately."""
        from .root import MqttRecoveryResult

        fn = recover_fn or self.mqtt_recover
        if fn is None:
            return MqttRecoveryResult(
                status="unsupported_model",
                ok=False,
                reason="no MQTT recovery handler configured",
                hint="请确认网关已接入并具备管理权限。",
            )
        async with self._recovery_lock:
            self.recovery_status = "recovering"
            self.recovery_attempts += 1
            self._recovery_last_mono = self.clock()
            self.recovery_last_attempt_ts = time.time()
            try:
                res = await fn()
            except Exception as exc:
                res = MqttRecoveryResult(
                    status="start_failed",
                    ok=False,
                    reason=f"recovery raised {type(exc).__name__}",
                    hint="请检查网关网络与管理权限后手动重试。",
                )
            self.recovery_status = str(getattr(res, "status", "start_failed"))
            self.recovery_reason = str(getattr(res, "reason", "") or "")[:200]
            self.recovery_hint = str(getattr(res, "hint", "") or "")[:240]
            if getattr(res, "ok", False):
                self.recovery_last_ok_ts = time.time()
                if force and not self.connected and not self._stopping:
                    with contextlib.suppress(Exception):
                        await self.client.disconnect()
                    try:
                        await self._open()
                    except Exception as exc:
                        if self.on_error is not None:
                            self.on_error(exc)
                        _LOG.debug("gateway_root immediate reconnect after recovery failed: %s", type(exc).__name__)
                    else:
                        self.reconnects += 1
                        cur_task = asyncio.current_task()
                        rtask = self._reconnect_task
                        if rtask is not None and rtask is not cur_task and not rtask.done():
                            self._reconnect_task = None
                            rtask.cancel()
                        self._refused_streak = 0
                        self.recovery_attempts = 0
                        self._recovery_last_mono = 0.0
                        if self.devices:
                            self._emit_devices()
                        self._restore_devices_online()
            elif self.recovery_status in ("permission_denied", "unsupported_model"):
                self.recovery_attempts = max(
                    self.recovery_attempts,
                    max(1, int(self.config.recover_max_attempts)),
                )
            return res
    def add_devices(self, devices: Iterable[DeviceInfo], *, gateway_did: str | None = None) -> int:
        """Seed or refresh gateway subdevices after cloud sync without clobbering live state."""
        if gateway_did and not self.config.gateway_did:
            self.config.gateway_did = gateway_did
        added = 0
        changed = False
        batch: list[DeviceInfo] = []
        for d in devices:
            batch.append(d)
            if (
                (self.config.gateway_did and d.did == self.config.gateway_did)
                or (self.config.host and d.ip == self.config.host and ".gateway." in (d.model or "").lower())
            ):
                if d.token and not self.config.gateway_token:
                    self.config.gateway_token = d.token
                if d.model and not self.config.model_class:
                    from .root import RootManager

                    klass = RootManager().classify(d)
                    if klass != "unknown":
                        self.config.model_class = klass
            if not d.did or d.did in self._excluded:
                continue
            cur = self.devices.get(d.did)
            if cur is None:
                if len(self.devices) >= 4096:
                    break
                self.devices[d.did] = d
                added += 1
                changed = True
            else:
                if not cur.model and d.model:
                    cur.model = d.model
                    changed = True
                if not cur.urn and d.urn:
                    cur.urn = d.urn
                    changed = True
                if not cur.name and d.name:
                    cur.name = d.name
                    changed = True
                if not cur.mac and d.mac:
                    cur.mac = d.mac
                    changed = True
                if not cur.protocol and d.protocol:
                    cur.protocol = d.protocol
                    changed = True
                if not cur.parent_did and d.parent_did:
                    cur.parent_did = d.parent_did
                    changed = True
                if cur.online is None and d.online is not None:
                    cur.online = d.online
                    changed = True
                if d.extra:
                    for ek, ev in d.extra.items():
                        if ev is not None and ek not in cur.extra:
                            cur.extra[ek] = ev
                            changed = True
        self._index_group_members(batch)
        if changed:
            self._gw_did_dirty = True
            if self.connected:
                self._emit_devices()
        return added
    def record_mesh_group_members(self, group_did: str, member_dids: Iterable[Any]) -> None:
        """Cache observed BLE Mesh group member DIDs locally for WAN-outage fallback."""
        if not isinstance(group_did, str) or not group_did or group_did in self._excluded:
            return
        cur = list(self.mesh_group_members.get(group_did, ()))
        seen = set(cur)
        for item in member_dids:
            m_did = item.get("did") if isinstance(item, Mapping) else item
            if (
                not isinstance(m_did, str)
                or not m_did
                or m_did == group_did
                or m_did in self._excluded
                or m_did in seen
            ):
                continue
            if len(cur) >= 256:
                break
            seen.add(m_did)
            cur.append(m_did)
        if cur:
            if group_did not in self.mesh_group_members and len(self.mesh_group_members) >= 512:
                self.mesh_group_members.pop(next(iter(self.mesh_group_members)), None)
            self.mesh_group_members[group_did] = cur
    def mesh_group_members_for(self, group_did: str) -> list[str]:
        """Return deduplicated local member DIDs for *group_did*."""
        out: list[str] = []
        seen: set[str] = set()

        def _add(m_did: Any) -> None:
            if (
                isinstance(m_did, str)
                and m_did
                and m_did != group_did
                and m_did not in self._excluded
                and m_did not in seen
            ):
                seen.add(m_did)
                out.append(m_did)

        for m in self.mesh_group_members.get(group_did, ()):
            _add(m)
        gdev = self.devices.get(group_did)
        if gdev is not None and isinstance(gdev.extra, Mapping):
            for key in ("members", "group_members", "child_dids"):
                raw = gdev.extra.get(key)
                if isinstance(raw, (list, tuple, set)):
                    for item in raw:
                        _add(item.get("did") if isinstance(item, Mapping) else item)
        for d in self.devices.values():
            if not isinstance(d.extra, Mapping):
                continue
            if d.extra.get("group_did") == group_did:
                _add(d.did)
            groups = d.extra.get("groups")
            if isinstance(groups, (list, tuple, set)) and group_did in groups:
                _add(d.did)
        return out
    def _index_group_members(self, devices: Iterable[DeviceInfo]) -> None:
        for d in devices:
            if not d.did or d.did in self._excluded or not isinstance(d.extra, Mapping):
                continue
            for key in ("members", "group_members", "child_dids"):
                raw = d.extra.get(key)
                if isinstance(raw, (list, tuple, set)):
                    self.record_mesh_group_members(d.did, raw)
            gdid = d.extra.get("group_did")
            if isinstance(gdid, str) and gdid:
                self.record_mesh_group_members(gdid, (d.did,))
            groups = d.extra.get("groups")
            if isinstance(groups, (list, tuple, set)):
                for g in groups:
                    if isinstance(g, str) and g:
                        self.record_mesh_group_members(g, (d.did,))
    def _emit_avail(self, did: str, online: bool) -> None:
        self.bus.publish(AVAILABILITY, AvailEvent(did, online, TransportKind.GATEWAY_ROOT, origin=self._origin))
    def _emit_devices(self) -> None:
        self.bus.publish(
            DEVICES,
            DevicesEvent(TransportKind.GATEWAY_ROOT, list(self.devices.values()), origin=self._origin),
        )
    def _on_bus_prop(self, pv: Any) -> None:
        if isinstance(pv, PropValue) and pv.code == 0 and pv.origin != self.instance_id:
            self._prop_diff.invalidate_key(pv.key.did, pv.key.siid, pv.key.piid)
            if self._zigbee_gate is not None:
                self._zigbee_gate.invalidate_device(pv.key.did)
    async def start(self) -> None:
        self._stopping = False
        if self._unsub_prop is None:
            self._unsub_prop = self.bus.subscribe(PROP, self._on_bus_prop)
        if not _cat_conv.is_loaded():
            await asyncio.to_thread(_cat_conv.load)
        self.client.on_message(self._on_message)
        hook = getattr(self.client, "on_close", None)
        if callable(hook):
            hook(self._on_lost)
        try:
            await self._open()
        except Exception as exc:
            if self.on_error is not None:
                self.on_error(exc)
            _LOG.warning(
                "gateway_root %s:%d failed to connect at startup (%s); retrying in background "
                "(check gateway root / local MQTT port)",
                self.config.host,
                self.config.port,
                type(exc).__name__,
            )
            # the gateway is down at boot: keep trying in the background (the caller still
            # sees this first failure), else it stays down until the entry is reloaded
            self._last_start_refused = _is_connection_refused(exc)
            if not self._stopping and (self._reconnect_task is None or self._reconnect_task.done()):
                self._reconnect_task = asyncio.get_running_loop().create_task(
                    self._reconnect([], boot=True))
            raise
        if self.devices:
            self._emit_devices()
    async def _open(self) -> None:
        await self.client.connect()
        try:
            topics = list(self.config.subscribe_topics)
            if self.config.subscribe_topics == DEFAULT_SUB_TOPICS and "central/report" not in topics:
                topics.append("central/report")
            await self.client.subscribe(topics)
            if self._disconnect_grace is not None:
                self._disconnect_grace.cancel()
                self._disconnect_grace = None
            self._connected_at = self.clock()
            if self.on_pre_connected is not None:
                with contextlib.suppress(Exception):
                    await self.on_pre_connected()
        except BaseException:
            with contextlib.suppress(Exception):
                await self.client.disconnect()
            raise
        self._set_connected(True)
    async def stop(self) -> None:
        self._stopping = True
        if self._unsub_prop is not None:
            self._unsub_prop()
            self._unsub_prop = None
        self._force_pair_until = 0.0
        if self._disconnect_grace is not None:
            self._disconnect_grace.cancel()
            self._disconnect_grace = None
        bg = list(self._bg_tasks)
        self._bg_tasks.clear()
        await cancel_tasks(bg, exclude_current=False)
        task, self._reconnect_task = self._reconnect_task, None
        await cancel_tasks((task,), exclude_current=False)
        self._set_connected(False)
        await self.client.disconnect()
    def set_excluded(self, excluded: Iterable[str]) -> None:
        """Skip excluded DIDs during push decoding."""
        self._excluded = normalize_excluded(excluded)
        self._gw_did_dirty = True
    def fresh(self, tup: tuple[str, int, int]) -> bool:
        """True when a cached value exists and is younger than ``cache_ttl``."""
        ts = self.cache_ts.get(tup)
        if ts is None or tup not in self.cache:
            return False
        ttl = self.config.cache_ttl
        if not self.cache_from_push.get(tup, True):
            dev = self.devices.get(tup[0])
            if dev is not None and self._is_mesh_dev(dev):
                ttl = min(ttl, _POLL_CACHE_TTL_S)
        return (self.clock() - ts) < ttl
    def _set_connected(self, value: bool) -> None:
        self.connected = value
        if self.on_state is not None:
            self.on_state(value)
    # -- lost connection -> offline + backoff reconnect --------------------
    @staticmethod
    def _is_mesh_dev(dev: DeviceInfo) -> bool:
        did = dev.did
        if did.startswith("group."):
            return False
        proto = (dev.protocol or "").strip().lower()
        if proto in ("mesh", "ble_mesh") or is_mesh_urn((dev.urn or "").strip().lower()):
            return True
        return _cat_conv.model_kind(dev.model) == "mesh"
    def _mark_all_offline(self, dids: set[str] | None = None) -> None:
        for dev in self.devices.values():
            if dids is not None and dev.did not in dids:
                continue
            if dev.online is not False:
                dev.online = False
                self._emit_avail(dev.did, False)
    def _on_lost(self) -> None:
        if self._stopping or not self.connected:
            return
        _LOG.warning("gateway_root broker connection lost; reconnecting")
        self._set_connected(False)
        session_s = max(0.0, self.clock() - self._connected_at) if self._connected_at else 0.0
        gw_did = self._gateway_did()
        owned_dids = {
            d.did
            for d in self.devices.values()
            if not gw_did
            or d.did == gw_did
            or d.did.startswith("lumi.")
            or (
                (d.parent_did == gw_did or d.did in self.heard)
                if self._is_mesh_dev(d)
                else (d.parent_did in (None, "", "0", gw_did) or d.did in self.heard)
            )
        }
        was_online = [d for d in self.devices.values() if d.did in owned_dids and d.online is not False]
        self.heard.clear()
        self.prop_pushed.clear()
        self.prop_pushed_keys.clear()
        if self._disconnect_grace is not None:
            self._disconnect_grace.cancel()
            self._disconnect_grace = None
        if self.config.disconnect_grace > 0:
            loop = asyncio.get_running_loop()

            def _expire() -> None:
                self._disconnect_grace = None
                if not self._stopping and not self.connected:
                    self._mark_all_offline(owned_dids)

            self._disconnect_grace = loop.call_later(self.config.disconnect_grace, _expire)
        else:
            self._mark_all_offline(owned_dids)
        self.cache.clear()
        self.cache_ts.clear()
        self.cache_from_push.clear()
        self._prop_diff.clear()
        if self._zigbee_gate is not None:
            self._zigbee_gate.clear()
        self.miio_ack_seen = False
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = asyncio.get_running_loop().create_task(
                self._reconnect([d.did for d in was_online], session_s=session_s))
    async def _reconnect(self, restore: list[str], *, boot: bool = False, session_s: float = 0.0) -> None:
        """Reopen with backoff. ``boot``: the first start failed; retry quietly (debug logs
        only) and announce the devices once connected, as a successful start does."""
        backoff = Backoff(self.config.reconnect_min, self.config.reconnect_max, jitter="spread")
        stable_s = stable_after(self.config.reconnect_max)
        settle_s = min(1.0, self.config.reconnect_min)
        fails = 1 if boot else 0
        started_mono = self.clock()
        refused_streak = 1 if (boot and self._last_start_refused) else 0
        self._refused_streak = refused_streak
        immediate_retry = False
        first_wait = True
        if boot:
            backoff.failed()
        while not self._stopping:
            if immediate_retry:
                immediate_retry = False
            else:
                if first_wait and not boot and session_s > 0.0:
                    wait = after_session(backoff, session_s, stable_s=stable_s, settle_s=settle_s)
                else:
                    wait = extended_delay(backoff, fails)
                    if self.config.auto_recover_mqtt:
                        wait = min(wait, 15.0)
                first_wait = False
                await asyncio.sleep(wait)
            if self._stopping:
                return
            with contextlib.suppress(Exception):  # best-effort cleanup
                await self.client.disconnect()
            try:
                await self._open()
            except Exception as exc:
                fails += 1
                refused = _is_connection_refused(exc)
                refused_streak = (refused_streak + 1) if refused else 0
                self._refused_streak = refused_streak
                if refused and refused_streak == 1 and fails > 1:
                    backoff.reset()
                    fails = 1
                if self.on_error is not None:
                    self.on_error(exc)
                if not boot and (fails <= 3 or fails % 10 == 0):
                    _LOG.info("gateway_root reconnect failed (%d): %s", fails, type(exc).__name__)
                else:
                    _LOG.debug("gateway_root reconnect failed (%d): %s", fails, type(exc).__name__)
                if (
                    refused
                    and self.config.auto_recover_mqtt
                    and self.mqtt_recover is not None
                    and refused_streak >= max(1, int(self.config.recover_min_failures))
                    and (self.clock() - started_mono) >= max(0.0, float(self.config.recover_boot_grace_s))
                ):
                    max_att = max(1, int(self.config.recover_max_attempts))
                    if self.recovery_attempts >= max_att:
                        if self.recovery_status in ("idle", "recovered", "already_listening"):
                            self.recovery_status = "exhausted"
                            self.recovery_reason = f"reached max MQTT recovery attempts ({max_att})"
                            self.recovery_hint = "请检查网关端 MQTT 服务或管理权限，排除故障后点击立即恢复。"
                    else:
                        cooldown = max(0.0, float(self.config.recover_cooldown_s))
                        since_last = self.clock() - self._recovery_last_mono
                        if self._recovery_last_mono == 0.0 or since_last >= cooldown:
                            res = await self.trigger_mqtt_recovery(force=False)
                            if getattr(res, "ok", False):
                                _LOG.info(
                                    "gateway_root %s:%d MQTT service recovered (%s); reconnecting immediately",
                                    self.config.host,
                                    self.config.port,
                                    getattr(res, "status", "recovered"),
                                )
                                backoff.reset()
                                fails = 0
                                refused_streak = 0
                                self._refused_streak = 0
                                immediate_retry = True
                                continue
                            _LOG.warning(
                                "gateway_root %s:%d MQTT auto-recovery failed (%s): %s",
                                self.config.host,
                                self.config.port,
                                getattr(res, "status", "failed"),
                                getattr(res, "reason", ""),
                            )
                backoff.failed()
                continue
            self.reconnects += 1
            self._clear_recovery_error()
            if boot:
                _LOG.debug("gateway_root broker connected after %d failed attempts", fails)
                if self.devices:
                    self._emit_devices()
                self._restore_devices_online()
                return
            self._restore_devices_online(restore)
            if fails >= 3:
                _LOG.info("gateway_root broker reconnected after %d failed attempts", fails)
            else:
                _LOG.info("gateway_root broker reconnected")
            fails = 0
            return
    async def publish(self, topic: str, payload: bytes) -> None:
        await self.client.publish(topic, payload)
    def arm_force_pair(self, seconds: int = 60) -> None:
        """Accept joining Zigbee devices locally (8.0.2110 -> 8.0.2111) for ``seconds``."""
        self._force_pair_until = self.clock() + max(1, min(int(seconds), 254))
    def disarm_force_pair(self) -> None:
        self._force_pair_until = 0.0
    # -- inbound -----------------------------------------------------------
    def _on_message(self, topic: str, payload: bytes) -> None:
        try:
            if _LOG.isEnabledFor(logging.DEBUG):
                _LOG.debug("gateway_root rx [%s] %s", topic, payload[:512].decode("utf-8", "replace"))
            if (
                topic in (self.config.zigbee_recv_topic, "zigbee/send", "zigbee/recv")
                or topic.endswith(("zigbee/send", "zigbee/recv"))
                or topic.startswith("zigbee")
            ):
                self._handle_zigbee(payload)
            elif (
                topic.endswith(("miio/report", "central/report"))
                or "miio" in topic
                or topic.startswith("central/")
            ):
                self._handle_miio(payload, topic=topic)
        except Exception:  # a bad frame must never kill the reader loop
            _LOG.exception("bridge failed to handle message on %s", topic)
    def _maybe_force_pair(self, payload: bytes | dict[str, Any]) -> None:
        if self._force_pair_until <= self.clock():
            return
        data = payload if isinstance(payload, dict) else loads_object(payload)
        if not isinstance(data, dict):
            return
        params = data.get("params")
        if not isinstance(params, list):
            return
        for item in params:
            if not isinstance(item, dict) or item.get("res_name") != _ctl.RES_PAIR_DISCOVERED:
                continue
            mac_val = item.get("value")
            if not mac_val:
                continue
            reply = {
                "cmd": "write",
                "did": _ctl.GATEWAY_DID,
                "params": [{"res_name": _ctl.RES_PAIR_CMD, "value": mac_val}],
            }
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            def _on_pair_done(task: asyncio.Task[Any]) -> None:
                self._bg_tasks.discard(task)
                if not task.cancelled():
                    exc = task.exception()
                    if exc is not None:
                        _LOG.debug("gateway_root force-pair publish failed: %s", exc)

            t = loop.create_task(self.publish(self.config.zigbee_send_topic, dumps_bytes(reply)))
            self._bg_tasks.add(t)
            t.add_done_callback(_on_pair_done)
    def _handle_zigbee(self, payload: bytes) -> None:
        if (
            _NATIVE_PARSE_ZB is not None
            and isinstance(payload, (bytes, bytearray))
            and self._force_pair_until <= self.clock()
            and b"mi_spec_event" not in payload
        ):
            try:
                env = _NATIVE_PARSE_ZB(payload)
            except ValueError:
                env = False
            if env is not False:
                if env is not None:
                    self._handle_zigbee_parsed_env(env)
                return
        raw = loads_object(payload.rstrip(b"\x00\x08") if isinstance(payload, (bytes, bytearray)) else payload)
        if not isinstance(raw, dict):
            return
        self._maybe_force_pair(raw)
        if (
            raw.get("cmd") == "heartbeat"
            and not (isinstance(raw.get("did"), str) and raw.get("did"))
        ):
            params = raw.get("params")
            if isinstance(params, list):
                for entry in params:
                    if not isinstance(entry, dict):
                        continue
                    sub_did = entry.get("did")
                    if isinstance(sub_did, str) and sub_did:
                        sub = {"cmd": "heartbeat", **entry}
                        self._handle_zigbee_item(sub, sub)
            return
        self._handle_zigbee_item(raw, raw)
