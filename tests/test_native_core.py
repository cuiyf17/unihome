"""Fail-fast native loader and 1000-round differential/roundtrip tests for ``unihome_core``."""
# ruff: noqa: E402

from __future__ import annotations

import base64
import hashlib
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

STUBS = Path(__file__).resolve().parent / "ha" / "stubs"
if str(STUBS) not in sys.path:
    sys.path.insert(0, str(STUBS))

from custom_components.unihome.video.stream_framing import (
    AnnexBFramer,
    packetize_h264_rtp,
    split_annexb_nalus,
)
from custom_components.unihome.video.xiaomi import decrypt_smartcamera_image
from unihome.ble import mibeacon, protocol_core
from unihome.core.native import get_native_core, native_diagnostics
from unihome.platforms.aqara.lan import lan_key as aqara_lan_key
from unihome.platforms.broadlink.protocol import pack_packet, unpack_packet
from unihome.platforms.gree.cipher import create_cipher
from unihome.platforms.haier.uss import biz_decrypt, biz_encrypt, destuff_epp, stuff_epp, uss_aes_key
from unihome.platforms.midea.security import (
    V3PacketType,
    decode_v2_packet,
    decode_v3_packet,
    encode_v2_packet,
    encode_v3_encrypted,
)
from unihome.platforms.sgcc.smcrypto import sm3_hex, sm4_decrypt_b64, sm4_encrypt_b64
from unihome.platforms.tplink.protocol import klap_auth_hash, pack_tcp_frame, unpack_tcp_frame, xor_decrypt, xor_encrypt
from unihome.platforms.tuya.crypto import (
    aes_ecb_decrypt,
    aes_ecb_encrypt,
    aes_gcm_decrypt,
    aes_gcm_encrypt,
    crc32_u32,
    derive_session_key,
    hmac_sha256,
)
from unihome.platforms.zhonghong.protocol import build as zh_build, checksum as zh_checksum
from unihome.transports.cloud.rc4 import decrypt as rc4_dec, encrypt as rc4_enc, encrypt_params, make_nonce, sign_nonce
from unihome.transports.miio_lan.protocol import Codec

ROOT = Path(__file__).resolve().parent.parent


def test_native_core_metadata_and_fail_fast(tmp_path: Path) -> None:
    info = native_diagnostics()
    assert info["backend"] == "rust-native-abi3"
    assert info["core_version"] == "0.1.0"

    # Subprocess with missing _native directory must raise NativeKernelUnavailableError (no Python fallback).
    env = dict(os.environ)
    env["UNIHOME_NATIVE_DIR"] = str(tmp_path)
    env["UNIHOME_DISABLE_INSTALLED_NATIVE"] = "1"
    env["PYTHONPATH"] = str(ROOT)
    code = (
        "import sys, pathlib; "
        "from unihome.core import native as n; "
        "sys.modules.pop('unihome_core', None); "
        "n.reset_native_cache(); "
        "n._candidate_dirs = lambda: (pathlib.Path(r'" + str(tmp_path) + "'),); "
        "n.get_native_core()"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert proc.returncode != 0
    assert "NativeKernelUnavailableError" in proc.stderr


def test_ble_mesh_engine_dedup_and_5db_hysteresis() -> None:
    eng = get_native_core().BleMeshEngine(512)
    mac = 0xA4C138112233
    assert eng.ingest_and_check_new(1, mac, 0x0101, -70) is True
    for p in (2, 3, 4, 5):
        assert eng.ingest_and_check_new(p, mac, 0x0101, -55 if p == 2 else -75) is False
    # Proxy 2 is stronger (-55 > -70 + 5), hysteresis switches to 2; then proxy 3 within < 5 dB stays on 2.
    assert eng.resolve_nearest_proxy(mac, 1, 5) == 2
    eng.observe_rssi(3, mac, -53)
    assert eng.resolve_nearest_proxy(mac, 2, 5) == 2
    st = eng.stats()
    assert st["total_packets"] == 5
    assert st["duplicate_packets"] == 4


def test_1000_round_randomized_native_roundtrips() -> None:
    rng = random.Random(20261215)
    for idx in range(1000):
        # 1. miio pack/unpack + Crypto
        tok = rng.randbytes(16)
        payload = f'{{"id":{idx},"v":{rng.randint(1, 999999)}}}'.encode()
        c1 = Codec(tok)
        c2 = Codec(tok)
        did, stamp, plain = c2.unpack(c1.pack(0x112233445566 + idx, idx, payload))
        assert did == 0x112233445566 + idx
        assert stamp == idx
        assert plain == payload

        # 2. MiBeacon v5 AES-CCM roundtrip
        bkey = rng.randbytes(16)
        if bkey in (b"\x00" * 16, b"\xff" * 16):
            bkey = bytes(range(16))
        mac = f"A4:C1:38:{(idx >> 16) & 0xFF:02X}:{(idx >> 8) & 0xFF:02X}:{idx & 0xFF:02X}"
        raw_mb = mibeacon.build_frame(
            version=5,
            product_id=0x055B,
            frame_cnt=idx & 0xFF,
            ext_cnt=(idx >> 8) & 0xFFFFFF,
            mac=mac,
            objects=b"\x04\x10\x02\xe8\x00",
            bindkey=bkey,
        )
        fr = mibeacon.parse_frame(raw_mb)
        pt_mb, full_cnt = mibeacon.decrypt_payload(fr, bkey)
        assert pt_mb == b"\x04\x10\x02\xe8\x00"
        assert full_cnt == idx
        assert [(o.eid, o.data) for o in mibeacon.parse_objects(pt_mb)] == [(0x1004, b"\xe8\x00")]

        # 3. RC4 + Cloud params
        ssec = base64.b64encode(tok).decode()
        nonce = make_nonce(1700000000 + idx)
        sn = sign_nonce(ssec, nonce)
        msg = f'{{"did":"{idx}"}}'
        assert rc4_dec(sn, rc4_enc(sn, msg)).decode("utf-8") == msg
        if idx % 20 == 0:
            wp, sn2 = encrypt_params("POST", "/miotspec/prop/get", ssec, nonce, {"data": msg})
            assert sn2 == sn
            assert rc4_dec(sn2, wp["data"]).decode("utf-8") == msg

        # 4. Tuya ECB + GCM + HMAC + CRC32
        t_iv = rng.randbytes(12)
        t_ct = aes_ecb_encrypt(tok, payload)
        assert aes_ecb_decrypt(tok, t_ct) == payload
        g_ct, g_tag = aes_gcm_encrypt(tok, payload, t_iv, aad=b"tuya")
        assert aes_gcm_decrypt(tok, g_ct, t_iv, g_tag, aad=b"tuya") == payload
        assert len(hmac_sha256(tok, payload)) == 32
        assert crc32_u32(payload) == (crc32_u32(payload) & 0xFFFFFFFF)

        # 5. Periodic multi-brand & media/energy checks (every 10 rounds -> 100 full multi-protocol runs)
        if idx % 10 == 0:
            # Gree V1 & V2
            gv1 = create_cipher(1, tok)
            pk1, _ = gv1.encrypt({"idx": idx})
            assert gv1.decrypt(pk1) == {"idx": idx}
            gv2 = create_cipher(2, tok)
            pk2, tg2 = gv2.encrypt({"idx": idx})
            assert gv2.decrypt(pk2, tg2) == {"idx": idx}

            # Midea V2 & V3
            m2 = encode_v2_packet(123456, payload)
            assert decode_v2_packet(m2) == payload
            m3 = encode_v3_encrypted(idx & 0xFFFF, payload, tok)
            pt_t, pt_b = decode_v3_packet(m3, tok)
            assert pt_t == V3PacketType.ENCRYPTED_REQUEST and pt_b == payload

            # Broadlink
            bp = pack_packet(0x7540, 0x006A, idx & 0xFFFF, "AA:BB:CC:DD:EE:FF", 0x100 + idx, b"\x01\x02\x03\x04", key=tok)
            bu = unpack_packet(bp, key=tok)
            assert bu.payload[:4] == b"\x01\x02\x03\x04"

            # ZhongHong / Haier / Aqara / TP-Link / SM3+SM4
            zf = zh_build(1, 0x31, 1, 1, b"\x01\x02")
            assert zf[-1] == zh_checksum(zf[:-1])
            lkey_str = tok.hex()
            assert len(uss_aes_key(lkey_str)) == 16
            h_ct = biz_encrypt(idx, b"\xff\xff\x0a\x00\xff", lkey_str)
            h_sn, h_pt = biz_decrypt(h_ct, lkey_str)
            assert h_sn == idx and h_pt == b"\xff\xff\x0a\x00\xff"
            assert destuff_epp(stuff_epp(b"\xff\xff\x01\xff\x02")) == b"\xff\xff\x01\xff\x02"
            assert len(aqara_lan_key("1234567890abcdef", "abcdef1234567890")) == 32
            assert xor_decrypt(xor_encrypt(payload)) == payload
            assert unpack_tcp_frame(pack_tcp_frame(payload)) == payload
            assert len(klap_auth_hash("user", "pass")) == 32
            assert sm3_hex(b"abc").startswith("66c7f0f462eeedd9")
            assert sm4_decrypt_b64(sm4_encrypt_b64(msg, lkey_str[:16]), lkey_str[:16]) == msg

            # Annex-B / RTP / SmartCamera (ensure NALU1 doesn't end in 0x00 before 0x000001, matching H.264 RBSP trailing bit)
            nalu1 = b"\x67\x42\x00\x1e" + rng.randbytes(8) + b"\x80"
            nalu2 = b"\x65" + rng.randbytes(40) + b"\x80"
            nalus = split_annexb_nalus(b"\x00\x00\x00\x01" + nalu1 + b"\x00\x00\x01" + nalu2)
            assert nalus == [nalu1, nalu2]
            fr = AnnexBFramer()
            assert fr.push(b"\x00\x00\x00\x01" + nalu1 + b"\x00\x00\x01") == [nalu1]
            assert fr.flush() == []
            assert len(packetize_h264_rtp(nalu2 * 50, mtu=100)) >= 2
            jpeg_plain = b"\xff\xd8\xff\xe0" + rng.randbytes(64)
            assert decrypt_smartcamera_image(jpeg_plain, ssec, b"\x00" * 16) == jpeg_plain

        if idx % 100 == 0:
            # Verify derive_session_key & Mesh KDFs
            assert len(derive_session_key(tok, rng.randbytes(16), rng.randbytes(16), version="3.4")) == 16
            nid, enc_k, priv_k = protocol_core.k2(tok)
            assert 0 <= nid <= 127 and len(enc_k) == 16 and len(priv_k) == 16
            assert hashlib.sha256  # keep lint happy


def test_jsonwire_orjson_preserves_ensure_ascii_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    """With ``orjson`` present, non-ASCII payloads still escape cleanly unless ``ensure_ascii=False``."""
    import json
    from types import SimpleNamespace

    from unihome.net import jsonwire

    calls: list[int] = []

    def _stub_dumps(obj: Any, *, option: int = 0) -> bytes:
        calls.append(option)
        return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, sort_keys=bool(option & 1)).encode("utf-8")

    monkeypatch.setattr(jsonwire, "_orjson", SimpleNamespace(dumps=_stub_dumps, OPT_SORT_KEYS=1))

    # Default (ensure_ascii=True): non-ASCII must escape to \uXXXX, matching stdlib json.
    assert jsonwire.dumps_compact([1, "é"]) == '[1,"\\u00e9"]'
    assert jsonwire.dumps_bytes({"é": "中"}) == b'{"\\u00e9":"\\u4e2d"}'
    assert jsonwire.dumps_bytes({"b": 1, "a": "é"}, sort_keys=True) == b'{"a":"\\u00e9","b":1}'
    assert jsonwire.dumps_compact({"é": 1}, allow_nan=False) == '{"\\u00e9":1}'

    # Explicit ensure_ascii=False uses orjson UTF-8 output directly.
    assert jsonwire.dumps_compact([1, "é"], ensure_ascii=False) == '[1,"é"]'
    assert jsonwire.dumps_bytes({"é": "中"}, ensure_ascii=False) == '{"é":"中"}'.encode()

    # Pure ASCII takes the zero-escape orjson fast path directly.
    before = len(calls)
    assert jsonwire.dumps_bytes({"b": 2, "a": 1}, sort_keys=True) == b'{"a":1,"b":2}'
    assert len(calls) == before + 1


def test_wave2a_rust_and_adapter_bugfixes() -> None:
    from unihome.ble import ad as ble_ad
    from unihome.ble.adapter import BleAdapter, BleKeyInfo, CachedKeyProvider
    from unihome.core.bus import EventBus
    from unihome.transports.cloud.rc4 import RC4

    native = get_native_core()
    assert not hasattr(native, "lan_udp_exchange")
    assert not hasattr(native, "compute_month_bill_json")
    assert not hasattr(native.CatalogEngine, "get_xg3_device_bytes")

    # 1. BleMeshEngine: proxy_id==0 does not insert phantom proxy; clear_mibeacon_keys unpins; reset clears keys.
    eng = native.BleMeshEngine(256)
    mac = "A4:C1:38:22:33:44"
    mac_u64 = 0xA4C138223344
    bkey = bytes(range(1, 17))
    assert eng.register_mibeacon_key(mac_u64, bkey, 8) is True
    assert eng.stats()["pinned_devices"] == 1

    f1 = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=1, ext_cnt=0, mac=mac,
        objects=b"\x04\x10\x02\xe8\x00", bindkey=bkey,
    )
    res = eng.ingest_mibeacon_fast(0, f1, 0, -60, 1000)
    assert res is not None and res[0] == 1
    assert eng.proxy_rssi_map(mac_u64) == []

    # seed_mibeacon_v4_state on already-seeded key preserves auth_payloads/cnt_mask.
    f2 = mibeacon.build_frame(
        version=5, product_id=0x055B, frame_cnt=2, ext_cnt=0, mac=mac,
        objects=b"\x04\x10\x02\xe9\x00", bindkey=bkey,
    )
    eng.seed_mibeacon_v4_state(mac_u64, 2, 1100, mibeacon.parse_frame(f2).payload)
    dup_f1 = eng.ingest_mibeacon_fast(1, f1, 0, -62, 1200)
    assert dup_f1 is not None and dup_f1[0] == 0

    eng.clear_mibeacon_keys()
    assert eng.stats()["pinned_devices"] == 0
    assert eng.register_mibeacon_key(mac_u64, bkey, 8) is True
    eng.reset()
    assert eng.ingest_mibeacon_fast(1, f1, 0, -60, 1300) is None

    # 2. decrypt_mibeacon_v2_ctr bounds check.
    with pytest.raises(ValueError):
        native.decrypt_mibeacon_v2_ctr(bkey, b"\x00" * 13, b"\x00" * (65535 * 16 + 1))

    # 3. decode_esphome_raw_advs tracked_u64s pre-filter.
    tracked_mac = "11:22:33:44:55:66"
    noise_mac = "AA:BB:CC:DD:EE:FF"
    payload = ble_ad.build_esphome_raw_advs([
        (tracked_mac, -65, b""),
        (noise_mac, -55, ble_ad.build_ad_structure(0xFF, b"\x4c\x00\x02\x15")),
    ])
    filtered = native.decode_esphome_raw_advs(payload, True, {int(tracked_mac.replace(":", ""), 16)})
    assert len(filtered) == 1 and filtered[0][0] == int(tracked_mac.replace(":", ""), 16)

    # 4. BleAdapter upgrades stale ble_... DID on ingest_mibeacon_fast path.
    bus = EventBus()
    prov = CachedKeyProvider([BleKeyInfo(mac=mac, bindkey=bkey, did="", model="lywsd03mmc")])
    adapter = BleAdapter(bus, prov)
    seen_dids: list[str] = []
    bus.subscribe("prop", lambda pv: seen_dids.append(pv.key.did))
    assert adapter.ingest_mibeacon(f1, -60, source_node="proxy1") == 1
    assert seen_dids == ["ble_a4c138223344"]
    prov.replace([BleKeyInfo(mac=mac, bindkey=bkey, did="blt.3.upgraded", model="lywsd03mmc")])
    seen_dids.clear()
    assert adapter.ingest_mibeacon(f2, -58, source_node="proxy1") == 1
    assert seen_dids == ["blt.3.upgraded"]

    # 5. RC4 stateful multi-chunk streaming parity + bytearray FFI compatibility.
    r_stream = RC4(bytearray(b"stream-key-123"))
    r_stream.drop(1024)
    c1 = r_stream.crypt(bytearray(b"hello "))
    c2 = r_stream.crypt(bytearray(b"world!"))
    assert c1 + c2 == native.rc4_drop(bytearray(b"stream-key-123"), 1024, bytearray(b"hello world!"))

    # 6. Bytearray accepted across ble/crypto/annexb FFI boundaries; 12-byte legacy key never unlocks v5.
    assert native.has_relevant_ble_ad(bytearray(b"\x02\x01\x06\x04\x16\x95\xfe\x01")) is True
    assert native.aes_ecb(bytearray(16), bytearray(16)) == native.aes_ecb(bytes(16), bytes(16))
    assert native.split_annexb_nalus(bytearray(b"\x00\x00\x00\x01\x67\x42")) == [b"\x67\x42"]
    assert isinstance(native.decrypt_mibeacon_v2_ctr(bytearray(16), bytearray(13), bytearray(b"abc")), bytes)

    assert native.MeshPduCodec(b"\x11" * 16, b"\x22" * 16, 0, 1) is not None
    assert hasattr(native, "MeshRuntimeCore")  # mesh-runtime enabled in v0.6.22 for proximity/mibeacon fast paths

    legacy12 = b"\x33" * 12
    eng2 = native.BleMeshEngine(64)
    assert eng2.register_mibeacon_key(mac_u64, legacy12, 8) is True
    # ingest_mibeacon_fast returns None for 12-byte legacy token on v5 frames (no 16B expansion mismatch).
    assert eng2.ingest_mibeacon_fast(1, f1, 0, -60, 1000) is None
    # Registering 16-byte key overwrites legacy flag cleanly.
    assert eng2.register_mibeacon_key(mac_u64, bkey, 8) is True
    res_16 = eng2.ingest_mibeacon_fast(1, f1, 0, -60, 1000)
    assert res_16 is not None and res_16[0] == 1


def test_r3_rc4_concurrent_gil_release_and_drop_bounds() -> None:
    """R3[11] & R3[66]: shared Rc4Cipher never AB-BA deadlocks across GIL release, and drop_bytes is bounded."""
    import threading

    native = get_native_core()
    cipher = native.Rc4Cipher(b"secret-key-12345")
    errors: list[BaseException] = []
    stop = threading.Event()

    def _worker_large() -> None:
        try:
            buf = b"A" * 16384  # >= GIL_RELEASE_MIN_BYTES (4096)
            for _ in range(150):
                if stop.is_set():
                    return
                out = cipher.crypt(buf)
                assert len(out) == len(buf)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)
            stop.set()

    def _worker_small() -> None:
        try:
            buf = b"B" * 16  # < 4096 (GIL held)
            for _ in range(300):
                if stop.is_set():
                    return
                out = cipher.crypt(buf)
                assert len(out) == len(buf)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)
            stop.set()

    def _worker_drop() -> None:
        try:
            for i in range(100):
                if stop.is_set():
                    return
                cipher.drop(4096 if i % 2 == 0 else 64)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)
            stop.set()

    threads = [
        threading.Thread(target=_worker_large, daemon=True),
        threading.Thread(target=_worker_small, daemon=True),
        threading.Thread(target=_worker_drop, daemon=True),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)
        assert not t.is_alive(), "Rc4Cipher AB-BA deadlock detected"
    assert not errors

    # R3[66]: drop_bytes bounds & chunked stateful drop parity (including GIL-release size >= 4096).
    max_drop = 1_048_576
    for bad in (max_drop + 1, 2**63 - 1):
        with pytest.raises(ValueError):
            native.rc4_drop(b"k", bad, b"x")
        with pytest.raises(ValueError):
            native.Rc4Cipher(b"k").drop(bad)

    c_state = native.Rc4Cipher(b"parity-key")
    c_state.drop(0)
    c_state.drop(4096)
    c_state.drop(max_drop)
    # Advancing by 4096 then max_drop: verify chunked drop matches two sequential rc4_drop calls vs single stream.
    c_ref = native.Rc4Cipher(b"parity-key")
    _ = c_ref.crypt(b"\x00" * 4096)
    _ = c_ref.crypt(b"\x00" * max_drop)
    assert c_state.crypt(b"payload") == c_ref.crypt(b"payload")

    c_cap = native.Rc4Cipher(b"parity-key")
    c_cap.drop(max_drop)
    assert c_cap.crypt(b"payload") == native.rc4_drop(b"parity-key", max_drop, b"payload")


def test_r3_link_encode_frame_byteslike_views() -> None:
    """R3[96]: link_encode_frame uses BytesLike for bytes/bytearray/memoryview and rejects non-byte views."""
    native = get_native_core()
    expected = native.link_encode_frame(1, 0, b"abcd", True)

    assert native.link_encode_frame(1, 0, bytearray(b"abcd"), True) == expected
    assert native.link_encode_frame(1, 0, memoryview(b"abcd"), True) == expected
    assert native.link_encode_frame(1, 0, memoryview(b"abcd").cast("B", shape=(2, 2)), True) == expected
    assert native.link_encode_frame(1, 0, memoryview(b"aXbXcXdX")[::2], True) == expected
    assert native.link_encode_frame(1, 0, {"k": memoryview(b"abcd")}, True) == native.link_encode_frame(
        1, 0, {"k": b"abcd"}, True
    )

    for bad_view in (
        memoryview(b"\x01\x00\x02\x00").cast("H"),
        memoryview(b"abcd").cast("H"),
        memoryview(b"\xff\x01").cast("b"),
    ):
        with pytest.raises(TypeError):
            native.link_encode_frame(1, 0, bad_view, True)
