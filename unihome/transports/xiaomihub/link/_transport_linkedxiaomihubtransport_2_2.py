# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'transport' == '__init__' else _il.import_module('.transport', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _LinkedXiaomiHubTransportSplitMixin2:
    __slots__ = ()

    def _decode_siid0(self, did: str, piid: int, val: Any) -> list[Any] | None:
        raw: bytes | None = None
        if isinstance(val, (bytes, bytearray)):
            raw = bytes(val)
        elif isinstance(val, str):
            s = val.strip()
            if len(s) >= 2 and len(s) % 2 == 0:
                try:
                    raw = bytes.fromhex(s)
                except ValueError:
                    raw = None
        if not raw:
            return None
        try:
            from unihome.ble.catalog import decode_convs, resolve_ble_convs
            from unihome.ble.objects import decode_object

            dev = self._devs.get(did)
            model = dev.model if dev is not None else ""
            extra = dev.extra if (dev is not None and isinstance(dev.extra, dict)) else None
            raw_pdid = extra.get("pdid") if extra is not None else None
            pdid = (
                int(raw_pdid)
                if isinstance(raw_pdid, int) and not isinstance(raw_pdid, bool) and raw_pdid > 0
                else None
            )
            convs = resolve_ble_convs(model, pdid, piid) if (model or pdid) else ()
            readings = decode_convs(convs, raw) if convs else []
            if not readings:
                readings = decode_object(piid, raw, model=model)
            return readings or None
        except Exception:
            _LOG.debug("link siid=0 EID decode failed for %s eid=0x%04x", did, piid, exc_info=True)
            return None
    def _publish_link_prop(self, did: str, siid: int, piid: int, val: Any, now: float) -> None:
        if siid == 0 and 0 < piid <= 0xFFFF:
            readings = self._decode_siid0(did, piid, val)
            if readings:
                try:
                    from unihome.ble.adapter import BLE_VIRTUAL_ORIGIN
                    from unihome.ble.objects import event_args

                    for r in readings:
                        if r.kind == "prop":
                            ps, pp = r.spec_id
                            self._virtual_cache_keys.add((did, ps, pp))
                            self._cache_set(did, ps, pp, r.value, now)
                            self.bus.publish(
                                busmod.PROP,
                                PropValue(
                                    PropKey(did, ps, pp),
                                    r.value,
                                    0,
                                    now,
                                    self.kind,
                                    origin=BLE_VIRTUAL_ORIGIN,
                                ),
                            )
                        else:
                            es, ee = r.spec_id
                            if len(self._pushed_event_dids) < 8192:
                                self._pushed_event_dids.add(did)
                            self.bus.publish(
                                busmod.EVENT,
                                Event(did, es, ee, event_args(r.value, r.key), now, self.kind),
                            )
                    return
                except Exception:
                    _LOG.debug("link siid=0 EID decode failed for %s eid=0x%04x", did, piid, exc_info=True)
        if (did, siid, piid) in self._virtual_cache_keys:
            from unihome.ble.adapter import BLE_VIRTUAL_ORIGIN

            self.bus.publish(
                busmod.PROP,
                PropValue(PropKey(did, siid, piid), val, 0, now, self.kind, origin=BLE_VIRTUAL_ORIGIN),
            )
        else:
            self.bus.publish(busmod.PROP, PropValue(PropKey(did, siid, piid), val, 0, now, self.kind))
    def _did(self, ref: Any) -> str | None:
        if is_strict_int(ref):
            return self._did_by_ref.get(ref)
        if isinstance(ref, str) and ref in self._devs:
            return ref
        return None
    def _emit_devices(self) -> None:
        self.bus.publish(busmod.DEVICES, busmod.DevicesEvent(self.kind, list(self._devs.values()), origin=self))
    # ---- Transport API ------------------------------------------------
    def _link(self) -> LinkClient | None:
        c = self._client
        return c if self._active == "link" and c is not None and c.is_open else None
    def _fb_connected(self) -> XiaomiHubTransport | None:
        fb = self._fallback
        return fb if fb is not None and fb.health.connected else None
    def _resolve(self, did: str) -> str | None:
        if did in self._devs:
            return did
        found = self._did_by_nid.get(did)
        if found is not None:
            return found
        nid = P.node_id_for_did(did)
        if nid in self._devs:
            return nid
        return self._did_by_nid.get(nid)
    def _wire_did(self, did: str) -> Any:
        ref = self._ref_by_did.get(did)
        return ref if ref is not None else did
    def _note_rtt(self, t0: float) -> None:
        if self.health.rtt_ms_ewma is None:
            self._record_rtt((time.perf_counter() - t0) * 1000)
    async def list_devices(self) -> list[DeviceInfo]:
        if self._link() is not None:
            return list(self._devs.values())
        fb = self._fb_connected()
        return await fb.list_devices() if fb else []
    def can_reach(self, did: str) -> bool:
        if self._is_excluded(did):
            return False
        if self._link() is not None:
            real = self._resolve(did)
            if real is None or self._is_excluded(real):
                return False
            dev = self._devs[real]
            return self._link_online(dev) or (
                self._bridge_online is not False and real.startswith("blt.")
            )
        fb = self._fb_connected()
        return bool(fb and fb.can_reach(did))
    async def ping(self, did: str | None = None) -> float:
        client = self._link()
        if client is None:
            raise NotSupported("ping needs the link channel")
        try:
            ms = await client.ping(self.link_cfg.request_timeout_s)
        except LinkError as exc:
            raise TransportError(str(exc)) from exc
        self._record_rtt(ms, clock=None)
        return ms
    def _fallback_or_raise(self, exc: Exception | None = None) -> XiaomiHubTransport:
        fb = self._fb_connected()
        if fb is None:
            raise TransportError("xiaomihub not connected" if exc is None else f"xiaomihub link: {exc}") from exc
        return fb
    async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
        keys = list(keys)
        client = self._link()
        if client is None:
            return await self._fallback_or_raise().get_props(keys)
        reals = [self._resolve(k.did) for k in keys]
        if any(r is None for r in reals):
            raise NotSupported("xiaomihub cannot reach device")
        out: list[PropValue | None] = [None] * len(keys)
        remote_idx: list[int] = []
        remote_req: list[list[Any]] = []
        for i, (k, r) in enumerate(zip(keys, reals, strict=True)):
            ck = (k.did, k.siid, k.piid)
            if ck in self._virtual_cache_keys and ck in self._cache:
                val, ts = self._cache[ck]
                out[i] = PropValue(k, val, 0, ts, self.kind)
            elif r is not None and self._devs[r].extra.get("local_hub") is True:
                if ck in self._cache:
                    val, ts = self._cache[ck]
                    out[i] = PropValue(k, val, 0, ts, self.kind)
                else:
                    out[i] = PropValue(k, None, P.ERR_NO_VALUE, source=self.kind)
            else:
                remote_idx.append(i)
                remote_req.append([self._wire_did(r), k.siid, k.piid])
        if not remote_req:
            return [pv for pv in out if pv is not None]
        t0 = time.perf_counter()
        try:
            res = await client.request(C.GET, remote_req, self.link_cfg.request_timeout_s)
        except LinkRemoteError as exc:
            raise TransportError(str(exc)) from exc
        except LinkError as exc:
            return await self._fallback_or_raise(exc).get_props(keys)
        self._note_rtt(t0)
        elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
        for i in remote_idx:
            self._last_op_rtt_ms[keys[i].did] = elapsed_ms
        now = time.monotonic()
        for j, i in enumerate(remote_idx):
            k = keys[i]
            rec = res[j] if isinstance(res, list) and j < len(res) else None
            if isinstance(rec, list) and len(rec) >= 2 and isinstance(rec[1], int):
                out[i] = PropValue(k, rec[0], rec[1], now, self.kind)
            else:
                out[i] = PropValue(k, None, P.ERR_NO_VALUE, source=self.kind)
        return [pv for pv in out if pv is not None]
    async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
        vals = list(values)
        client = self._link()
        if client is None:
            return await self._fallback_or_raise().set_props(vals)
        reals = [self._resolve(v.key.did) for v in vals]
        if any(r is None for r in reals):
            raise NotSupported("xiaomihub cannot reach writable device")
        if reals and all(r is not None and self._devs[r].extra.get("writable") is False for r in reals):
            raise NotSupported("xiaomihub: read-only device")
        out: list[PropValue | None] = [None] * len(vals)
        grouped: dict[Any, list[tuple[int, list[Any]]]] = {}
        for i, (v, r) in enumerate(zip(vals, reals, strict=True)):
            val = v.value
            tv = type(val)
            if tv is float and not math.isfinite(val):
                out[i] = PropValue(v.key, val, P.ERR_INVALID, source=self.kind)
                continue
            if not (
                tv is bool
                or tv is float
                or tv is str
                or tv is _NONETYPE
                or (tv is int and _INT64_MIN <= val < _INT64_MAX)
            ):
                try:
                    C.encode_value(val)
                except C.CodecError:
                    out[i] = PropValue(v.key, val, P.ERR_INVALID, source=self.kind)
                    continue
            target = self._wire_did(r)
            if isinstance(client, LinkClient):
                client.invalidate_prop(
                    v.key.siid,
                    v.key.piid,
                    dev_ref=target if isinstance(target, int) else None,
                    did=r,
                )
            grouped.setdefault(target, []).append((i, [target, v.key.siid, v.key.piid, val]))
        req: list[list[Any]] = []
        idx: list[int] = []
        for items in grouped.values():
            for orig_i, rec in items:
                idx.append(orig_i)
                req.append(rec)
        if req:
            t0 = time.perf_counter()
            try:
                codes = await client.request(C.SET, req, self.link_cfg.request_timeout_s)
            except LinkRemoteError as exc:
                raise TransportError(str(exc)) from exc
            except LinkError as exc:
                if isinstance(exc.__cause__, TimeoutError) or "timeout" in str(exc).lower() or "timed out" in str(exc).lower():
                    raise TransportError(f"xiaomihub link set timeout: {exc}") from exc
                return await self._fallback_or_raise(exc).set_props(vals)
            self._note_rtt(t0)
            elapsed_ms = max(0.0, (time.perf_counter() - t0) * 1000.0)
            for i in idx:
                self._last_op_rtt_ms[vals[i].key.did] = elapsed_ms
            for j, i in enumerate(idx):
                code = (
                    codes[j]
                    if isinstance(codes, list) and j < len(codes) and is_strict_int(codes[j])
                    else P.ERR_TIMEOUT
                )
                if code == 0:
                    self._mark_confirmed_online(vals[i].key.did)
                out[i] = PropValue(vals[i].key, vals[i].value, code, source=self.kind)
            sent_codes = [out[i].code for i in idx if out[i] is not None]
            if sent_codes and all(c in (-4003, -4004) for c in sent_codes):
                raise NotSupported("xiaomihub: device not writable")
            if sent_codes and all(c < 0 for c in sent_codes):
                all_offline_codes = all(c in DEVICE_OFFLINE_CODES for c in sent_codes)
                for did in {vals[i].key.did for i in idx}:
                    self._confirmed_online_dids.pop(did, None)
                    if all_offline_codes and not self._is_excluded(did):
                        self._publish_avail(did, False)
                raise TransportError(f"xiaomihub: write failed ({sent_codes[0]})")
        return [o for o in out if o is not None]
    async def call_action(self, call: ActionCall) -> dict:
        client = self._link()
        if client is None:
            return await self._fallback_or_raise().call_action(call)
        real = self._resolve(call.did)
        if real is None:
            raise NotSupported("xiaomihub cannot reach writable device")
        if self._devs[real].extra.get("writable") is False:
            raise NotSupported(f"xiaomihub: device {real} is read-only")
        t0 = time.perf_counter()
        try:
            res = await client.request(C.ACTION, [self._wire_did(real), call.siid, call.aiid, list(call.params)[:16]],
                                       self.link_cfg.request_timeout_s)
        except LinkRemoteError as exc:
            msg = str(exc).lower()
            if exc.code in (-4003, -4004) or any(
                tok in msg for tok in ("read-only", "unknown device", "inactive")
            ):
                raise NotSupported(str(exc)) from exc
            raise TransportError(str(exc)) from exc
        except C.CodecError as exc:
            raise TransportError(f"invalid action: {exc}") from exc
        except LinkError as exc:
            msg = str(exc).lower()
            if "link closed" in msg or "timeout" in msg:
                raise AmbiguousTransportError(f"xiaomihub link: {exc}") from exc
            return await self._fallback_or_raise(exc).call_action(call)
        self._note_rtt(t0)
        self._last_op_rtt_ms[call.did] = max(0.0, (time.perf_counter() - t0) * 1000.0)
        if not isinstance(res, dict):
            raise TransportError("bad action result")
        code = res.get("code")
        if code in (-4003, -4004):
            raise NotSupported(f"xiaomihub: action not writable ({code})")
        if is_strict_int(code) and code < 0:
            raise TransportError(f"xiaomihub: action failed ({code})")
        return {"code": code if is_strict_int(code) else -1, "out": res.get("out") if isinstance(
            res.get("out"), list) else []}
