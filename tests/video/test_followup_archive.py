"""Archive root changes and completion state. Empty MP4 fixtures only."""

import time
import json
from unittest.mock import AsyncMock
import pytest
from tests.video.test_system_archive import a, archive, add_clip


def event(fid, ts):
    return dict(file_id=fid, did="camA", duration_s=15, is_over=True, create_time_ms=ts)


def prepare(ar, ev):
    ar.manager.xiaomi.async_list_cloud_events = AsyncMock(return_value=[ev])

    async def save(**kwargs):
        path = add_clip(kwargs["root"], ev["did"], ev["file_id"], ev["create_time_ms"])
        return dict(
            create_time_ms=ev["create_time_ms"],
            duration_s=15,
            event_type="motion",
            media_content_id="m",
            thumbnail_url="",
            size_bytes=1,
            filename=path.name,
            path=str(path),
        )

    ar._download_and_save_clip = AsyncMock(side_effect=save)


@pytest.mark.parametrize("primed", [False, True])
async def test_first_directory_switch(tmp_path, primed):
    ar, root = archive(tmp_path)
    ar.start()
    try:
        if primed:
            ar.apply_options()
        now = int(time.time() * 1000)
        add_clip(root, "camA", "old", now)
        prepare(ar, event("old", now))
        res = await ar.async_sync(did="camA", session=object())
        assert res["skipped"] == 1 and ar.last_clip("camA")
        new = tmp_path / "separate-archive"
        ar.manager.config()["archive"]["storage_dir"] = str(new)
        ar.apply_options()
        res = await ar.async_sync(did="camA", session=object())
        print(
            "directory switch prior apply",
            primed,
            "new downloads",
            ar._download_and_save_clip.await_count,
            "skipped",
            res["skipped"],
        )
        assert ar._download_and_save_clip.await_count == 1
    finally:
        await ar.async_stop()


@pytest.mark.parametrize("evicted", [False, True])
async def test_incomplete_record_later_completed(tmp_path, monkeypatch, evicted):
    ar, root = archive(tmp_path)
    ts = int(time.time() * 1000) - 180000
    path = add_clip(root, "camA", "short", ts)
    path.write_bytes(b"fixture")
    path.with_suffix(".json").write_text(
        json.dumps(dict(file_id="short", create_time_ms=ts, is_over=False, duration_s=3))
    )
    add_clip(root, "camB", "newer", ts + 1000)
    if evicted:
        monkeypatch.setattr(a, "_MAX_SEEN_CLIPS", 1)
    prepare(ar, event("short", ts))
    res = await ar.async_sync(did="camA", session=object())
    print(
        "3s partial -> 15s complete, evicted",
        evicted,
        "download calls",
        ar._download_and_save_clip.await_count,
        "seen",
        ar._seen.get(("camA", "short")),
        "skipped",
        res["skipped"],
    )
    assert ar._download_and_save_clip.await_count == 1


async def test_late_old_event_keeps_latest(tmp_path):
    ar, root = archive(tmp_path)
    now = int(time.time() * 1000)
    add_clip(root, "camA", "recent", now)
    prepare(ar, event("older", now - 60000))
    res = await ar.async_sync(did="camA", session=object())
    current = ar.last_clip("camA")["create_time_ms"]
    print("backfill saved", res["saved"], "latest moved back ms", now - current)
    assert current == now
