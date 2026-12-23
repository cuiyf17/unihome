# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt_bridge' == '__init__' else _il.import_module('.mqtt_bridge', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _GatewayRootTransportSplitMixin2:
    __slots__ = ()

    def _is_sleepy_zigbee(self, did: str) -> bool:
        dev = self.bridge.devices.get(did)
        if dev is None:
            return False
        m = (dev.model or "").strip().lower()
        return m in ("lumi.weather", "lumi.remote", "lumi.sen_ill", "lumi.vibration") or m.startswith((
            "lumi.sensor_",
            "lumi.weather.",
            "lumi.magnet.",
            "lumi.motion.",
            "lumi.vibration.",
            "lumi.remote.",
            "lumi.sen_ill.",
            "lumi.flood.",
            "lumi.airmonitor.",
            "lumi.lock.",
            "lumi.smoke.",
            "lumi.natgas.",
            "lumi.cube.",
            "lumi.ctrl_86sw",
            "lumi.86sw",
            "lumi.button.",
            "lumi.knob.",
            "lumi.airrtc.",
        ))
    def _is_mains_mesh_subdevice(self, did: str) -> bool:
        if not self._is_mesh_subdevice(did) or self._is_ble(did) or self._is_mesh_group(did):
            return False
        dev = self.bridge.devices.get(did)
        if dev is None:
            return False
        extra = getattr(dev, "extra", None)
        if isinstance(extra, Mapping) and (extra.get("sleepy") or extra.get("battery_powered") or extra.get("passive")):
            return False
        return not is_sleepy_mesh_model(dev.model)
    def _is_push_only_read(self, did: str) -> bool:
        return (
            self._is_ble(did)
            or self._is_mesh_subdevice(did)
            or self._is_mesh_group(did)
            or self._is_sleepy_zigbee(did)
        )
    def _is_mesh_group(self, did: str) -> bool:
        if did.startswith("group.") or bool(self.bridge.mesh_group_members.get(did)):
            return True
        dev = self.bridge.devices.get(did)
        if dev is None:
            return False
        if (dev.protocol or "").strip().lower() == "mesh_group":
            return True
        return _cat_conv.model_kind(dev.model) == "mesh_group"
    def _is_gateway_miio(self, did: str) -> bool:
        if self._is_mesh_group(did):
            return True
        dev = self.bridge.devices.get(did)
        if dev is None:
            return False
        if mgl03_conv.is_gateway_model(dev.model) or _cat_conv.model_kind(dev.model) == "gateway":
            return True
        if self._is_mesh_subdevice(did):
            return True
        return did.isdigit()
    async def _request_and_collect(
        self,
        keys: list[PropKey],
        timeout: float,
        *,
        hit_ts: dict[tuple[str, int, int], float] | None = None,
        active_mesh_dids: AbstractSet[str] = frozenset(),
    ) -> dict[tuple[str, int, int], PropValue]:
        by_did: dict[str, list[PropKey]] = {}
        for k in keys:
            if self._is_push_only_read(k.did) and k.did not in active_mesh_dids:
                continue  # BLE / sleepy / unprobed BLE Mesh / sleepy Zigbee are push-only
            by_did.setdefault(k.did, []).append(k)
        # Never block 3s waiting for a reply that cannot come
        want = {(k.did, k.siid, k.piid) for ks in by_did.values() for k in ks}
        grace = min(self.config.partial_grace, timeout) if self.config.partial_grace > 0 else None

        def _encode_zigbee_get(did: str, items: list[PropKey]) -> bytes:
            return zigbee_conv.encode_get(did, items, model=self._device_model(did))

        return await self._publish_and_collect(
            want, timeout, by_did, mgl03_conv.encode_miio_get, _encode_zigbee_get,
            partial_grace=grace, hit_ts=hit_ts,
        )
    async def _publish_and_collect(
        self, want: set[tuple[str, int, int]], timeout: float, by_did: dict[str, list[Any]],
        miio_encode: Callable[..., Any], zigbee_encode: Callable[[str, list[Any]], Any],
        *, write_values: Mapping[tuple[str, int, int], PropValue] | None = None,
        partial_grace: float | None = None,
        hit_ts: dict[tuple[str, int, int], float] | None = None,
        pace_every: int = 0,
        pace_delay: float = 0.02,
    ) -> dict[tuple[str, int, int], PropValue]:
        """Listen for ``want`` first (so no reply is missed), publish one request per device
        (miio topic for the gateway itself, zigbee topic otherwise), return what came back."""
        done, got, unsub = self._begin_collect(
            want, timeout, write_values=write_values, partial_grace=partial_grace, hit_ts=hit_ts,
        )
        sent_ids: list[int] = []
        try:
            for sent_n, (did, items) in enumerate(by_did.items(), start=1):
                if self._is_gateway_miio(did):
                    self._miio_req_id = (self._miio_req_id + 1) % 2_000_000_000 or 1
                    rid = self._miio_req_id
                    sent_ids.append(rid)
                    self.bridge.pending_miio_ids.add(rid)
                    if write_values is None:
                        self.bridge.pending_miio_reads.add(rid)
                    self.bridge.pending_miio_targets[rid] = [
                        (did, int(item.key.siid), int(item.key.piid))
                        if hasattr(item, "key")
                        else (did, int(item.siid), int(item.piid))
                        for item in items
                    ]
                    await self.bridge.publish(
                        self.config.miio_send_topic, miio_encode(did, items, req_id=rid))
                else:
                    await self.bridge.publish(self.config.zigbee_send_topic, zigbee_encode(did, items))
                if pace_every > 0 and sent_n % pace_every == 0 and sent_n < len(by_did):
                    await asyncio.sleep(pace_delay)
            if not done.done():
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(timeout):
                        await done
            return got
        except MqttError as exc:
            raise TransportError(f"gateway_root publish failed: {exc}") from exc
        finally:
            for rid in sent_ids:
                self.bridge.pending_miio_ids.discard(rid)
                self.bridge.pending_miio_reads.discard(rid)
                self.bridge.pending_miio_targets.pop(rid, None)
            unsub()
            if not done.done():
                done.cancel()
    def _begin_collect(
        self,
        want: set[tuple[str, int, int]],
        timeout: float,
        *,
        write_values: Mapping[tuple[str, int, int], PropValue] | None = None,
        partial_grace: float | None = None,
        hit_ts: dict[tuple[str, int, int], float] | None = None,
    ) -> tuple[asyncio.Future[None], dict[tuple[str, int, int], PropValue], Callable[[], None]]:
        """Subscribe to PROP synchronously without allocating a wrapper Task."""
        got: dict[tuple[str, int, int], PropValue] = {}
        loop = asyncio.get_running_loop()
        done: asyncio.Future[None] = loop.create_future()
        if not want:
            done.set_result(None)
            return done, got, lambda: None
        grace_handle: asyncio.TimerHandle | None = None

        def _arm_grace() -> None:
            nonlocal grace_handle
            if partial_grace is None or partial_grace <= 0 or partial_grace >= timeout or done.done():
                return
            if grace_handle is not None:
                grace_handle.cancel()
            grace_handle = loop.call_later(
                partial_grace, lambda: done.set_result(None) if not done.done() else None
            )

        def _h(pv: PropValue) -> None:
            if pv.source != self.kind:
                return
            tup = (pv.key.did, pv.key.siid, pv.key.piid)
            if tup in want:
                if hit_ts is not None and tup not in hit_ts:
                    hit_ts[tup] = time.monotonic()
                got[tup] = pv
                if len(got) == len(want) and not done.done():
                    done.set_result(None)
                else:
                    _arm_grace()

        on_prop_fn = getattr(self.bridge, "on_prop", None)
        if callable(on_prop_fn):
            unsub_prop = on_prop_fn(_h)

            def _bus_h(pv: PropValue) -> None:
                if pv.origin is None:
                    _h(pv)
        else:
            unsub_prop = None

            def _bus_h(pv: PropValue) -> None:
                if pv.origin in (None, self.bridge.instance_id):
                    _h(pv)

        unsub_bus_prop = self.bus.subscribe(PROP, _bus_h)
        unsub_ack: Callable[[], None] | None = None
        if write_values is not None:
            def _ack_h(did: str, siid: int, piid: int, code: int) -> None:
                tup = (did, siid, piid)
                if tup in want and tup not in got:
                    if hit_ts is not None and tup not in hit_ts:
                        hit_ts[tup] = time.monotonic()
                    orig = write_values.get(tup)
                    val = orig.value if orig is not None else None
                    got[tup] = PropValue(key=PropKey(did, siid, piid), value=val, code=code, source=self.kind)
                    if len(got) == len(want) and not done.done():
                        done.set_result(None)
                    else:
                        _arm_grace()

            unsub_ack = self.bridge.on_write_ack(_ack_h)

        unsubscribed = False

        def _unsub_all() -> None:
            nonlocal grace_handle, unsubscribed
            if unsubscribed:
                return
            unsubscribed = True
            if grace_handle is not None:
                grace_handle.cancel()
                grace_handle = None
            if unsub_prop is not None:
                unsub_prop()
            unsub_bus_prop()
            if unsub_ack is not None:
                unsub_ack()

        return done, got, _unsub_all
    def _start_collect(
        self,
        want: set[tuple[str, int, int]],
        timeout: float,
        *,
        write_values: Mapping[tuple[str, int, int], PropValue] | None = None,
        partial_grace: float | None = None,
        hit_ts: dict[tuple[str, int, int], float] | None = None,
    ) -> tuple[asyncio.Future[dict[tuple[str, int, int], PropValue]], Callable[[], None]]:
        """Subscribe to PROP *now* (synchronously) and return a future that
        resolves with the matching values once all arrived, after partial_grace, or on timeout."""
        loop = asyncio.get_running_loop()
        done, got, unsub = self._begin_collect(
            want, timeout, write_values=write_values, partial_grace=partial_grace, hit_ts=hit_ts,
        )
        res_fut: asyncio.Future[dict[tuple[str, int, int], PropValue]] = loop.create_future()
        if done.done():
            unsub()
            res_fut.set_result(got)
            return res_fut, lambda: None

        def _finish() -> None:
            unsub()
            if not res_fut.done():
                res_fut.set_result(got)

        timeout_handle = loop.call_later(timeout, _finish)

        def _on_done(_f: asyncio.Future[None]) -> None:
            timeout_handle.cancel()
            _finish()

        done.add_done_callback(_on_done)

        def _cancel_and_unsub() -> None:
            timeout_handle.cancel()
            if not done.done():
                done.cancel()
            unsub()

        return res_fut, _cancel_and_unsub
