"""Controlled empty archive files, no real video or account."""

import time
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock, AsyncMock
from tests.video.test_video_archive import _make_fake_hass
from custom_components.unihome.video import archive as a


def archive(tmp_path):
    h = _make_fake_hass(tmp_path)
    cfg = dict(a.DEFAULT_ARCHIVE_OPTIONS, enabled=True, max_days=1, max_files=100)
    api = NS(is_ready=lambda: True, _endpoints=lambda: None, invalidate_still=Mock())
    manager = NS(
        config=lambda: {"archive": cfg},
        xiaomi=api,
        supervisor=NS(async_has_ffmpeg=AsyncMock(), ffmpeg_path=""),
    )
    ar = a.VideoClipArchive(h, manager, NS())
    ar._eligible_entries = lambda: [("camA", "A", "m"), ("camB", "B", "m")]
    ar._notify_camera_state = Mock()
    return ar, a.resolve_archive_dir(h, cfg["storage_dir"], validate_writable=True)


def add_clip(root, did, fid, ts):
    d = root / did
    d.mkdir(parents=True, exist_ok=True)
    stem = a.build_clip_stem(ts, fid)
    (d / (stem + ".mp4")).touch()
    (d / (stem + ".json")).write_text(
        json.dumps(dict(create_time_ms=ts, file_id=fid, duration_s=3, is_over=True))
    )
    return d / (stem + ".mp4")


async def test_prune_updates_last(tmp_path):
    ar, root = archive(tmp_path)
    path = add_clip(root, "camA", "expired", int(time.time() * 1000) - 3 * 86400000)
    await ar._ensure_seen_loaded(root)
    assert ar.last_clip("camA")
    await ar.async_prune()
    assert not path.exists()
    print("pruned last file", not path.exists(), "last_clip present", bool(ar.last_clip("camA")))
    assert ar.last_clip("camA") is None


async def test_seen_is_scoped_to_camera(tmp_path):
    ar, root = archive(tmp_path)
    now = int(time.time() * 1000)
    add_clip(root, "camA", "shared", now)
    ar.manager.xiaomi.async_list_cloud_events = AsyncMock(
        return_value=[
            dict(file_id="shared", did="camB", duration_s=3, is_over=True, create_time_ms=now)
        ]
    )

    async def save(**kw):
        add_clip(root, "camB", "shared", now)
        return dict(
            create_time_ms=now,
            duration_s=3,
            event_type="motion",
            media_content_id="m",
            thumbnail_url="",
            size_bytes=1,
            filename="demo.mp4",
            path="demo.mp4",
        )

    ar._download_and_save_clip = save
    result = await ar.async_sync(did="camB", session=object())
    print("different camera same file id", "saved", result["saved"], "skipped", result["skipped"])
    assert result["saved"] == 1


async def test_archive_index_bound_after_restart(tmp_path, monkeypatch):
    ar, root = archive(tmp_path)
    monkeypatch.setattr(
        a, "_scan_clips_sync", lambda root: [dict(did="camA", file_id=str(i)) for i in range(12000)]
    )
    await ar._ensure_seen_loaded(root)
    print("synthetic archive index after reload", len(ar._seen))
    assert len(ar._seen) <= 8192


async def test_busy_event_needs_followup(tmp_path):
    ar, _ = archive(tmp_path)
    ar.async_sync = AsyncMock()
    async with ar._lock:
        await ar._async_bg_sync(did="camB")
    import asyncio

    await asyncio.sleep(0)
    queued = bool(ar._event_handles or ar._tasks)
    print("busy event replayed", ar.async_sync.await_count, "queued", queued)
    await ar.async_stop()
    assert ar.async_sync.await_count or queued


async def test_warm_archive_does_not_redownload_newest(tmp_path, monkeypatch):
    ar, root = archive(tmp_path)
    now = int(time.time() * 1000)

    def row(i):
        return dict(
            did="camA", file_id=f"evt{i}", duration_s=3, is_over=True, create_time_ms=now - i * 1000
        )

    add_clip(root, "camA", "evt0", now)
    # A real scan returns newest first. Keep the old history synthetic.
    with monkeypatch.context() as ctx:
        ctx.setattr(a, "_scan_clips_sync", lambda root: [row(i) for i in range(8192)])
        await ar._ensure_seen_loaded(root)
    ar.manager.xiaomi.async_list_cloud_events = AsyncMock(side_effect=[[row(-1)], [row(0)]])
    ar._download_and_save_clip = AsyncMock(
        return_value=dict(
            create_time_ms=now + 1000,
            duration_s=3,
            event_type="motion",
            media_content_id="m",
            thumbnail_url="",
            size_bytes=1,
            filename="demo.mp4",
            path="demo.mp4",
        )
    )
    first = await ar.async_sync(did="camA", session=object())
    assert first["saved"] == 1
    second = await ar.async_sync(did="camA", session=object())
    print(
        "newest already archived download attempts",
        ar._download_and_save_clip.await_count,
        "second saved",
        second["saved"],
    )
    assert ar._download_and_save_clip.await_count == 1
