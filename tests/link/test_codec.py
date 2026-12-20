import math

import pytest

from unihome.transports.xiaomihub.link import codec as C


@pytest.mark.parametrize("v", [
    None, True, False, 0, 1, 63, 64, -1, -64, 2**40, -(2**63), 2**63 - 1, 0.5, -1.25, math.inf,
    "", "héllo", b"", b"\x00\xff", [], [1, [2, [3]]], {}, {"a": 1, "b": [None, "x"]},
])
def test_value_round_trip(v):
    assert C.decode_value(C.encode_value(v)) == v


def test_small_ints_are_one_byte_and_bool_is_not_int():
    assert C.encode_value(5) == bytes([0x45])
    assert C.encode_value(True) == bytes([C.T_TRUE])
    assert C.decode_value(C.encode_value(True)) is True


def test_tuple_encodes_as_list():
    assert C.decode_value(C.encode_value((1, 2))) == [1, 2]


@pytest.mark.parametrize("bad", [object(), {1: 2}, 2**64, set()])
def test_unencodable(bad):
    with pytest.raises(C.CodecError):
        C.encode_value(bad)


def test_depth_limit():
    v: list = []
    for _ in range(C.MAX_DEPTH + 2):
        v = [v]
    with pytest.raises(C.CodecError):
        C.encode_value(v)


@pytest.mark.parametrize("raw", [
    b"", b"\x05", b"\x05\x05ab", b"\x07\x05", b"\x08\x01\x41\x41", b"\x20", b"\x04\x00",
    b"\x05\x02\xff\xfe", b"\x07\xff\xff\xff\xff\x0f", b"\x03" + b"\xff" * 11, b"\x40\x40",
])
def test_malformed_values_raise_codec_error_only(raw):
    with pytest.raises(C.CodecError):
        C.decode_value(raw)


def test_frame_round_trip_and_incremental_decoder():
    a = C.encode_frame(C.PROPS, 0, [[0, 2, 1, True]])
    b = C.encode_frame(C.RESULT, 300, [0])
    c = C.encode_frame(C.PING, 7)
    stream = a + b + c
    dec = C.FrameDecoder()
    got = []
    for i in range(len(stream)):          # byte by byte
        got += dec.feed(stream[i:i + 1])
    assert got == [(C.PROPS, 0, [[0, 2, 1, True]]), (C.RESULT, 300, [0]), (C.PING, 7, None)]


def test_set_frame_is_compact():
    # one mesh switch command: ~ a dozen bytes vs ~90 bytes of MQTT JSON + topic
    f = C.encode_frame(C.SET, 1, [[3, 2, 1, True]])
    assert len(f) <= 12


def test_frame_limits():
    with pytest.raises(C.CodecError):
        C.encode_frame(0x80)
    with pytest.raises(C.CodecError):
        C.FrameDecoder().feed(b"\x00")
    with pytest.raises(C.CodecError):
        C.FrameDecoder(max_frame=10).feed(C.enc_uvarint(11))


async def test_read_frame_from_stream():
    import asyncio
    r = asyncio.StreamReader()
    r.feed_data(C.encode_frame(C.RESULT, 9, {"code": 0}))
    r.feed_eof()
    assert await C.read_frame(r) == (C.RESULT, 9, {"code": 0})


def test_decode_rejects_int_outside_64bit_range():
    # ZigZag varint for 2**63 exceeds signed int64 / u64 bounds
    raw = bytes([C.T_INT]) + C.enc_uvarint(1 << 64)
    with pytest.raises(C.CodecError, match="varint overflow"):
        C.decode_value(raw)


def test_dec_uvarint_rejects_u64_overflow():
    max_u64 = (1 << 64) - 1
    enc_max = C.enc_uvarint(max_u64)
    assert C.dec_uvarint(enc_max, 0) == (max_u64, len(enc_max))
    with pytest.raises(C.CodecError, match="varint overflow"):
        C.dec_uvarint(b"\x80" * 9 + b"\x02", 0)
    with pytest.raises(C.CodecError, match="varint overflow"):
        C.decode_frame_inner(b"\x05" + b"\x80" * 9 + b"\x02")


def test_enc_subclass_variants_and_errors():
    from collections import UserString
    from enum import IntEnum

    class _Mode(IntEnum):
        OFF = 0
        ON = 1
        BIG = 300

    class _SubInt(int):
        pass

    class _SubFloat(float):
        pass

    class _SubStr(str):
        pass

    class _SubBytes(bytes):
        pass

    class _SubList(list):
        pass

    class _SubDict(dict):
        pass

    assert C.decode_value(C.encode_value(_Mode.ON)) == 1
    assert C.decode_value(C.encode_value(_Mode.BIG)) == 300
    assert C.decode_value(C.encode_value(_SubInt(-5))) == -5
    assert C.decode_value(C.encode_value(_SubFloat(2.5))) == 2.5
    assert C.decode_value(C.encode_value(_SubStr("sub"))) == "sub"
    assert C.decode_value(C.encode_value(_SubBytes(b"\x01\x02"))) == b"\x01\x02"
    assert C.decode_value(C.encode_value(bytearray(b"ab"))) == b"ab"
    assert C.decode_value(C.encode_value(memoryview(b"cd"))) == b"cd"
    assert C.decode_value(C.encode_value(_SubList([1, _SubStr("x")]))) == [1, "x"]
    assert C.decode_value(C.encode_value(_SubDict({"k": _Mode.BIG}))) == {"k": 300}

    with pytest.raises(C.CodecError, match="64-bit"):
        C.encode_value(_SubInt(1 << 63))
    with pytest.raises(C.CodecError, match="list too long"):
        C.encode_value(_SubList([0] * (C.MAX_ITEMS + 1)))
    with pytest.raises(C.CodecError, match="map too long"):
        C.encode_value(_SubDict({str(i): i for i in range(C.MAX_ITEMS + 1)}))
    with pytest.raises(C.CodecError, match="map keys must be str"):
        C.encode_value(_SubDict({1: "v"}))
    with pytest.raises(C.CodecError, match="cannot encode"):
        C.encode_value(UserString("unsupported"))
