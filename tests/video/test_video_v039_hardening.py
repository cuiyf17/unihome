"""Regression tests for v0.3.9 video lifecycle, cache budgets, panel row batching, and cloud snapshot flush."""
from __future__ import annotations

import asyncio
import sys
import time
import types
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.unihome.core.cloud import CloudAccountManager, _snapshot_sig
from custom_components.unihome.video import manager as vm_mod
from custom_components.unihome.video.go2rtc import Go2RtcSupervisor, UniHomeWebRTCProvider, _ActiveSession
from custom_components.unihome.video.manager import VideoManager
from unihome.transports.cloud import MemoryTokenStore


def _install_fake_go2rtc_ws(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    clients: list[Any] = []

    class _FakeWsClient:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self.closed = False
            self.sent: list[Any] = []
            clients.append(self)

        def subscribe(self, _cb: Any) -> None:
            return None

        async def send(self, msg: Any) -> None:
            self.sent.append(msg)

        async def close(self) -> None:
            self.closed = True

    fake_ws_mod = types.ModuleType("go2rtc_client.ws")
    fake_ws_mod.Go2RtcWsClient = _FakeWsClient  # type: ignore[attr-defined]
    fake_ws_mod.ReceiveMessages = object  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCAnswer = object  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCCandidate = object  # type: ignore[attr-defined]
    fake_ws_mod.WebRTCOffer = lambda sdp, ice: (sdp, ice)  # type: ignore[attr-defined]
    fake_ws_mod.WsError = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "go2rtc_client", types.ModuleType("go2rtc_client"))
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", fake_ws_mod)
    return clients


def _make_camera(entity_id: str = "camera.battery_doorbell") -> Any:
    return SimpleNamespace(
        entity_id=entity_id,
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(
            configuration=SimpleNamespace(ice_servers=[])
        ),
    )


async def test_webrtc_second_viewer_early_abort_does_not_stop_active_viewer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When viewer 'one' is active, viewer 'two' aborting during resolve must NOT stop the camera."""
    _install_fake_go2rtc_ws(monkeypatch)
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c), bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="")
    sup.ensure_started = AsyncMock(return_value=(object(), "http://localhost"))  # type: ignore[method-assign]
    sup.async_set_stream = AsyncMock()  # type: ignore[method-assign]
    sup.async_delete_stream = AsyncMock()  # type: ignore[method-assign]

    resolve_two_entered = asyncio.Event()
    release_two = asyncio.Event()
    call_idx = 0

    async def _resolve(_cam: Any) -> list[str]:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 2:
            resolve_two_entered.set()
            await release_two.wait()
        return ["xiaomi://10.0.0.88?did=123"]

    on_close = AsyncMock()
    prov = UniHomeWebRTCProvider(hass, sup, resolve_stream=_resolve, on_close=on_close)  # type: ignore[arg-type]
    cam = _make_camera()

    # Viewer 'one' establishes an active session.
    await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\n", "one", lambda _m: None)
    assert "one" in prov._sessions
    assert sup.active_count == 1

    # Viewer 'two' aborts during resolve while 'one' is still watching.
    task_two = asyncio.create_task(
        prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\n", "two", lambda _m: None)
    )
    await resolve_two_entered.wait()
    prov.async_close_session("two")
    release_two.set()
    await task_two

    assert "one" in prov._sessions
    assert "two" not in prov._sessions
    assert sup.active_count == 1
    on_close.assert_not_awaited()
    sup.async_delete_stream.assert_not_awaited()

    # Closing the last active viewer 'one' finally stops the camera cleanly.
    prov.async_close_session("one")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not prov._sessions
    assert sup.active_count == 0
    on_close.assert_awaited_once_with(cam)
    sup.async_delete_stream.assert_awaited_once()


async def test_webrtc_concurrent_inflight_abort_and_ensure_started_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Protect concurrent inflight viewer on early abort; release camera if last viewer fails in ensure_started."""
    _install_fake_go2rtc_ws(monkeypatch)
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c), bus=None)

    # Branch 1: 'one' and 'two' concurrently resolve; 'two' aborts early -> must NOT stop camera while 'one' is inflight.
    sup1 = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="")
    sup1.ensure_started = AsyncMock(return_value=(object(), "http://localhost"))  # type: ignore[method-assign]
    sup1.async_set_stream = AsyncMock()  # type: ignore[method-assign]
    sup1.async_delete_stream = AsyncMock()  # type: ignore[method-assign]
    one_entered = asyncio.Event()
    two_entered = asyncio.Event()
    release_one = asyncio.Event()
    release_two = asyncio.Event()
    idx = 0

    async def _resolve_both(_cam: Any) -> list[str]:
        nonlocal idx
        idx += 1
        cur = idx
        if cur == 1:
            one_entered.set()
            await release_one.wait()
        else:
            two_entered.set()
            await release_two.wait()
        return ["xiaomi://10.0.0.88?did=123"]

    on_close1 = AsyncMock()
    prov1 = UniHomeWebRTCProvider(hass, sup1, resolve_stream=_resolve_both, on_close=on_close1)  # type: ignore[arg-type]
    cam1 = _make_camera("camera.doorbell_concurrent")

    t1 = asyncio.create_task(prov1.async_handle_async_webrtc_offer(cam1, "v=0\r\nm=video 9\r\n", "one", lambda _m: None))
    t2 = asyncio.create_task(prov1.async_handle_async_webrtc_offer(cam1, "v=0\r\nm=video 9\r\n", "two", lambda _m: None))
    await asyncio.gather(one_entered.wait(), two_entered.wait())

    prov1.async_close_session("two")
    release_two.set()
    await t2
    on_close1.assert_not_awaited()
    sup1.async_delete_stream.assert_not_awaited()

    release_one.set()
    await t1
    assert "one" in prov1._sessions
    on_close1.assert_not_awaited()

    # Branch 2: resolve returns sources, then ensure_started raises HomeAssistantError on last viewer -> releases camera.
    sup2 = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="")
    sup2.ensure_started = AsyncMock(side_effect=HomeAssistantError("go2rtc binary missing"))  # type: ignore[method-assign]
    sup2.async_delete_stream = AsyncMock()  # type: ignore[method-assign]
    on_close2 = AsyncMock()
    prov2 = UniHomeWebRTCProvider(
        hass,
        sup2,
        resolve_stream=AsyncMock(return_value=["xiaomi://10.0.0.88?did=123"]),
        on_close=on_close2,
    )  # type: ignore[arg-type]
    cam2 = _make_camera("camera.doorbell_fail_start")
    sent_errs: list[Any] = []

    await prov2.async_handle_async_webrtc_offer(cam2, "v=0\r\nm=video 9\r\n", "solo", sent_errs.append)
    assert sup2.active_count == 0
    assert not prov2._sessions
    on_close2.assert_awaited_once_with(cam2)
    sup2.async_delete_stream.assert_awaited_once()
    assert len(sent_errs) == 1
    assert "go2rtc binary missing" in getattr(sent_errs[0], "message", "")

    # Branch 3: ensure_started fails for viewer 'two' while viewer 'one' is active -> does NOT stop camera.
    sup3 = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="")
    sup3.ensure_started = AsyncMock(side_effect=[(object(), "http://localhost"), HomeAssistantError("transient start error")])  # type: ignore[method-assign]
    sup3.async_set_stream = AsyncMock()  # type: ignore[method-assign]
    sup3.async_delete_stream = AsyncMock()  # type: ignore[method-assign]
    on_close3 = AsyncMock()
    prov3 = UniHomeWebRTCProvider(
        hass,
        sup3,
        resolve_stream=AsyncMock(return_value=["xiaomi://10.0.0.88?did=123"]),
        on_close=on_close3,
    )  # type: ignore[arg-type]
    cam3 = _make_camera("camera.doorbell_fail_second")
    await prov3.async_handle_async_webrtc_offer(cam3, "v=0\r\nm=video 9\r\n", "one", lambda _m: None)
    await prov3.async_handle_async_webrtc_offer(cam3, "v=0\r\nm=video 9\r\n", "two", lambda _m: None)
    assert "one" in prov3._sessions
    assert sup3.active_count == 1
    on_close3.assert_not_awaited()


async def test_manual_async_scan_and_port_recheck_do_not_writeback_after_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-flight manual async_scan, port recheck, and auto-heal must not write back after async_stop."""
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_1": {
                    "id": "g2h_1",
                    "kind": "g2h_ram",
                    "name": "Camera-Hub-G2H-1",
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
    saved_calls: list[Any] = []
    pushed: list[tuple[str, Any]] = []
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        panel_push=lambda ev, data: pushed.append((ev, data)),
    )
    entry = SimpleNamespace(entry_id="e1", options=opts)
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c))
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    mgr._save_config = lambda cfg: saved_calls.append(cfg)  # type: ignore[method-assign]
    reg_sync_calls: list[int] = []
    mgr._sync_direct_registries = lambda: reg_sync_calls.append(1)  # type: ignore[method-assign]

    scan_entered = asyncio.Event()
    release_scan = asyncio.Event()

    async def _slow_scan(_hass: Any, *, timeout: float = 1.6) -> list[dict[str, Any]]:
        scan_entered.set()
        await release_scan.wait()
        return [
            {
                "id": "g2h_54_ef_44_c8_f3_0a",
                "kind": "g2h_ram",
                "name": "主卧G2H",
                "host": "10.0.0.76",
                "port": 554,
                "mac": "54:EF:44:C8:F3:0A",
                "telnet_open": True,
                "rtsp_open": True,
            }
        ]

    monkeypatch.setattr(vm_mod, "async_scan_lan_video_candidates", _slow_scan)

    scan_task = asyncio.create_task(mgr.async_scan(timeout=1.6))
    await scan_entered.wait()
    await mgr.async_stop()
    release_scan.set()
    res = await scan_task

    assert res == []
    assert mgr._mdns_cache == []
    assert mgr._scan_done is False
    assert mgr._host_open_ports == {}
    assert rt._bridged_ha_cache == {}
    assert pushed == []
    assert saved_calls == []
    assert reg_sync_calls == []

    # Port recheck completing after async_stop also writes nothing back.
    mgr2 = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    probe_entered = asyncio.Event()
    release_probe = asyncio.Event()

    async def _slow_probe(_host: str, _ports: tuple[int, ...], *, timeout: float = 0.65) -> set[int]:
        probe_entered.set()
        try:
            await release_probe.wait()
        except asyncio.CancelledError:
            return {23, 554}
        return {23, 554}

    monkeypatch.setattr(vm_mod, "async_probe_host_ports", _slow_probe)
    recheck_task = asyncio.create_task(mgr2._async_recheck_host_ports("10.0.0.76", 554))
    await probe_entered.wait()
    await mgr2.async_stop()
    release_probe.set()
    await recheck_task

    assert mgr2._host_open_ports == {}
    assert mgr2._host_probe_ts == {}
    assert rt._bridged_ha_cache == {}
    assert pushed == []


async def test_save_source_and_delete_invalidate_inflight_still_preventing_stale_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Switching /a -> /b on same source id must not let a late /a still poison /b's cache."""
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
                    "path": "/a",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(entry_id="e1", options=opts)
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c))
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    mgr._scan_done = True

    def _fake_update_options(_hass: Any, ent: Any, **kwargs: Any) -> None:
        ent.options.update(kwargs)
        rt.options.update(kwargs)

    monkeypatch.setattr(vm_mod, "update_entry_options", _fake_update_options)
    monkeypatch.setattr(vm_mod, "async_probe_rtsp", AsyncMock(return_value={"ok": True, "codecs": ["H264"], "status": 200}))
    monkeypatch.setattr(vm_mod, "async_probe_host_ports", AsyncMock(return_value={554}))

    frame_a = b"\xff\xd8FRAME_A\xff\xd9"
    frame_b = b"\xff\xd8FRAME_B\xff\xd9"
    fetch_a_entered = asyncio.Event()
    release_a = asyncio.Event()

    async def _fake_snapshot(_sid: str, urls: list[str]) -> bytes | None:
        if any(u.endswith("/a") for u in urls):
            fetch_a_entered.set()
            try:
                await release_a.wait()
            except asyncio.CancelledError:
                # Simulate an uncancelled/shielded late completion returning stale frame A
                return frame_a
            return frame_a
        return frame_b

    mgr.supervisor.async_get_snapshot = _fake_snapshot  # type: ignore[method-assign]

    # Start in-flight fetch on /a
    task_a = asyncio.create_task(mgr.async_get_direct_still("cam1"))
    await fetch_a_entered.wait()

    # Switch same id cam1 from /a to /b via save_source
    await mgr.async_handle_ws_action(
        "save_source",
        {"config": {"id": "cam1", "kind": "rtsp", "host": "10.0.0.10", "port": 554, "path": "/b", "enabled": True}},
    )

    # Fetch /b immediately -> gets B and caches B
    got_b = await mgr.async_get_direct_still("cam1")
    assert got_b == frame_b

    # Now let stale /a complete late -> must NOT overwrite /b in cache
    release_a.set()
    late_res = await task_a
    assert late_res == frame_a
    # Also simulate an uncancelled stale coroutine calling _async_fetch_direct_still directly with old gen
    await mgr._async_fetch_direct_still("cam1", {"kind": "rtsp", "host": "10.0.0.10", "port": 554, "path": "/a"}, stop_epoch=mgr._stop_epoch, gen=0)
    assert await mgr.async_get_direct_still("cam1") == frame_b
    assert mgr._direct_still_cache["cam1"][0] == frame_b

    # Delete source clears cache & bytes; late stale fetch must not repopulate
    await mgr.async_handle_ws_action("delete_source", {"config": {"id": "cam1"}})
    assert "cam1" not in mgr._direct_still_cache
    assert mgr._direct_still_cache_bytes == 0
    await mgr._async_fetch_direct_still("cam1", {"kind": "rtsp", "host": "10.0.0.10", "port": 554, "path": "/b"}, stop_epoch=mgr._stop_epoch, gen=mgr._direct_still_gen.get("cam1", 0))
    assert "cam1" not in mgr._direct_still_cache
    assert mgr._direct_still_cache_bytes == 0


async def test_direct_still_byte_budget_and_rtsp_codecs_cache_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct still cache enforces total byte budget & returns oversized valid frames uncached; codecs cache prunes expired & stays bounded."""
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "cam_big": {
                    "id": "cam_big",
                    "kind": "rtsp",
                    "name": "Big",
                    "host": "10.0.0.20",
                    "port": 554,
                    "path": "/stream1",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    mgr = VideoManager(None, SimpleNamespace(entry_id="e1", options=opts), rt, token_store=MemoryTokenStore())

    # Default 12 MiB budget holds 12 x 1 MiB frames without thrashing while capping 4 MiB worst-case growth
    assert vm_mod._DIRECT_STILL_MAX_BYTES == 12 * 1024 * 1024
    now0 = time.monotonic()
    one_mib = b"J" * (1024 * 1024)
    for i in range(12):
        mgr._cache_direct_still(f"rot_{i}", one_mib, now0 + i * 0.1)
    assert len(mgr._direct_still_cache) == 12
    assert mgr._direct_still_cache_bytes == 12 * 1024 * 1024
    mgr._clear_direct_still_cache()
    assert mgr._direct_still_cache_bytes == 0

    monkeypatch.setattr(vm_mod, "_DIRECT_STILL_MAX_BYTES", 1024)
    now = time.monotonic()

    # Fill budget: 3 x 400B -> oldest evicted so total <= 1024B
    mgr._cache_direct_still("s1", b"1" * 400, now)
    mgr._cache_direct_still("s2", b"2" * 400, now + 1)
    mgr._cache_direct_still("s3", b"3" * 400, now + 2)
    assert list(mgr._direct_still_cache.keys()) == ["s2", "s3"]
    assert mgr._direct_still_cache_bytes == 800

    # Replacement updates byte count accurately
    mgr._cache_direct_still("s2", b"2" * 200, now + 3)
    assert mgr._direct_still_cache_bytes == 600

    # Valid oversized frame (> budget) is returned by async_get_direct_still without caching or evicting existing entries
    oversized = b"\xff\xd8" + (b"X" * 1500) + b"\xff\xd9"
    monkeypatch.setattr(vm_mod, "async_probe_rtsp", AsyncMock(return_value={"ok": True, "codecs": ["H264"], "status": 200}))
    mgr.supervisor.async_get_snapshot = AsyncMock(return_value=oversized)  # type: ignore[method-assign]
    got = await mgr.async_get_direct_still("cam_big")
    assert got == oversized
    assert "cam_big" not in mgr._direct_still_cache
    assert mgr._direct_still_cache_bytes == 600

    # Expiry decrements bytes accurately
    mgr._prune_direct_still_cache(now + vm_mod._DIRECT_STILL_TTL_S + 10.0)
    assert mgr._direct_still_cache == {}
    assert mgr._direct_still_cache_bytes == 0

    # _rtsp_codecs_cache: 500 expired URLs + 1 new credentialed URL -> only 1 scrubbed entry remains
    past = time.monotonic() - 10.0
    for i in range(500):
        mgr._rtsp_codecs_cache[f"rtsp://10.0.1.{i % 250}:554/ch{i}"] = (past, ("H264",), 200)
    assert len(mgr._rtsp_codecs_cache) == 500

    codecs, status = await mgr._async_get_rtsp_codecs("rtsp://admin:SuperSecret99@10.0.0.20:554/stream1")
    assert codecs == ("H264",)
    assert status == 200
    assert len(mgr._rtsp_codecs_cache) == 1
    only_key = next(iter(mgr._rtsp_codecs_cache))
    assert "SuperSecret99" not in only_key
    assert "://***@" in only_key

    # Non-expired entries stay bounded at _RTSP_CODECS_CACHE_MAX_ENTRIES
    future = time.monotonic() + 600.0
    for i in range(vm_mod._RTSP_CODECS_CACHE_MAX_ENTRIES + 50):
        mgr._cache_rtsp_codecs(f"rtsp://10.0.2.{i % 250}:554/live{i}", future, ("H264",), 200, time.monotonic())
    assert len(mgr._rtsp_codecs_cache) == vm_mod._RTSP_CODECS_CACHE_MAX_ENTRIES


async def test_host_targeted_and_batched_panel_row_updates_64_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """64-channel scan batches into 1 row build (64 rows, not 4096); multi-channel host builds only its channels; unsubscribed skips."""
    sources: dict[str, dict[str, Any]] = {}
    # 60 single-channel hosts + 1 host with 4 channels = 64 channels total
    for i in range(60):
        sid = f"cam_{i}"
        sources[sid] = {
            "id": sid,
            "kind": "rtsp",
            "name": f"Cam {i}",
            "host": f"10.0.10.{i + 1}",
            "port": 554,
            "path": "/stream1",
            "enabled": True,
        }
    for ch in range(4):
        sid = f"nvr_ch{ch}"
        sources[sid] = {
            "id": sid,
            "kind": "rtsp",
            "name": f"NVR Ch {ch}",
            "host": "10.0.10.200",
            "port": 554,
            "path": f"/ch{ch}",
            "enabled": True,
        }

    opts = {"video": {"enabled": True, "sources": sources, "lock_cameras": {}}}
    pushed: list[tuple[str, Any]] = []
    panel_subs: list[Any] = [object()]
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        _panel_subs=panel_subs,
        _has_panel_subs=lambda: bool(panel_subs),
        panel_push=lambda ev, data: pushed.append((ev, data)),
    )
    mgr = VideoManager(None, SimpleNamespace(entry_id="e1", options=opts), rt, token_store=MemoryTokenStore())

    orig_collect = mgr.collect_panel_device_rows
    collect_calls: list[int] = []

    def _spy_collect(*, allow_recheck: bool = True, hosts: set[str] | frozenset[str] | None = None) -> list[dict[str, Any]]:
        rows = orig_collect(allow_recheck=allow_recheck, hosts=hosts)
        collect_calls.append(len(rows))
        return rows

    mgr.collect_panel_device_rows = _spy_collect  # type: ignore[method-assign]

    # 1. Batch scan across all 61 hosts (64 channels): 1 collect call generating 64 rows, not 4096
    cands = [
        {"id": f"cam_{i}", "kind": "rtsp", "host": f"10.0.10.{i + 1}", "port": 554, "rtsp_open": True}
        for i in range(60)
    ] + [{"id": "nvr_ch0", "kind": "rtsp", "host": "10.0.10.200", "port": 554, "rtsp_open": True}]
    monkeypatch.setattr(vm_mod, "async_scan_lan_video_candidates", AsyncMock(return_value=cands))

    await mgr.async_scan(timeout=0.5)
    assert collect_calls == [64]
    assert len(pushed) == 64
    assert len(rt._bridged_ha_cache) == 64

    # 2. Single host update on 4-channel NVR builds ONLY 4 rows and notifies all 4 channels
    collect_calls.clear()
    pushed.clear()
    mgr._record_host_ports("10.0.10.200", {23, 554}, replace_ports=(23, 554, 8554))
    assert collect_calls == [4]
    assert {row["did"] for _ev, row in pushed} == {f"video_nvr_ch{ch}" for ch in range(4)}

    # 3. When no panel subscribers are active, skip row rebuilding entirely and evict stale cache entries
    collect_calls.clear()
    pushed.clear()
    panel_subs.clear()
    mgr._record_host_ports("10.0.10.1", set(), replace_ports=(23, 554, 8554))
    assert collect_calls == []
    assert pushed == []
    assert "video_cam_0" not in rt._bridged_ha_cache


async def test_cloud_snapshot_same_content_dedup_and_failed_save_flush() -> None:
    """Unchanged snapshot skips redundant delayed writes; failed coalesced save stays dirty and retries on close."""
    class _FlakyStore:
        def __init__(self) -> None:
            self.data: dict[str, Any] | None = {"user_id": "u1", "devices": [{"did": "d1", "room": "客厅"}]}
            self.saves = 0
            self.delay_calls = 0
            self.fail_next = False
            self.pending_fn: Any = None

        async def async_load(self) -> dict[str, Any] | None:
            return dict(self.data) if self.data is not None else None

        async def async_save(self, data: dict[str, Any]) -> None:
            self.saves += 1
            if self.fail_next:
                self.fail_next = False
                raise OSError("disk full")
            self.data = dict(data)

        def async_delay_save(self, fn: Any, _delay: float) -> None:
            self.delay_calls += 1
            self.pending_fn = fn

    store = _FlakyStore()
    cam = CloudAccountManager(None, store_factory=lambda _k: store, restore=None)
    await cam.async_load(auto_import=False, allow_session=False)
    assert cam._saved_sig == _snapshot_sig(cam.data)

    # Identical content does NOT arm delayed save or rewrite
    await cam._async_save_snapshot(delay_s=5.0)
    assert store.delay_calls == 0
    assert store.saves == 0

    # Firing delayed save callback does not falsely mark _saved_sig as persisted (HA Store swallows WriteError)
    cam.data["devices"][0]["room"] = "卧室"
    await cam._async_save_snapshot(delay_s=5.0)
    assert store.delay_calls == 1
    assert callable(store.pending_fn)
    store.pending_fn()
    assert cam._delay_save_armed is False
    assert cam._saved_sig is None

    # Failed coalesced save (no delay_fn) logs without crashing, stays dirty, and retries on async_close()
    store2 = SimpleNamespace(
        saves=0,
        fail_next=True,
        async_load=AsyncMock(return_value={"user_id": "u1", "devices": []}),
    )

    async def _save2(data: dict[str, Any]) -> None:
        store2.saves += 1
        if store2.fail_next:
            store2.fail_next = False
            raise OSError("transient io error")

    store2.async_save = _save2
    cam2 = CloudAccountManager(None, store_factory=lambda _k: store2, restore=None)
    await cam2.async_load(auto_import=False, allow_session=False)
    cam2.data["devices"] = [{"did": "d2"}]
    await cam2._async_save_snapshot(delay_s=2.0)
    assert cam2._coalesced_save_task is not None
    await cam2._coalesced_save_task
    assert store2.saves == 1
    assert cam2._dirty_snapshot is True
    assert cam2._saved_sig is None

    await cam2.async_close()
    assert store2.saves == 2
    assert cam2._dirty_snapshot is False


@pytest.mark.parametrize("mode", ["all", "same_tick", "successive", "staggered_ws_close"])
async def test_webrtc_multi_viewer_teardown_deduplicates_stream_delete_and_device_stop(mode: str) -> None:
    """Two viewers on one stream closing together or successively close both WS & refs, but delete/stop exactly once."""
    from unittest.mock import Mock

    sup = SimpleNamespace(async_delete_stream=AsyncMock(), release_stream_ref=Mock())
    on_close = AsyncMock()
    prov = UniHomeWebRTCProvider(None, sup, resolve_stream=AsyncMock(), on_close=on_close)  # type: ignore[arg-type]

    async def _slow_close() -> None:
        await asyncio.sleep(0.02)

    ws_a = SimpleNamespace(close=AsyncMock())
    ws_b = SimpleNamespace(close=AsyncMock(side_effect=_slow_close if mode == "staggered_ws_close" else None))
    cam = _make_camera("camera.door_dedup")
    prov._opened_streams.add("cam1")
    prov._sessions["a"] = _ActiveSession(session_id="a", stream_id="cam1", camera=cam, ws_client=ws_a)
    prov._sessions["b"] = _ActiveSession(session_id="b", stream_id="cam1", camera=cam, ws_client=ws_b)

    if mode in ("all", "staggered_ws_close"):
        await prov.async_close_all_sessions()
    else:
        prov.async_close_session("a")
        if mode == "successive":
            await asyncio.sleep(0)
        prov.async_close_session("b")
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    assert ws_a.close.await_count == 1
    assert ws_b.close.await_count == 1
    assert sup.release_stream_ref.call_count == 2
    assert sup.async_delete_stream.await_count == 1
    assert on_close.await_count == 1

    # Re-opening and closing the same stream in a new lifecycle must still delete & stop once.
    ws_c = SimpleNamespace(close=AsyncMock())
    prov._sessions["c"] = _ActiveSession(session_id="c", stream_id="cam1", camera=cam, ws_client=ws_c)
    prov.async_close_session("c")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert ws_c.close.await_count == 1
    assert sup.release_stream_ref.call_count == 3
    assert sup.async_delete_stream.await_count == 2
    assert on_close.await_count == 2


async def test_webrtc_cleanup_propagates_errors_and_still_stops_camera() -> None:
    """If async_delete_stream raises, _on_close still runs once and the error is not silently swallowed."""
    from unittest.mock import Mock

    sup = SimpleNamespace(
        async_delete_stream=AsyncMock(side_effect=RuntimeError("go2rtc delete boom")),
        release_stream_ref=Mock(),
    )
    on_close = AsyncMock()
    prov = UniHomeWebRTCProvider(None, sup, resolve_stream=AsyncMock(), on_close=on_close)  # type: ignore[arg-type]
    ws = SimpleNamespace(close=AsyncMock())
    cam = _make_camera("camera.door_err")
    sess = _ActiveSession(session_id="s1", stream_id="cam_err", camera=cam, ws_client=ws)

    with pytest.raises(RuntimeError, match="go2rtc delete boom"):
        await prov._async_teardown_session(sess)

    ws.close.assert_awaited_once()
    on_close.assert_awaited_once_with(cam)
    assert sup.release_stream_ref.call_count == 1

