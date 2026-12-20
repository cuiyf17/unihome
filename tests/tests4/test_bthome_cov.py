"""Edge-case coverage for unihome.ble.bthome (malformed frames, v1 data types, updates)."""
from __future__ import annotations

import struct
import sys

import pytest

from unihome.ble import bthome
from unihome.ble.bthome import (
    BTHOME_V1_ENC_UUID16,
    BTHOME_V1_UUID16,
    BTHOME_V2_UUID16,
    BTHomeError,
    bthome_to_updates,
    parse_bthome,
)

MAC = "54:48:E6:8F:80:A5"
KEY = bytes(range(16))


def _v2(objs: bytes, dev_info: int = 0x40) -> bytes:
    return bytes([dev_info]) + objs


def test_decrypt_rejects_bad_key_length_and_failed_tag() -> None:
    with pytest.raises(BTHomeError, match="16-byte"):
        bthome._decrypt_ccm(b"\0" * 13, b"\0" * 8, b"short")
    with pytest.raises(BTHomeError, match="decryption failed"):
        bthome._decrypt_ccm(b"\0" * 13, b"\0" * 8, KEY)


def test_decrypt_without_cryptography_reports_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "cryptography.hazmat.primitives.ciphers.aead", None)
    with pytest.raises(BTHomeError, match="unavailable"):
        bthome._decrypt_ccm(b"\0" * 13, b"\0" * 8, KEY)


@pytest.mark.parametrize("mac", ["", "not-a-mac"])
def test_encrypted_frame_needs_valid_mac(mac: str) -> None:
    with pytest.raises(BTHomeError, match="valid MAC"):
        bthome._mac_bytes_be(mac)
    payload = bytes([0x41]) + bytes(12)
    with pytest.raises(BTHomeError, match="valid MAC"):
        parse_bthome(BTHOME_V2_UUID16, payload, mac=mac, bindkey=KEY)


def test_v2_truncated_objects() -> None:
    for objs, msg in [
        (bytes([0x0F]), "truncated binary"),
        (bytes([0x3A]), "truncated button"),
        (bytes([0x3C, 0x01]), "truncated dimmer"),
        (bytes([0x53]), "variable-length BTHome object"),
        (bytes([0x53, 5, 65]), "variable-length BTHome payload"),
        (bytes([0x02, 0x01]), "truncated BTHome object 0x02"),
    ]:
        with pytest.raises(BTHomeError, match=msg):
            parse_bthome(BTHOME_V2_UUID16, _v2(objs))


def test_v2_dimmer_text_raw_and_unknown_objects() -> None:
    objs = (
        bytes([0x3C, 0x02, 3])          # dimmer rotate_right, 3 steps
        + bytes([0x3C, 0x00, 1])        # "none" is dropped
        + bytes([0x3C, 0x7F, 1])        # unknown code is dropped
        + bytes([0x3A, 0x00])           # button "none" dropped
        + bytes([0x53, 2]) + b"hi"      # text
        + bytes([0x54, 2, 0xAB, 0xCD])  # raw
        + bytes([0x0B]) + (1234).to_bytes(3, "little")   # power 12.34 W
        + bytes([0x09, 7])              # count (factor 1.0 stays int)
        + bytes([0xFE, 0x01])           # unknown object: framing stops here
        + bytes([0x09, 9])
    )
    frame = parse_bthome(BTHOME_V2_UUID16, _v2(objs, 0x44))
    assert frame.trigger_based is True
    got = [(m.name, m.kind, m.value) for m in frame.measurements]
    assert got == [
        ("dimmer", "event", "rotate_right"),
        ("text", "sensor", "hi"),
        ("raw", "sensor", "abcd"),
        ("power", "sensor", 12.34),
        ("count", "sensor", 7),
    ]
    assert frame.measurements[0].args == {"event_type": "rotate_right", "steps": 3}


def test_v2_float_with_integral_value_is_rounded() -> None:
    frame = parse_bthome(BTHOME_V2_UUID16, _v2(bytes([0x03]) + (5000).to_bytes(2, "little")))
    assert frame.measurements[0].value == 50.0


def test_v2_reserved_bit_and_error_branches() -> None:
    mac_le = bytes.fromhex("a5808fe64854")
    with pytest.raises(BTHomeError, match="reserved"):
        parse_bthome(BTHOME_V2_UUID16, bytes([0x42]) + mac_le + bytes([0x01, 50]), mac=MAC)
    frame = parse_bthome(BTHOME_V2_UUID16, bytes([0x40, 0x01, 50]), mac=MAC)
    assert frame.mac == MAC
    assert frame.measurements[0].value == 50
    with pytest.raises(BTHomeError, match="empty"):
        parse_bthome(BTHOME_V2_UUID16, b"\x40")
    with pytest.raises(BTHomeError, match="unsupported BTHome version"):
        parse_bthome(BTHOME_V2_UUID16, bytes([0x20, 0x01, 1]))
    with pytest.raises(BTHomeError, match="reserved"):
        parse_bthome(BTHOME_V2_UUID16, bytes([0x42, 1, 2, 3, 4, 5]))
    with pytest.raises(BTHomeError, match="requires bindkey"):
        parse_bthome(BTHOME_V2_UUID16, bytes([0x41]) + bytes(12), mac=MAC)
    with pytest.raises(BTHomeError, match="truncated encrypted BTHome v2"):
        parse_bthome(BTHOME_V2_UUID16, bytes([0x41]) + bytes(8), mac=MAC, bindkey=KEY)


def test_v1_encrypted_error_branches_and_unknown_uuid() -> None:
    with pytest.raises(BTHomeError, match="requires bindkey"):
        parse_bthome(BTHOME_V1_ENC_UUID16, bytes(12), mac=MAC)
    with pytest.raises(BTHomeError, match="truncated encrypted BTHome v1"):
        parse_bthome(BTHOME_V1_ENC_UUID16, bytes(8), mac=MAC, bindkey=KEY)
    with pytest.raises(BTHomeError, match="unknown BTHome service UUID"):
        parse_bthome(0x1234, bytes(4))


def _v1(*elements: tuple[int, int, bytes]) -> bytes:
    """Each element is (dtype, object id, raw value bytes)."""
    out = b""
    for dtype, oid, raw in elements:
        out += bytes([(dtype << 5) | (len(raw) + 1), oid]) + raw
    return out


def test_v1_data_types_and_events() -> None:
    payload = _v1(
        (0, 0x00, b"\x05"),                       # packet id (uint)
        (1, 0x02, struct.pack("<h", -250)),       # signed temperature
        (2, 0x04, struct.pack("<f", 1013.25)),    # float32 pressure
        (2, 0x0C, struct.pack("<e", 3.0)),        # float16 voltage
        (3, 0x53, b"abc"),                        # string, unknown to numeric specs
        (4, 0x54, b"\x01\x02"),                   # other dtype -> hex
        (0, 0x15, b""),                           # binary with empty value
        (0, 0x0F, b"\x01"),                       # binary true
        (0, 0x3A, b"\x04"),                       # button long_press
        (0, 0x3A, b"\x00"),                       # button none -> dropped
        (0, 0x3A, b""),                           # empty button payload falls through
    )
    frame = parse_bthome(BTHOME_V1_UUID16, payload, mac=MAC)
    assert frame.packet_id == 5
    got = {(m.name, m.kind): m.value for m in frame.measurements}
    assert got[("temperature", "sensor")] == -2.5
    assert got[("pressure", "sensor")] == 10.1325
    assert got[("voltage", "sensor")] == 0.003
    assert got[("obj_53", "sensor")] == "abc"
    assert got[("obj_54", "sensor")] == "0102"
    assert got[("battery_low", "binary")] is False
    assert got[("generic_boolean", "binary")] is True
    assert got[("button", "event")] == "long_press"


def test_v1_malformed_and_non_finite() -> None:
    for payload in (bytes([0x00, 0x01]), bytes([0x25, 0x02, 0x01])):
        with pytest.raises(BTHomeError, match="malformed BTHome v1"):
            parse_bthome(BTHOME_V1_UUID16, payload)
    nan = _v1((2, 0x04, struct.pack("<f", float("nan"))))
    with pytest.raises(BTHomeError, match="non-finite"):
        parse_bthome(BTHOME_V1_UUID16, nan)


def test_to_updates_splits_props_and_events() -> None:
    payload = _v2(
        bytes([0x00, 3, 0x02]) + struct.pack("<h", 2000) + bytes([0x2D, 1, 0x3A, 0x01])
    )
    frame = parse_bthome(BTHOME_V2_UUID16, payload)
    props, events = bthome_to_updates("d1", frame)
    assert [(p.key.siid, p.key.piid, p.value) for p in props] == [
        (bthome.SIID_NUMERIC, 0x02, 20.0),
        (bthome.SIID_BINARY, 0x2D, True),
    ]
    assert len(events) == 1 and events[0].siid == bthome.SIID_EVENT
    assert events[0].args == [{"event_type": "press"}]
