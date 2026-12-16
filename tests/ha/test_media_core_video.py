"""Tests for P1-7 Rust media-core convergence in video/g2h.py, go2rtc.py, and xiaomi.py."""
from __future__ import annotations

import asyncio
import base64
import gzip
from types import SimpleNamespace
from typing import Any

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
import pytest

from custom_components.unihome.video import g2h as g2h_mod, go2rtc as go2rtc_mod, xiaomi as xiaomi_mod


def _make_synthetic_g2h_elf() -> bytes:
    buf = bytearray(b"\x7fELF\x01\x01\x01" + b"\x00" * 8192)
    task_blob = b"gpio_task\x00\x00\x00miio_task\x00\x00\x00aiot_task\x00"
    buf[0x1200 : 0x1200 + len(task_blob)] = task_blob
    ir_off = 0x1800
    buf[ir_off : ir_off + 6] = b"\x13\x48\x38\xb5\x78\x44"
    buf[ir_off + 0x34 : ir_off + 0x34 + 8] = b"\x20\x46\x01\x21\xbd\xe8\x38\x40"
    return bytes(buf)


def test_g2h_native_and_fallback_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _make_synthetic_g2h_elf()
    b64_gz = base64.b64encode(gzip.compress(raw)).decode()

    # Native path
    off_nat = g2h_mod.find_g2h_patch_offsets(raw)
    bin_nat, meta_nat = g2h_mod.patch_g2h_camera_binary(raw)
    gz_nat = g2h_mod._analyze_g2h_gz_b64(b64_gz)
    cmd_nat = g2h_mod.build_g2h_busybox_patch_cmd(
        off_nat["task_offset"], off_nat["irled_offset"], expected_md5=meta_nat["patched_md5"]
    )
    sub_nat = g2h_mod.infer_rtsp_sub_path("/Streaming/Channels/101?transportmode=unicast")
    ez_nat = g2h_mod.ezviz_fallback_path("/Streaming/Channels/101")

    # Python fallback path when native core is absent
    monkeypatch.setattr(g2h_mod, "_native_core", lambda: None)
    off_py = g2h_mod.find_g2h_patch_offsets(raw)
    bin_py, meta_py = g2h_mod.patch_g2h_camera_binary(raw)
    gz_py = g2h_mod._analyze_g2h_gz_b64(b64_gz)
    cmd_py = g2h_mod.build_g2h_busybox_patch_cmd(
        off_py["task_offset"], off_py["irled_offset"], expected_md5=meta_py["patched_md5"]
    )
    sub_py = g2h_mod.infer_rtsp_sub_path("/Streaming/Channels/101?transportmode=unicast")
    ez_py = g2h_mod.ezviz_fallback_path("/Streaming/Channels/101")

    assert off_nat == off_py
    assert bin_nat == bin_py
    assert meta_nat == meta_py
    assert gz_nat == gz_py
    assert cmd_nat == cmd_py
    assert sub_nat == sub_py == "/Streaming/Channels/102?transportmode=unicast"
    assert ez_nat == ez_py == "/h264/ch1/main/av_stream"

    with pytest.raises(ValueError):
        g2h_mod.build_g2h_busybox_patch_cmd(-1, 100)


async def test_g2h_rtsp_probe_uses_native_rtsp_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    reqs: list[str] = []

    async def _fake_send(_host: str, _port: int, raw_req: bytes, _timeout: float) -> str:
        txt = raw_req.decode()
        reqs.append(txt)
        if "Authorization:" not in txt:
            return (
                "RTSP/1.0 401 Unauthorized\r\n"
                "CSeq: 1\r\n"
                'WWW-Authenticate: Digest realm="CamRealm", nonce="n1", qop="auth"\r\n'
                "Server: UniHomeTest\r\n\r\n"
            )
        return (
            "RTSP/1.0 200 OK\r\n"
            "CSeq: 2\r\n"
            "Server: UniHomeTest\r\n\r\n"
            "v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=rtpmap:8 PCMA/8000\r\n"
        )

    monkeypatch.setattr(g2h_mod, "_send_rtsp_once", _fake_send)
    res = await g2h_mod.async_probe_rtsp("rtsp://admin:pw123@10.0.0.10:554/14")
    assert res["ok"] is True
    assert res["status"] == 200
    assert res["server"] == "UniHomeTest"
    assert res["codecs"] == ["H264", "PCMA"]
    assert len(reqs) == 2
    assert 'qop=auth, nc=00000001, cnonce="unihome01"' in reqs[1]


def test_go2rtc_media_core_helpers_and_direct_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP
    from webrtc_models import RTCIceCandidateInit

    assert go2rtc_mod.EVENT_HOMEASSISTANT_STOP == EVENT_HOMEASSISTANT_STOP
    assert go2rtc_mod.RTCIceCandidateInit is RTCIceCandidateInit

    dirty = "rtsp://admin:topsecret@192.168.1.10:554/stream1?token=abc&password=xyz"
    scrubbed_nat = go2rtc_mod.scrub_media_url(dirty)
    assert "topsecret" not in scrubbed_nat
    assert "abc" not in scrubbed_nat
    assert "xyz" not in scrubbed_nat

    assert go2rtc_mod._is_blocked_webrtc_ip("198.18.0.1") is True
    assert go2rtc_mod._is_blocked_webrtc_ip("fdfe:dcba:9876::1") is True
    assert go2rtc_mod._is_blocked_webrtc_ip("10.8.0.5", frozenset({"10.8.0.5"})) is True
    assert go2rtc_mod._is_blocked_webrtc_ip("192.168.1.20") is False

    # Fallback parity
    monkeypatch.setattr(go2rtc_mod, "_native_core", lambda: None)
    assert go2rtc_mod.scrub_media_url(dirty) == scrubbed_nat
    assert go2rtc_mod._is_blocked_webrtc_ip("198.18.0.1") is True
    assert go2rtc_mod._is_blocked_webrtc_ip("192.168.1.20") is False


async def test_go2rtc_provider_uses_webrtc_analyze_sdp_and_filter_sort() -> None:
    registered: dict[str, list[str]] = {}
    sent: list[Any] = []

    class _MockWsClient:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._cb = None

        def subscribe(self, cb: Any) -> None:
            self._cb = cb

        async def send(self, _msg: Any) -> None:
            assert self._cb is not None
            self._cb(go2rtc_mod._FallbackWebRTCAnswer("v=0\r\n"))
            self._cb(go2rtc_mod._FallbackWebRTCCandidate("candidate:1 1 udp 2 198.18.0.1 9 typ host"))
            self._cb(go2rtc_mod._FallbackWebRTCCandidate("candidate:2 1 udp 2 192.168.1.99 28555 typ host"))
            self._cb(go2rtc_mod._FallbackWebRTCCandidate("candidate:3 1 udp 2 192.168.1.20 28555 typ host"))
            self._cb(go2rtc_mod._FallbackWebRTCCandidate("candidate:4 1 udp 2 127.0.0.1 28555 typ host"))

        async def close(self) -> None:
            pass

    sup = SimpleNamespace(
        _ffmpeg="/usr/bin/ffmpeg",
        _registered_streams={},
        _blocked_webrtc_ips=frozenset(),
        _preferred_webrtc_ips=("192.168.1.20",),
        acquire_stream_ref=lambda: None,
        release_stream_ref=lambda: None,
        ensure_started=lambda: asyncio.sleep(0, result=(object(), "http://localhost")),
        async_has_ffmpeg=lambda: asyncio.sleep(0, result=True),
        async_set_stream=lambda sid, srcs: asyncio.sleep(0, result=registered.__setitem__(sid, list(srcs))),
        async_delete_stream=lambda sid: asyncio.sleep(0, result=registered.pop(sid, None)),
    )

    orig_get_ws = go2rtc_mod._get_ws_primitives
    try:
        go2rtc_mod._get_ws_primitives = lambda: (  # type: ignore[assignment]
            _MockWsClient,
            go2rtc_mod._FallbackWebRTCAnswer,
            go2rtc_mod._FallbackWebRTCCandidate,
            go2rtc_mod._FallbackWebRTCOffer,
            go2rtc_mod._FallbackWsError,
        )
        prov = go2rtc_mod.UniHomeWebRTCProvider(
            SimpleNamespace(data={}, async_create_task=asyncio.create_task, bus=None),  # type: ignore[arg-type]
            sup,  # type: ignore[arg-type]
            resolve_stream=lambda _cam: asyncio.sleep(0, result=["rtsp://192.168.1.50:554/14"]),
            on_close=lambda _cam: asyncio.sleep(0),
            get_stream_codecs=lambda _cam: ("HEVC",),
        )
        cam = SimpleNamespace(
            entity_id="camera.test_hevc",
            async_get_webrtc_client_configuration=lambda: SimpleNamespace(
                configuration=SimpleNamespace(ice_servers=[])
            ),
        )
        await prov.async_handle_async_webrtc_offer(
            cam,  # type: ignore[arg-type]
            "v=0\r\nm=video 9\r\nm=audio 9\r\n",
            "sess_media",
            sent.append,
        )
        await asyncio.sleep(0.08)
    finally:
        go2rtc_mod._get_ws_primitives = orig_get_ws

    reg = registered["camera.test_hevc"]
    assert any("#video=h264" in src for src in reg)
    assert any("#audio=opus" in src for src in reg)
    cands = [m.candidate.candidate for m in sent if hasattr(m, "candidate")]
    assert len(cands) == 3
    assert "127.0.0.1" in cands[0]
    assert "192.168.1.20" in cands[1]
    assert "192.168.1.99" in cands[2]


def test_xiaomi_x25519_native_keypair_and_shared_secret() -> None:
    pub1_hex, priv1_hex = xiaomi_mod.generate_x25519_keypair_hex()
    pub2_hex, priv2_hex = xiaomi_mod.generate_x25519_keypair_hex()
    assert len(bytes.fromhex(pub1_hex)) == 32
    assert len(bytes.fromhex(priv1_hex)) == 32

    s1 = xiaomi_mod.derive_x25519_shared_secret_hex(priv1_hex, pub2_hex)
    s2 = xiaomi_mod.derive_x25519_shared_secret_hex(priv2_hex, pub1_hex)
    assert s1 == s2
    assert len(bytes.fromhex(s1)) == 32

    # Cross-check against cryptography X25519 implementation.
    crypto_shared = (
        X25519PrivateKey.from_private_bytes(bytes.fromhex(priv1_hex))
        .exchange(X25519PublicKey.from_public_bytes(bytes.fromhex(pub2_hex)))
        .hex()
    )
    assert s1 == crypto_shared
