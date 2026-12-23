# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _XiaomiHubTransportSplitMixin2:
    __slots__ = ()

    def _cache_state_prop(self, node: _Node, siid: int, piid: int, val: Any, now: float) -> None:
        pkey = (siid, piid)
        gkey = (node.nid, siid, piid)
        if pkey in node.last:
            del node.last[pkey]
            node.last[pkey] = (val, now)
            self._prop_lru[gkey] = None
            self._prop_lru.move_to_end(gkey)
            return
        while len(node.last) >= _MAX_PROPS_PER_NODE:
            old_pk = next(iter(node.last))
            node.last.pop(old_pk, None)
            self._prop_lru.pop((node.nid, old_pk[0], old_pk[1]), None)
        while len(self._prop_lru) >= _MAX_PROPS_GLOBAL:
            (g_nid, g_siid, g_piid), _ = self._prop_lru.popitem(last=False)
            g_node = self._nodes.get(g_nid)
            if g_node is not None:
                g_node.last.pop((g_siid, g_piid), None)
        node.last[pkey] = (val, now)
        self._prop_lru[gkey] = None
    def _on_state(self, nid: str, payload: bytes) -> None:
        if nid in self._excluded_nids:
            return
        upd = P.parse_state(payload)
        if upd is None or len(upd.props) > P.MAX_STATE_PROPS:
            return
        try:
            node = self._node(nid)
        except KeyError:
            return
        if self._is_excluded(node.did, node.nid):
            return
        now = time.monotonic()
        if upd.mesh:
            node.mesh = True
        self._set_online(node, self._bridge_online is not False)
        for siid, piid, val in upd.props:
            self._cache_state_prop(node, siid, piid, val, now)
            self.bus.publish(busmod.PROP, PropValue(PropKey(node.did, siid, piid), val, 0, now, self.kind))
            self._resolve_inflight(nid, siid, piid, val, now)
        for siid, eiid in upd.events:
            args = upd.event_args.get((siid, eiid), [])
            if len(self._pushed_event_dids) < 8192:
                self._pushed_event_dids.add(node.did)
            self.bus.publish(busmod.EVENT, Event(node.did, siid, eiid, args, now, self.kind))
        self.health.last_ok = now
    def _resolve_inflight(self, nid: str, siid: int, piid: int, reported: Any, now: float) -> None:
        ikey = (nid, siid, piid)
        waiters = self._inflight.get(ikey)
        if not waiters:
            return
        remaining: list[_PendingWrite] = []
        for w in waiters:
            if w.fut.done():
                continue
            if now < w.sent_at:
                remaining.append(w)
                continue
            if _values_match(reported, w.expected_value, step=w.step, tol=w.tol):
                rtt = (now - w.sent_at) * 1000.0
                if self.health.rtt_ms_ewma is None and 0 <= rtt < 5000:
                    self._record_rtt(rtt, clock=None)
                w.fut.set_result(reported)
            else:
                remaining.append(w)
        if remaining:
            self._inflight[ikey] = remaining
        else:
            self._inflight.pop(ikey, None)
    def _set_online(self, node: _Node, online: bool) -> None:
        want = bool(online) and self._connected
        if node.online is want:
            return
        node.online = want
        if not self._is_excluded(node.did, node.nid):
            self.bus.publish(busmod.AVAILABILITY, busmod.AvailEvent(node.did, want, self.kind, origin=self))
    # ---- discovery -> devices -----------------------------------------
    def _schedule_devices(self) -> None:
        if self._devices_handle is not None or self._stopping:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        delay = min(0.2, max(0.02, self.cfg.discovery_settle_s))
        self._devices_handle = loop.call_later(delay, self._emit_devices)
    def _emit_devices(self) -> None:
        self._devices_handle = None
        self.bus.publish(busmod.DEVICES, busmod.DevicesEvent(self.kind, self._device_infos(), origin=self))
    def _device_infos(self) -> list[DeviceInfo]:
        out = []
        for n in self._nodes.values():
            info = self._info_by_did.get(n.did, {})
            disc_model = (
                n.model
                if n.model and not n.model.startswith(("MIoT BLE/Mesh", "MIoT Subdevice"))
                else ""
            )
            extra: dict[str, Any] = {"node_id": n.nid, "pdid": n.pdid, "keys": sorted(n.keys)}
            if n.room:
                extra["room"] = n.room
            out.append(DeviceInfo(
                did=n.did,
                model=info.get("model") or disc_model or (f"xiaomi.pdid.{n.pdid}" if n.pdid else "xiaomi.unknown"),
                name=info.get("name") or n.name,
                ip=info.get("ip") or None,
                mac=info.get("mac") or None,
                protocol="mesh" if n.mesh else "ble",
                online=n.online,
                extra=extra,
            ))
        return out
    # ---- Transport API ------------------------------------------------
    async def list_devices(self) -> list[DeviceInfo]:
        if not self._connected:
            return []
        if self._connected_at is not None:
            wait = self.cfg.discovery_settle_s - (time.monotonic() - self._connected_at)
            if wait > 0:
                await asyncio.sleep(wait)
        return self._device_infos()
    def can_reach(self, did: str) -> bool:
        return (
            not self._is_excluded(did)
            and self._connected
            and self._bridge_online is not False
            and P.nid_for_did(did) in self._nodes
        )
    def _require_connected(self) -> MqttClient:
        if not self._connected or self._client is None:
            raise TransportError("xiaomihub not connected")
        return self._client
    def _node_for(self, did: str, *, need_mesh: bool = False) -> _Node:
        node = self._nodes.get(P.nid_for_did(did))
        if node is None or (need_mesh and not node.mesh):
            raise NotSupported(f"xiaomihub cannot reach {'writable ' if need_mesh else ''}device")
        return node
    async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
        keys = list(keys)
        self._require_connected()
        nodes = [self._node_for(k.did) for k in keys]
        out = []
        for k, node in zip(keys, nodes, strict=True):
            hit = node.last.get((k.siid, k.piid))
            if hit is None:
                out.append(PropValue(k, None, P.ERR_NO_VALUE, source=self.kind))
            else:
                out.append(PropValue(k, hit[0], 0, hit[1], self.kind))
        return out
    def _step_and_tol(self, did: str, siid: int, piid: int) -> tuple[float | None, float | None]:
        if self._spec_lookup is None:
            return None, None
        spec = self._spec_lookup(did, siid, piid)
        if spec is None:
            return None, None
        if is_strict_int(spec) or isinstance(spec, float):
            return None, float(spec)
        vr = getattr(spec, "value_range", None)
        step = getattr(vr, "step", None) if vr is not None else getattr(spec, "step", None)
        tol = getattr(spec, "tol", None)
        return step, tol
    def _remove_inflight(self, ikey: tuple[str, int, int], w: _PendingWrite) -> None:
        waiters = self._inflight.get(ikey)
        if not waiters:
            return
        kept = [item for item in waiters if item is not w and not item.fut.done()]
        if kept:
            self._inflight[ikey] = kept
        else:
            self._inflight.pop(ikey, None)
    def _cancel_waits(self, waits: list[tuple[int, tuple[str, int, int], _PendingWrite]]) -> None:
        for _, ikey, w in waits:
            self._remove_inflight(ikey, w)
            if not w.fut.done():
                w.fut.cancel()
    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        vals = list(values)
        client = self._require_connected()
        nodes = [self._node_for(v.key.did, need_mesh=True) for v in vals]
        out: list[PropValue] = []
        waits: list[tuple[int, tuple[str, int, int], _PendingWrite]] = []
        loop = asyncio.get_running_loop()
        confirm = self.cfg.confirm_timeout_s > 0
        for v, node in zip(vals, nodes, strict=True):
            k = v.key
            real_did = self._real_did(node)
            try:
                payload = P.build_set_command(nid=node.nid, did=real_did,
                                              siid=k.siid, piid=k.piid, value=v.value)
            except (ValueError, TypeError):
                out.append(PropValue(k, v.value, P.ERR_INVALID, source=self.kind))
                continue
            if not confirm:
                try:
                    await client.publish(self._topics.set_topic(node.nid), payload)
                except MqttError as exc:
                    raise TransportError(str(exc)) from exc
                out.append(PropValue(k, v.value, WRITE_ACCEPTED, source=self.kind))
                continue
            ikey = (node.nid, k.siid, k.piid)
            prev = [w for w in self._inflight.get(ikey, ()) if not w.fut.done()]
            if len(prev) >= _MAX_INFLIGHT_PER_KEY:
                self._inflight[ikey] = prev
                out.append(PropValue(k, v.value, P.ERR_BUSY, source=self.kind))
                continue
            fut: asyncio.Future = loop.create_future()
            step, tol = self._step_and_tol(real_did or k.did, k.siid, k.piid)
            pw = _PendingWrite(
                fut=fut,
                expected_value=v.value,
                sent_at=time.monotonic(),
                step=step,
                tol=tol,
            )
            prev.append(pw)
            self._inflight[ikey] = prev
            try:
                await client.publish(self._topics.set_topic(node.nid), payload)
            except MqttError as exc:
                self._remove_inflight(ikey, pw)
                if not fut.done():
                    fut.cancel()
                self._cancel_waits(waits)
                raise TransportError(str(exc)) from exc
            out.append(PropValue(k, v.value, WRITE_ACCEPTED, source=self.kind))
            waits.append((len(out) - 1, ikey, pw))
        if confirm and waits:
            try:
                done, _ = await asyncio.wait([w.fut for _, _, w in waits], timeout=self.cfg.confirm_timeout_s)
            except BaseException:
                self._cancel_waits(waits)
                raise
            for i, ikey, w in waits:
                if w.fut in done and not w.fut.cancelled():
                    out[i].code = 0
                    out[i].value = w.fut.result()
                    wire_ms = max(0.0, (time.monotonic() - w.sent_at) * 1000.0)
                    link_ms = getattr(self.health, "rtt_ms_ewma", None)
                    self._set_op_rtt(
                        vals[i].key.did,
                        min(wire_ms, float(link_ms)) if link_ms is not None else wire_ms,
                    )
                else:
                    out[i].code = P.ERR_TIMEOUT
                    self._remove_inflight(ikey, w)
                    if not w.fut.done():
                        w.fut.cancel()
        return out
    async def call_action(self, call: ActionCall) -> dict:
        client = self._require_connected()
        node = self._node_for(call.did, need_mesh=True)
        t0 = time.monotonic()
        try:
            payload = P.build_action_command(nid=node.nid, did=self._real_did(node),
                                             siid=call.siid, aiid=call.aiid, params=call.params)
            await client.publish(self._topics.set_topic(node.nid), payload)
        except ValueError as exc:
            raise TransportError(f"invalid action: {exc}") from exc
        except MqttError as exc:
            raise TransportError(str(exc)) from exc
        wire_ms = max(0.0, (time.monotonic() - t0) * 1000.0)
        link_ms = getattr(self.health, "rtt_ms_ewma", None)
        self._set_op_rtt(call.did, float(link_ms) if link_ms is not None else wire_ms)
        return {"code": 0, "queued": True, "out": []}
