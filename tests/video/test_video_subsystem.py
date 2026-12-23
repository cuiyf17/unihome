# ruff: noqa: E402, F401, F811, F821, F822
"""Unit tests for the zero-idle-overhead WebRTC video subsystem."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import hashlib

from custom_components.unihome.camera import UniHomeCamera
from custom_components.unihome.const import DEFAULT_OPTIONS, LIVE_KEYS
from custom_components.unihome.diagnostics import redact
from custom_components.unihome.video import (
    Go2RtcSupervisor,
    UniHomeWebRTCProvider,
    VideoManager,
    async_probe_rtsp,
    build_g2h_busybox_patch_cmd,
    build_xiaomi_p2p_url,
    discover_local_video_candidates,
    generate_x25519_keypair_hex,
    normalize_video_options,
    patch_g2h_camera_binary,
    redact_video_options,
)
from custom_components.unihome.video.g2h import async_fetch_aqara_pro_rtsp_urls, clean_camera_name
from unihome.core.entities import Platform, build_entities
from unihome.core.spec import parse_spec
from unihome.core.types import DeviceInfo
from unihome.transports.cloud import LegacyApi, LegacyAuth, MemoryTokenStore
from unihome.transports.cloud.regions import CloudEndpoints
_load_split_part('_test_video_subsystem_part_1', globals())
_load_split_part('_test_video_subsystem_part_2', globals())
_load_split_part('_test_video_subsystem_part_3', globals())
_load_split_part('_test_video_subsystem_part_4', globals())


def test_panel_summary_deduplicates_mac_less_hap_mdns_g2h_against_saved_mac_sources(monkeypatch):
    entries = [
        SimpleNamespace(
            domain="aqara_gateway",
            entry_id="aq_corridor",
            source="user",
            disabled_by="user",
            title="Camera-Hub-G2H",
            data={"host": "10.0.0.47"},
            options={},
        ),
        SimpleNamespace(
            domain="aqara_gateway",
            entry_id="aq_living",
            source="user",
            disabled_by="user",
            title="Camera-Hub-G2H-F30A",
            data={},
            options={},
        ),
    ]
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_aa_bb_cc_c8_ef_c0": {
                    "id": "g2h_aa_bb_cc_c8_ef_c0",
                    "kind": "g2h_ram",
                    "name": "走廊摄像头",
                    "room": "走廊",
                    "brand": "Aqara",
                    "model": "lumi.camera.gwagl02",
                    "host": "10.0.0.47",
                    "port": 554,
                    "path": "/14",
                    "mac": "AA:BB:CC:C8:EF:C0",
                    "enabled": True,
                },
                "g2h_aa_bb_cc_c8_f3_0a": {
                    "id": "g2h_aa_bb_cc_c8_f3_0a",
                    "kind": "g2h_ram",
                    "name": "客厅摄像头",
                    "room": "客厅",
                    "brand": "Aqara",
                    "model": "lumi.camera.gwagl02",
                    "host": "10.0.0.76",
                    "port": 554,
                    "path": "/14",
                    "mac": "AA:BB:CC:C8:F3:0A",
                    "enabled": True,
                },
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set(), hub=SimpleNamespace(devices={}))
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(async_entries=lambda: entries),
    )
    mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    mgr._scan_done = True
    mgr._direct_entities["g2h_aa_bb_cc_c8_ef_c0"] = SimpleNamespace(entity_id="camera.corridor_cam")
    mgr._direct_entities["g2h_aa_bb_cc_c8_f3_0a"] = SimpleNamespace(entity_id="camera.living_cam")
    mgr._mdns_cache = [
        {
            "id": "g2h_10_0_0_47",
            "kind": "g2h_ram",
            "name": "Aqara G2H (EFC0)",
            "brand": "Aqara",
            "model": "lumi.camera.gwagl02",
            "host": "10.0.0.47",
            "port": 554,
            "path": "/14",
            "mac": "",
            "telnet_open": True,
            "rtsp_open": False,
        },
        {
            "id": "g2h_10_0_0_76",
            "kind": "g2h_ram",
            "name": "Aqara G2H (F30A)",
            "brand": "Aqara",
            "model": "lumi.camera.gwagl02",
            "host": "10.0.0.76",
            "port": 554,
            "path": "/14",
            "mac": "",
            "telnet_open": False,
            "rtsp_open": False,
        },
    ]

    monkeypatch.setattr(mgr.xiaomi, "async_status", lambda: asyncio.sleep(0, result={"ready": False, "source": None}))
    monkeypatch.setattr(
        "custom_components.unihome.video.manager.async_probe_host_ports",
        lambda host, _ports, timeout=0.65: asyncio.sleep(0, result={23, 554} if host == "10.0.0.47" else set()),
    )

    summary = asyncio.run(mgr.async_build_panel_summary())
    sources = summary["sources"]
    assert len(sources) == 2
    by_id = {r["id"]: r for r in sources}
    assert set(by_id) == {"g2h_aa_bb_cc_c8_ef_c0", "g2h_aa_bb_cc_c8_f3_0a"}
    assert by_id["g2h_aa_bb_cc_c8_ef_c0"]["entity_id"] == "camera.corridor_cam"
    assert by_id["g2h_aa_bb_cc_c8_ef_c0"]["telnet_open"] is True
    assert by_id["g2h_aa_bb_cc_c8_ef_c0"]["rtsp_open"] is True
    assert by_id["g2h_aa_bb_cc_c8_f3_0a"]["name"] == "客厅摄像头"
    assert by_id["g2h_aa_bb_cc_c8_f3_0a"]["room"] == "客厅"
    assert by_id["g2h_aa_bb_cc_c8_f3_0a"]["entity_id"] == "camera.living_cam"
    assert all(r["configured"] is True and r["enabled"] is True for r in sources)


def test_xiaomi_smartcamera_aes_encrypted_event_still_and_refresh_action(monkeypatch):
    import base64
    from cryptography.hazmat.primitives import padding as sym_padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from custom_components.unihome.video.xiaomi import XiaomiVideoAuth

    ssecurity_raw = b"0123456789abcdef"
    ssecurity_b64 = base64.b64encode(ssecurity_raw).decode("ascii")
    jpeg_plain = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01FAKE_CAT_EYE_JPEG\xff\xd9"
    req_log: list[tuple[str, str, str | None, dict[str, Any]]] = []

    class _FakeAuth:
        async def session_token(self):
            return {"user_id": "1001", "ssecurity": ssecurity_b64, "service_token": "svc_tok"}

    class _FakeApi:
        auth = _FakeAuth()

        async def request_base(
            self,
            path: str,
            payload: dict[str, Any],
            *,
            base_url: str | None = None,
            plain_headers: bool = False,
            method: str = "POST",
            raw_bytes: bool = False,
            extra_params=None,
        ):
            req_log.append((method, path, base_url, dict(payload)))
            if path == "/common/app/get/eventlist":
                assert method == "GET"
                assert base_url == "https://business.smartcamera.api.io.mi.com"
                return {
                    "code": 0,
                    "data": {
                        "thirdPartPlayUnits": [
                            {
                                "createTime": 1760000000000,
                                "fileId": "file_abc",
                                "imgStoreId": "sto_xyz",
                            }
                        ]
                    },
                }
            if path == "/miot/camera/app/v1/img":
                assert method == "GET"
                assert raw_bytes is True
                assert base_url == "https://processor.smartcamera.api.io.mi.com"
                assert extra_params == {"yetAnotherServiceToken": "svc_tok"}
                iv = base64.b64decode(payload["segmentIv"])
                padder = sym_padding.PKCS7(128).padder()
                padded = padder.update(jpeg_plain) + padder.finalize()
                enc = Cipher(algorithms.AES(ssecurity_raw), modes.CBC(iv)).encryptor()
                return enc.update(padded) + enc.finalize()
            raise AssertionError(f"unexpected path {path}")

    async def _run():
        xv = XiaomiVideoAuth(None, None)
        xv._api = _FakeApi()
        xv._loaded = True
        img = await xv.async_get_cloud_event_still("397000173", "loock.cateye.v02")
        assert img == jpeg_plain
        assert len(req_log) == 2

        # Second cached call skips network.
        img2 = await xv.async_get_cloud_event_still("397000173", "loock.cateye.v02")
        assert img2 == jpeg_plain
        assert len(req_log) == 2

        # VideoManager refresh_still clears cache and fetches image via HA camera component.
        opts = {"video": {"enabled": True, "sources": {}, "lock_cameras": {}}}
        rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
        hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c))
        mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
        mgr.xiaomi = xv

        async def _fake_get_img(_h, eid, timeout=8):
            assert eid == "camera.ke_ting_zhi_neng_mao_yan"
            return SimpleNamespace(content=await xv.async_get_cloud_event_still("397000173", "loock.cateye.v02"))

        import homeassistant.components.camera as ha_cam
        monkeypatch.setattr(ha_cam, "async_get_image", _fake_get_img, raising=False)
        res = await mgr.async_handle_ws_action("refresh_still", {"config": {"entity_id": "camera.ke_ting_zhi_neng_mao_yan"}})
        assert res["ok"] is True
        assert res["has_image"] is True
        assert len(req_log) == 4

        import voluptuous as vol
        from custom_components.unihome.ws.ecosystems import ws_ecosystem_action

        raw_schema = getattr(ws_ecosystem_action, "_ws_schema", None)
        if isinstance(raw_schema, dict):
            validated = vol.Schema(raw_schema)({
                "type": "unihome/ecosystem_action",
                "protocol": "video",
                "action": "refresh_still",
                "config": {"entity_id": "camera.ke_ting_zhi_neng_mao_yan"},
            })
            assert validated["action"] == "refresh_still"

    asyncio.run(_run())


def test_go2rtc_read_frame_jpeg_reassembles_multichunk_stream_and_rejects_truncated_jpeg(monkeypatch):
    import os
    import tempfile
    import aiohttp
    from aiohttp import web
    import custom_components.unihome.video.go2rtc as go2rtc_mod
    from custom_components.unihome.video.go2rtc import Go2RtcSupervisor

    full_jpeg = b"\xff\xd8" + (b"\x44" * 96000) + b"\xff\xd9"
    trunc_jpeg = b"\xff\xd8" + (b"\x44" * 96000)
    oversize_jpeg = b"\xff\xd8" + (b"\x44" * 40000) + b"\xff\xd9"
    modes = {"full": full_jpeg, "trunc": trunc_jpeg, "oversize": oversize_jpeg}

    async def _run():
        async def _handler(request):
            src = request.query.get("src", "full")
            payload = modes[src]
            resp = web.StreamResponse(status=200, headers={"Content-Type": "image/jpeg"})
            await resp.prepare(request)
            for idx in range(0, len(payload), 8192):
                await resp.write(payload[idx : idx + 8192])
                await asyncio.sleep(0.001)
            await resp.write_eof()
            return resp

        app = web.Application()
        app.router.add_get("/api/frame.jpeg", _handler)
        runner = web.AppRunner(app)
        await runner.setup()
        with tempfile.TemporaryDirectory(prefix="g2r_", dir="/tmp") as tmpdir:
            sock_path = os.path.join(tmpdir, "g.sock")
            site = web.UnixSite(runner, sock_path)
            await site.start()
            sup = Go2RtcSupervisor(None)
            try:
                async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=sock_path)) as sess:
                    got_full = await sup._read_frame_jpeg(sess, "http://localhost", "full")
                    assert got_full == full_jpeg
                    assert got_full.startswith(b"\xff\xd8") and got_full.endswith(b"\xff\xd9")

                    got_trunc = await sup._read_frame_jpeg(sess, "http://localhost", "trunc")
                    assert got_trunc is None

                    monkeypatch.setattr(go2rtc_mod, "_SNAPSHOT_MAX_BYTES", 32768)
                    got_over = await sup._read_frame_jpeg(sess, "http://localhost", "oversize")
                    assert got_over is None
            finally:
                await runner.cleanup()

    asyncio.run(_run())


def test_direct_rtsp_camera_flips_offline_on_dial_fail_and_recovers(monkeypatch):
    from custom_components.unihome.video import manager as vm_mod

    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "onvif_cam": {
                    "id": "onvif_cam",
                    "kind": "rtsp",
                    "name": "厨房摄像头",
                    "room": "厨房",
                    "brand": "TP-Link",
                    "model": "TL-IPC55AE",
                    "host": "192.168.1.143",
                    "port": 554,
                    "path": "/stream1",
                    "sub_path": "/stream2",
                    "mac": "68:77:24:83:2f:d9",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    pushed: list[tuple[str, Any]] = []
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        _panel_subs=[object()],
        _has_panel_subs=lambda: True,
        panel_push=lambda ev, data: pushed.append((ev, data)),
    )
    mgr = VideoManager(SimpleNamespace(data={}), SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    cam = SimpleNamespace(
        source_id="onvif_cam",
        entity_id="camera.chu_fang_she_xiang_tou",
        stream_source=lambda: asyncio.sleep(0, result="rtsp://192.168.1.143:554/stream1"),
    )

    # Initial unprobed RTSP state reports optimistic online=True.
    rows0 = mgr.collect_panel_device_rows(allow_recheck=False)
    assert rows0[0]["online"] is True
    assert rows0[0]["paths"][0]["available"] is True

    # Dial failure during stream resolve marks the camera offline and pushes live delta.
    monkeypatch.setattr(vm_mod, "async_probe_rtsp", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": False, "status": 0}))

    async def _run() -> None:
        urls = await mgr.async_resolve_live_stream(cam, "")
        assert urls == [
            "rtsp://192.168.1.143:554/stream1",
            "rtsp://192.168.1.143:554/stream2",
        ]

    asyncio.run(_run())
    rows1 = mgr.collect_panel_device_rows(allow_recheck=False)
    assert rows1[0]["online"] is False
    assert rows1[0]["paths"][0]["available"] is False
    assert pushed[-1][0] == "device" and pushed[-1][1]["online"] is False

    # Recovering port :554 flips the camera back to online=True and pushes again.
    mgr._record_host_ports("192.168.1.143", {554}, replace_ports=(554,))
    rows2 = mgr.collect_panel_device_rows(allow_recheck=False)
    assert rows2[0]["online"] is True
    assert rows2[0]["paths"][0]["available"] is True
    assert pushed[-1][0] == "device" and pushed[-1][1]["online"] is True


def test_reconcile_saved_sources_updates_mac_matched_rtsp_dhcp_ip():
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "onvif_68_77_24_83_2f_d9": {
                    "id": "onvif_68_77_24_83_2f_d9",
                    "kind": "rtsp",
                    "name": "厨房摄像头",
                    "brand": "TP-Link",
                    "model": "TL-IPC55AE",
                    "host": "192.168.1.143",
                    "port": 554,
                    "path": "/stream1",
                    "mac": "68:77:24:83:2f:d9",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    saved: list[dict[str, Any]] = []
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
    )
    mgr = VideoManager(SimpleNamespace(data={}), SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    mgr._save_config = lambda cfg: saved.append(cfg)  # type: ignore[method-assign]
    mgr._mdns_cache = [
        {
            "id": "onvif_68_77_24_83_2f_d9",
            "kind": "rtsp",
            "host": "192.168.1.166",
            "port": 554,
            "path": "/stream1",
            "mac": "68:77:24:83:2f:d9",
            "rtsp_open": True,
        }
    ]
    mgr._reconcile_saved_sources()
    assert saved
    assert saved[-1]["sources"]["onvif_68_77_24_83_2f_d9"]["host"] == "192.168.1.166"







