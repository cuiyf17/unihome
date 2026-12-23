# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'client' == '__init__' else _il.import_module('.client', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class ZhongHongUdpClient(_ZhongHongBaseClient):
    """Async connected-UDP gateway session (default port 43708).

    Marks ``connected = True`` only after a valid frame arrives from the gateway, learns
    the gateway's real address byte (e.g. ``0`` on B17), syncs ``query_all`` every
    ``poll_interval`` seconds, and accepts unsolicited UDP frames immediately.
    """

    _task_prefix = "zhonghong-udp"

    def __init__(self, cfg: ZhongHongConfig, *,
                 on_frame: Callable[[P.Frame], None],
                 on_state: Callable[[bool, str], None] | None = None,
                 on_rtt: Callable[[float], None] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 create_endpoint: Callable[..., Any] | None = None) -> None:
        super().__init__(cfg, on_frame=on_frame, on_state=on_state, on_rtt=on_rtt, clock=clock)
        self._create_endpoint = create_endpoint
        self._transport: asyncio.DatagramTransport | None = None
        self._rx_waiter: asyncio.Future[None] | None = None
        self._sleep_waiter: asyncio.Future[None] | None = None
        self._udp_error: Exception | None = None
        self._rx_flag = False
        self._got_frame_flag = False
        self._awaiting_uid = True
        self._probe_sent_at: float | None = None
        self._last_dgram: tuple[bytes, int, list[P.Frame]] | None = None
        self._last_bus_dgram: tuple[bytes, int, list[P.Frame]] | None = None
        self._native_hub: Any = None
        self._native_sock_id: int | None = None
        self._native_done_fut: asyncio.Future[None] | None = None
        self._last_native_poll_cfg: tuple[Any, ...] | None = None
        self.dropped_bytes = 0

    def _clear_waiters(self) -> None:
        _cleanup_future(self._rx_waiter)
        _cleanup_future(self._sleep_waiter)
        _cleanup_future(self._native_done_fut)
        self._rx_waiter = None
        self._sleep_waiter = None
        self._native_done_fut = None

    async def _close_with(self, err: str) -> None:
        self._notify_closed(err, "zhonghong UDP session closed")
        self._clear_waiters()
        self._udp_error = None
        self._last_dgram = None
        self._last_bus_dgram = None
        self._last_native_poll_cfg = None
        nhub, sid = self._native_hub, self._native_sock_id
        self._native_hub = None
        self._native_sock_id = None
        if nhub is not None and sid is not None:
            with contextlib.suppress(Exception):
                nhub.close_udp(sid)
        tr, self._transport = self._transport, None
        if tr is not None:
            tr.close()

    def _can_use_native_udp(self, loop: asyncio.AbstractEventLoop) -> bool:
        return (
            self._create_endpoint is None
            and self._clock is time.monotonic
            and io_hub_enabled("udp")
            and "create_datagram_endpoint" not in getattr(loop, "__dict__", {})
        )

    def _sync_native_udp_poll(self) -> None:
        hub = self._native_hub
        sid = self._native_sock_id
        if hub is None or sid is None:
            return
        cfg = self.cfg
        dedup_enabled = (
            not self._awaiting_uid
            and not self._acks
            and (
                any(u.on for u in self._unit_states.values())
                or self._idle_unchanged >= 6
            )
        )
        if self._awaiting_uid or not self._got_frame_flag:
            params: tuple[Any, ...] = (bool(dedup_enabled), None, b"", 0, b"", 1000, 3)
            if params == self._last_native_poll_cfg:
                return
            self._last_native_poll_cfg = params
            with contextlib.suppress(Exception):
                hub.configure_udp_poll(sid, dedup_enabled=bool(dedup_enabled), interval_ms=None)
            return
        interval_ms = int(max(50.0, self._effective_interval(cfg.poll_interval) * 1000.0))
        gw = self.active_gateway
        primary_payload = P.query_all(gw)
        secondary_payload = P.query_bus(gw)
        probe_timeout_ms = int(max(50.0, cfg.probe_timeout * 1000.0))
        max_failures = int(cfg.max_probe_failures)
        params = (
            dedup_enabled,
            interval_ms,
            primary_payload,
            UDP_BUS_POLL_EVERY,
            secondary_payload,
            probe_timeout_ms,
            max_failures,
        )
        if params == self._last_native_poll_cfg:
            return
        self._last_native_poll_cfg = params
        with contextlib.suppress(Exception):
            hub.configure_udp_poll(
                sid,
                dedup_enabled=dedup_enabled,
                interval_ms=interval_ms,
                primary_payload=primary_payload,
                secondary_every=UDP_BUS_POLL_EVERY,
                secondary_payload=secondary_payload,
                probe_timeout_ms=probe_timeout_ms,
                max_failures=max_failures,
            )

    def _after_frames(self) -> None:
        self._sync_native_udp_poll()

    def _on_acks_changed(self) -> None:
        self._sync_native_udp_poll()

    def _on_native_closed(self, reason: str) -> None:
        low = str(reason or "").lower()
        exc: Exception = TimeoutError(reason) if "udp polls" in low else ConnectionResetError(reason)
        self._on_udp_error(exc)
        fut = self._native_done_fut
        if fut is not None and not fut.done():
            fut.set_exception(exc)

    def _sendto(self, data: bytes, *, expect_reply: bool = False) -> float:
        if self._native_hub is not None and self._native_sock_id is not None:
            t0 = self._clock()
            try:
                self._native_hub.send_udp(self._native_sock_id, data, expect_reply=expect_reply)
            except Exception as exc:
                raise ConnectionError(f"zhonghong UDP send failed: {exc}") from exc
            return t0
        tr = self._transport
        if tr is None or tr.is_closing():
            raise ConnectionError("zhonghong gateway not connected")
        t0 = self._clock()
        tr.sendto(data)
        return t0

    async def _send_command_frame(self, data: bytes) -> float:
        if self._native_hub is not None and self._native_sock_id is not None:
            self._sync_native_udp_poll()
            return self._sendto(data, expect_reply=True)
        return self._sendto(data)

    async def _wait_rx(self, timeout: float, *, handshake: bool = False) -> None:
        if self._udp_error is not None:
            raise self._udp_error
        if self._got_frame_flag if handshake else self._rx_flag:
            return
        fut = asyncio.get_running_loop().create_future()
        self._rx_waiter = fut
        try:
            async with asyncio.timeout(timeout):
                await fut
        finally:
            if self._rx_waiter is fut:
                self._rx_waiter = None
            _cleanup_future(fut)

    async def _sleep(self, delay: float) -> None:
        if self._udp_error is not None:
            raise self._udp_error
        if delay <= 0:
            return
        fut = asyncio.get_running_loop().create_future()
        self._sleep_waiter = fut
        try:
            async with asyncio.timeout(delay):
                await fut
        except TimeoutError:
            return
        finally:
            if self._sleep_waiter is fut:
                self._sleep_waiter = None
            _cleanup_future(fut)

    async def _session(self) -> None:
        cfg = self.cfg
        loop = asyncio.get_running_loop()
        opened_native = False
        if self._can_use_native_udp(loop):
            hub = get_io_hub()
            if hub is not None:
                try:
                    sid = hub.open_udp(
                        cfg.host,
                        cfg.port,
                        on_datagram=self._on_datagram,
                        on_closed=self._on_native_closed,
                    )
                except NotImplementedError:
                    opened_native = False
                else:
                    if self._stopped:
                        hub.close_udp(sid)
                        raise ConnectionError("zhonghong UDP session closed")
                    self._native_hub = hub
                    self._native_sock_id = sid
                    opened_native = True
        if not opened_native:
            create = self._create_endpoint or loop.create_datagram_endpoint
            async with asyncio.timeout(cfg.connect_timeout):
                tr, _ = await create(
                    lambda: _UdpProto(self), remote_addr=(cfg.host, cfg.port)
                )
            if self._stopped:
                tr.close()
                raise ConnectionError("zhonghong UDP session closed")
            self._transport = tr
        self._clear_waiters()
        if opened_native:
            self._native_done_fut = loop.create_future()
        self._udp_error = None
        self._got_frame_flag = False
        self._rx_flag = False
        self._awaiting_uid = self.gateway_uid is None
        self._last_cmd_ts = None
        self._last_dgram = None
        self._last_bus_dgram = None
        self._last_native_poll_cfg = None
        self._unit_states.clear()
        self._idle_unchanged = 0
        self.active_gateway = cfg.gateway_addr

        primary = cfg.gateway_addr
        candidates = [primary, *(alt for alt in (0, 1, 2) if alt != primary)]
        deadline = self._clock() + cfg.connect_timeout
        round_idx = 0
        while not self._got_frame_flag:
            rem = deadline - self._clock()
            if rem <= 0:
                raise TimeoutError("no UDP reply from zhonghong gateway")
            self._probe_sent_at = self._clock()
            if self.gateway_uid is None:
                self._sendto(P.query_gateway_id())
            targets = (primary,) if round_idx == 0 else candidates
            for gw in targets:
                self._sendto(P.query_bus(gw))
                self._sendto(P.query_all(gw))
            wait_s = min(0.35 if round_idx == 0 else 0.5, rem)
            round_idx += 1
            with contextlib.suppress(TimeoutError):
                await self._wait_rx(wait_s, handshake=True)
        self._awaiting_uid = False
        if opened_native and self._native_done_fut is not None:
            self._sync_native_udp_poll()
            fut = self._native_done_fut
            poll_guard = max(0.5, min(5.0, float(cfg.poll_interval)))
            try:
                while not fut.done():
                    if self._udp_error is not None:
                        raise self._udp_error
                    if (
                        self._stopped
                        or self._native_hub is None
                        or getattr(self._native_hub, "_closed", False)
                        or self._native_sock_id is None
                    ):
                        if self._stopped:
                            return
                        raise ConnectionResetError("io_hub closed")
                    try:
                        await asyncio.wait_for(asyncio.shield(fut), timeout=poll_guard)
                    except TimeoutError:
                        continue
                await fut
            finally:
                if self._native_done_fut is fut:
                    _cleanup_future(fut)
            return
        await self._poll_loop()

    def _wake_idle_loop(self) -> None:
        waiter = self._sleep_waiter
        if waiter is not None and not waiter.done():
            waiter.set_result(None)

    async def _poll_loop(self) -> None:
        cfg = self.cfg
        poll_num = 0
        while not self._stopped:
            interval = self._effective_interval(cfg.poll_interval)
            idle = self._clock() - (self.last_rx or 0.0)
            if idle < interval:
                await self._sleep(interval - idle)
                continue
            poll_num += 1
            sent = self._clock()
            self.probes += 1
            self._rx_flag = False
            if poll_num % UDP_BUS_POLL_EVERY == 0:
                self._sendto(P.query_bus(self.active_gateway))
            self._sendto(P.query_all(self.active_gateway))
            try:
                await self._wait_rx(cfg.probe_timeout)
            except TimeoutError:
                self.probe_failures += 1
                if self.probe_failures >= cfg.max_probe_failures:
                    raise TimeoutError(
                        f"no answer to {self.probe_failures} UDP polls"
                    ) from None
                continue
            self.probe_failures = 0
            self.last_probe_rtt_ms = max(0.0, (self._clock() - sent) * 1000.0)
            self._on_rtt(self.last_probe_rtt_ms)

    def _on_datagram(self, data: bytes) -> None:
        expected_gw = self.active_gateway if self.connected else None
        frames: list[P.Frame] | None = None
        if self.connected and not self._awaiting_uid and expected_gw is not None:
            cached = self._last_dgram
            cached_bus = self._last_bus_dgram
            if cached is not None and cached[0] == data and cached[1] == expected_gw:
                frames = cached[2]
            elif cached_bus is not None and cached_bus[0] == data and cached_bus[1] == expected_gw:
                frames = cached_bus[2]
        if frames is None:
            frames, uid, dropped = P.decode_datagram(
                data, expected_gw, expect_uid=self._awaiting_uid
            )
            self.dropped_bytes += dropped
            if uid is not None:
                self.gateway_uid = uid
            if not frames:
                return
            if self.connected and not self._awaiting_uid and expected_gw is not None:
                if len(frames) == 1 and frames[0].function == P.FN_STATUS and frames[0].control == P.ST_BUS:
                    self._last_bus_dgram = (data, expected_gw, frames)
                else:
                    self._last_dgram = (data, expected_gw, frames)
        now = self._clock()
        self.last_rx = now
        self.active_gateway = frames[0].gateway
        self.probe_failures = 0
        self._awaiting_uid = False
        if self._native_hub is not None and self._native_sock_id is not None and self.connected:
            with contextlib.suppress(Exception):
                rtt = self._native_hub.udp_rtt_ms(self._native_sock_id)
                if rtt is not None and rtt != self.last_probe_rtt_ms:
                    self.last_probe_rtt_ms = float(rtt)
                    self._on_rtt(self.last_probe_rtt_ms)
        if not self.connected:
            self.sessions += 1
            self.connected = True
            self._on_state(True, "")
            if self._probe_sent_at is not None:
                self.last_probe_rtt_ms = max(0.0, (now - self._probe_sent_at) * 1000.0)
                self._on_rtt(self.last_probe_rtt_ms)
        self._got_frame_flag = True
        self._rx_flag = True
        if self._rx_waiter is not None and not self._rx_waiter.done():
            self._rx_waiter.set_result(None)
        self._deliver_frames(frames)

    def _on_udp_error(self, exc: Exception) -> None:
        if self._udp_error is None:
            self._udp_error = exc
        for waiter in (self._rx_waiter, self._sleep_waiter):
            if waiter is not None and not waiter.done():
                waiter.set_exception(exc)

    # -------------------------------------------------------------- sending

    def _has_link(self) -> bool:
        if self._native_hub is not None and self._native_sock_id is not None:
            return True
        tr = self._transport
        return tr is not None and not tr.is_closing()

    async def _send_raw(self, data: bytes) -> None:
        self._sendto(data)

    def stats(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "sessions": self.sessions,
            "frames": self.frames,
            "probes": self.probes,
            "probe_failures": self.probe_failures,
            "dropped_bytes": self.dropped_bytes,
            "active_gateway": self.active_gateway,
            "connected": self.connected,
        }
        if self.gateway_uid:
            out["gateway_uid"] = self.gateway_uid
        return out
