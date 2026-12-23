# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'mqtt' == '__init__' else _il.import_module('.mqtt', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
_MQTT_STREAM_DECODER_CLS = get_native_core().MqttStreamDecoder
# control packet header bytes (type in the high nibble, flags zero)
CONNECT, CONNACK, PUBLISH, PUBACK = 0x10, 0x20, 0x30, 0x40
PUBREC, PUBREL, PUBCOMP = 0x50, 0x60, 0x70
SUBSCRIBE, SUBACK, UNSUBSCRIBE, UNSUBACK = 0x80, 0x90, 0xA0, 0xB0
PINGREQ, PINGRESP, DISCONNECT = 0xC0, 0xD0, 0xE0
MAX_PACKET = 1 << 20          # default inbound cap; sessions pick their own
MAX_REMAINING = 268_435_455   # largest value of a 4-byte remaining length
NO_PROPS = b"\x00"            # empty MQTT 5 property block
_B1 = tuple(bytes((i,)) for i in range(128))
_U16 = struct.Struct(">H")
_ACK_STRUCT = struct.Struct(">BBH")
_PINGREQ_PKT = bytes((PINGREQ, 0))
_DISCONNECT_PKT = bytes((DISCONNECT, 0))
_MAX_ACK_QUEUE = 4096
CONNACK_REASONS = {
    1: "unacceptable protocol version",
    2: "identifier rejected",
    3: "server unavailable",
    4: "bad username or password",
    5: "not authorized",
}
AUTH_RC_311 = frozenset({4, 5})
AUTH_RC_5 = frozenset({0x84, 0x85, 0x86, 0x87, 0x8C})
RC_QUOTA_EXCEEDED = 0x97
# TLS alerts a server sends when it does not accept the client certificate
_AUTH_ALERTS = ("CERTIFICATE_EXPIRED", "BAD_CERTIFICATE", "UNKNOWN_CA", "CERTIFICATE_REVOKED",
                "CERTIFICATE_UNKNOWN", "UNSUPPORTED_CERTIFICATE", "CERTIFICATE_REQUIRED",
                "ACCESS_DENIED", "HANDSHAKE_FAILURE")
# exceptions that mean "the link is gone"
LINK_ERRORS: tuple[type[BaseException], ...] = (
    OSError, asyncio.IncompleteReadError, TimeoutError, _ssl.SSLError)
def _normalize_native_send_exc(exc: BaseException) -> BaseException:
    if isinstance(exc, RuntimeError):
        return ConnectionResetError(str(exc))
    return exc
class MqttError(Exception):
    """Protocol or connection failure.

    ``auth`` is True when the broker refused our identity, ``code`` carries the
    CONNACK return / reason code when there is one.
    """

    def __init__(self, msg: str = "", *, auth: bool = False, code: int | None = None) -> None:
        super().__init__(msg)
        self.auth = auth
        self.code = code
class MqttEncodeError(MqttError, ValueError):
    """A value does not fit the wire format (length or string too long)."""
class ConnectRefused(MqttError):
    """CONNACK with a non-zero return code."""

    def __init__(self, rc: int, version: int = 4) -> None:
        text = CONNACK_REASONS.get(rc, rc) if version == 4 else f"0x{rc:02x}"
        auth = rc in (AUTH_RC_5 if version == 5 else AUTH_RC_311)
        super().__init__(f"CONNACK refused: {text}", auth=auth, code=rc)
        self.rc = rc

    @property
    def auth_failed(self) -> bool:
        return self.auth
def is_auth_tls_error(exc: BaseException) -> bool:
    """True for a TLS alert saying the server refused our client certificate."""
    if not isinstance(exc, _ssl.SSLError):
        return False
    text = f"{getattr(exc, 'reason', '') or ''} {exc}".upper()
    return any(a in text for a in _AUTH_ALERTS)
# ------------------------------------------------------------------ codec
def encode_remaining_length(n: int) -> bytes:
    if n < 0 or n > MAX_REMAINING:
        raise MqttEncodeError("remaining length out of range")
    if n < 128:
        return _B1[n]
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)
def decode_varint(buf: bytes, off: int) -> tuple[int, int]:
    """(value, new offset) of a variable byte integer inside ``buf``."""
    mult, val = 1, 0
    for _ in range(4):
        if off >= len(buf):
            raise MqttError("short varint")
        b = buf[off]
        off += 1
        val += (b & 0x7F) * mult
        if not b & 0x80:
            return val, off
        mult *= 128
    raise MqttError("bad varint")
def skip_props(buf: bytes, off: int) -> int:
    """Skip an MQTT 5 property block; returns the offset after it."""
    n, off = decode_varint(buf, off)
    if off + n > len(buf):
        raise MqttError("short properties")
    return off + n
def mqtt_string(s: str | bytes) -> bytes:
    raw = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    if len(raw) > 0xFFFF:
        raise MqttEncodeError("string too long")
    return _U16.pack(len(raw)) + raw
def packet(header: int, body: bytes) -> bytes:
    return bytes((header,)) + encode_remaining_length(len(body)) + body
class Will(NamedTuple):
    topic: str
    payload: bytes = b""
    retain: bool = False
    qos: int = 0
def build_connect(client_id: str, keepalive: int, username: str | None = None,
                  password: str | None = None, *, clean: bool = True, version: int = 4,
                  will: Will | None = None) -> bytes:
    flags = 0x02 if clean else 0
    payload = mqtt_string(client_id)
    if will is not None and will.topic:
        flags |= 0x04 | (will.qos << 3) | (0x20 if will.retain else 0)
        payload += (NO_PROPS if version == 5 else b"") + mqtt_string(will.topic) + mqtt_string(will.payload)
    if username is not None:
        flags |= 0x80
        payload += mqtt_string(username)
        if password is not None:
            flags |= 0x40
            payload += mqtt_string(password)
    var = mqtt_string("MQTT") + bytes((version, flags)) + _U16.pack(keepalive)
    if version == 5:
        var += NO_PROPS
    return packet(CONNECT, var + payload)
def build_publish(topic: str, payload: bytes, qos: int = 0, packet_id: int = 0,
                  retain: bool = False, *, dup: bool = False, version: int = 4,
                  check_topic: bool = False) -> bytes:
    if qos not in (0, 1, 2):
        raise ValueError("QoS must be 0, 1 or 2")
    if check_topic and not valid_publish_topic(topic):
        raise ValueError("invalid publish topic")
    topic_b = topic.encode() if isinstance(topic, str) else bytes(topic)
    tlen = len(topic_b)
    if tlen > 0xFFFF:
        raise MqttEncodeError("string too long")
    header = PUBLISH | (0x08 if dup else 0) | (qos << 1) | (1 if retain else 0)
    rem_len = 2 + tlen + (2 if qos else 0) + (1 if version == 5 else 0) + len(payload)
    rl = _B1[rem_len] if rem_len < 128 else encode_remaining_length(rem_len)
    parts = [bytes((header,)), rl, _U16.pack(tlen), topic_b]
    if qos:
        parts.append(_U16.pack(packet_id))
    if version == 5:
        parts.append(NO_PROPS)
    if payload:
        parts.append(payload)
    return b"".join(parts)
def valid_publish_topic(topic: str) -> bool:
    """Not empty and no wildcard (central hub paths accept any topic matching this rule)."""
    return bool(topic) and "+" not in topic and "#" not in topic
def build_ack(kind: int, packet_id: int) -> bytes:
    """PUBACK / PUBREC / PUBREL / PUBCOMP with success (same bytes in 3.1.1 and 5)."""
    return _ACK_STRUCT.pack(kind | (0x02 if kind == PUBREL else 0), 2, packet_id)
def build_subscribe(packet_id: int, filters: list[tuple[str, int]], version: int = 4) -> bytes:
    parts = [_U16.pack(packet_id)]
    if version == 5:
        parts.append(NO_PROPS)
    for tf, qos in filters:
        if not tf:
            raise ValueError("empty topic filter")
        parts.append(mqtt_string(tf))
        parts.append(bytes((qos,)))
    return packet(SUBSCRIBE | 0x02, b"".join(parts))
def build_unsubscribe(packet_id: int, filters: list[str], version: int = 4) -> bytes:
    body = (_U16.pack(packet_id) + (NO_PROPS if version == 5 else b"")
            + b"".join(mqtt_string(f) for f in filters))
    return packet(UNSUBSCRIBE | 0x02, body)
def ack_codes(body: bytes, version: int = 4) -> list[int]:
    """Reason / return codes of a SUBACK or UNSUBACK body."""
    off = 2
    if version == 5:
        off = skip_props(body, off)
    return list(body[off:])
def ack_reason(body: bytes) -> int:
    """Reason code of a PUBACK/PUBREC/PUBREL/PUBCOMP body (0 when omitted)."""
    return body[2] if len(body) > 2 else 0
_FIXED_CONNACK_PROPS: dict[int, tuple[str, int]] = {
    **dict.fromkeys((0x24, 0x25, 0x28, 0x29, 0x2A), (">B", 1)),
    **dict.fromkeys((0x13, 0x21, 0x22), (">H", 2)),
    **dict.fromkeys((0x11, 0x27), (">I", 4)),
}
_UTF8_CONNACK_PROPS = frozenset({0x12, 0x15, 0x1A, 0x1C, 0x1F})
def _read_u16_slice(buf: bytes, idx: int) -> tuple[bytes, int] | None:
    if idx + 2 > len(buf):
        return None
    end = idx + 2 + _U16.unpack_from(buf, idx)[0]
    return (buf[idx + 2 : end], end) if end <= len(buf) else None
def parse_connack_props(body: bytes, version: int = 4) -> dict[int, Any]:
    """Decode MQTT 5 CONNACK properties safely; returns ``{prop_id: value}``."""
    if version != 5 or len(body) <= 2:
        return {}
    try:
        plen, off = decode_varint(body, 2)
    except MqttError:
        return {}
    props = body[off : min(len(body), off + plen)]
    out: dict[int, Any] = {}
    i = 0
    while i < len(props):
        pid = props[i]
        i += 1
        if pid in _FIXED_CONNACK_PROPS:
            fmt, width = _FIXED_CONNACK_PROPS[pid]
            if i + width > len(props):
                break
            out[pid] = struct.unpack_from(fmt, props, i)[0]
            i += width
        elif pid in _UTF8_CONNACK_PROPS or pid == 0x16:
            part = _read_u16_slice(props, i)
            if part is None:
                break
            raw, i = part
            out[pid] = raw.decode("utf-8", "replace") if pid in _UTF8_CONNACK_PROPS else raw
        elif pid == 0x26:  # User property: key + value UTF-8 pair
            key_part = _read_u16_slice(props, i)
            val_part = _read_u16_slice(props, key_part[1]) if key_part is not None else None
            if val_part is None:
                break
            i = val_part[1]
        else:
            break
    return out
class Publish(NamedTuple):
    topic: str
    payload: bytes
    qos: int
    retain: bool
    dup: bool
    packet_id: int | None
def parse_publish(header: int, body: bytes, version: int = 4) -> Publish:
    """Decode a PUBLISH; raises MqttError on a truncated packet."""
    blen = len(body)
    if blen < 2:
        raise MqttError("short PUBLISH")
    tlen = _U16.unpack_from(body, 0)[0]
    idx = 2 + tlen
    if blen < idx:
        raise MqttError("short PUBLISH topic")
    topic = body[2:idx].decode("utf-8", "replace")
    qos = (header >> 1) & 0x03
    if qos == 3:
        raise MqttError("bad PUBLISH QoS 3")
    pid = None
    if qos:
        if blen < idx + 2:
            raise MqttError("short PUBLISH id")
        pid = _U16.unpack_from(body, idx)[0]
        idx += 2
    if version == 5:
        if idx >= blen:
            raise MqttError("short properties")
        if body[idx] == 0:
            idx += 1
        else:
            idx = skip_props(body, idx)
    return Publish(topic, body[idx:], qos, bool(header & 1), bool(header & 8), pid)
async def read_packet(reader: asyncio.StreamReader,
                      max_size: int = MAX_PACKET) -> tuple[int, bytes]:
    """(header byte, body). The size is checked before the body is read."""
    buf = getattr(reader, "_buffer", None)
    if (
        type(buf) is bytearray
        and getattr(reader, "_exception", None) is None
        and not getattr(reader, "_paused", False)
    ):
        blen = len(buf)
        if blen >= 2:
            b = buf[1]
            if not (b & 0x80):
                length = b
                off = 2
            else:
                length = b & 0x7F
                mult = 128
                off = 2
                for _ in range(3):
                    if off >= blen:
                        off = -1
                        break
                    b = buf[off]
                    off += 1
                    length += (b & 0x7F) * mult
                    if not (b & 0x80):
                        break
                    mult *= 128
                else:
                    raise MqttError("malformed remaining length")
            if off > 0:
                if length > max_size:
                    raise MqttError("packet too large")
                end = off + length
                if blen >= end:
                    hdr = buf[0]
                    body = bytes(buf[off:end]) if length else b""
                    del buf[:end]
                    if not buf and buf.__sizeof__() > 65536:
                        reader._buffer = bytearray()  # type: ignore[attr-defined]
                    return hdr, body
    head = await reader.readexactly(2)       # header + first length byte in one read
    b = head[1]
    length = b & 0x7F
    if b & 0x80:
        mult = 128
        for _ in range(3):
            b = (await reader.readexactly(1))[0]
            length += (b & 0x7F) * mult
            if not b & 0x80:
                break
            mult *= 128
        else:
            raise MqttError("malformed remaining length")
    if length > max_size:
        raise MqttError("packet too large")
    body = await reader.readexactly(length) if length else b""
    buf = getattr(reader, "_buffer", None)
    if isinstance(buf, bytearray) and not buf and buf.__sizeof__() > 65536:
        reader._buffer = bytearray()  # type: ignore[attr-defined]
    return head[0], body
_ORIG_READ_PACKET = read_packet
_ORIG_OPEN_CONNECTION = asyncio.open_connection
_FALLBACK_CACHE_MAX = 64
_SYSTEM_TLS_FALLBACK: OrderedDict[tuple[str, int], None] = OrderedDict()
_PINNED_MTLS_FALLBACK: OrderedDict[tuple[str, int, str], None] = OrderedDict()
def _fallback_cache_has(cache: OrderedDict[Any, None], key: Any) -> bool:
    if key in cache:
        cache.move_to_end(key)
        return True
    return False
def _fallback_cache_put(cache: OrderedDict[Any, None], key: Any) -> None:
    cache[key] = None
    cache.move_to_end(key)
    while len(cache) > _FALLBACK_CACHE_MAX:
        cache.popitem(last=False)
def can_use_native_mqtt() -> bool:
    return (
        asyncio.open_connection is _ORIG_OPEN_CONNECTION
        and read_packet is _ORIG_READ_PACKET
        and io_hub_enabled("mqtt")
    )
def topic_matches(flt: str, topic: str) -> bool:
    if flt == "#":
        return True
    if "+" not in flt and "#" not in flt:
        return flt == topic
    if flt and topic and not topic.startswith("$") and "#" not in flt[:-1]:
        return bool(get_native_core().mqtt_topic_matches_py(flt, topic))
    fp, tp = flt.split("/"), topic.split("/")
    for i, part in enumerate(fp):
        if part == "#":
            return True
        if i >= len(tp):
            return False
        if part != "+" and part != tp[i]:
            return False
    return len(fp) == len(tp)
def _alloc_free_pid(current: int, is_busy: Callable[[int], bool]) -> int:
    pid = current
    for _ in range(0xFFFF):
        pid = pid % 0xFFFF + 1
        if not is_busy(pid):
            return pid
    raise MqttError("no free packet id")
async def call_maybe_async(
    fn: Callable[..., Any],
    *args: Any,
    debug_only: bool = False,
    err_msg: str = "mqtt callback failed",
) -> None:
    """Call a hook that may be sync or async; log and swallow its errors."""
    try:
        r = fn(*args)
        if r is not None and inspect.isawaitable(r):
            await r
    except Exception:
        if debug_only:
            _LOG.debug(err_msg)
        else:
            _LOG.exception(err_msg)
# ---------------------------------------------------------------- session
MessageHandler = Callable[[Publish], Any]
def _cleanup_transport_fds(writer: asyncio.StreamWriter | None) -> None:
    """Detach registered reader/writer FDs if both socket FD and event loop are still open."""
    if writer is None:
        return
    sock = None
    with contextlib.suppress(Exception):
        sock = writer.get_extra_info("socket")
    if sock is None:
        return
    fileno_fn = getattr(sock, "fileno", None)
    if not callable(fileno_fn):
        return
    try:
        fd = fileno_fn()
    except (OSError, ValueError, AttributeError):
        return
    if not isinstance(fd, int) or fd < 0:
        return
    loop = getattr(writer, "_loop", None)
    if loop is None:
        with contextlib.suppress(RuntimeError):
            loop = asyncio.get_running_loop()
    if loop is None:
        return
    try:
        if loop.is_closed():
            return
        loop.remove_reader(fd)
        loop.remove_writer(fd)
    except (OSError, ValueError, RuntimeError):
        pass
def _native_close_exc(reason: str, *, default_cls: type[OSError] = OSError) -> BaseException:
    low = str(reason or "").lower()
    if "ping timeout" in low or "keepalive timeout" in low:
        return MqttError(reason)
    if "tls_pin_mismatch:" in low or "tls:" in low or "tcp:" in low:
        return OSError(reason)
    if "io_hub closed" in low:
        return ConnectionError(reason)
    if "eof" in low or "closed" in low:
        return asyncio.IncompleteReadError(b"", 1)
    if "reset" in low:
        return ConnectionResetError(reason)
    if "broken pipe" in low:
        return BrokenPipeError(reason)
    return default_cls(reason)
