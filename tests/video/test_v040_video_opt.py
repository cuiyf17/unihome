"""Regression tests for v0.4.0 video, WebRTC, go2rtc, battery camera, and still-cache fixes."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import sys
import time
import types
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.unihome.camera import UniHomeCamera, UniHomeDirectCamera
from custom_components.unihome.video import g2h as g2h_mod, go2rtc as go2rtc_mod, manager as vm_mod
from custom_components.unihome.video.go2rtc import (
    Go2RtcSupervisor,
    UniHomeWebRTCProvider,
    _FallbackGo2RtcWsClient,
)
from custom_components.unihome.video.manager import VideoManager
from custom_components.unihome.video.xiaomi import XiaomiVideoAuth, is_battery_p2p_model
from unihome.core.entities import Platform, build_entities
from unihome.core.spec import parse_spec
from unihome.core.types import DeviceInfo
from unihome.transports.cloud import MemoryTokenStore


def _make_camera(entity_id: str = "camera.test_cam") -> Any:
    return SimpleNamespace(
        entity_id=entity_id,
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(
            configuration=SimpleNamespace(ice_servers=[])
        ),
    )


async def test_go2rtc_cold_start_preserves_active_streams_and_hibernate_keeps_yaml(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ensure_started() must not wipe _active_streams; idle hibernate keeps matching go2rtc.yaml; async_stop resets & removes."""
    import aiohttp

    class _FakeProc:
        returncode = None
        stderr = None

        def terminate(self) -> None:
            self.returncode = 0

        async def wait(self) -> int:
            return 0

    class _FakeResp:
        status = 200

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _FakeSession:
        closed = False

        def get(self, *_a: Any, **_kw: Any) -> _FakeResp:
            return _FakeResp()

        async def close(self) -> None:
            self.closed = True

    blocking_calls: list[str] = []
    profile_calls = 0

    async def _spy_run_blocking(_hass: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        blocking_calls.append(getattr(fn, "__name__", str(fn)))
        return fn(*args, **kwargs)

    def _fake_profile() -> tuple[list[str], frozenset[str]]:
        nonlocal profile_calls
        profile_calls += 1
        return ["192.168.1.50"], frozenset()

    monkeypatch.setattr(go2rtc_mod, "run_blocking", _spy_run_blocking)
    monkeypatch.setattr(go2rtc_mod, "_discover_webrtc_network_profile", _fake_profile)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(side_effect=lambda *_a, **_kw: _FakeProc()))
    monkeypatch.setattr(aiohttp, "UnixConnector", lambda **_kw: object())
    monkeypatch.setattr(aiohttp, "ClientSession", lambda **_kw: _FakeSession())

    hass = SimpleNamespace(async_create_task=asyncio.create_task, bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="/usr/bin/go2rtc", ffmpeg_path="")

    # Simulate an inflight stream ref held before cold-start completes.
    sup.acquire_stream_ref()
    assert sup.active_count == 1
    await sup.ensure_started()
    assert sup.active_count == 1
    assert blocking_calls == ["_prepare_go2rtc_spawn"]
    assert profile_calls == 1

    cfg_path = Path(sup._cfg_path or "")
    temp_dir = Path(sup._temp_dir or "")
    assert cfg_path.is_file()
    mtime_before = cfg_path.stat().st_mtime_ns

    # Idle hibernate keeps go2rtc.yaml on disk and next cold-start within 60s reuses network profile cache & yaml bytes.
    sup._active_streams = 0
    await sup._idle_cleanup()
    assert cfg_path.is_file()

    blocking_calls.clear()
    await sup.ensure_started()
    assert blocking_calls == ["_prepare_go2rtc_spawn"]
    assert profile_calls == 1
    assert cfg_path.stat().st_mtime_ns == mtime_before

    # async_stop() resets refs and removes temp dir + yaml.
    sup.acquire_stream_ref()
    await sup.async_stop()
    assert sup.active_count == 0
    assert not temp_dir.exists()


async def test_webrtc_buffers_early_browser_ice_candidates_and_locks_fallback_ws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Early browser candidates buffer up to 32 during inflight offer and flush right after WebRTCOffer; WS connect is locked."""
    sent_msgs: list[Any] = []

    class _FakeWsClient:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._cb = None
            self.closed = False

        def subscribe(self, cb: Any) -> None:
            self._cb = cb

        async def send(self, msg: Any) -> None:
            sent_msgs.append(msg)

        async def close(self) -> None:
            self.closed = True

    class _Offer:
        def __init__(self, sdp: str, ice: Any) -> None:
            self.sdp = sdp
            self.ice = ice

    class _Cand:
        def __init__(self, candidate: str) -> None:
            self.candidate = candidate

    fake_ws_mod = types.ModuleType("go2rtc_client.ws")
    fake_ws_mod.Go2RtcWsClient = _FakeWsClient  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCAnswer = object  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCCandidate = _Cand  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCOffer = _Offer  # type: ignore[attr-defined]
    fake_ws_mod.WsError = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "go2rtc_client", types.ModuleType("go2rtc_client"))
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", fake_ws_mod)

    sup = Go2RtcSupervisor(SimpleNamespace(async_create_task=asyncio.create_task, bus=None), binary_path="")
    sup.ensure_started = AsyncMock(return_value=(object(), "http://localhost"))  # type: ignore[method-assign]
    sup.async_set_stream = AsyncMock()  # type: ignore[method-assign]
    sup.async_delete_stream = AsyncMock()  # type: ignore[method-assign]
    sup.async_has_ffmpeg = AsyncMock(side_effect=AssertionError("should not check ffmpeg when native OPUS matches"))  # type: ignore[method-assign]

    resolve_entered = asyncio.Event()
    release_resolve = asyncio.Event()

    async def _resolve(_cam: Any) -> list[str]:
        resolve_entered.set()
        await release_resolve.wait()
        return ["rtsp://10.0.0.12:554/live"]

    prov = UniHomeWebRTCProvider(
        SimpleNamespace(data={}, async_create_task=asyncio.create_task),
        sup,
        resolve_stream=_resolve,
        on_close=AsyncMock(),
        get_stream_codecs=lambda _c: ("H264", "OPUS"),
    )
    cam = _make_camera("camera.opus_cam")
    offer_sdp = "v=0\r\nm=video 9\r\na=rtpmap:96 H264/90000\r\nm=audio 9\r\na=rtpmap:111 opus/48000/2\r\n"

    offer_task = asyncio.create_task(
        prov.async_handle_async_webrtc_offer(cam, offer_sdp, "sess_early_ice", lambda _m: None)
    )
    await resolve_entered.wait()

    # Send 35 early candidates while offer is inflight; capped at 32.
    for idx in range(35):
        await prov.async_on_webrtc_candidate(
            "sess_early_ice",
            SimpleNamespace(candidate=f"candidate:{idx} 1 udp 1 192.168.1.50 {50000 + idx} typ host"),  # type: ignore[arg-type]
        )
    assert len(prov._inflight_candidates["sess_early_ice"]) == 32

    release_resolve.set()
    await offer_task

    assert isinstance(sent_msgs[0], _Offer)
    assert len(sent_msgs) == 33
    assert all(isinstance(m, _Cand) for m in sent_msgs[1:])
    assert sent_msgs[1].candidate.startswith("candidate:0 ")
    assert sent_msgs[-1].candidate.startswith("candidate:31 ")
    assert "sess_early_ice" not in prov._inflight_candidates
    assert "sess_early_ice" not in prov._inflight_sessions

    # Failure cleans up _inflight_candidates in finally:.
    sup2 = Go2RtcSupervisor(SimpleNamespace(async_create_task=asyncio.create_task, bus=None), binary_path="")
    sup2.ensure_started = AsyncMock(side_effect=RuntimeError("boot fail"))  # type: ignore[method-assign]
    sup2.async_delete_stream = AsyncMock()  # type: ignore[method-assign]
    prov2 = UniHomeWebRTCProvider(
        SimpleNamespace(data={}, async_create_task=asyncio.create_task),
        sup2,
        resolve_stream=_resolve,
        on_close=AsyncMock(),
    )
    resolve_entered.clear()
    release_resolve.clear()
    fail_task = asyncio.create_task(
        prov2.async_handle_async_webrtc_offer(cam, offer_sdp, "sess_fail", lambda _m: None)
    )
    await resolve_entered.wait()
    await prov2.async_on_webrtc_candidate(
        "sess_fail",
        SimpleNamespace(candidate="candidate:1 1 udp 1 192.168.1.50 50000 typ host"),  # type: ignore[arg-type]
    )
    assert len(prov2._inflight_candidates["sess_fail"]) == 1
    release_resolve.set()
    await fail_task
    assert "sess_fail" not in prov2._inflight_candidates

    # Concurrent _FallbackGo2RtcWsClient._ensure_connected() opens only 1 WS connection.
    import aiohttp

    connect_calls = 0

    class _FakeSlowWs:
        closed = False

        async def send_json(self, _p: Any) -> None:
            return None

        async def close(self) -> None:
            self.closed = True

        def __aiter__(self):
            async def _empty():
                if False:
                    yield SimpleNamespace(type=aiohttp.WSMsgType.TEXT)

            return _empty()

    async def _slow_ws_connect(*_a: Any, **_kw: Any) -> _FakeSlowWs:
        nonlocal connect_calls
        connect_calls += 1
        await asyncio.sleep(0.02)
        return _FakeSlowWs()

    cli = _FallbackGo2RtcWsClient(SimpleNamespace(ws_connect=_slow_ws_connect), "http://localhost", source="cam1")  # type: ignore[arg-type]
    ws1, ws2 = await asyncio.gather(cli._ensure_connected(), cli._ensure_connected())
    assert ws1 is ws2
    assert connect_calls == 1
    await cli.close()


async def test_negative_still_cache_invalidation_and_camera_intervals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Negative still caching (60s) suppresses repeat offline probes & invalidates on save/delete/g2h_enable/refresh/port change."""
    assert vm_mod._DIRECT_STILL_TTL_S == 300.0
    assert vm_mod._DIRECT_STILL_NEG_TTL_S == 60.0

    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "cam1": {
                    "id": "cam1",
                    "kind": "rtsp",
                    "name": "Cam 1",
                    "host": "10.0.0.10",
                    "port": 554,
                    "path": "/stream1",
                    "enabled": True,
                },
                "bat_direct": {
                    "id": "bat_direct",
                    "kind": "rtsp",
                    "name": "Battery",
                    "model": "ezviz.cs-cb2",
                    "host": "10.0.0.99",
                    "port": 554,
                    "path": "/stream1",
                    "enabled": True,
                },
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(entry_id="e1", options=opts)
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(
            async_update_entry=lambda e, options=None, **_kw: (e.options.update(options or {}), opts.update(options or {}))
        ),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    mgr._scan_done = True

    probe_mock = AsyncMock(return_value={"ok": False, "reachable": False, "status": 0})
    snap_mock = AsyncMock(return_value=b"\xff\xd8FRAME\xff\xd9")
    monkeypatch.setattr(vm_mod, "async_probe_rtsp", probe_mock)
    monkeypatch.setattr(vm_mod, "async_probe_host_ports", AsyncMock(return_value={554}))
    mgr.supervisor.async_get_snapshot = snap_mock  # type: ignore[method-assign]

    # Battery direct source never calls RTSP probe or go2rtc snapshot.
    assert await mgr.async_get_direct_still("bat_direct") is None
    assert probe_mock.await_count == 0
    assert snap_mock.await_count == 0

    # Offline cam1 caches None negatively, avoiding repeat probe on second poll.
    assert await mgr.async_get_direct_still("cam1") is None
    assert await mgr.async_get_direct_still("cam1") is None
    assert probe_mock.await_count == 1

    # Host port-state change invalidates negative cache.
    mgr._record_host_ports("10.0.0.10", {554}, replace_ports=(23, 554, 8554))
    assert "cam1" not in mgr._direct_still_cache
    assert await mgr.async_get_direct_still("cam1") is None
    assert probe_mock.await_count == 2

    # save_source invalidates negative cache.
    await mgr.async_handle_ws_action(
        "save_source",
        {"config": {"id": "cam1", "kind": "rtsp", "host": "10.0.0.10", "port": 554, "path": "/stream1", "enabled": True}},
    )
    assert "cam1" not in mgr._direct_still_cache
    assert await mgr.async_get_direct_still("cam1") is None
    assert probe_mock.await_count == 3

    # refresh_still invalidates direct still cache without wiping Xiaomi still cache.
    mgr.xiaomi._still_cache["xm1"] = (b"\xff\xd8XM\xff\xd9", time.monotonic())
    mgr._direct_entities["cam1"] = SimpleNamespace(entity_id="camera.cam1")
    import homeassistant.components.camera as ha_cam

    monkeypatch.setattr(ha_cam, "async_get_image", AsyncMock(return_value=SimpleNamespace(content=b"")), raising=False)
    await mgr.async_handle_ws_action("refresh_still", {"config": {"entity_id": "camera.cam1"}})
    assert "cam1" not in mgr._direct_still_cache
    assert "xm1" in mgr.xiaomi._still_cache

    # g2h_enable invalidates negative cache on g2h source.
    mgr._cache_direct_still("g2h_1", None, time.monotonic())
    monkeypatch.setattr(vm_mod, "async_enable_g2h_ram_rtsp", AsyncMock(return_value={"ok": False, "error": "no telnet"}))
    await mgr.async_handle_ws_action("g2h_enable", {"config": {"id": "g2h_1", "host": "10.0.0.76"}})
    assert "g2h_1" not in mgr._direct_still_cache

    # delete_source clears cache and prunes per-source keys.
    mgr._ir_state_by_sid["cam1"] = True
    await mgr.async_handle_ws_action("delete_source", {"config": {"id": "cam1"}})
    assert "cam1" not in mgr._direct_still_cache
    assert "cam1" not in mgr._ir_state_by_sid

    # Camera entity frame intervals, update_source_config equality guard, and _build_attrs valid_port.
    direct = UniHomeDirectCamera(rt, "pro1", {"kind": "aqara_rtsp", "host": "10.0.0.33", "port": "bad"})
    assert direct._attr_frame_interval == 10.0
    assert direct.extra_state_attributes["port"] == 8554
    writes = 0
    direct.hass = hass  # type: ignore[assignment]
    direct.async_write_ha_state = lambda: globals().__setitem__("_unused", 1)  # type: ignore[method-assign]

    def _count_write() -> None:
        nonlocal writes
        writes += 1

    direct.async_write_ha_state = _count_write  # type: ignore[method-assign]
    direct.update_source_config({"kind": "aqara_rtsp", "host": "10.0.0.33", "port": "bad"})
    assert writes == 0
    direct.update_source_config({"kind": "aqara_rtsp", "host": "10.0.0.33", "port": 8554})
    assert writes == 1

    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v02:1",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:p2p-stream:00007881:loock-v02:1",
            "actions": [
                {"iid": 1, "type": "urn:miot-spec-v2:action:start-p2p-stream:00002839:loock-v02:1", "in": []},
                {"iid": 2, "type": "urn:miot-spec-v2:action:stop-stream:00002822:loock-v02:1", "in": []},
            ],
        }],
    })
    cam_desc = next(d for d in build_entities(spec) if d.platform == Platform.CAMERA)
    p2p_cam = UniHomeCamera(
        SimpleNamespace(
            value=lambda *_a: None,
            has_state=lambda *_a: False,
            last_seen={},
            device_info=lambda _i: {},
            option=lambda _k, d=None: d,
            hub=SimpleNamespace(spec_for=lambda _d: spec, device=lambda _d: None),
        ),
        DeviceInfo(did="9002", model="loock.cateye.v02", name="Doorbell", ip="10.0.0.92"),
        cam_desc,
    )
    assert p2p_cam._attr_frame_interval == 30.0


async def test_battery_models_stop_stream_and_mdns_skip_and_rtsp_socket_reuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Battery models match expanded list + battery_level role, stop via _post_plain first, skip mDNS TCP probes, and reuse RTSP socket."""
    for model in ("mijia.camera.bw300", "xiaomi.bw400", "xiaomi.bw500", "ezviz.cs-cb2", "cs-bc1", "cs-db2c", "cs-dp2c"):
        assert is_battery_p2p_model(model) is True
    assert is_battery_p2p_model("lumi.camera.gwagl02") is False

    # async_stop_p2p_stream routes via _post_plain first, falling back to runtime.async_action only when no legacy API exists.
    runtime_calls: list[Any] = []
    fake_rt = SimpleNamespace(async_action=AsyncMock(side_effect=lambda *a: runtime_calls.append(a)))
    xv = XiaomiVideoAuth(None, fake_rt)
    post_calls: list[tuple[str, dict[str, Any]]] = []

    async def _fake_post(path: str, payload: dict[str, Any], **_kw: Any) -> dict[str, Any]:
        post_calls.append((path, payload))
        return {}

    xv._api = object()  # type: ignore[assignment]
    xv._post_plain = _fake_post  # type: ignore[method-assign]
    await xv.async_stop_p2p_stream(did="d1", stop_action=(2, 2))
    assert post_calls == [("/miotspec/action", {"params": {"did": "d1", "siid": 2, "aiid": 2, "in": []}})]
    assert runtime_calls == []

    xv._api = None
    xv._no_dedicated_token = True
    await xv.async_stop_p2p_stream(did="d2", stop_action=(3, 4))
    assert runtime_calls == [("d2", 3, 4, ())]

    # Manager checks camera.has("battery_level") when model doesn't match battery list.
    opts = {"video": {"enabled": True, "sources": {}, "lock_cameras": {}}}
    mgr = VideoManager(None, SimpleNamespace(entry_id="e1", options=opts), SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d)))
    mgr.xiaomi.async_stop_p2p_stream = AsyncMock()  # type: ignore[method-assign]
    bat_cam = SimpleNamespace(
        did="d_bat",
        info=SimpleNamespace(model="custom.camera.v1", ip="10.0.0.95"),
        has=lambda role: role == "battery_level",
        action=lambda name: SimpleNamespace(siid=2, aiid=2) if name == "stop_stream" else None,
    )
    await mgr.async_on_stream_closed(bat_cam)
    mgr.xiaomi.async_stop_p2p_stream.assert_awaited_once_with(did="d_bat", stop_action=(2, 2))

    # mDNS scan excludes battery models before TCP probing and probes row["port"] instead of hardcoded 554.
    probed: list[tuple[str, tuple[int, ...]]] = []

    async def _fake_probe(host: str, ports: tuple[int, ...] = (23, 554, 8554), *, timeout: float = 0.45) -> set[int]:
        probed.append((host, ports))
        return set(ports)

    monkeypatch.setattr(g2h_mod, "async_probe_host_ports", _fake_probe)
    monkeypatch.setitem(sys.modules, "zeroconf", types.SimpleNamespace(Zeroconf=lambda: SimpleNamespace(close=lambda: None)))
    monkeypatch.setattr(
        g2h_mod,
        "_collect_mdns_sync",
        lambda *_a: [
            {
                "service_type": "_ezviz._tcp.local.",
                "name": "EZVIZ-CS-CB2",
                "server": "cb2.local",
                "port": 554,
                "host": "10.0.0.61",
                "props": {"md": "CS-CB2"},
            },
            {
                "service_type": "_rtsp._tcp.local.",
                "name": "CustomRTSP",
                "server": "cam.local",
                "port": 9554,
                "host": "10.0.0.62",
                "props": {"md": "IPCam"},
            },
        ],
    )
    cands = await g2h_mod.async_scan_lan_video_candidates()
    assert probed == [("10.0.0.62", (9554,))]
    by_host = {c["host"]: c for c in cands}
    assert by_host["10.0.0.61"]["rtsp_open"] is False
    assert by_host["10.0.0.62"]["rtsp_open"] is True


async def test_qr_poll_pending_skip_apply_options_if_needed_and_xiaomi_optimizations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify xm_qr_poll pending skip, apply_options_if_needed, idle_ttl 180 preservation, preload, and G2H auto-heal backoff."""
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "idle_ttl_s": 180,
            "sources": {
                "g2h_1": {
                    "id": "g2h_1",
                    "kind": "g2h_ram",
                    "name": "G2H",
                    "host": "10.0.0.76",
                    "port": 554,
                    "path": "/14",
                    "enabled": True,
                    "auto_ram_rtsp": True,
                }
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(entry_id="e1", options=opts)
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(
            async_update_entry=lambda e, options=None, **_kw: (e.options.update(options or {}), opts.update(options or {}))
        ),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())

    # start() preloads token store so _no_dedicated_token is resolved and cloud_event_still skips task spawn.
    mgr.start()
    assert mgr._preload_task is not None
    await mgr._preload_task
    assert mgr.xiaomi._no_dedicated_token is True
    assert await mgr.xiaomi.async_get_cloud_event_still("d1", "loock.cateye.v02") is None

    # apply_options_if_needed() short-circuits when config unchanged.
    apply_calls = 0
    orig_apply = mgr.apply_options

    def _spy_apply() -> None:
        nonlocal apply_calls
        apply_calls += 1
        orig_apply()

    mgr.apply_options = _spy_apply  # type: ignore[method-assign]
    mgr.apply_options_if_needed()
    assert apply_calls == 0

    opts["video"]["idle_ttl_s"] = 90
    mgr.apply_options_if_needed()
    assert apply_calls == 1
    mgr.apply_options_if_needed()
    assert apply_calls == 1

    # _reconcile_saved_sources preserves idle_ttl_s == 180.
    opts["video"]["idle_ttl_s"] = 180
    mgr._mdns_cache = []
    mgr._reconcile_saved_sources()
    assert mgr.config()["idle_ttl_s"] == 180

    # xm_qr_poll skips async_build_panel_summary when status == "pending".
    panel_calls = 0

    async def _spy_panel(*, force_probe: bool = False) -> dict[str, Any]:
        nonlocal panel_calls
        panel_calls += 1
        return {"force_probe": force_probe}

    mgr.async_build_panel_summary = _spy_panel  # type: ignore[method-assign]
    mgr.xiaomi.async_qr_poll = AsyncMock(return_value={"ok": True, "status": "pending"})  # type: ignore[method-assign]
    res_pending = await mgr.async_handle_ws_action("xm_qr_poll", {"config": {"login_id": "l1"}})
    assert res_pending == {"ok": True, "status": "pending"}
    assert panel_calls == 0

    mgr.xiaomi.async_qr_poll = AsyncMock(return_value={"ok": True, "status": "confirmed"})  # type: ignore[method-assign]
    res_done = await mgr.async_handle_ws_action("xm_qr_poll", {"config": {"login_id": "l1"}})
    assert "video" in res_done
    assert panel_calls == 1

    # action == "scan" records _host_probe_ts and passes force_probe=False.
    monkeypatch.setattr(
        vm_mod,
        "async_scan_lan_video_candidates",
        AsyncMock(return_value=[{"id": "g2h_1", "kind": "g2h_ram", "host": "10.0.0.76", "port": 554, "telnet_open": True, "rtsp_open": True}]),
    )
    res_scan = await mgr.async_handle_ws_action("scan", {})
    assert res_scan["video"]["force_probe"] is False
    assert ("10.0.0.76", (23, 554)) in mgr._host_probe_ts

    await mgr.async_stop()


async def test_g2h_auto_heal_backoff_and_xiaomi_invalidate_gen(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """G2H auto-heal applies 15s->60s->300s backoff and logs WARNING; invalidate_still gen prevents stale overwrite."""
    opts = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_1": {"id": "g2h_1", "kind": "g2h_ram", "host": "10.0.0.76", "port": 554, "path": "/14", "enabled": True, "auto_ram_rtsp": True}
            },
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c))
    mgr = VideoManager(hass, SimpleNamespace(entry_id="e1", options=opts), rt, token_store=MemoryTokenStore())
    mgr._started = True

    monkeypatch.setattr(vm_mod, "async_enable_g2h_ram_rtsp", AsyncMock(return_value={"ok": False, "error": "telnet refused"}))
    caplog.set_level(logging.WARNING)
    await mgr._async_auto_heal_g2h_ram("10.0.0.76", opts["video"]["sources"]["g2h_1"])
    cd1 = mgr._g2h_auto_heal_cooldown["10.0.0.76"] - time.monotonic()
    assert 10.0 <= cd1 <= 16.0
    assert mgr._g2h_auto_heal_failures["10.0.0.76"] == 1

    await mgr._async_auto_heal_g2h_ram("10.0.0.76", opts["video"]["sources"]["g2h_1"])
    cd2 = mgr._g2h_auto_heal_cooldown["10.0.0.76"] - time.monotonic()
    assert 55.0 <= cd2 <= 61.0
    assert mgr._g2h_auto_heal_failures["10.0.0.76"] == 2

    await mgr._async_auto_heal_g2h_ram("10.0.0.76", opts["video"]["sources"]["g2h_1"])
    cd3 = mgr._g2h_auto_heal_cooldown["10.0.0.76"] - time.monotonic()
    assert 295.0 <= cd3 <= 301.0
    assert any("auto-heal failed" in rec.message for rec in caplog.records)
    await mgr.async_stop()

    # Xiaomi invalidate_still bumps generation token so late inflight still cannot repopulate cache.
    xv = XiaomiVideoAuth(None, None)
    xv._cache_still_if_current("d1", b"\xff\xd8OLD\xff\xd9", time.monotonic(), gen=0)
    assert xv._still_cache["d1"][0] == b"\xff\xd8OLD\xff\xd9"
    xv.invalidate_still("d1")
    xv._cache_still_if_current("d1", b"\xff\xd8STALE\xff\xd9", time.monotonic(), gen=0)
    assert "d1" not in xv._still_cache


async def test_rtsp_digest_single_socket_reuse_and_mdns_fast_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """async_probe_rtsp reuses one TCP socket for CSeq 1 & 2; _collect_mdns_sync uses timeout=250 & cache."""
    import hashlib

    conn_count = 0
    cseqs_per_conn: list[list[str]] = []

    async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal conn_count
        conn_count += 1
        reqs: list[str] = []
        cseqs_per_conn.append(reqs)
        realm = "TestRealm"
        nonce = "nonce123"
        try:
            while True:
                data = await reader.readuntil(b"\r\n\r\n")
                txt = data.decode()
                reqs.append(txt)
                if "Authorization:" not in txt:
                    writer.write(
                        (
                            "RTSP/1.0 401 Unauthorized\r\n"
                            "CSeq: 1\r\n"
                            f'WWW-Authenticate: Digest realm="{realm}", nonce="{nonce}"\r\n\r\n'
                        ).encode()
                    )
                    await writer.drain()
                else:
                    ha1 = hashlib.md5(f"admin:{realm}:pw".encode()).hexdigest()
                    ha2 = hashlib.md5(f"DESCRIBE:rtsp://127.0.0.1:{port}/s1".encode()).hexdigest()
                    resp_h = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
                    assert f'response="{resp_h}"' in txt
                    sdp = "v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
                    writer.write(
                        (
                            "RTSP/1.0 200 OK\r\n"
                            "CSeq: 2\r\n"
                            f"Content-Length: {len(sdp)}\r\n\r\n"
                            + sdp
                        ).encode()
                    )
                    await writer.drain()
                    break
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()

    srv = await asyncio.start_server(_handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        res = await g2h_mod.async_probe_rtsp(f"rtsp://admin:pw@127.0.0.1:{port}/s1", timeout=2.0)
        assert res["ok"] is True
        assert res["codecs"] == ["H264"]
        assert conn_count == 1
        assert len(cseqs_per_conn[0]) == 2
    finally:
        srv.close()
        await srv.wait_closed()

    # _collect_mdns_sync passes timeout=250 and filters cached non-camera _hap entries.
    seen_timeouts: list[int] = []

    class _FakeBrowser:
        def __init__(self, zc: Any, stype: str, listener: Any) -> None:
            if stype == "_rtsp._tcp.local.":
                listener.add_service(zc, stype, "Cam1._rtsp._tcp.local.")
            elif stype == "_hap._tcp.local.":
                listener.add_service(zc, stype, "Light1._hap._tcp.local.")

        def cancel(self) -> None:
            return None

    class _FakeServiceInfo:
        def __init__(self, stype: str, name: str) -> None:
            self.stype = stype
            self.name = name
            self.addresses = [b"\x0a\x00\x00\x32"]
            self.port = 80
            self.server = "light.local."
            self.properties = {b"md": b"HueBulb"}

        def load_from_cache(self, _zc: Any) -> bool:
            return self.stype == "_hap._tcp.local."

    class _FakeZc:
        cache = object()

        def get_service_info(self, _stype: str, _name: str, timeout: int = 800) -> Any:
            seen_timeouts.append(timeout)
            return SimpleNamespace(
                addresses=[b"\x0a\x00\x00\x33"],
                port=554,
                server="cam1.local.",
                properties={},
            )

    monkeypatch.setitem(
        sys.modules,
        "zeroconf",
        types.SimpleNamespace(ServiceBrowser=_FakeBrowser, ServiceInfo=_FakeServiceInfo),
    )
    rows = g2h_mod._collect_mdns_sync(_FakeZc(), ("_rtsp._tcp.local.", "_hap._tcp.local."), 0.01)
    assert seen_timeouts == [250]
    assert len(rows) == 1
    assert rows[0]["host"] == "10.0.0.51"
