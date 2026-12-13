"""ZhongHong (中宏/中弘) VRF gateway wire format and frame codec.

Specs follow the public V2.37 protocol and clean-room frame rules documented in
``docs/zhonghong.md``.

Every frame on the TCP socket (default port 9999) is::

    gateway | function | control | count | payload ... | checksum

``checksum`` is the sum of every byte before it, modulo 256. ``function`` picks the
payload layout:

* ``0x50`` status. ``control`` 0x01 one unit, 0x0F several, 0xFF all: ``count`` records
  of 10 bytes ``outdoor, indoor, power, target, mode, fan, room, error, -, -``.
  ``control`` 0x02 (bus list): ``count`` records of 3 bytes ``outdoor, indoor, online``.
* ``0x31`` power, ``0x32`` target temperature, ``0x33`` mode, ``0x34`` fan speed: the new
  value sits in ``control``; the payload is ``count`` 2-byte unit addresses. The gateway
  echoes a write back byte for byte, then pushes a status frame once the unit updates.

Requests the client sends use the same header; a query for "every unit" puts 0xFF in
``count`` and one 2-byte address ``FF FF`` as payload. Requests are never received, so
the reader decodes only gateway replies and pushes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from struct import Struct

_STATUS_REC_STRUCT = Struct("9Bx")
_PRESENCE_REC_STRUCT = Struct("3B")
_ADDR_REC_STRUCT = Struct("2B")

DEFAULT_PORT = 9999
DEFAULT_UDP_PORT = 43708
DEFAULT_GATEWAY_ADDR = 1
DEFAULT_UDP_GATEWAY_ADDR = 0

FN_STATUS = 0x50
FN_POWER = 0x31
FN_TARGET = 0x32
FN_MODE = 0x33
FN_FAN = 0x34
FN_SWING = 0x35
FN_GW_HELLO = 0xB0
CONTROL_FUNCTIONS = frozenset({FN_POWER, FN_TARGET, FN_MODE, FN_FAN, FN_SWING})

ST_ONE = 0x01
ST_BUS = 0x02
ST_FAULT = 0x04
ST_SOME = 0x0F
ST_ALL = 0xFF
ONLINE_OK = 0x01
ONLINE_OFF = 0x02
_STATUS_RECORD = {ST_ONE: 10, ST_FAULT: 10, ST_SOME: 10, ST_ALL: 10, ST_BUS: 3}
_CLIMATE_CONTROLS = frozenset({ST_ONE, ST_SOME, ST_ALL})
_ADDR_RECORD = 2

#: mode byte -> name, as the gateway reports it (V2.37 spec + B17 firmware)
MODES: dict[int, str] = {
    0x00: "auto",
    0x01: "cool",
    0x02: "dry",
    0x04: "fan_only",
    0x08: "heat",
}
_FANS: dict[int, str] = {
    0x00: "auto",
    0x06: "breeze",
    0x04: "low",
    0x05: "medium_low",
    0x02: "medium",
    0x03: "medium_high",
    0x01: "high",
}
TEMP_MIN = 16
TEMP_MAX = 32

HEADER_LEN = 4
GW_UID_LEN = 16
_HEARTBEAT_BYTES = b"\x12\x34"
_HB0 = _HEARTBEAT_BYTES[0]
_HB1 = _HEARTBEAT_BYTES[1]
#: largest frame we accept: 255 status records plus header and checksum
MAX_FRAME = HEADER_LEN + 10 * 255 + 1
_QUERY_GW_ID = b"\xff\xb0\x00\x00\x00\x00\xaf"
_PREBUILT_GWS = (0, 1, 2)
_PREBUILT_QUERIES: dict[int, tuple[bytes, ...]] = {
    ctl: tuple(
        bytes((gw, FN_STATUS, ctl, 0xFF, 0xFF, 0xFF, (gw + FN_STATUS + ctl + 0x2FD) & 0xFF))
        for gw in _PREBUILT_GWS
    )
    for ctl in (ST_ALL, ST_BUS, ST_FAULT)
}
_QUERY_CACHE: dict[tuple[int, int], bytes] = {}


class ZhongHongProtocolError(ValueError):
    """A frame could not be built or understood."""


def checksum(data: bytes | bytearray | memoryview) -> int:
    return sum(data) & 0xFF


def _byte(v: int, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xFF:
        raise ZhongHongProtocolError(f"{what} must be a byte, got {v!r}")
    return v


def build(gateway: int, function: int, control: int, count: int, payload: bytes = b"") -> bytes:
    if (
        type(gateway) is int
        and type(function) is int
        and type(control) is int
        and type(count) is int
        and 0 <= (gateway | function | control | count) <= 0xFF
    ):
        gw, fn, ctl, cnt = gateway, function, control, count
    else:
        gw = _byte(gateway, "gateway")
        fn = _byte(function, "function")
        ctl = _byte(control, "control")
        cnt = _byte(count, "count")
    if not payload:
        return bytes((gw, fn, ctl, cnt, (gw + fn + ctl + cnt) & 0xFF))
    raw_payload = payload if type(payload) is bytes else bytes(payload)
    n_payload = len(raw_payload)
    frame = bytearray(5 + n_payload)
    frame[0] = gw
    frame[1] = fn
    frame[2] = ctl
    frame[3] = cnt
    frame[4 : 4 + n_payload] = raw_payload
    frame[-1] = (gw + fn + ctl + cnt + sum(raw_payload)) & 0xFF
    return bytes(frame)


def _query_frame(gateway: int, control: int) -> bytes:
    if type(gateway) is int:
        if 0 <= gateway <= 2:
            return _PREBUILT_QUERIES[control][gateway]
        if 0 <= gateway <= 0xFF:
            key = (control, gateway)
            frame = _QUERY_CACHE.get(key)
            if frame is None:
                frame = bytes((
                    gateway,
                    FN_STATUS,
                    control,
                    0xFF,
                    0xFF,
                    0xFF,
                    (gateway + FN_STATUS + control + 0x2FD) & 0xFF,
                ))
                _QUERY_CACHE[key] = frame
            return frame
    return build(gateway, FN_STATUS, control, 0xFF, b"\xff\xff")


def query_all(gateway: int) -> bytes:
    """Status of every unit; also the idle health probe."""
    return _query_frame(gateway, ST_ALL)


def query_bus(gateway: int) -> bytes:
    """Which indoor units are on the gateway's bus."""
    return _query_frame(gateway, ST_BUS)


def query_faults(gateway: int) -> bytes:
    """Build V2.37 OEM ASCII fault-code query."""
    return _query_frame(gateway, ST_FAULT)


def query_gateway_id() -> bytes:
    """UDP gateway identity query (FF B0 00 00 00 00 AF -> 16-byte hardware UID)."""
    return _QUERY_GW_ID


def query_one(gateway: int, outdoor: int, indoor: int) -> bytes:
    if (
        type(gateway) is int
        and type(outdoor) is int
        and type(indoor) is int
        and 0 <= (gateway | outdoor | indoor) <= 0xFF
    ):
        return bytes(
            (
                gateway,
                FN_STATUS,
                ST_ONE,
                1,
                outdoor,
                indoor,
                (gateway + FN_STATUS + ST_ONE + 1 + outdoor + indoor) & 0xFF,
            )
        )
    return build(gateway, FN_STATUS, ST_ONE, 1, bytes((_byte(outdoor, "outdoor"),
                                                       _byte(indoor, "indoor"))))


def command(gateway: int, function: int, value: int, outdoor: int, indoor: int) -> bytes:
    """One write to one unit; ``value`` is the raw power/target/mode/fan/swing byte."""
    if isinstance(function, bool) or not isinstance(function, int) or function not in CONTROL_FUNCTIONS:
        fn_repr = f"0x{function:02x}" if type(function) is int else repr(function)
        raise ZhongHongProtocolError(f"not a control function: {fn_repr}")
    if (
        type(gateway) is int
        and type(function) is int
        and type(value) is int
        and type(outdoor) is int
        and type(indoor) is int
        and 0 <= (gateway | function | value | outdoor | indoor) <= 0xFF
    ):
        return bytes(
            (
                gateway,
                function,
                value,
                1,
                outdoor,
                indoor,
                (gateway + function + value + 1 + outdoor + indoor) & 0xFF,
            )
        )
    return build(gateway, function, value, 1, bytes((_byte(outdoor, "outdoor"),
                                                     _byte(indoor, "indoor"))))


# ------------------------------------------------------------------ decoded frames

@dataclass(frozen=True, slots=True)
class UnitStatus:
    outdoor: int
    indoor: int
    on: bool
    target: int
    mode: int
    fan: int
    room: int
    error: int
    swing: int = 0

    @property
    def addr(self) -> tuple[int, int]:
        return (self.outdoor, self.indoor)


@dataclass(frozen=True, slots=True)
class UnitPresence:
    outdoor: int
    indoor: int
    online: int

    @property
    def addr(self) -> tuple[int, int]:
        return (self.outdoor, self.indoor)


@dataclass(frozen=True, slots=True)
class UnitFault:
    """Decoded 10-byte V2.37 OEM ASCII fault record."""

    outdoor: int
    indoor: int
    code: str

    @property
    def addr(self) -> tuple[int, int]:
        return (self.outdoor, self.indoor)


@dataclass(frozen=True, slots=True)
class Frame:
    gateway: int
    function: int
    control: int
    count: int
    payload: bytes
    _raw: bytes | None = field(default=None, repr=False, compare=False)

    @property
    def raw(self) -> bytes:
        return (
            self._raw
            if self._raw is not None
            else build(self.gateway, self.function, self.control, self.count, self.payload)
        )

    def statuses(self) -> list[UnitStatus]:
        if self.function != FN_STATUS or self.control not in _CLIMATE_CONTROLS:
            return []
        p = self.payload
        rem = len(p) % 10
        buf = p if rem == 0 else memoryview(p)[: len(p) - rem]
        return [
            UnitStatus(out, ind, pw == 1 or pw == 3, tgt, mode, fan, room, err, swing)
            for out, ind, pw, tgt, mode, fan, room, err, swing in _STATUS_REC_STRUCT.iter_unpack(buf)
        ]

    def presence(self) -> list[UnitPresence]:
        if self.function != FN_STATUS or self.control != ST_BUS:
            return []
        p = self.payload
        rem = len(p) % 3
        buf = p if rem == 0 else memoryview(p)[: len(p) - rem]
        return [UnitPresence(out, ind, on) for out, ind, on in _PRESENCE_REC_STRUCT.iter_unpack(buf)]

    def faults(self) -> list[UnitFault]:
        if self.function != FN_STATUS or self.control != ST_FAULT:
            return []
        p = self.payload
        return [
            UnitFault(
                outdoor=p[i],
                indoor=p[i + 1],
                code=p[i + 2 : i + 10].split(b"\x00", 1)[0].strip().decode("ascii", errors="replace"),
            )
            for i in range(0, len(p) - 9, 10)
        ]

    def addresses(self) -> list[tuple[int, int]]:
        if self.function not in CONTROL_FUNCTIONS or (
            self.count > 1 and self.payload == b"\xff\xff"
        ):
            return []
        p = self.payload
        rem = len(p) & 1
        buf = p if rem == 0 else memoryview(p)[: len(p) - 1]
        return list(_ADDR_REC_STRUCT.iter_unpack(buf))


def payload_len(function: int, control: int, count: int) -> int | None:
    """Payload size the gateway sends for this header, None when the header is unknown."""
    if function == FN_STATUS:
        rec = _STATUS_RECORD.get(control)
        return None if rec is None else rec * count
    if function in CONTROL_FUNCTIONS:
        return _ADDR_RECORD * count
    return None


def _starts_valid_frame(
    view: memoryview, start: int, rem: int, gateway: int | None
) -> bool:
    """Return True when ``view[start : start + rem]`` begins with a complete valid frame."""
    if rem < 5:
        return False
    gw, fn, ctl, n = view[start], view[start + 1], view[start + 2], view[start + 3]
    if gateway is not None and gw != gateway:
        return False
    if n == 0:
        return (
            fn == FN_STATUS
            and ctl in _STATUS_RECORD
            and view[start + 4] == ((gw + FN_STATUS + ctl) & 0xFF)
        )
    if rem < 7:
        return False
    if (
        n == 0xFF
        and (fn == FN_STATUS or fn in CONTROL_FUNCTIONS)
        and view[start + 4] == 0xFF
        and view[start + 5] == 0xFF
    ):
        return view[start + 6] == ((gw + fn + ctl + n - 2) & 0xFF)
    if n == 0xFF and fn in CONTROL_FUNCTIONS:
        return False
    plen = payload_len(fn, ctl, n)
    if plen is None:
        return False
    total = HEADER_LEN + plen + 1
    if rem < total:
        return False
    return (sum(view[start : start + total - 1]) & 0xFF) == view[start + total - 1]


def is_empty_status_frame(data: bytes | bytearray, gateway: int | None = None) -> int | None:
    """Return gateway byte if *data* contains a valid 5-byte empty status reply (count == 0)."""
    for i in range(len(data) - 4):
        gw = data[i]
        if (
            (gateway is None or gw == gateway)
            and data[i + 1] == FN_STATUS
            and data[i + 2] in _STATUS_RECORD
            and data[i + 3] == 0
            and ((gw + FN_STATUS + data[i + 2]) & 0xFF) == data[i + 4]
        ):
            return gw
    return None


def _is_heartbeat_head(view: memoryview, pos: int, rem: int, gateway: int | None) -> bool | None:
    """Disambiguate leading ``0x12 0x34`` between TCP heartbeat and ``gw=0x12 FN_FAN``."""
    if gateway is not None and gateway != _HB0:
        return True
    if rem < 4:
        return True if rem == 3 and view[pos + 2] not in _FANS else None
    ctl, n = view[pos + 2], view[pos + 3]
    if ctl not in _FANS or n == 0:
        return True
    if n > 1:
        if _starts_valid_frame(view, pos + 2, rem - 2, gateway):
            return True
        if rem >= 7 and view[pos + 4] == 0xFF and view[pos + 5] == 0xFF:
            return ((ctl + n + 0x44) & 0xFF) != view[pos + 6]
        if n == 0xFF:
            if rem < 7 and (rem < 5 or view[pos + 4] == 0xFF) and (rem < 6 or view[pos + 5] == 0xFF):
                return None
            return True
    need = HEADER_LEN + _ADDR_RECORD * n + 1
    if rem < need:
        return None
    return (sum(view[pos : pos + need - 1]) & 0xFF) != view[pos + need - 1]


def _scan_frames(
    view: memoryview,
    gateway: int | None,
    frames: list[Frame],
    raw_bytes: bytes | None = None,
) -> tuple[int, int, int]:
    """Scan *view* with a cursor, returning ``(consumed, dropped, heartbeats)``."""
    n_buf = len(view)
    pos = 0
    dropped = 0
    heartbeats = 0
    append_frame = frames.append
    hdr_len = HEADER_LEN
    hb0 = _HB0
    hb1 = _HB1
    fn_status = FN_STATUS
    control_fns = CONTROL_FUNCTIONS
    status_rec = _STATUS_RECORD
    status_len_get = status_rec.get
    addr_record = _ADDR_RECORD
    while pos < n_buf:
        rem = n_buf - pos
        if rem >= 2 and view[pos] == hb0 and view[pos + 1] == hb1:
            hb = _is_heartbeat_head(view, pos, rem, gateway)
            if hb is True:
                pos += 2  # 2-byte TCP keepalive frame (0x12 0x34)
                heartbeats += 1
                continue
            if hb is None:
                break
        if rem < hdr_len + 1:
            break
        gw, fn, ctl, n = view[pos], view[pos + 1], view[pos + 2], view[pos + 3]
        if gateway is not None and gw != gateway:
            pos += 1
            dropped += 1
            continue
        if n == 0:
            if (
                fn == fn_status
                and ctl in status_rec
                and view[pos + 4] == ((gw + fn_status + ctl) & 0xFF)
            ):
                pos += 5  # Empty status reply (count == 0)
            else:
                pos += 1
                dropped += 1
            continue
        if (
            fn == fn_status
            and n == 0xFF
            and rem >= 7
            and view[pos + 4] == 0xFF
            and view[pos + 5] == 0xFF
        ):
            if view[pos + 6] == ((gw + ctl + 0x4D) & 0xFF):
                pos += 7  # reflected "every unit" query (ST_ALL / ST_BUS / ST_FAULT)
            else:
                pos += 1
                dropped += 1
            continue
        if n > 1 and fn in control_fns:
            if n == 0xFF and (
                (rem >= 5 and view[pos + 4] != 0xFF)
                or (rem >= 6 and view[pos + 5] != 0xFF)
            ):
                pos += 1
                dropped += 1
                continue
            if rem < 7:
                break
            if (
                view[pos + 4] == 0xFF
                and view[pos + 5] == 0xFF
                and view[pos + 6] == ((gw + fn + ctl + n - 2) & 0xFF)
            ):
                raw = raw_bytes if (raw_bytes is not None and pos == 0 and n_buf == 7) else bytes(view[pos : pos + 7])
                append_frame(Frame(gw, fn, ctl, n, b"\xff\xff", raw))
                pos += 7
                continue
            if n == 0xFF:
                pos += 1
                dropped += 1
                continue
        if fn == fn_status:
            rec_len = status_len_get(ctl)
            plen = None if rec_len is None else rec_len * n
        elif fn in control_fns:
            plen = addr_record * n
        else:
            plen = None
        if plen is None:
            pos += 1
            dropped += 1
            continue
        total = hdr_len + plen + 1
        if rem < total:
            break
        raw = raw_bytes if (raw_bytes is not None and pos == 0 and total == n_buf) else bytes(view[pos : pos + total])
        if ((sum(raw) - raw[-1]) & 0xFF) != raw[-1]:
            pos += 1
            dropped += 1
            continue
        append_frame(Frame(gw, fn, ctl, n, raw[hdr_len : total - 1], raw))
        pos += total
    return pos, dropped, heartbeats


class FrameReader:
    """Stream decoder. Feed raw socket bytes, get whole checked frames back.

    Garbage, unknown headers and bad checksums cost one byte each (the reader slides
    forward to resynchronise). The buffer never holds more than one maximum frame.
    """

    __slots__ = ("_buf", "dropped", "gateway", "heartbeats")

    def __init__(self, gateway: int | None = None) -> None:
        self._buf = bytearray()
        self.gateway = gateway
        self.dropped = 0          # bytes skipped while resynchronising
        self.heartbeats = 0

    @property
    def pending(self) -> int:
        return len(self._buf)

    def resync(self) -> list[Frame]:
        """Skip one leading byte of an incomplete head frame and decode the remainder."""
        if self._buf == _HEARTBEAT_BYTES:
            self._buf.clear()
            if self._buf.__sizeof__() > 4096:
                self._buf = bytearray()
            self.heartbeats += 1
            return []
        if self._buf:
            del self._buf[:1]
            self.dropped += 1
            if not self._buf and self._buf.__sizeof__() > 4096:
                self._buf = bytearray()
        return self._drain()

    def feed(self, data: bytes | bytearray | memoryview) -> list[Frame]:
        if not data:
            return []
        buf = self._buf
        if not buf:
            frames: list[Frame] = []
            raw_bytes = data if type(data) is bytes else None
            own_view = not isinstance(data, memoryview)
            view = memoryview(data) if own_view else data
            try:
                pos, dropped, hbs = _scan_frames(view, self.gateway, frames, raw_bytes)
                self.dropped += dropped
                self.heartbeats += hbs
                if pos < len(view):
                    buf.extend(view[pos:])
            finally:
                if own_view:
                    view.release()
            return frames
        buf += data
        return self._drain()

    def _drain(self) -> list[Frame]:
        buf = self._buf
        if not buf:
            if buf.__sizeof__() > 4096:
                self._buf = bytearray()
            return []
        frames: list[Frame] = []
        view = memoryview(buf)
        try:
            pos, dropped, hbs = _scan_frames(view, self.gateway, frames)
            self.dropped += dropped
            self.heartbeats += hbs
        finally:
            view.release()
        if pos:
            del buf[:pos]
            if not buf and buf.__sizeof__() > 4096:
                self._buf = bytearray()
        if len(buf) > MAX_FRAME:          # cannot happen with the length rules; belt and braces
            self.dropped += len(buf)
            buf.clear()
            if buf.__sizeof__() > 4096:
                self._buf = bytearray()
        return frames


def decode_datagram(
    data: bytes | bytearray | memoryview,
    gateway: int | None = None,
    *,
    expect_uid: bool = True,
) -> tuple[list[Frame], str | None, int]:
    """Decode one discrete UDP datagram into ``(frames, gateway_uid, dropped_bytes)``.

    Valid status/bus/control frames have lengths ``5 + 10n``, ``5 + 3n`` or ``5 + 2n``, none
    of which can ever equal 16; a 16-byte datagram is the hardware UID answer to ``0xB0``.
    """
    raw = data if type(data) is bytes else bytes(data)
    if raw == _HEARTBEAT_BYTES:
        return [], None, 0
    nbytes = len(raw)
    if nbytes == 5:
        gw, fn, ctl, count = raw[0], raw[1], raw[2], raw[3]
        if (
            count == 0
            and (gateway is None or gw == gateway)
            and fn == FN_STATUS
            and ctl in _STATUS_RECORD
            and ((gw + FN_STATUS + ctl) & 0xFF) == raw[4]
        ):
            return [], None, 0
    elif nbytes >= 7:
        gw, fn, ctl, count = raw[0], raw[1], raw[2], raw[3]
        if count >= 1 and (gateway is None or gw == gateway):
            if fn == FN_STATUS:
                rec_len = _STATUS_RECORD.get(ctl)
                if (
                    rec_len is not None
                    and nbytes == HEADER_LEN + rec_len * count + 1
                    and ((sum(raw) - raw[-1]) & 0xFF) == raw[-1]
                ):
                    return (
                        [Frame(gw, fn, ctl, count, raw[HEADER_LEN : nbytes - 1], raw)],
                        None,
                        0,
                    )
            elif fn in CONTROL_FUNCTIONS:
                if nbytes == 7:
                    if count == 1 and ((gw + fn + ctl + 1 + raw[4] + raw[5]) & 0xFF) == raw[6]:
                        return [Frame(gw, fn, ctl, 1, raw[4:6], raw)], None, 0
                    if (
                        count > 1
                        and raw[4] == 0xFF
                        and raw[5] == 0xFF
                        and ((gw + fn + ctl + count - 2) & 0xFF) == raw[6]
                    ):
                        return [Frame(gw, fn, ctl, count, b"\xff\xff", raw)], None, 0
                elif (
                    count < 0xFF
                    and nbytes == HEADER_LEN + _ADDR_RECORD * count + 1
                    and ((sum(raw) - raw[-1]) & 0xFF) == raw[-1]
                ):
                    return (
                        [Frame(gw, fn, ctl, count, raw[HEADER_LEN : nbytes - 1], raw)],
                        None,
                        0,
                    )
    reader = FrameReader(gateway)
    frames = reader.feed(raw)
    if reader.pending == len(_HEARTBEAT_BYTES) and reader._buf == _HEARTBEAT_BYTES:
        frames.extend(reader.resync())
    if expect_uid and nbytes == GW_UID_LEN and (not frames or reader.dropped or reader.pending):
        return [], raw.hex().upper(), 0
    return frames, None, reader.dropped + reader.pending
