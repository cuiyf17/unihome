# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'api' == '__init__' else _il.import_module('.api', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _EspHomeProxyClientSplitMixin1:
    __slots__ = ()

    @property
    def connected(self) -> bool:
        return self._connected
    @property
    def ble_connected_addrs(self) -> frozenset[int]:
        return frozenset(self._ble_connected_addrs)
    @property
    def supports_active_ble(self) -> bool:
        return bool(self.device_info_obj.bluetooth_proxy_feature_flags & BLE_PROXY_FEATURE_ACTIVE_CONNECTIONS)
    @property
    def supports_remote_caching(self) -> bool:
        return bool(self.device_info_obj.bluetooth_proxy_feature_flags & BLE_PROXY_FEATURE_REMOTE_CACHING)
    @property
    def supports_scanner_state(self) -> bool:
        return bool(self.device_info_obj.bluetooth_proxy_feature_flags & BLE_PROXY_FEATURE_STATE_AND_MODE)
    @property
    def supports_adv_tx(self) -> bool:
        return "send_mesh_pdu" in self.services
    @property
    def rtt_ms(self) -> float | None:
        if self._connected and self._native_conn_id and self._io_hub is not None:
            fn = getattr(self._io_hub, "esphome_rtt_ms", None)
            if callable(fn):
                with contextlib.suppress(Exception):
                    hub_rtt = fn(self._native_conn_id)
                    if isinstance(hub_rtt, (int, float)) and hub_rtt > 0.0:
                        self._rtt_ms = float(hub_rtt)
        return self._rtt_ms

    @rtt_ms.setter
    def rtt_ms(self, value: float | None) -> None:
        self._rtt_ms = float(value) if isinstance(value, (int, float)) else None
    def _record_rtt(self, rtt_ms: float) -> None:
        sample = max(0.0, float(rtt_ms))
        if self._rtt_ms is None or (self._rtt_ms >= 35.0 and sample < 35.0):
            self._rtt_ms = sample
        else:
            self._rtt_ms = (1.0 - _RTT_EWMA_ALPHA) * self._rtt_ms + _RTT_EWMA_ALPHA * sample
    def _fire_disconnect(self, reason: str) -> None:
        if self._disconnect_fired or self._closing:
            return
        self._disconnect_fired = True
        if self._on_disconnect is not None:
            with contextlib.suppress(Exception):
                self._on_disconnect(self.name, reason)
    def _spawn_bg(self, coro: Any, *, name: str = "") -> None:
        _spawn_bg_task(self._bg_tasks, coro, name=name)
    async def _send_control_reply(self, msg_type: int, payload: bytes, *, close_after: bool = False) -> None:
        with contextlib.suppress(Exception):
            await self._write_and_drain([(msg_type, payload)], timeout=3.0, allow_closing=close_after)
        if close_after:
            self._connected = False
            self._fire_disconnect("peer requested disconnect")
            await self.close()
    def _reset_conn_fields(self) -> None:
        self._closing = False
        self._peer_disconnecting = False
        self._disconnect_fired = False
        self._ble_connected_addrs.clear()
        self.connections_free = 0
        self.connections_limit = 0
        self.connections_reported = False
        self.server_keepalive_interval = 0
        self.scanner_state = None
        self.scanner_mode = None
        self.scanner_configured_mode = None
        self.subscription_confirmed = False
        self.subscription_conflict = False
        self.last_ble_error = 0
    async def _open_and_hello(
        self, hello_pb: bytes, *, timeout: float, gen: int
    ) -> bytes:
        hub = None
        if asyncio.open_connection is _ORIG_OPEN_CONNECTION:
            from unihome.net.io_hub import get_io_hub

            hub = get_io_hub()
        if hub is not None:
            self._rx_queue.clear()
            self._enc_cs = None
            self._dec_cs = None
            self._codec = None

            def _on_frame(msg_type: int, payload: bytes) -> None:
                if gen == self._session_gen and self._connected:
                    self._dispatch_packet(msg_type, payload)

            def _on_ble_adv(mac_int: int, rssi: int, addr_type: int, raw_ad: bytes) -> None:
                if gen != self._session_gen or not self._connected:
                    return
                adv = parse_ad_structures(
                    mac_from_int(mac_int),
                    rssi,
                    raw_ad,
                    address_type=addr_type,
                    source_node=self.name,
                    rx_mono=time.monotonic(),
                )
                self._emit_adv(adv)

            def _on_disconnected(reason: str) -> None:
                if gen != self._session_gen:
                    return
                self._native_conn_id = 0
                self._io_hub = None
                self._connected = False
                self.last_error = reason
                self._fail_pending(EspHomeApiError(f"disconnected: {reason}"))
                self._fire_disconnect(reason)
                self._cancel_subscription_watchdog()

            try:
                cid = await hub.open_esphome(
                    self.host,
                    self.port,
                    noise_psk=self.noise_psk or None,
                    connect_timeout=timeout,
                    on_frame=_on_frame,
                    on_ble_adv=_on_ble_adv,
                    on_disconnected=_on_disconnected,
                    tracked_provider=self._current_tracked_addrs,
                )
            except Exception as exc:
                if self.noise_psk and "plaintext" in str(exc).lower():
                    raise EspHomeApiError("device uses plaintext API; clear noise_psk to connect") from exc
                raise
            self._io_hub = hub
            self._native_conn_id = cid
            self._connected = True
            t0 = time.monotonic()
            hello_resp = await self._request_one(MSG_HELLO_REQ, hello_pb, MSG_HELLO_RESP, timeout=timeout)
            self._record_rtt((time.monotonic() - t0) * 1000.0)
            return hello_resp

        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=timeout,
        )
        configure_tcp_socket(self._writer)
        self._rx_queue.clear()
        self._enc_cs = None
        self._dec_cs = None
        self._codec = _ESPHOME_STREAM_CODEC_CLS(bool(self.noise_psk))
        if self.noise_psk:
            await asyncio.wait_for(self._noise_handshake(), timeout=timeout)

        self._connected = True
        self._rx_task = asyncio.create_task(self._rx_loop(gen), name=f"esphome-rx-{self.name}")

        t0 = time.monotonic()
        hello_resp = await self._request_one(MSG_HELLO_REQ, hello_pb, MSG_HELLO_RESP, timeout=timeout)
        self._record_rtt((time.monotonic() - t0) * 1000.0)
        return hello_resp
    async def connect(self, timeout: float = 10.0, *, login: bool = True) -> EspHomeDeviceInfo:
        del login
        async with self._connect_lock:
            if (
                self._writer is not None
                or self._native_conn_id
                or self._connected
                or self._rx_task is not None
                or self._ping_task is not None
            ):
                await self._close_impl()
            self._session_gen += 1
            gen = self._session_gen
            self._reset_conn_fields()
            try:
                hello_pb = pb_field_str(1, self.client_info) + pb_field_varint(2, 1) + pb_field_varint(3, 10)
                hello_resp = await self._open_and_hello(hello_pb, timeout=timeout, gen=gen)
                api_maj, api_min, server_name = 1, 10, self.name
                for fnum, wtype, val in pb_iter_views(hello_resp):
                    if fnum == 1 and wtype == 0:
                        api_maj = int(val)  # type: ignore[arg-type]
                    elif fnum == 2 and wtype == 0:
                        api_min = int(val)  # type: ignore[arg-type]
                    elif fnum == 4 and wtype == 2:
                        server_name = bytes(val).decode("utf-8", "replace") or server_name  # type: ignore[arg-type]
                    elif fnum == 5 and wtype == 0:
                        self.server_keepalive_interval = int(val)  # type: ignore[arg-type]

                if (api_maj, api_min) < (1, 10):
                    with contextlib.suppress(TimeoutError):
                        await self._request_one(MSG_CONNECT_REQ, b"", MSG_CONNECT_RESP, timeout=3.0)

                t_info = time.monotonic()
                info_raw = await self._request_one(MSG_DEVICE_INFO_REQ, b"", MSG_DEVICE_INFO_RESP, timeout=timeout)
                self._record_rtt((time.monotonic() - t_info) * 1000.0)
                name, mac, ver, bt_flags, bt_mac = server_name, "", "", 0, ""
                for fnum, wtype, val in pb_iter_views(info_raw):
                    if fnum == 2 and wtype == 2:
                        name = bytes(val).decode("utf-8", "replace") or name  # type: ignore[arg-type]
                    elif fnum == 3 and wtype == 2:
                        mac = bytes(val).decode("utf-8", "replace")  # type: ignore[arg-type]
                    elif fnum == 4 and wtype == 2:
                        ver = bytes(val).decode("utf-8", "replace")  # type: ignore[arg-type]
                    elif fnum == 15 and wtype == 0:
                        bt_flags = int(val)  # type: ignore[arg-type]
                    elif fnum == 18 and wtype == 2:
                        bt_mac = bytes(val).decode("utf-8", "replace")  # type: ignore[arg-type]

                self.name = name or self.name
                self.device_info_obj = EspHomeDeviceInfo(
                    name=self.name,
                    friendly_name=self.name,
                    mac_address=mac,
                    esphome_version=ver,
                    bluetooth_proxy_feature_flags=bt_flags,
                    bluetooth_mac_address=bt_mac,
                    api_version_major=api_maj,
                    api_version_minor=api_min,
                )
                await self._discover_services(timeout=min(timeout, 5.0))
                if not self._native_conn_id:
                    self._ping_task = asyncio.create_task(self._ping_loop(gen), name=f"esphome-ping-{self.name}")
                self.last_error = ""
                return self.device_info_obj
            except Exception as exc:
                detail = str(exc) or type(exc).__name__
                self.last_error = detail
                await self._close_impl()
                raise EspHomeApiError(f"{self.name}: {detail}") from exc
            except BaseException:
                await self._close_impl()
                raise
    async def device_info(self) -> EspHomeDeviceInfo:
        """Compatibility helper matching ``aioesphomeapi.APIClient.device_info``."""
        return self.device_info_obj
    async def list_entities_services(self) -> tuple[list[Any], list[EspHomeServiceDef]]:
        """Compatibility helper returning ``([], list(services.values()))``."""
        return [], list(self.services.values())
    def subscribe_states(self, _cb: Any) -> Callable[[], None]:
        return lambda: None
    def subscribe_bluetooth_le_raw_advertisements(
        self, cb: Callable[[Any], None]
    ) -> Callable[[], None]:
        self._adv_listeners.append(cb)
        return lambda: self._adv_listeners.remove(cb) if cb in self._adv_listeners else None
    def subscribe_bluetooth_connections_free(
        self, cb: Callable[[int, int], None]
    ) -> Callable[[], None]:
        self._conn_free_listeners.append(cb)
        return lambda: (
            self._conn_free_listeners.remove(cb) if cb in self._conn_free_listeners else None
        )
    async def disconnect(self) -> None:
        await self.close()
    async def _noise_handshake(self) -> None:
        assert self._reader is not None and self._writer is not None
        read_fn = getattr(self._reader, "read", None)
        if callable(read_fn):
            codec = self._codec
            if codec is None or not codec.is_noise():
                codec = _ESPHOME_STREAM_CODEC_CLS(True)
                self._codec = codec
            try:
                init_wire = codec.start_handshake(self.noise_psk)
            except ValueError as exc:
                raise EspHomeApiError(str(exc)) from exc
            self._writer.write(init_wire)
            await self._writer.drain()

            while not codec.is_ready():
                chunk = await read_fn(4096)
                if not chunk:
                    raise asyncio.IncompleteReadError(b"", 3)
                try:
                    if codec.complete_handshake(chunk):
                        break
                except ValueError as exc:
                    msg = str(exc)
                    if "plaintext" in msg:
                        raise EspHomeApiError("device uses plaintext API; clear noise_psk to connect") from exc
                    raise EspHomeApiError(msg) from exc
            try:
                trailing = codec.feed_bytes(b"")
            except ValueError as exc:
                raise EspHomeApiError(str(exc)) from exc
            if trailing:
                self._rx_queue.extend(trailing)
            return

        self._codec = None
        psk = decode_noise_psk(self.noise_psk)
        hs = NoiseNNpsk0Handshake(psk, initiator=True)
        msg1 = hs.write_message_1(b"")
        frame1_len = len(msg1) + 1
        frame1_hdr = _ST_NOISE_FRAME_HDR.pack(0x01, frame1_len & 0xFFFF)
        self._writer.write(NOISE_CLIENT_HELLO + frame1_hdr + b"\x00" + msg1)
        await self._writer.drain()

        srv_hello = await self._read_noise_raw_frame()
        if not srv_hello or srv_hello[0] != 0x01:
            raise EspHomeApiError("invalid Noise ServerHello from ESPHome")
        srv_hs = await self._read_noise_raw_frame()
        if not srv_hs:
            raise EspHomeApiError("empty Noise handshake response")
        if srv_hs[0] != 0x00:
            reason = srv_hs[1:].decode("utf-8", "replace")
            raise EspHomeApiError(f"Noise handshake rejected: {reason}")
        _, self._enc_cs, self._dec_cs = hs.read_message_2(srv_hs[1:])
    async def _read_noise_raw_frame(self) -> bytes:
        assert self._reader is not None
        hdr = await self._reader.readexactly(3)
        if hdr[0] == 0x00:
            raise EspHomeApiError("device uses plaintext API; clear noise_psk to connect")
        if hdr[0] != 0x01:
            raise EspHomeApiError(f"unexpected Noise indicator byte: 0x{hdr[0]:02x}")
        length = (hdr[1] << 8) | hdr[2]
        return await self._reader.readexactly(length)
    async def _finish_varint_stream(self, first_byte: int, second_byte: int | None = None) -> tuple[int, bool]:
        assert self._reader is not None
        result = first_byte & 0x7F
        shift = 7
        consumed_second = False
        if (first_byte & 0x80) == 0:
            return result, False
        if second_byte is not None:
            consumed_second = True
            result |= (second_byte & 0x7F) << shift
            if (second_byte & 0x80) == 0:
                return result, True
            shift += 7
        while shift <= 21:
            b = (await self._reader.readexactly(1))[0]
            result |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                return result, consumed_second
            shift += 7
        raise EspHomeApiError("plaintext varint overflow")
    async def _read_packet(self) -> tuple[int, bytes | memoryview]:
        assert self._reader is not None
        reader = self._reader
        dec_cs = self._dec_cs
        if dec_cs is not None:
            buf = getattr(reader, "_buffer", None)
            wait_fn = getattr(reader, "_wait_for_data", None)
            if isinstance(buf, bytearray) and callable(wait_fn):
                exc = getattr(reader, "_exception", None)
                if exc is not None:
                    raise exc
                while len(buf) < 3:
                    if getattr(reader, "_eof", False):
                        incomplete = bytes(buf)
                        buf.clear()
                        raise asyncio.IncompleteReadError(incomplete, 3)
                    await wait_fn("_read_packet")
                ind = buf[0]
                if ind == 0x00:
                    raise EspHomeApiError("device uses plaintext API; clear noise_psk to connect")
                if ind != 0x01:
                    raise EspHomeApiError(f"unexpected Noise indicator byte: 0x{ind:02x}")
                length = (buf[1] << 8) | buf[2]
                total = 3 + length
                while len(buf) < total:
                    if getattr(reader, "_eof", False):
                        del buf[:3]
                        incomplete = bytes(buf)
                        buf.clear()
                        raise asyncio.IncompleteReadError(incomplete, length)
                    await wait_fn("_read_packet")
                mv = memoryview(buf)
                slice_mv: memoryview | None = None
                try:
                    slice_mv = mv[3:total]
                    plain = dec_cs.decrypt_with_ad(b"", slice_mv)
                finally:
                    if slice_mv is not None:
                        slice_mv.release()
                    mv.release()
                    if len(buf) == total:
                        buf.clear()
                    else:
                        del buf[:total]
                resume_fn = getattr(reader, "_maybe_resume_transport", None)
                if callable(resume_fn):
                    resume_fn()
            else:
                ct = await self._read_noise_raw_frame()
                plain = dec_cs.decrypt_with_ad(b"", ct)
            if len(plain) < 4:
                raise EspHomeApiError("decrypted Noise frame too short")
            msg_type, msg_len = _NOISE_DATA_HDR.unpack_from(plain, 0)
            if 4 + msg_len > len(plain):
                raise EspHomeApiError(f"truncated Noise payload ({len(plain) - 4} < {msg_len})")
            return msg_type, memoryview(plain)[4:4 + msg_len]

        try:
            hdr = await reader.readexactly(3)
        except asyncio.IncompleteReadError as exc:
            if exc.partial and exc.partial[0] == 0x01:
                raise EspHomeApiError("device requires Noise encryption key") from exc
            raise
        preamble, b1, b2 = hdr[0], hdr[1], hdr[2]
        if preamble == 0x01:
            raise EspHomeApiError("device requires Noise encryption key")
        if preamble != 0x00:
            raise EspHomeApiError(f"invalid plaintext preamble: 0x{preamble:02x}")
        if (b1 & 0x80) == 0 and (b2 & 0x80) == 0:
            msg_len, msg_type = b1, b2
        elif (b1 & 0x80) == 0:
            msg_len = b1
            msg_type, _ = await self._finish_varint_stream(b2)
        else:
            msg_len, _ = await self._finish_varint_stream(b1, b2)
            t0 = (await reader.readexactly(1))[0]
            msg_type, _ = await self._finish_varint_stream(t0)
        if msg_len > 65535:
            raise EspHomeApiError(f"frame too large: {msg_len}")
        payload = await reader.readexactly(msg_len) if msg_len else b""
        return msg_type, payload
    def _send_packet(self, msg_type: int, payload: bytes, *, allow_closing: bool = False) -> None:
        if not self._connected and not allow_closing:
            raise EspHomeApiError("not connected")
        if len(payload) > 65500:
            raise EspHomeApiError(f"payload too large: {len(payload)}")
        if self._native_conn_id and self._io_hub is not None:
            try:
                self._io_hub.send_esphome(self._native_conn_id, msg_type, payload)
            except Exception as exc:
                raise EspHomeApiError(str(exc)) from exc
            return
        if self._writer is None:
            raise EspHomeApiError("not connected")
        if self._enc_cs is not None:
            data_hdr = _NOISE_DATA_HDR.pack(msg_type & 0xFFFF, len(payload) & 0xFFFF)
            ct = self._enc_cs.encrypt_with_ad(b"", data_hdr if not payload else data_hdr + payload)
            self._writer.write(_ST_NOISE_FRAME_HDR.pack(0x01, len(ct) & 0xFFFF) + ct)
            return
        codec = self._codec
        if codec is None:
            if self.noise_psk:
                raise EspHomeApiError("Noise handshake not completed")
            codec = _ESPHOME_STREAM_CODEC_CLS(False)
            self._codec = codec
        try:
            wire = codec.encode_frame(msg_type, payload)
        except ValueError as exc:
            raise EspHomeApiError(str(exc)) from exc
        self._writer.write(wire)
    async def _write_and_drain(
        self,
        packets: list[tuple[int, bytes]],
        *,
        timeout: float = 10.0,
        allow_closing: bool = False,
    ) -> None:
        async with self._write_lock:
            if not self._connected and not allow_closing:
                raise EspHomeApiError("not connected")
            if self._native_conn_id and self._io_hub is not None:
                for msg_type, payload in packets:
                    self._send_packet(msg_type, payload, allow_closing=allow_closing)
                return
            if self._writer is None:
                raise EspHomeApiError("not connected")
            for msg_type, payload in packets:
                self._send_packet(msg_type, payload, allow_closing=allow_closing)
            await asyncio.wait_for(self._writer.drain(), timeout=timeout)
    @staticmethod
    def _supersede_future(fut: asyncio.Future[Any] | None) -> None:
        if fut is not None and not fut.done():
            fut.set_exception(EspHomeApiError("superseded by newer request"))
    async def _request_one(self, req_type: int, payload: bytes, resp_type: int, timeout: float = 5.0) -> bytes:
        fut: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        waiters = self._pending_one.get(resp_type)
        if waiters is None:
            waiters = deque()
            self._pending_one[resp_type] = waiters
        waiters.append(fut)
        try:
            await self._write_and_drain([(req_type, payload)], timeout=timeout)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            cur_waiters = self._pending_one.get(resp_type)
            if cur_waiters is not None:
                with contextlib.suppress(ValueError):
                    cur_waiters.remove(fut)
                if not cur_waiters:
                    self._pending_one.pop(resp_type, None)
    async def _discover_services(self, timeout: float = 5.0) -> None:
        self.services.clear()
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending_list_services = fut
        try:
            await self._write_and_drain([(MSG_LIST_ENTITIES_REQ, b"")], timeout=timeout)
            await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError:
            pass
        finally:
            if self._pending_list_services is fut:
                self._pending_list_services = None
    def _cancel_subscription_watchdog(self) -> None:
        task = self._sub_watchdog_task
        self._sub_watchdog_task = None
        if task is not None and not task.done():
            task.cancel()
    def _arm_subscription_watchdog(self) -> None:
        self._cancel_subscription_watchdog()
        if not self.supports_scanner_state or not self._connected or self._closing or self.subscription_confirmed:
            return
        task = asyncio.create_task(
            self._subscription_watchdog_loop(),
            name=f"esphome-adv-watchdog-{self.name}",
        )
        self._sub_watchdog_task = task

        def _done(t: asyncio.Task[None]) -> None:
            if self._sub_watchdog_task is t:
                self._sub_watchdog_task = None
            if not t.cancelled():
                with contextlib.suppress(BaseException):
                    t.exception()

        task.add_done_callback(_done)
    async def _subscription_watchdog_loop(self) -> None:
        """Resubscribe BLE advertisements until `BluetoothScannerStateResponse` confirms the slot."""
        attempt = 0
        delays = self._sub_retry_delays or _SUBSCRIPTION_RETRY_DELAYS
        try:
            while self._connected and not self._closing and not self.subscription_confirmed:
                delay = delays[min(attempt, len(delays) - 1)]
                await asyncio.sleep(delay)
                if not self._connected or self._closing or self.subscription_confirmed:
                    return
                self.subscription_conflict = True
                if attempt == 0:
                    _LOG.warning(
                        "%s: no BluetoothScannerStateResponse %.0fs after subscribing; "
                        "another client or stale session may hold the single BLE advertisement slot; resubscribing",
                        self.name,
                        delay,
                    )
                else:
                    _LOG.debug(
                        "%s: awaiting BluetoothScannerStateResponse (attempt %d); resubscribing",
                        self.name,
                        attempt + 1,
                    )
                try:
                    await self._write_and_drain(
                        [(MSG_BLE_SUB_ADV_REQ, _BLE_SUB_RAW_PAYLOAD)],
                        timeout=5.0,
                    )
                except EspHomeApiError as exc:
                    _LOG.debug("%s: advertisement resubscribe stopped: %s", self.name, exc)
                    return
                except Exception as exc:
                    _LOG.debug("%s: advertisement resubscribe failed (%s); retrying", self.name, exc)
                attempt += 1
        except asyncio.CancelledError:
            return
    async def _subscribe_ble_packets(self, packets: list[tuple[int, bytes]]) -> None:
        self._cancel_subscription_watchdog()
        self.subscription_confirmed = False
        self.subscription_conflict = False
        await self._write_and_drain(packets, timeout=10.0)
        self._arm_subscription_watchdog()
    async def subscribe_ble_adv(self) -> None:
        """Subscribe to raw BLE advertisements (`flags=1`) and arm stale-slot watchdog when supported."""
        await self._subscribe_ble_packets([(MSG_BLE_SUB_ADV_REQ, _BLE_SUB_RAW_PAYLOAD)])
    async def subscribe_bluetooth(self) -> None:
        """Subscribe to raw BLE advertisements (``flags=1``) and connection slot counts."""
        await self._subscribe_ble_packets(
            [
                (MSG_BLE_CONN_FREE_SUB_REQ, b""),
                (MSG_BLE_SUB_ADV_REQ, _BLE_SUB_RAW_PAYLOAD),
            ]
        )
