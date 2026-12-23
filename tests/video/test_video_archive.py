# ruff: noqa: E402, F401, F811, F821, F822
"""Unit tests for Xiaomi SmartCamera event clip local archiving, pruning, and media source."""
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
import base64
import importlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from custom_components.unihome.video import (
    DEFAULT_ARCHIVE_OPTIONS,
    VideoManager,
    normalize_archive_options,
    parse_hls_playlist,
    resolve_archive_dir,
)
from custom_components.unihome.video.archive import (
    EVENT_CLIP_SAVED,
    build_clip_stem,
    decrypt_aes_cbc_pkcs7,
    delete_clip_sync,
    is_xiaomi_archive_candidate,
    prune_archive_sync,
)
from unihome.core.spec import DeviceSpec, SpecService, Urn
from unihome.core.types import DeviceInfo, TransportKind
from unihome.transports.cloud import MemoryTokenStore
_load_split_part('_test_video_archive_part_1', globals())
_load_split_part('_test_video_archive_part_2', globals())


def test_mp4_unlink_failure_preserves_sidecars_and_stops_eviction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MP4 unlink failure must preserve .jpg/.json, report failed=1, and not evict newer clips."""
    from custom_components.unihome.video.archive import _delete_clip_with_meta_sync

    root = tmp_path / "clips"
    d_dir = root / "cam1"
    d_dir.mkdir(parents=True)
    stems = [
        build_clip_stem(1800000000000, "old1"),
        build_clip_stem(1800000005000, "new1"),
    ]
    for idx, stem in enumerate(stems):
        (d_dir / f"{stem}.mp4").write_bytes(b"M" * 1024)
        (d_dir / f"{stem}.jpg").write_bytes(b"\xff\xd8JPG\xff\xd9")
        (d_dir / f"{stem}.json").write_text(
            json.dumps({"create_time_ms": 1800000000000 + idx * 5000, "file_id": f"fid{idx}"}),
            encoding="utf-8",
        )

    orig_unlink = Path.unlink

    def _fail_mp4_unlink(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.suffix == ".mp4":
            raise OSError("simulated mp4 unlink failure")
        orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _fail_mp4_unlink)

    res = prune_archive_sync(root, max_mb=0, max_days=0, max_files=1)
    assert res["deleted"] == 0
    assert res["freed_bytes"] == 0
    assert res["failed"] == 1
    assert res["clip_count"] == 2
    assert len(list(d_dir.glob("*.mp4"))) == 2
    assert len(list(d_dir.glob("*.jpg"))) == 2
    assert len(list(d_dir.glob("*.json"))) == 2

    # Pass 1 per-device cap also stops evicting newer clips for cam1 after failure
    res_ov = prune_archive_sync(
        root, max_mb=0, max_days=0, max_files=0, device_overrides={"cam1": {"max_files": 1}}
    )
    assert res_ov["deleted"] == 0
    assert res_ov["failed"] == 1
    assert res_ov["clip_count"] == 2

    assert delete_clip_sync(root, "cam1", f"{stems[0]}.mp4") is False
    assert _delete_clip_with_meta_sync(root, "cam1", f"{stems[0]}.mp4") == (False, "", None)
    assert len(list(d_dir.glob("*.jpg"))) == 2
    assert len(list(d_dir.glob("*.json"))) == 2


def test_scan_clips_sync_limit_reads_minimal_sidecars_and_did_filter_skips_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_scan_clips_sync(limit=1) reads <= 1 sidecar among 102 clips, and did_filter skips other cameras."""
    from custom_components.unihome.video.archive import _scan_clips_sync

    root = tmp_path / "clips"
    cam_a = root / "cam_a"
    cam_b = root / "cam_b"
    cam_a.mkdir(parents=True)
    cam_b.mkdir(parents=True)

    for i in range(102):
        stem = build_clip_stem(1800000000000 + i * 1000, f"item{i:03d}")
        (cam_a / f"{stem}.mp4").write_bytes(b"V" * 16)
        (cam_a / f"{stem}.json").write_text(json.dumps({"file_id": f"item{i:03d}"}), encoding="utf-8")

    b_stem = build_clip_stem(1800000999000, "other_cam")
    (cam_b / f"{b_stem}.mp4").write_bytes(b"B" * 16)
    (cam_b / f"{b_stem}.json").write_text(json.dumps({"file_id": "other_cam"}), encoding="utf-8")

    reads: list[Path] = []
    orig_read_text = Path.read_text

    def _tracked_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        reads.append(self)
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _tracked_read_text)

    got_a = _scan_clips_sync(root, limit=1, did_filter="cam_a")
    assert len(got_a) == 1
    assert got_a[0]["did"] == "cam_a"
    assert got_a[0]["file_id"] == "item101"
    assert len(reads) <= 1

    # Verify did_filter skips unrelated camera directories completely
    reads.clear()
    scandir_targets: list[Path] = []
    orig_scandir = os.scandir

    def _tracked_scandir(path: Any = ".") -> Any:
        scandir_targets.append(Path(path))
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", _tracked_scandir)
    filtered = _scan_clips_sync(root, did_filter="cam_b")
    assert len(filtered) == 1
    assert filtered[0]["did"] == "cam_b"
    assert cam_a not in scandir_targets
    assert root not in scandir_targets


def test_replace_clip_outputs_sync_commits_sidecars_before_mp4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_replace_clip_outputs_sync writes .jpg and .json before os.replace commits .mp4, cleaning up on failure."""
    from custom_components.unihome.video.archive import _replace_clip_outputs_sync

    dst_dir = tmp_path / "cam1"
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True)
    out_mp4 = work_dir / "out.mp4"
    out_mp4.write_bytes(b"MP4DATA")
    dst_mp4 = dst_dir / "20261218_120000_c1.mp4"
    dst_thumb = dst_dir / "20261218_120000_c1.jpg"
    dst_json = dst_dir / "20261218_120000_c1.json"

    events: list[str] = []
    orig_replace = os.replace

    def _spy_replace(src: Any, dst: Any) -> None:
        dst_p = Path(dst)
        if dst_p == dst_mp4:
            # Sidecars must already exist on disk before dst_mp4 is committed
            assert dst_thumb.is_file()
            assert dst_json.is_file()
            events.append("mp4")
        elif dst_p == dst_thumb:
            events.append("jpg")
        elif dst_p == dst_json:
            events.append("json")
        orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", _spy_replace)
    total = _replace_clip_outputs_sync(
        out_mp4,
        dst_mp4,
        b"\xff\xd8THUMB\xff\xd9",
        dst_thumb,
        {"file_id": "c1"},
        dst_json,
    )
    assert events == ["jpg", "json", "mp4"]
    assert total == dst_mp4.stat().st_size + dst_thumb.stat().st_size + dst_json.stat().st_size

    # When os.replace fails on dst_mp4, staged .jpg and .json are cleaned up
    out_mp4_2 = work_dir / "out2.mp4"
    out_mp4_2.write_bytes(b"MP4DATA2")
    dst_mp4_2 = dst_dir / "20261218_120001_c2.mp4"
    dst_thumb_2 = dst_dir / "20261218_120001_c2.jpg"
    dst_json_2 = dst_dir / "20261218_120001_c2.json"

    def _fail_mp4_replace(src: Any, dst: Any) -> None:
        if Path(dst) == dst_mp4_2:
            raise OSError("disk full")
        orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", _fail_mp4_replace)
    with pytest.raises(OSError, match="disk full"):
        _replace_clip_outputs_sync(
            out_mp4_2,
            dst_mp4_2,
            b"\xff\xd8THUMB2\xff\xd9",
            dst_thumb_2,
            {"file_id": "c2"},
            dst_json_2,
        )
    assert not dst_mp4_2.exists()
    assert not dst_thumb_2.exists()
    assert not dst_json_2.exists()


def test_storage_probe_sync_did_filter_skips_other_camera_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_storage_probe_sync(did_filter=...) only reads that camera's directory and stays fresh after unlink."""
    from types import SimpleNamespace

    from custom_components.unihome.video.archive import _storage_probe_sync

    root = tmp_path / "clips"
    fake_hass = SimpleNamespace(config=SimpleNamespace(media_dirs={"local": str(tmp_path)}))
    for cam in ("cam0", "cam1", "cam2", "cam3"):
        cam_dir = root / cam
        cam_dir.mkdir(parents=True)
        for i in range(4):
            ts = 1780000000000 + i * 1000
            stem = build_clip_stem(ts, f"{cam}_{i}")
            (cam_dir / f"{stem}.mp4").write_bytes(b"X" * 16)
            (cam_dir / f"{stem}.json").write_text(
                json.dumps({"create_time_ms": ts, "name": cam, "file_id": stem, "event_type": "motion"}),
                encoding="utf-8",
            )

    scandir_targets: list[Path] = []
    orig_scandir = os.scandir

    def _tracked_scandir(path: Any = ".") -> Any:
        scandir_targets.append(Path(path))
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", _tracked_scandir)
    for target_cam in ("cam0", "cam3", "unknown"):
        scandir_targets.clear()
        snap = _storage_probe_sync(fake_hass, str(root), did_filter=target_cam, limit=1)
        if target_cam == "unknown":
            assert snap["by_did"] == {}
            assert snap["clips"] == []
            assert all(p.name not in ("cam0", "cam1", "cam2", "cam3") for p in scandir_targets)
        else:
            assert set(snap["by_did"]) == {target_cam}
            assert snap["by_did"][target_cam]["clip_count"] == 4
            assert len(snap["clips"]) == 1 and snap["clips"][0]["did"] == target_cam
            assert all(p.name == target_cam for p in scandir_targets)

    # Deleting the latest clip immediately changes the next query result (no stale cache).
    latest_path = Path(_storage_probe_sync(fake_hass, str(root), did_filter="cam0", limit=1)["clips"][0]["path"])
    latest_path.unlink()
    after = _storage_probe_sync(fake_hass, str(root), did_filter="cam0", limit=1)
    assert after["by_did"]["cam0"]["clip_count"] == 3
    assert Path(after["clips"][0]["path"]) != latest_path

