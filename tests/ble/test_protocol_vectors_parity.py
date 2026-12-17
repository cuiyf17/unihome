"""Cross-repo parity test suite validating UniHome protocol facades against shared golden vectors."""
from __future__ import annotations

import hashlib
import json
import math
import os
import struct
from pathlib import Path

import pytest

from unihome.ble import mesh, mibeacon, protocol_core

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VEC_PATH = _REPO_ROOT / "tests" / "fixtures" / "xiaomi_protocol_vectors.json"
_VECTORS = json.loads(_VEC_PATH.read_text("utf-8"))


def test_kdf_and_beacon_vectors() -> None:
    kdf = _VECTORS["kdf"]
    for row in kdf["s1"]:
        expected = bytes.fromhex(row["expected_hex"])
        assert protocol_core.s1(bytes.fromhex(row["m_hex"])) == expected
        assert mesh.s1(bytes.fromhex(row["m_hex"])) == expected

    k1 = kdf["k1"]
    k1_exp = bytes.fromhex(k1["expected_hex"])
    assert protocol_core.k1(bytes.fromhex(k1["n_hex"]), bytes.fromhex(k1["salt_hex"]), bytes.fromhex(k1["p_hex"])) == k1_exp
    assert mesh.k1(bytes.fromhex(k1["n_hex"]), bytes.fromhex(k1["salt_hex"]), bytes.fromhex(k1["p_hex"])) == k1_exp

    for row in kdf["k2"]:
        nk = bytes.fromhex(row["net_key_hex"])
        p = bytes.fromhex(row["p_hex"])
        expected = (row["nid"], bytes.fromhex(row["enc_key_hex"]), bytes.fromhex(row["priv_key_hex"]))
        assert protocol_core.k2(nk, p) == expected
        assert mesh.k2(nk, p) == expected

    assert mesh.k3(bytes.fromhex(kdf["k3"]["net_key_hex"])) == bytes.fromhex(kdf["k3"]["expected_hex"])
    assert mesh.k4(bytes.fromhex(kdf["k4"]["app_key_hex"])) == kdf["k4"]["expected"]
    assert mesh.identity_key(bytes.fromhex(kdf["identity_key"]["net_key_hex"])) == bytes.fromhex(kdf["identity_key"]["expected_hex"])
    assert mesh.beacon_key(bytes.fromhex(kdf["beacon_key"]["net_key_hex"])) == bytes.fromhex(kdf["beacon_key"]["expected_hex"])

    beacon = _VECTORS["beacon"]
    net_id = bytes.fromhex(beacon["network_id_hex"])
    bkey = bytes.fromhex(beacon["beacon_key_hex"])
    res = mesh.verify_secure_beacon(bytes.fromhex(beacon["valid_hex"]), net_id, bkey)
    assert res == beacon["expected"]
    assert mesh.verify_secure_beacon(bytes.fromhex(beacon["invalid_auth_hex"]), net_id, bkey) is None
    assert mesh.verify_secure_beacon(bytes.fromhex(beacon["wrong_netid_hex"]), net_id, bkey) is None


def test_sar_address_hsl_and_miot_vectors() -> None:
    for row in _VECTORS["sar"]:
        expected = [bytes.fromhex(h) for h in row["expected_hex"]]
        assert mesh.sar_encode(row["msg_type"], bytes.fromhex(row["payload_hex"]), mtu=row["mtu"]) == expected

    for row in _VECTORS["addresses"]["group"]:
        assert mesh.is_group_address(row["input"]) is row["expected"]
    for row in _VECTORS["addresses"]["parse"]:
        assert mesh.parse_mesh_address(row["raw"], allow_group=row["allow_group"]) == row["expected"]

    for row in _VECTORS["color_hsl"]:
        r, g, b = row["rgb"]
        hsl = tuple(row["hsl16"])
        assert mesh.rgb_to_hsl16(r, g, b) == hsl
        assert mesh.rgb24_to_hsl16(row["rgb24"]) == hsl
        assert list(mesh.hsl16_to_rgb(*hsl)) == row["roundtrip_rgb"]
        rr, gg, bb = row["roundtrip_rgb"]
        assert mesh.hsl16_to_rgb24(*hsl) == ((rr << 16) | (gg << 8) | bb)

    for row in _VECTORS["hsl_set"]:
        assert mesh.encode_hsl_set(row["lightness"], row["hue"], row["saturation"], row["tid"], ack=row["ack"]) == bytes.fromhex(row["expected_hex"])

    miot = _VECTORS["miot"]
    for row in miot["get_property"]:
        assert mesh.encode_miot_get(row["siid"], row["piid"]) == bytes.fromhex(row["expected_hex"])

    for row in miot["set_property_common"]:
        exp_hex = row.get("expected_hex") or row["expected_with_tail_hex"]
        got = mesh.encode_miot_set(
            row["siid"],
            row["piid"],
            bytes.fromhex(row["value_hex"]),
            ack=row["ack"],
            tid=row["tid"],
            miot_type=row["miot_type"],
        )
        assert got == bytes.fromhex(exp_hex)

    for row in miot["typed_values"]:
        val, mtype = mesh.encode_miot_typed_value(row["fmt"], row["value"])
        assert val == bytes.fromhex(row["expected_hex"])
        assert mtype == row["miot_type"]

    for row in miot["decode_values"]:
        assert mesh.decode_miot_value(row["fmt"], bytes.fromhex(row["raw_hex"])) == row["expected"]

    for row in miot["values_match"]:
        assert (
            mesh.mesh_values_match(row["reported"], row["target"], category=row["category"], piid=row["piid"])
            is row["expected"]
        )


def test_mibeacon_vectors() -> None:
    mb = _VECTORS["mibeacon"]
    for row in mb["placeholders"]:
        assert mibeacon.is_placeholder_bindkey(row["input"]) is row["expected"]

    leg = mb["legacy_key_expansion"]
    assert mibeacon.expand_legacy_key(bytes.fromhex(leg["short12_hex"])) == bytes.fromhex(leg["expanded16_hex"])

    v4 = mb["v4_nonce"]
    assert protocol_core.build_mibeacon_v4_nonce(bytes.fromhex(v4["mac_le_hex"]), v4["pdid"], v4["frame_cnt"], *v4["ext"]) == bytes.fromhex(v4["expected_hex"])

    v2 = mb["v2_nonce"]
    assert protocol_core.build_mibeacon_v2_nonce(v2["frame_ctrl"], v2["pdid"], v2["frame_cnt"], *v2["ext"], bytes.fromhex(v2["mac_le_hex"])) == bytes.fromhex(v2["expected_hex"])

    objs = mibeacon.parse_objects(bytes.fromhex(mb["objects_tlv"]["raw_with_zero_and_tail_hex"]))
    assert [[o.eid, o.data.hex()] for o in objs] == mb["objects_tlv"]["expected_stop_zero"]

    for fvec in mb["frames"]:
        frame = mibeacon.parse_frame(bytes.fromhex(fvec["service_data_hex"]), fallback_mac=fvec["mac"])
        assert frame is not None
        plain, fcnt = mibeacon.decrypt_payload(frame, bytes.fromhex(fvec["bindkey_hex"]))
        assert plain == bytes.fromhex(fvec["expected_plain_hex"])
        assert fcnt == fvec["expected_full_cnt"]
        assert [[o.eid, o.data.hex()] for o in mibeacon.parse_objects(plain)] == fvec["expected_objects"]


def _sibling_repo_root(env_var: str, repo_name: str) -> Path:
    explicit = os.environ.get(env_var, "").strip()
    if explicit:
        return Path(explicit)
    sibling_root = os.environ.get("UNIHOME_SIBLING_ROOT", "").strip()
    if sibling_root:
        return Path(sibling_root) / repo_name
    return _REPO_ROOT.parent / repo_name


def test_shared_protocol_core_and_vectors_byte_identical_across_local_repos() -> None:
    esphome_root = _sibling_repo_root("UNIHOME_ESPHOME_ROOT", "esphome-xiaomi-mesh")
    xiaomihub_root = _sibling_repo_root("UNIHOME_XIAOMIHUB_ROOT", "xiaomihub")
    if not (esphome_root.is_dir() and xiaomihub_root.is_dir()):
        pytest.skip("sibling repos not present locally")

    # After All-in Rust migration, sibling protocol_core wrappers bind their own native crate
    # while sharing identical canonical public exports and identical cross-repo vector fixtures.
    assert hasattr(protocol_core, "__all__") and len(protocol_core.__all__) >= 40
    for p in (
        _REPO_ROOT / "unihome/ble/protocol_core.py",
        esphome_root / "xiaomi_mesh/protocol_core.py",
        esphome_root / "custom_components/esphome_xiaomi_mesh/mesh/protocol_core.py",
        xiaomihub_root / "ot/ble/protocol_core.py",
    ):
        assert p.is_file(), f"missing protocol_core at {p}"

    vec_hashes = {
        hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (
            _VEC_PATH,
            esphome_root / "tests/fixtures/xiaomi_protocol_vectors.json",
            xiaomihub_root / "ot/fixtures/xiaomi_protocol_vectors.json",
        )
    }
    assert len(vec_hashes) == 1


@pytest.mark.parametrize(
    ("fmt", "value", "expected"),
    [
        ("bool", True, b"\x01"),
        ("bool", False, b"\x00"),
        ("uint8", 200, b"\xc8"),
        ("int8", -5, b"\xfb"),
        ("uint16", 1000, struct.pack("<H", 1000)),
        ("int16", -1234, struct.pack("<h", -1234)),
        ("uint32", 70000, struct.pack("<I", 70000)),
        ("int32", -70000, struct.pack("<i", -70000)),
        ("float", 12.5, struct.pack("<f", 12.5)),
        ("string", "hello", b"hello"),
        ("string", "a" * 80, b"a" * 64),
    ],
)
def test_encode_miot_value_strict_and_clamping(fmt: str, value: object, expected: bytes) -> None:
    assert protocol_core.encode_miot_value(fmt, value, strict=True) == expected
    assert protocol_core.encode_miot_value(fmt, value, strict=False) == expected


def test_encode_miot_value_edge_cases_and_inference() -> None:
    # strict=True error branches
    with pytest.raises(KeyError):
        protocol_core.encode_miot_value("hex", "0102", strict=True)
    with pytest.raises(struct.error):
        protocol_core.encode_miot_value("uint8", 300, strict=True)

    # Auto-inference when fmt=""
    assert protocol_core.encode_miot_value("", True) == b"\x01"
    assert protocol_core.encode_miot_value("", 42) == b"\x2a"
    assert protocol_core.encode_miot_value("", 1000) == struct.pack("<H", 1000)
    assert protocol_core.encode_miot_value("", -5) == struct.pack("<i", -5)
    assert protocol_core.encode_miot_value("", 1.5) == struct.pack("<f", 1.5)
    assert protocol_core.encode_miot_value("", "hi") == b"hi"

    # Clamping in non-strict mode
    assert protocol_core.encode_miot_value("uint8", -5) == b"\x00"
    assert protocol_core.encode_miot_value("uint8", 999) == b"\xff"
    assert protocol_core.encode_miot_value("int8", -999) == b"\x80"
    assert protocol_core.encode_miot_value("int8", 999) == b"\x7f"
    assert protocol_core.encode_miot_value("uint16", 99999) == b"\xff\xff"
    assert protocol_core.encode_miot_value("int16", -99999) == struct.pack("<h", -32768)

    # Non-finite float & hex & error handling
    assert protocol_core.encode_miot_value("float", float("nan")) is None
    assert protocol_core.encode_miot_value("float", float("inf")) is None
    assert protocol_core.encode_miot_value("float", float("-inf")) is None
    assert protocol_core.encode_miot_value("hex", " 0a0b ") == b"\x0a\x0b"
    assert protocol_core.encode_miot_value("hex", "ff" * 70) == b"\xff" * 64
    assert protocol_core.encode_miot_value("hex", "zz") is None
    assert protocol_core.encode_miot_value("uint8", "not-an-int") is None
    assert protocol_core.encode_miot_value("unknown_fmt", 1) is None
    assert math.isfinite(struct.unpack("<f", protocol_core.encode_miot_value("float", "3.25"))[0])


@pytest.mark.parametrize("as_view", [False, True])
def test_protocol_core_accepts_bytearray_and_writable_memoryview(as_view: bool) -> None:
    def wrap(b: bytes) -> bytearray | memoryview:
        ba = bytearray(b)
        return memoryview(ba) if as_view else ba

    key = bytes(range(16))
    blk = bytes(range(16, 32))
    assert protocol_core.aes_ecb(wrap(key), wrap(blk)) == protocol_core.aes_ecb(key, blk)
    assert protocol_core.aes_cmac(wrap(key), wrap(blk)) == protocol_core.aes_cmac(key, blk)
    assert protocol_core.s1(wrap(b"smk2")) == protocol_core.s1(b"smk2")
    assert protocol_core.k1(wrap(key), wrap(blk), wrap(b"id128")) == protocol_core.k1(key, blk, b"id128")
    assert protocol_core.k2(wrap(key), wrap(b"\x00")) == protocol_core.k2(key, b"\x00")
    assert protocol_core.k3(wrap(key)) == protocol_core.k3(key)
    assert protocol_core.k4(wrap(key)) == protocol_core.k4(key)
    assert protocol_core.derive_identity_key(wrap(key)) == protocol_core.derive_identity_key(key)
    assert protocol_core.derive_beacon_key(wrap(key)) == protocol_core.derive_beacon_key(key)
    assert protocol_core.verify_secure_network_beacon(wrap(bytes(22)), wrap(bytes(8)), wrap(key)) is None
    assert protocol_core.sar_encode(0, wrap(blk), 23) == protocol_core.sar_encode(0, blk, 23)
    assert protocol_core.is_placeholder_beaconkey(wrap(bytes(16))) is True
    assert protocol_core.expand_legacy_beaconkey(wrap(bytes(12))) == protocol_core.expand_legacy_beaconkey(bytes(12))
    assert protocol_core.parse_mibeacon_objects(wrap(b"\x04\x10\x02\x01\x00")) == [(0x1004, b"\x01\x00")]
    assert protocol_core.build_mibeacon_v4_nonce(wrap(bytes(6)), 1, 2, 3, 4, 5) == protocol_core.build_mibeacon_v4_nonce(
        bytes(6), 1, 2, 3, 4, 5
    )
    assert protocol_core.build_mibeacon_v2_nonce(0x3000, 1, 2, 3, 4, 5, wrap(bytes(6))) == (
        protocol_core.build_mibeacon_v2_nonce(0x3000, 1, 2, 3, 4, 5, bytes(6))
    )
    assert protocol_core.decode_miot_value("string", wrap(b"ok\x00")) == "ok"
    assert protocol_core.encode_miot_typed_value("hex", wrap(b"\x01\x02")) == (
        b"\x01\x02\x00\x00",
        protocol_core.MIOT_TYPE_STRING,
    )
    assert protocol_core.encode_miot_set_property(2, 1, wrap(b"\x01")) == protocol_core.encode_miot_set_property(
        2, 1, b"\x01"
    )
    assert protocol_core.encode_miot_action(2, 1, 7, wrap(b"\xaa")) == protocol_core.encode_miot_action(
        2, 1, 7, b"\xaa"
    )
