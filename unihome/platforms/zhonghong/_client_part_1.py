# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'client' == '__init__' else _il.import_module('.client', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

READ_CHUNK = 1024
UDP_BUS_POLL_EVERY = 30
_ORIG_OPEN_CONNECTION = asyncio.open_connection
class _NativeTcpReader:
    __slots__ = ("_buf", "_closed", "_err", "_ev")

    def __init__(self) -> None:
        self._buf = bytearray()
        self._ev = asyncio.Event()
        self._closed = False
        self._err: BaseException | None = None

    def feed_data(self, data: bytes) -> None:
        if data:
            self._buf.extend(data)
            self._ev.set()

    def feed_eof(self, reason: str = "eof") -> None:
        self._closed = True
        low = str(reason or "").lower()
        if low and low != "eof" and self._err is None:
            self._err = ConnectionResetError(reason)
        self._ev.set()

    async def read(self, n: int = -1) -> bytes:
        while not self._buf:
            if self._err is not None:
                raise self._err
            if self._closed:
                return b""
            self._ev.clear()
            await self._ev.wait()
        if n < 0 or n >= len(self._buf):
            out = bytes(self._buf)
            self._buf.clear()
            return out
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out
class _NativeTcpWriter:
    __slots__ = ("_cid", "_closing", "_hub", "_reader")

    def __init__(self, reader: _NativeTcpReader) -> None:
        self._reader = reader
        self._hub: Any = None
        self._cid: int | None = None
        self._closing = False

    def attach(self, hub: Any, cid: int) -> None:
        self._hub = hub
        self._cid = cid
        if self._closing:
            with contextlib.suppress(Exception):
                hub.close_tcp(cid)

    def write(self, data: bytes) -> None:
        if self._closing or self._hub is None or self._cid is None:
            raise ConnectionError("zhonghong gateway not connected")
        try:
            self._hub.send_tcp(self._cid, data)
        except RuntimeError as exc:
            raise ConnectionResetError(f"zhonghong TCP send failed: {exc}") from exc

    async def drain(self) -> None:
        if self._closing or self._hub is None or self._cid is None:
            raise ConnectionError("zhonghong gateway not connected")

    def is_closing(self) -> bool:
        return self._closing

    def get_extra_info(self, name: str, default: Any = None) -> Any:
        return default

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        hub, cid = self._hub, self._cid
        self._hub = None
        self._cid = None
        if hub is not None and cid is not None:
            with contextlib.suppress(Exception):
                hub.close_tcp(cid)
        self._reader.feed_eof("eof")

    async def wait_closed(self) -> None:
        return None
@dataclass(slots=True)
class ZhongHongConfig:
    host: str
    port: int = P.DEFAULT_PORT
    gateway_addr: int = P.DEFAULT_GATEWAY_ADDR
    transport: str = "tcp"              # "udp" (port 43708) or "tcp" (port 9999)
    name: str = ""
    key: str = ""                       # stable id used in device ids; default host_gw
    connect_timeout: float = 5.0
    probe_interval: float = 3.0         # TCP: idle seconds before a health probe
    poll_interval: float = 1.0          # UDP: status-of-all sync interval (s)
    probe_timeout: float = 10.0         # wait for any frame after a probe/poll
    max_probe_failures: int = 3
    ack_timeout: float = 3.0            # wait for the echo of a write
    stall_timeout: float = 2.0          # TCP: a half frame idle this long is skipped
    min_command_gap: float = 0.1        # minimum spacing between consecutive VRF writes (s)
    backoff_min: float = 1.0
    backoff_max: float = 60.0

    @property
    def gateway_key(self) -> str:
        return self.key or f"{self.host}_{self.gateway_addr}"
_AckKey = bytes
def _ack_key_from_frame(f: P.Frame) -> bytes | None:
    if f._raw is not None and len(f._raw) == 7:
        return bytes(f._raw[1:6])
    if f.count == 1 and len(f.payload) == 2:
        return bytes((f.function, f.control, f.count, f.payload[0], f.payload[1]))
    return None
class _AckMap(dict[bytes, deque[asyncio.Future[None]]]):
    """ACK map keyed gateway-agnostically by ``bytes(frame[1:6])``."""

    def __contains__(self, key: object) -> bool:
        if isinstance(key, tuple) and len(key) == 5:
            _gw, fn, ctl, cnt, payload = key
            if isinstance(payload, (bytes, bytearray)) and len(payload) == 2:
                key = bytes((fn, ctl, cnt, payload[0], payload[1]))
        return super().__contains__(key)
def _pop_ack(acks: dict[_AckKey, deque[asyncio.Future[None]]], key: _AckKey) -> None:
    queue = acks.get(key)
    while queue:
        fut = queue.popleft()
        if not queue:
            acks.pop(key, None)
        if not fut.done():
            fut.set_result(None)
            return
    acks.pop(key, None)
def _cleanup_future(fut: asyncio.Future[None] | None) -> None:
    if fut is None:
        return
    if not fut.done():
        fut.cancel()
    elif not fut.cancelled():
        with contextlib.suppress(BaseException):
            _ = fut.exception()
def _discard_ack(
    acks: dict[_AckKey, deque[asyncio.Future[None]]],
    key: _AckKey,
    fut: asyncio.Future[None],
) -> None:
    queue = acks.get(key)
    if queue is not None:
        with contextlib.suppress(ValueError):
            queue.remove(fut)
        if not queue:
            acks.pop(key, None)
    _cleanup_future(fut)
def _fail_all_acks(acks: dict[_AckKey, deque[asyncio.Future[None]]], msg: str) -> None:
    for queue in acks.values():
        for fut in queue:
            if not fut.done():
                fut.set_exception(ConnectionError(msg))
            elif not fut.cancelled():
                with contextlib.suppress(BaseException):
                    _ = fut.exception()
    acks.clear()
class _ZhongHongBaseClient:
    """Shared session lifecycle, paced command queue, and ack handling for TCP/UDP clients."""

    _task_prefix = "zhonghong"

    def __init__(self, cfg: ZhongHongConfig, *,
                 on_frame: Callable[[P.Frame], None],
                 on_state: Callable[[bool, str], None] | None = None,
                 on_rtt: Callable[[float], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.cfg = cfg
        self._on_frame = on_frame
        self._on_state = on_state or (lambda _c, _e: None)
        self._on_rtt = on_rtt or (lambda _ms: None)
        self._clock = clock
        self._backoff = Backoff(cfg.backoff_min, cfg.backoff_max, jitter="spread")
        self._task: asyncio.Task[None] | None = None
        self._stopped = True
        self._cmd_lock = asyncio.Lock()
        self._last_cmd_ts: float | None = None
        self._acks: dict[_AckKey, deque[asyncio.Future[None]]] = _AckMap()
        self._rx = asyncio.Event()
        self.connected = False
        self.active_gateway = cfg.gateway_addr
        self.gateway_uid: str | None = None
        self.last_rx: float | None = None
        self.sessions = 0
        self.frames = 0
        self.probes = 0
        self.probe_failures = 0
        self.last_probe_rtt_ms: float | None = None
        self._unit_states: dict[tuple[int, int], P.UnitStatus] = {}
        self._idle_unchanged: int = 0

    def _wake_idle_loop(self) -> None:
        return

    def _after_frames(self) -> None:
        return

    def _on_acks_changed(self) -> None:
        return

    def _reset_idle_backoff(self) -> None:
        self._idle_unchanged = 0
        self._wake_idle_loop()

    def _effective_interval(self, base: float) -> float:
        if not self._unit_states or any(u.on for u in self._unit_states.values()):
            return base
        if self._idle_unchanged < 3:
            return base
        step = min(self._idle_unchanged - 2, 4)
        if base < 0.5:
            idle_cap = max(base, base * 16.0)
        else:
            idle_cap = max(base, 30.0 if base >= 2.0 else 15.0)
        return min(idle_cap, base * (2 ** step))

    def _track_frames_activity(self, frames: list[P.Frame]) -> bool:
        woke = False
        for f in frames:
            if f.function in P.CONTROL_FUNCTIONS:
                if self._idle_unchanged:
                    woke = True
                self._idle_unchanged = 0
            elif f.function == P.FN_STATUS and f.control in (P.ST_ALL, P.ST_SOME, P.ST_ONE):
                statuses = f.statuses()
                if not statuses:
                    continue
                changed = False
                for st in statuses:
                    addr = st.addr
                    if self._unit_states.get(addr) != st:
                        self._unit_states[addr] = st
                        changed = True
                if changed:
                    if self._idle_unchanged:
                        woke = True
                    self._idle_unchanged = 0
                elif f.control == P.ST_ALL:
                    if self._unit_states and all(not u.on for u in self._unit_states.values()):
                        self._idle_unchanged += 1
                    else:
                        if self._idle_unchanged:
                            woke = True
                        self._idle_unchanged = 0
        return woke

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if not self._stopped:
            return
        self._stopped = False
        self._task = asyncio.get_running_loop().create_task(
            self._run(), name=f"{self._task_prefix}:{self.cfg.gateway_key}")

    async def stop(self) -> None:
        self._stopped = True
        task, self._task = self._task, None
        await finish_cleanup(self._shutdown(task))

    async def _shutdown(self, task: asyncio.Task[None] | None) -> None:
        try:
            await cancel_task(task)
        finally:
            await self._close_with("")

    async def _session(self) -> None:
        raise NotImplementedError

    async def _close_with(self, err: str) -> None:
        raise NotImplementedError

    def _has_link(self) -> bool:
        raise NotImplementedError

    async def _send_raw(self, data: bytes) -> None:
        raise NotImplementedError

    async def _send_command_frame(self, data: bytes) -> float:
        t0 = self._clock()
        await self._send_raw(data)
        return t0

    async def _run(self) -> None:
        while not self._stopped:
            t0 = self._clock()
            err = ""
            try:
                await self._session()
            except asyncio.CancelledError:
                await self._close_with("")
                raise
            except Exception as exc:     # every failure ends the session; retry below
                err = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            await self._close_with(err)
            if self._stopped:
                break
            lasted = self._clock() - t0
            delay = after_session(self._backoff, lasted,
                                  stable_s=stable_after(self.cfg.backoff_max),
                                  settle_s=self.cfg.backoff_min)
            await asyncio.sleep(delay)

    def _notify_closed(self, err: str, ack_msg: str) -> None:
        was = self.connected
        self.connected = False
        _fail_all_acks(self._acks, err or ack_msg)
        if was or err:
            try:
                self._on_state(False, err or "closed")
            except Exception:
                pass

    def _deliver_frames(self, frames: list[P.Frame]) -> None:
        if self._track_frames_activity(frames):
            self._wake_idle_loop()
        for f in frames:
            self.frames += 1
            if self._acks and f.function in P.CONTROL_FUNCTIONS:
                ack_key = _ack_key_from_frame(f)
                if ack_key is not None:
                    _pop_ack(self._acks, ack_key)
            try:
                self._on_frame(f)
            except Exception:            # a consumer bug must not kill the socket
                continue
        self._after_frames()

    async def send_command(self, function: int, value: int, outdoor: int, indoor: int) -> float:
        """Write one value (paced by min_command_gap) and await its 7-byte echo."""
        if not self.connected or not self._has_link():
            raise ConnectionError("zhonghong gateway not connected")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[None] = loop.create_future()
        ack_key: _AckKey | None = None
        try:
            async with self._cmd_lock:
                if self._last_cmd_ts is not None and self.cfg.min_command_gap > 0:
                    gap = self.cfg.min_command_gap - (self._clock() - self._last_cmd_ts)
                    if gap > 0:
                        await asyncio.sleep(gap)
                if not self.connected or not self._has_link():
                    raise ConnectionError("zhonghong gateway not connected")
                frame = P.command(self.active_gateway, function, value, outdoor, indoor)
                ack_key = bytes(frame[1:6])
                self._acks.setdefault(ack_key, deque()).append(fut)
                t0 = await self._send_command_frame(frame)
                self._last_cmd_ts = self._clock()
                self._reset_idle_backoff()
            try:
                await asyncio.wait_for(asyncio.shield(fut), self.cfg.ack_timeout)
            except TimeoutError:
                raise TimeoutError("zhonghong gateway did not echo the write") from None
            return max(0.0, (self._clock() - t0) * 1000.0)
        finally:
            if ack_key is not None:
                _discard_ack(self._acks, ack_key, fut)
                self._on_acks_changed()

    async def _send_query(self, frame: bytes) -> None:
        if not self._has_link():
            raise ConnectionError("zhonghong gateway not connected")
        await self._send_command_frame(frame)

    async def query_unit(self, outdoor: int, indoor: int) -> None:
        """One status query for one unit (used only for a unit with no state yet)."""
        await self._send_query(P.query_one(self.active_gateway, outdoor, indoor))

    async def query_faults(self) -> None:
        """Send a V2.37 OEM ASCII fault-code query."""
        await self._send_query(P.query_faults(self.active_gateway))

    async def query_all(self) -> None:
        """Query full status table for all indoor units on the active gateway."""
        await self._send_query(P.query_all(self.active_gateway))

    async def query_bus(self) -> None:
        """Query the bus address inventory on the active gateway."""
        await self._send_query(P.query_bus(self.active_gateway))
