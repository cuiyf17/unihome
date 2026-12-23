# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'api' == '__init__' else _il.import_module('.api', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeProxyClientSplitMixin2:
    __slots__ = ()

    async def ble_connect(
        self,
        address: int,
        *,
        address_type: int = 0,
        use_cache: bool = False,
        timeout: float = 15.0,
    ) -> int:
        fut: asyncio.Future[tuple[bool, int, int]] = asyncio.get_running_loop().create_future()
        self._supersede_future(self._pending_conn.get(address))
        self._pending_conn[address] = fut
        self.last_ble_error = 0
        req_type = BLE_REQ_CONNECT_V3_WITH_CACHE if use_cache else BLE_REQ_CONNECT_V3_WITHOUT_CACHE
        payload = (
            pb_field_varint(1, address)
            + pb_field_varint(2, req_type)
            + pb_field_varint(3, 1)
            + pb_field_varint(4, address_type, force=True)
        )
        request_sent = False
        try:
            await self._write_and_drain([(MSG_BLE_DEVICE_REQ, payload)], timeout=min(timeout, 10.0))
            request_sent = True
            connected, mtu, err = await asyncio.wait_for(fut, timeout=timeout)
            if not connected or err != 0:
                self.last_ble_error = err
                raise EspHomeApiError(
                    f"BLE connect failed (connected={connected}, err={err}, hci=0x{err & 0xFF:02X})",
                    error_code=err,
                )
            self.last_ble_error = 0
            return mtu or 23
        except TimeoutError:
            if request_sent and self._connected:
                with contextlib.suppress(Exception):
                    await self.ble_disconnect(address)
            raise
        except asyncio.CancelledError:
            if request_sent and self._connected:
                with contextlib.suppress(BaseException):
                    await finish_cleanup(self.ble_disconnect(address), grace=3.0)
            raise
        finally:
            if self._pending_conn.get(address) is fut:
                self._pending_conn.pop(address, None)
    async def ble_disconnect(self, address: int) -> None:
        if not self._connected:
            return
        payload = pb_field_varint(1, address) + pb_field_varint(2, BLE_REQ_DISCONNECT)
        with contextlib.suppress(Exception):
            await self._write_and_drain([(MSG_BLE_DEVICE_REQ, payload)], timeout=5.0)
    async def ble_get_services(self, address: int, timeout: float = 10.0) -> list[GattService]:
        fut: asyncio.Future[list[GattService]] = asyncio.get_running_loop().create_future()
        old = self._pending_services.get(address)
        if old is not None:
            self._supersede_future(old[1])
        self._pending_services[address] = ([], fut)
        try:
            await self._write_and_drain([(MSG_BLE_GATT_SERVICES_REQ, pb_field_varint(1, address))], timeout=timeout)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            entry = self._pending_services.get(address)
            if entry is not None and entry[1] is fut:
                self._pending_services.pop(address, None)
    async def _await_gatt_ack(
        self,
        pending: dict[tuple[int, int], asyncio.Future[None]],
        key: tuple[int, int],
        msg_type: int,
        payload: bytes,
        timeout: float,
    ) -> None:
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._supersede_future(pending.get(key))
        pending[key] = fut
        try:
            await self._write_and_drain([(msg_type, payload)], timeout=timeout)
            await asyncio.wait_for(fut, timeout=timeout)
        finally:
            if pending.get(key) is fut:
                pending.pop(key, None)
    async def ble_start_notify(self, address: int, handle: int, *, enable: bool = True, timeout: float = 6.0) -> None:
        payload = pb_field_varint(1, address) + pb_field_varint(2, handle) + pb_field_varint(3, 1 if enable else 0)
        await self._await_gatt_ack(self._pending_notify, (address, handle), MSG_BLE_GATT_NOTIFY_REQ, payload, timeout)
    async def ble_write_gatt(
        self,
        address: int,
        handle: int,
        data: bytes,
        *,
        response: bool = False,
        timeout: float = 6.0,
    ) -> None:
        payload = (
            pb_field_varint(1, address)
            + pb_field_varint(2, handle)
            + pb_field_varint(3, 1 if response else 0)
            + pb_field_bytes(4, data, force=True)
        )
        if not response:
            await self._write_and_drain([(MSG_BLE_GATT_WRITE_REQ, payload)], timeout=timeout)
            return
        await self._await_gatt_ack(self._pending_write, (address, handle), MSG_BLE_GATT_WRITE_REQ, payload, timeout)
    async def ble_write_descriptor(self, address: int, handle: int, data: bytes, *, timeout: float = 6.0) -> None:
        payload = pb_field_varint(1, address) + pb_field_varint(2, handle) + pb_field_bytes(3, data, force=True)
        await self._await_gatt_ack(self._pending_write, (address, handle), MSG_BLE_GATT_WRITE_DESC_REQ, payload, timeout)
    async def send_adv_mesh_pdu(self, net_pdu: bytes | Sequence[bytes]) -> bool:
        """Invoke ESPHome ``send_mesh_pdu`` service to broadcast one or more raw ``0x2A`` Mesh ADVs."""
        svc = self.services.get("send_mesh_pdu")
        if svc is None or not self._connected:
            return False
        if isinstance(net_pdu, (bytes, bytearray)):
            pdu_list: Sequence[bytes] = (net_pdu if type(net_pdu) is bytes else bytes(net_pdu),)
        else:
            pdu_list = [p if type(p) is bytes else bytes(p) for p in net_pdu]
        if not pdu_list:
            return False
        svc_hdr = pb_field_fixed32(1, svc.key, force=True)
        packets = [
            (MSG_EXECUTE_SERVICE_REQ, svc_hdr + pb_field_bytes(2, pb_field_str(4, pdu.hex(), force=True)))
            for pdu in pdu_list
        ]
        await self._write_and_drain(packets, timeout=5.0)
        return True
    async def execute_service(self, service: EspHomeServiceDef | str, data: dict[str, Any] | None = None) -> bool:
        """Invoke a discovered ESPHome user service by definition or name."""
        svc = self.services.get(service) if isinstance(service, str) else service
        if svc is None or not self._connected:
            return False
        if svc.name == "send_mesh_pdu" and data:
            pdus = data.get("net_pdus")
            if isinstance(pdus, Sequence) and not isinstance(pdus, (bytes, bytearray, str)):
                return await self.send_adv_mesh_pdu(pdus)
            pdu = data.get("net_pdu")
            if isinstance(pdu, (bytes, bytearray)):
                return await self.send_adv_mesh_pdu(pdu)
            pdu_hex = str(data.get("pdu_hex") or "")
            if pdu_hex:
                return await self.send_adv_mesh_pdu(bytes.fromhex(pdu_hex))
        parts: list[bytes] = [pb_field_fixed32(1, svc.key, force=True)]
        if data:
            for val in data.values():
                if isinstance(val, bool):
                    parts.append(pb_field_bytes(2, pb_field_varint(1, 1 if val else 0, force=True)))
                elif isinstance(val, int):
                    parts.append(
                        pb_field_bytes(
                            2,
                            pb_field_varint(2, val, force=True) + pb_field_sint32(5, val, force=True),
                        )
                    )
                elif isinstance(val, float):
                    parts.append(pb_field_bytes(2, pb_field_float32(3, val, force=True)))
                elif isinstance(val, str):
                    parts.append(pb_field_bytes(2, pb_field_str(4, val, force=True)))
        req_pb = parts[0] if len(parts) == 1 else b"".join(parts)
        await self._write_and_drain([(MSG_EXECUTE_SERVICE_REQ, req_pb)], timeout=5.0)
        return True
    def _effective_ping_timing(self) -> tuple[float, float]:
        """Return `(ping_interval_s, pong_timeout_s)` honoring `HelloResponse.keepalive_interval`."""
        if self.server_keepalive_interval > 0:
            ping_interval = max(15.0, float(self.server_keepalive_interval))
            pong_timeout = max(8.0, min(1.5 * ping_interval, 300.0))
            return ping_interval, pong_timeout
        return _PING_INTERVAL_S, _PING_TIMEOUT_S
    async def _ping_loop(self, gen: int | None = None) -> None:
        if gen is None:
            gen = self._session_gen
        try:
            while gen == self._session_gen and self._connected and not self._closing:
                ping_interval, pong_timeout = self._effective_ping_timing()
                await asyncio.sleep(ping_interval)
                if gen != self._session_gen or not self._connected or self._closing:
                    break
                t0 = time.monotonic()
                await self._request_one(MSG_PING_REQ, b"", MSG_PING_RESP, timeout=pong_timeout)
                rtt_ms = (time.monotonic() - t0) * 1000.0
                if rtt_ms >= 35.0 and gen == self._session_gen and self._connected and not self._closing:
                    with contextlib.suppress(Exception):
                        tw = time.monotonic()
                        await self._request_one(MSG_PING_REQ, b"", MSG_PING_RESP, timeout=min(pong_timeout, 1.5))
                        rtt_ms = min(rtt_ms, (time.monotonic() - tw) * 1000.0)
                self._record_rtt(rtt_ms)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if gen != self._session_gen:
                return
            reason = f"ping timeout: {exc}"
            self.last_error = reason
            self._connected = False
            self._fire_disconnect(reason)
            await self.close()
    async def _rx_loop(self, gen: int | None = None) -> None:
        if gen is None:
            gen = self._session_gen
        reason = "closed"
        try:
            while gen == self._session_gen and self._rx_queue and self._connected and not self._closing:
                msg_type, payload = self._rx_queue.popleft()
                self._dispatch_packet(msg_type, payload)
            reader = self._reader
            codec = self._codec
            read_fn = getattr(reader, "read", None) if reader is not None else None
            if (
                codec is not None
                and codec.is_ready()
                and self._dec_cs is None
                and callable(read_fn)
            ):
                while gen == self._session_gen and self._connected and not self._closing:
                    chunk = await read_fn(65536)
                    if not chunk:
                        raise asyncio.IncompleteReadError(b"", 1)
                    try:
                        frames = codec.feed_bytes(chunk)
                    except ValueError as exc:
                        raise EspHomeApiError(str(exc)) from exc
                    for msg_type, payload in frames:
                        if gen != self._session_gen or not self._connected or self._closing:
                            break
                        self._dispatch_packet(msg_type, payload)
            else:
                while gen == self._session_gen and self._connected and not self._closing:
                    msg_type, payload = await self._read_packet()
                    self._dispatch_packet(msg_type, payload)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            if gen == self._session_gen:
                self.last_error = reason
        finally:
            if gen == self._session_gen:
                self._connected = False
                self._fail_pending(EspHomeApiError(f"disconnected: {reason}"))
                self._fire_disconnect(reason)
                self._cancel_subscription_watchdog()
                if self._ping_task is not None and not self._ping_task.done():
                    self._ping_task.cancel()
                writer = self._writer
                if writer is not None and not self._closing and not self._peer_disconnecting:
                    self._writer = None
                    with contextlib.suppress(Exception):
                        writer.close()
    def _emit_adv(self, adv: Advertisement) -> None:
        self.adv_count += 1
        if self._on_raw_adv is not None:
            with contextlib.suppress(Exception):
                self._on_raw_adv(self.name, adv)
        listeners = self._adv_listeners
        if listeners:
            for cb in tuple(listeners):
                with contextlib.suppress(Exception):
                    cb([adv])
    def set_tracked_addrs(
        self,
        tracked_addrs: set[int] | frozenset[int] | Callable[[], set[int] | frozenset[int]] | None,
    ) -> None:
        self._tracked_addrs = tracked_addrs
        if self._native_conn_id and self._io_hub is not None:
            self._io_hub.refresh_tracked_macs()
    def _current_tracked_addrs(self) -> set[int] | frozenset[int] | None:
        t = self._tracked_addrs
        return t() if callable(t) else t
    def _dispatch_raw_adv_resp(self, payload: bytes | memoryview) -> None:
        now = time.monotonic()
        tracked = self._current_tracked_addrs()
        raw_payload = payload if isinstance(payload, (bytes, bytearray)) else bytes(payload)
        for addr, rssi, atype, raw_bytes in _DECODE_ESPHOME_RAW_ADVS(
            raw_payload, True, tracked if tracked else None
        ):
            adv = parse_ad_structures(
                mac_from_int(addr),
                rssi,
                raw_bytes,
                address_type=atype,
                source_node=self.name,
                rx_mono=now,
            )
            self._emit_adv(adv)
    def _dispatch_packet(self, msg_type: int, payload: bytes | memoryview) -> None:
        try:
            self._dispatch_packet_inner(msg_type, payload)
        except (ValueError, struct.error) as exc:
            _LOG.warning(
                "esphome %s: dropping malformed frame msg_type=%d: %s",
                self.name,
                msg_type,
                exc,
            )
    def _dispatch_packet_inner(self, msg_type: int, payload: bytes | memoryview) -> None:
        if msg_type == MSG_BLE_RAW_ADV_RESP:
            self._dispatch_raw_adv_resp(payload)
            return
        if msg_type == MSG_BLE_GATT_NOTIFY_DATA_RESP:
            addr = handle = 0
            data_mv: memoryview | None = None
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 0:
                    handle = int(val)  # type: ignore[arg-type]
                elif fnum == 3 and wtype == 2:
                    data_mv = val  # type: ignore[assignment]
            if self._on_gatt_notify is not None and addr and handle and data_mv is not None:
                with contextlib.suppress(Exception):
                    self._on_gatt_notify(self.name, addr, handle, bytes(data_mv))
            return
        if msg_type == MSG_PING_REQ:
            self._spawn_bg(self._send_control_reply(MSG_PING_RESP, b""), name=f"esphome-pong-{self.name}")
            return
        if msg_type == MSG_DISCONNECT_REQ:
            self._connected = False
            self._peer_disconnecting = True
            self._spawn_bg(
                self._send_control_reply(MSG_DISCONNECT_RESP, b"", close_after=True),
                name=f"esphome-disc-resp-{self.name}",
            )
            return
        if msg_type in self._pending_one:
            waiters = self._pending_one[msg_type]
            raw_payload = payload if isinstance(payload, bytes) else bytes(payload)
            while waiters:
                fut = waiters.popleft()
                if not fut.done():
                    fut.set_result(raw_payload)
                    break
            if not waiters:
                self._pending_one.pop(msg_type, None)
            return
        if msg_type == MSG_LIST_ENTITIES_SERVICE_RESP:
            sname, skey = "", 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 2:
                    sname = bytes(val).decode("utf-8", "replace")  # type: ignore[arg-type]
                elif fnum == 2:
                    if wtype == 5:
                        skey = _U32_LE.unpack_from(val, 0)[0]  # type: ignore[arg-type]
                    elif wtype == 0:
                        skey = int(val)  # type: ignore[arg-type]
            if sname and (sname == "send_mesh_pdu" or sname in self.services or len(self.services) < 32):
                self.services[sname] = EspHomeServiceDef(name=sname, key=skey)
            return
        if msg_type == MSG_LIST_ENTITIES_DONE:
            if self._pending_list_services is not None and not self._pending_list_services.done():
                self._pending_list_services.set_result(True)
            return
        if msg_type == MSG_BLE_LE_ADV_RESP:
            raw_le = payload if isinstance(payload, bytes) else bytes(payload)
            for adv in parse_esphome_message(
                MSG_BLE_LE_ADV_RESP, raw_le, source_node=self.name, rx_mono=time.monotonic()
            ):
                self._emit_adv(adv)
            return
        if msg_type == MSG_BLE_SCANNER_STATE_RESP:
            state = mode = cfg_mode = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    state = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 0:
                    mode = int(val)  # type: ignore[arg-type]
                elif fnum == 3 and wtype == 0:
                    cfg_mode = int(val)  # type: ignore[arg-type]
            self.scanner_state = state
            self.scanner_mode = mode
            self.scanner_configured_mode = cfg_mode
            self.subscription_confirmed = True
            self.subscription_conflict = False
            self._cancel_subscription_watchdog()
            if self._on_scanner_state is not None:
                with contextlib.suppress(Exception):
                    self._on_scanner_state(self.name, state, mode, cfg_mode)
            return
        if msg_type == MSG_BLE_CONN_FREE_RESP:
            free_val = self.connections_free
            limit_val = self.connections_limit
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    free_val = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 0:
                    limit_val = int(val)  # type: ignore[arg-type]
            self.connections_free = free_val
            self.connections_limit = limit_val
            self.connections_reported = True
            if self._conn_free_listeners:
                for cb in tuple(self._conn_free_listeners):
                    with contextlib.suppress(Exception):
                        cb(self.connections_free, self.connections_limit)
            return
        if msg_type == MSG_BLE_DEVICE_CONN_RESP:
            addr, conn, mtu, err = 0, False, 23, 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 0:
                    conn = bool(val)
                elif fnum == 3 and wtype == 0:
                    mtu = int(val)  # type: ignore[arg-type]
                elif fnum == 4 and wtype == 0:
                    err = _to_i32(int(val))  # type: ignore[arg-type]
            self.last_ble_error = err
            if conn:
                self._ble_connected_addrs.add(addr)
            else:
                self._ble_connected_addrs.discard(addr)
            fut = self._pending_conn.pop(addr, None)
            if not conn:
                self._fail_pending_addr(
                    addr,
                    EspHomeApiError(f"BLE peripheral disconnected (err={err})", error_code=err),
                )
            if fut is not None and not fut.done():
                fut.set_result((conn, mtu, err))
            elif not conn and self._on_gatt_notify is not None:
                with contextlib.suppress(Exception):
                    self._on_gatt_notify(self.name, addr, 0, b"")
            return
        if msg_type == MSG_BLE_GATT_SERVICES_RESP:
            addr = 0
            svcs: list[GattService] = []
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 2:
                    svcs.append(_parse_gatt_service(val))  # type: ignore[arg-type]
            entry = self._pending_services.get(addr)
            if entry is not None:
                entry[0].extend(svcs)
            return
        if msg_type == MSG_BLE_GATT_SERVICES_DONE:
            addr = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)  # type: ignore[arg-type]
            entry = self._pending_services.pop(addr, None)
            if entry is not None and not entry[1].done():
                entry[1].set_result(entry[0])
            return
        if msg_type == MSG_BLE_GATT_WRITE_RESP:
            self._resolve_gatt_ack(self._pending_write, payload)
            return
        if msg_type == MSG_BLE_GATT_NOTIFY_RESP:
            self._resolve_gatt_ack(self._pending_notify, payload)
            return
        if msg_type == MSG_BLE_GATT_ERROR_RESP:
            addr = handle = err = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)  # type: ignore[arg-type]
                elif fnum == 2 and wtype == 0:
                    handle = int(val)  # type: ignore[arg-type]
                elif fnum == 3 and wtype == 0:
                    err = _to_i32(int(val))  # type: ignore[arg-type]
            exc = EspHomeApiError(f"GATT error {err} on handle {handle}", error_code=err)
            for mapping in (self._pending_write, self._pending_notify):
                fut = mapping.pop((addr, handle), None)
                if fut is not None and not fut.done():
                    fut.set_exception(exc)
            svc_entry = self._pending_services.pop(addr, None)
            if svc_entry is not None and not svc_entry[1].done():
                svc_entry[1].set_exception(exc)
    @staticmethod
    def _resolve_gatt_ack(mapping: dict[tuple[int, int], asyncio.Future[None]], payload: bytes | memoryview) -> None:
        addr = handle = 0
        for fnum, wtype, val in pb_iter_views(payload):
            if fnum == 1 and wtype == 0:
                addr = int(val)  # type: ignore[arg-type]
            elif fnum == 2 and wtype == 0:
                handle = int(val)  # type: ignore[arg-type]
        fut = mapping.pop((addr, handle), None)
        if fut is not None and not fut.done():
            fut.set_result(None)
    def _fail_pending_addr(self, addr: int, exc: Exception) -> None:
        svc_entry = self._pending_services.pop(addr, None)
        if svc_entry is not None and not svc_entry[1].done():
            svc_entry[1].set_exception(exc)
        for mapping in (self._pending_write, self._pending_notify):
            if not mapping:
                continue
            for key in [k for k in mapping if k[0] == addr]:
                fut = mapping.pop(key, None)
                if fut is not None and not fut.done():
                    fut.set_exception(exc)
    def _fail_pending(self, exc: Exception) -> None:
        if self._pending_one:
            for waiters in list(self._pending_one.values()):
                while waiters:
                    fut = waiters.popleft()
                    if not fut.done():
                        fut.set_exception(exc)
            self._pending_one.clear()
        for d in (self._pending_conn, self._pending_write, self._pending_notify):
            if not d:
                continue
            for fut in list(d.values()):
                if not fut.done():
                    fut.set_exception(exc)
            d.clear()
        if self._pending_services:
            for _svcs, fut in list(self._pending_services.values()):
                if not fut.done():
                    fut.set_exception(exc)
            self._pending_services.clear()
        if self._pending_list_services is not None and not self._pending_list_services.done():
            self._pending_list_services.set_exception(exc)
    async def _close_impl(self, *, caller: asyncio.Task[Any] | None = None) -> None:
        self._session_gen += 1
        self._closing = True
        self._connected = False
        self._ble_connected_addrs.clear()
        self._fail_pending(EspHomeApiError("connection closed"))
        tasks = [
            t
            for t in (self._ping_task, self._rx_task, self._sub_watchdog_task, *self._bg_tasks)
            if t is not None and t is not caller
        ]
        self._ping_task = None
        self._rx_task = None
        self._sub_watchdog_task = None
        self._bg_tasks.clear()
        cid, self._native_conn_id = self._native_conn_id, 0
        hub, self._io_hub = self._io_hub, None
        if cid and hub is not None:
            hub.close_esphome(cid)
        writer, self._writer = self._writer, None
        await safe_close_writer(writer, timeout=2.0)
        self._reader = None
        self._codec = None
        self._enc_cs = None
        self._dec_cs = None
        self._rx_queue.clear()
        await cancel_tasks(tasks, exclude_current=True)
    async def close(self) -> None:
        caller = asyncio.current_task()
        await finish_cleanup(self._close_impl(caller=caller), grace=5.0)
