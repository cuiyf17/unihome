# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'client' == '__init__' else _il.import_module('.client', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class ZhongHongClient(_ZhongHongBaseClient):
    """Async TCP gateway session. Callbacks run on the event loop and must not block.

    ``on_frame(frame)`` gets every checked frame; ``on_state(connected, error)`` fires on
    every connect and disconnect; ``on_rtt(ms)`` after each answered health probe.
    """

    def __init__(self, cfg: ZhongHongConfig, *,
                 on_frame: Callable[[P.Frame], None],
                 on_state: Callable[[bool, str], None] | None = None,
                 on_rtt: Callable[[float], None] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 open_connection: Callable[..., Any] | None = None) -> None:
        super().__init__(cfg, on_frame=on_frame, on_state=on_state, on_rtt=on_rtt, clock=clock)
        self._open = open_connection or asyncio.open_connection
        self._write_lock = asyncio.Lock()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._got_bus = asyncio.Event()
        self._got_all = asyncio.Event()
        self._wake_probe = asyncio.Event()
        self._last_sync_at: float = 0.0
        self._last_tx_at: float | None = None
        self.decoder = P.FrameReader(None)

    # -------------------------------------------------------------- session loop

    async def _close_with(self, err: str) -> None:
        self._notify_closed(err, "zhonghong gateway connection closed")
        self._last_tx_at = None
        writer, self._writer = self._writer, None
        self._reader = None
        await safe_close_writer(writer)

    async def _write(self, data: bytes, *, clear_rx: bool = False) -> float:
        async with self._write_lock:
            writer = self._writer
            is_closing = getattr(writer, "is_closing", None)
            if writer is None or (callable(is_closing) and is_closing()):
                raise ConnectionError("zhonghong gateway not connected")
            tx_gap = min(0.08, max(0.0, self.cfg.min_command_gap))
            if self._last_tx_at is not None and tx_gap > 0:
                wait = tx_gap - (self._clock() - self._last_tx_at)
                if wait > 0:
                    await asyncio.sleep(wait)
                    writer = self._writer
                    is_closing = getattr(writer, "is_closing", None)
                    if writer is None or (callable(is_closing) and is_closing()):
                        raise ConnectionError("zhonghong gateway not connected")
            if clear_rx:
                self._rx.clear()
            t0 = self._clock()
            await self._send_raw(data)
            self._last_tx_at = self._clock()
            return t0

    async def _send_command_frame(self, data: bytes) -> float:
        return await self._write(data)

    async def _session(self) -> None:
        cfg = self.cfg
        reader: Any = None
        writer: Any = None
        use_native = (
            self._open is _ORIG_OPEN_CONNECTION
            and asyncio.open_connection is _ORIG_OPEN_CONNECTION
            and self._clock is time.monotonic
            and io_hub_enabled("tcp")
        )
        if use_native:
            hub = get_io_hub()
            if hub is not None:
                n_reader = _NativeTcpReader()
                n_writer = _NativeTcpWriter(n_reader)
                try:
                    cid = await hub.open_tcp(
                        cfg.host,
                        cfg.port,
                        connect_timeout=cfg.connect_timeout,
                        on_data=n_reader.feed_data,
                        on_closed=n_reader.feed_eof,
                    )
                except NotImplementedError:
                    n_writer.close()
                else:
                    n_writer.attach(hub, cid)
                    reader, writer = n_reader, n_writer
        if reader is None or writer is None:
            reader, writer = await asyncio.wait_for(self._open(cfg.host, cfg.port),
                                                    cfg.connect_timeout)
        self._reader, self._writer = reader, writer
        configure_tcp_socket(writer)
        self.decoder = P.FrameReader(None)
        self.active_gateway = cfg.gateway_addr
        self._got_bus.clear()
        self._got_all.clear()
        self._wake_probe.clear()
        self._rx.clear()
        self._unit_states.clear()
        self._idle_unchanged = 0
        self._last_cmd_ts = None
        self._last_tx_at = None
        now = self._clock()
        self._last_sync_at = now
        self.sessions += 1
        self.probe_failures = 0
        self.last_rx = now
        self.connected = True
        self._on_state(True, "")
        reader_task = asyncio.ensure_future(self._read_loop(reader))
        probe_task: asyncio.Task[None] | None = None
        try:
            async def _await_event_or_eof(event: asyncio.Event, budget: float) -> None:
                if reader_task.done():
                    exc = reader_task.exception()
                    raise exc if exc is not None else ConnectionError("zhonghong session ended")
                if event.is_set() or budget <= 0:
                    return
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(event.wait(), budget)
                if reader_task.done():
                    exc = reader_task.exception()
                    raise exc if exc is not None else ConnectionError("zhonghong session ended")

            await self._write(P.query_bus(self.active_gateway))
            await _await_event_or_eof(self._got_bus, min(2.5, cfg.connect_timeout * 0.45))
            if not reader_task.done():
                self._last_sync_at = self._clock()
                await self._write(P.query_all(self.active_gateway))
                if not self._got_all.is_set():
                    await _await_event_or_eof(self._got_all, min(1.5, cfg.connect_timeout * 0.25))
                    if (
                        not self._got_bus.is_set()
                        and not self._got_all.is_set()
                        and not reader_task.done()
                    ):
                        alt = 0 if self.active_gateway != 0 else 1
                        await self._write(P.query_bus(alt))
                        await _await_event_or_eof(self._got_bus, min(1.0, cfg.connect_timeout * 0.15))
                        if not self._got_all.is_set() and not reader_task.done():
                            self._last_sync_at = self._clock()
                            await self._write(P.query_all(alt))
            probe_task = asyncio.ensure_future(self._probe_loop())
            done, _ = await asyncio.wait({reader_task, probe_task},
                                         return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                exc = t.exception()
                if exc is not None:
                    raise exc
            raise ConnectionError("zhonghong session ended")
        finally:
            await cancel_tasks((reader_task, probe_task))

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        decoder = self.decoder
        feed = decoder.feed
        resync = decoder.resync
        read = reader.read
        rx = self._rx
        clock = self._clock
        deliver = self._deliver
        stall_timeout = self.cfg.stall_timeout
        try:
            while True:
                if decoder.pending:
                    try:
                        chunk = await asyncio.wait_for(read(READ_CHUNK), stall_timeout)
                    except TimeoutError:
                        deliver(resync())
                        continue
                else:
                    chunk = await read(READ_CHUNK)
                if not chunk:
                    raise ConnectionResetError("gateway closed the connection")
                self.last_rx = clock()
                rx.set()
                deliver(feed(chunk))
        finally:
            self._got_bus.set()
            self._got_all.set()
            rx.set()

    def _deliver(self, frames: list[P.Frame]) -> None:
        if frames:
            gw = frames[0].gateway
            self.active_gateway = gw
            if self.decoder.gateway is None:
                self.decoder.gateway = gw
            got_bus = self._got_bus
            got_all = self._got_all
            need_bus = not got_bus.is_set()
            need_all = not got_all.is_set()
            clock = self._clock
            fn_status = P.FN_STATUS
            st_bus = P.ST_BUS
            st_all = P.ST_ALL
            for f in frames:
                if f.function == fn_status:
                    if f.control == st_bus:
                        if need_bus:
                            got_bus.set()
                            need_bus = False
                    elif f.control == st_all:
                        if need_all:
                            got_all.set()
                            need_all = False
                        self._last_sync_at = clock()
        self._deliver_frames(frames)

    def _wake_idle_loop(self) -> None:
        self._wake_probe.set()

    async def _probe_loop(self) -> None:
        cfg = self.cfg
        while True:
            self._wake_probe.clear()
            now = self._clock()
            interval = self._effective_interval(cfg.probe_interval)
            since_sync = now - self._last_sync_at
            if since_sync < interval:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake_probe.wait(), interval - since_sync)
                continue
            if self._last_cmd_ts is not None:
                cmd_quiet = 0.35 - (now - self._last_cmd_ts)
                if cmd_quiet > 0:
                    await asyncio.sleep(cmd_quiet)
                    continue
            sent = self._clock()
            self._last_sync_at = sent
            self.probes += 1
            await self._write(P.query_all(self.active_gateway), clear_rx=True)
            try:
                await asyncio.wait_for(self._rx.wait(), cfg.probe_timeout)
            except TimeoutError:
                self.probe_failures += 1
                if self.probe_failures >= cfg.max_probe_failures:
                    raise TimeoutError(
                        f"no answer to {self.probe_failures} health probes") from None
                continue
            self.probe_failures = 0
            self.last_probe_rtt_ms = max(0.0, (self._clock() - sent) * 1000.0)
            self._on_rtt(self.last_probe_rtt_ms)

    # -------------------------------------------------------------- sending

    def _has_link(self) -> bool:
        writer = self._writer
        is_closing = getattr(writer, "is_closing", None)
        return writer is not None and not (callable(is_closing) and is_closing())

    async def _send_raw(self, data: bytes) -> None:
        writer = self._writer
        is_closing = getattr(writer, "is_closing", None)
        if writer is None or (callable(is_closing) and is_closing()):
            raise ConnectionError("zhonghong gateway not connected")
        writer.write(data)
        try:
            await asyncio.wait_for(writer.drain(), self.cfg.ack_timeout)
        except (TimeoutError, OSError):
            with contextlib.suppress(OSError, RuntimeError):
                writer.close()
            raise

    def stats(self) -> dict[str, Any]:
        return {"sessions": self.sessions, "frames": self.frames, "probes": self.probes,
                "probe_failures": self.probe_failures, "dropped_bytes": self.decoder.dropped,
                "active_gateway": self.active_gateway, "connected": self.connected}
class _UdpProto(asyncio.DatagramProtocol):
    __slots__ = ("_owner", "_transport")

    def __init__(self, owner: ZhongHongUdpClient) -> None:
        self._owner = owner
        self._transport: asyncio.BaseTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport

    def datagram_received(self, data: bytes, addr: Any) -> None:
        if self._transport is None or self._owner._transport is self._transport:
            self._owner._on_datagram(data)

    def error_received(self, exc: Exception) -> None:
        if self._transport is None or self._owner._transport is self._transport:
            self._owner._on_udp_error(exc)

    def connection_lost(self, exc: Exception | None) -> None:
        if self._transport is not None and self._owner._transport is not self._transport:
            return
        if exc is not None:
            self._owner._on_udp_error(exc)
        elif self._owner._transport is self._transport and self._transport is not None:
            self._owner._on_udp_error(ConnectionResetError("UDP transport closed"))
