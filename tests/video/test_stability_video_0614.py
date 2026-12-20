"""Regression tests for 0.6.14 go2rtc and video archive stability fixes."""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.unihome.video import archive as archive_mod
from custom_components.unihome.video import go2rtc as go2rtc_mod
from custom_components.unihome.video.go2rtc import Go2RtcSupervisor
from tests.video.test_video_archive import _make_fake_hass


def _make_archive(tmp_path: Path) -> tuple[archive_mod.VideoClipArchive, Path]:
    hass = _make_fake_hass(tmp_path)
    cfg = dict(archive_mod.DEFAULT_ARCHIVE_OPTIONS, enabled=True, max_days=1, max_files=100)
    endpoints = SimpleNamespace(smartcamera_api_base="https://processor.smartcamera.api.io.mi.com")
    api = SimpleNamespace(
        is_ready=lambda: True,
        _endpoints=lambda: endpoints,
        invalidate_still=lambda _did: None,
        async_fetch_cloud_event_m3u8=AsyncMock(
            return_value="#EXTM3U\n#EXTINF:2.0,\nhttps://cdn.cnbj1.fds.api.mi-img.com/seg0.ts\n"
        ),
        async_download_cloud_still_by_id=AsyncMock(return_value=None),
    )
    manager = SimpleNamespace(
        config=lambda: {"archive": cfg},
        xiaomi=api,
        supervisor=SimpleNamespace(async_has_ffmpeg=AsyncMock(return_value=False), ffmpeg_path=""),
    )
    ar = archive_mod.VideoClipArchive(hass, manager, SimpleNamespace())
    root = archive_mod.resolve_archive_dir(hass, cfg["storage_dir"], validate_writable=True)
    return ar, root


async def test_go2rtc_snapshot_acquires_ref_before_ensure_started_and_releases_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass = SimpleNamespace(async_create_task=asyncio.create_task, bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="/usr/bin/go2rtc", ffmpeg_path="")
    order: list[str] = []
    orig_acquire = sup.acquire_stream_ref
    orig_release = sup.release_stream_ref

    def _acquire() -> None:
        order.append("acquire")
        orig_acquire()

    def _release() -> None:
        order.append("release")
        orig_release()

    async def _ensure_started() -> tuple[Any, str]:
        assert sup.active_count == 1
        order.append("ensure_started")
        return object(), "http://localhost"

    async def _set_stream(_sid: str, _srcs: list[str]) -> None:
        order.append("set_stream")

    async def _read_frame(_sess: Any, _url: str, _sid: str) -> bytes:
        order.append("read_frame")
        return b"\xff\xd8ok\xff\xd9"

    async def _delete_stream(_sid: str) -> None:
        order.append("delete_stream")

    monkeypatch.setattr(sup, "acquire_stream_ref", _acquire)
    monkeypatch.setattr(sup, "release_stream_ref", _release)
    monkeypatch.setattr(sup, "ensure_started", _ensure_started)
    monkeypatch.setattr(sup, "async_set_stream", _set_stream)
    monkeypatch.setattr(sup, "_read_frame_jpeg", _read_frame)
    monkeypatch.setattr(sup, "async_delete_stream", _delete_stream)

    data = await sup.async_get_snapshot("cam_1", ["rtsp://example/live"])
    assert data == b"\xff\xd8ok\xff\xd9"
    assert order == [
        "acquire",
        "ensure_started",
        "set_stream",
        "read_frame",
        "delete_stream",
        "release",
    ]
    assert sup.active_count == 0


@pytest.mark.parametrize("exc", [HomeAssistantError("boom"), asyncio.CancelledError()])
async def test_go2rtc_snapshot_releases_ref_when_ensure_started_fails(
    monkeypatch: pytest.MonkeyPatch,
    exc: BaseException,
) -> None:
    hass = SimpleNamespace(async_create_task=asyncio.create_task, bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="/usr/bin/go2rtc", ffmpeg_path="")
    order: list[str] = []
    deleted: list[str] = []
    orig_acquire = sup.acquire_stream_ref
    orig_release = sup.release_stream_ref

    def _acquire() -> None:
        order.append("acquire")
        orig_acquire()

    def _release() -> None:
        order.append("release")
        orig_release()

    async def _ensure_started() -> tuple[Any, str]:
        assert sup.active_count == 1
        order.append("ensure_started")
        raise exc

    async def _delete_stream(sid: str) -> None:
        deleted.append(sid)

    monkeypatch.setattr(sup, "acquire_stream_ref", _acquire)
    monkeypatch.setattr(sup, "release_stream_ref", _release)
    monkeypatch.setattr(sup, "ensure_started", _ensure_started)
    monkeypatch.setattr(sup, "async_delete_stream", _delete_stream)

    with pytest.raises(type(exc)):
        await sup.async_get_snapshot("cam_1", ["rtsp://example/live"])

    assert order == ["acquire", "ensure_started", "release"]
    assert deleted == []
    assert sup.active_count == 0


async def test_go2rtc_ensure_started_serializes_with_idle_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Resp:
        status = 200

        async def __aenter__(self) -> _Resp:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _FakeSession:
        def __init__(self, label: str) -> None:
            self.label = label
            self.closed = False

        def get(self, *_a: Any, **_kw: Any) -> _Resp:
            return _Resp()

        async def close(self) -> None:
            self.closed = True

    class _FakeProc:
        def __init__(self) -> None:
            self.returncode: int | None = None
            self.stderr = None

    old_session = _FakeSession("old")
    new_session = _FakeSession("new")
    cleanup_entered = asyncio.Event()
    allow_cleanup_finish = asyncio.Event()

    hass = SimpleNamespace(async_create_task=asyncio.create_task, bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=45.0, binary_path="/usr/bin/go2rtc", ffmpeg_path="")
    sup._proc = _FakeProc()  # type: ignore[assignment]
    sup._session = old_session  # type: ignore[assignment]

    async def _fake_cleanup(*_a: Any, **_kw: Any) -> None:
        if sup._session is old_session:
            cleanup_entered.set()
            await allow_cleanup_finish.wait()
            old_session.closed = True
            sup._session = None
            sup._proc = None

    async def _fake_run_blocking(_hass: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    import aiohttp

    monkeypatch.setattr(sup, "_cleanup_process", _fake_cleanup)
    monkeypatch.setattr(go2rtc_mod, "run_blocking", _fake_run_blocking)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=_FakeProc()))
    monkeypatch.setattr(aiohttp, "UnixConnector", lambda **_kw: object())
    monkeypatch.setattr(aiohttp, "ClientSession", lambda **_kw: new_session)

    cleanup_task = asyncio.create_task(sup._idle_cleanup())
    await cleanup_entered.wait()

    start_task = asyncio.create_task(sup.ensure_started())
    await asyncio.sleep(0.02)
    assert not start_task.done(), "ensure_started returned a session while _idle_cleanup held _start_lock"

    allow_cleanup_finish.set()
    await cleanup_task
    returned_session, _ = await start_task

    assert returned_session is new_session
    assert returned_session is not old_session
    assert old_session.closed is True

    sup._cancel_idle_timer()
    if sup._temp_dir:
        shutil.rmtree(sup._temp_dir, ignore_errors=True)
        sup._temp_dir = None
    sup._session = None
    sup._proc = None


async def test_archive_bg_sync_propagates_cancelled_error(tmp_path: Path) -> None:
    ar, _root = _make_archive(tmp_path)
    ar.async_sync = AsyncMock(side_effect=asyncio.CancelledError())  # type: ignore[method-assign]

    with pytest.raises(asyncio.CancelledError):
        await ar._async_bg_sync(did="camA")


async def test_archive_clip_cleanup_never_calls_sync_rmtree_on_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ar, root = _make_archive(tmp_path)
    direct_calls: list[Any] = []
    offloaded_rmtree: list[Path] = []
    orig_rmtree = shutil.rmtree
    in_seg_get = asyncio.Event()

    def _forbid_direct_rmtree(path: Any, *args: Any, **kwargs: Any) -> Any:
        direct_calls.append(path)
        return orig_rmtree(path, *args, **kwargs)

    async def _spy_run_blocking(_hass: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        if fn is shutil.rmtree:
            # Complete the offloaded cleanup immediately while leaving work_dir
            # present to exercise the post-cancel branch that previously called
            # shutil.rmtree synchronously on the event loop.
            offloaded_rmtree.append(Path(args[0]))
            return None
        return fn(*args, **kwargs)

    class _HangingSession:
        def get(self, *_a: Any, **_kw: Any) -> Any:
            class _Ctx:
                async def __aenter__(self) -> Any:
                    in_seg_get.set()
                    await asyncio.sleep(10)

                async def __aexit__(self, *_a: Any) -> None:
                    return None

            return _Ctx()

    monkeypatch.setattr(archive_mod.shutil, "rmtree", _forbid_direct_rmtree)
    monkeypatch.setattr(archive_mod, "run_blocking", _spy_run_blocking)
    monkeypatch.setattr(archive_mod, "_is_allowed_xiaomi_url", lambda *_a, **_kw: True)

    ev = {
        "did": "camA",
        "model": "isa.camera.hlc7",
        "file_id": "evt1",
        "is_alarm": True,
        "create_time_ms": 1_700_000_000_000,
        "duration_s": 2.0,
        "event_type": "motion",
    }
    task = asyncio.create_task(
        ar._download_and_save_clip(
            root=root,
            ev=ev,
            name="Cam A",
            endpoints=ar.manager.xiaomi._endpoints(),
            ffmpeg_bin="",
            max_clip_bytes=1024 * 1024,
            save_thumb=False,
            sess=_HangingSession(),
        )
    )
    await in_seg_get.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert direct_calls == []
    assert len(offloaded_rmtree) == 1
    # Clean up the synthetic dir left behind by the stubbed offloaded rmtree.
    orig_rmtree(offloaded_rmtree[0], ignore_errors=True)


async def test_archive_initial_sync_offloads_resolve_archive_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ar, root = _make_archive(tmp_path)
    offloaded: list[str] = []

    async def _spy_run_blocking(_hass: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        offloaded.append(getattr(fn, "__name__", str(fn)))
        return fn(*args, **kwargs)

    monkeypatch.setattr(archive_mod, "run_blocking", _spy_run_blocking)
    ar._async_bg_sync = AsyncMock()  # type: ignore[method-assign]

    await ar._async_initial_sync()

    assert "resolve_archive_dir" in offloaded
    assert offloaded[0] == "resolve_archive_dir"
    assert root.exists()
    ar._async_bg_sync.assert_awaited_once_with(did=None)


async def test_clip_view_returns_403_without_auth_header_and_401_with_bearer(
    tmp_path: Path,
) -> None:
    from aiohttp import web

    ar, root = _make_archive(tmp_path)
    clip_dir = root / "397000173"
    clip_dir.mkdir(parents=True, exist_ok=True)
    jpg_name = "20261218_181309_601937536809697280.jpg"
    (clip_dir / jpg_name).write_bytes(b"\xff\xd8\xff\xd9")

    views: list[Any] = []
    ar.hass.http = SimpleNamespace(register_view=lambda v: views.append(v))
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(attached_video=SimpleNamespace(archive=ar))
    )
    ar.hass.config_entries = SimpleNamespace(
        async_loaded_entries=lambda dom: [entry] if dom == "unihome" else []
    )

    archive_mod.ensure_clip_view_registered(ar.hass)
    assert len(views) == 1
    view = views[0]
    assert view.requires_auth is False

    def _make_req(*, authenticated: bool = False, auth_header: str | None = None) -> Any:
        headers = {"Authorization": auth_header} if auth_header is not None else {}
        return SimpleNamespace(
            app={"hass": ar.hass},
            headers=headers,
            get=lambda k, default=None: authenticated if k == "ha_authenticated" else default,
        )

    # Expired/missing ?authSig= without Authorization header -> 403 (never triggers IP ban).
    for method in (view.get, view.head):
        with pytest.raises(web.HTTPForbidden):
            await method(_make_req(authenticated=False), "397000173", jpg_name)
        with pytest.raises(web.HTTPForbidden):
            await method(_make_req(authenticated=False), "397000173", "missing.jpg")

    # Invalid Authorization Bearer header -> 401 (counted by HA ban middleware).
    for method in (view.get, view.head):
        with pytest.raises(web.HTTPUnauthorized):
            await method(
                _make_req(authenticated=False, auth_header="Bearer invalid"),
                "397000173",
                jpg_name,
            )

    # Authenticated GET and HEAD succeed with 200.
    resp_get = await view.get(_make_req(authenticated=True), "397000173", jpg_name)
    assert isinstance(resp_get, web.FileResponse)
    assert resp_get.headers.get("Content-Type") == "image/jpeg"
    resp_head = await view.head(_make_req(authenticated=True), "397000173", jpg_name)
    assert resp_head.status == 200
    assert resp_head.content_type == "image/jpeg"
