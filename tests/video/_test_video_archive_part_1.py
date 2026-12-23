# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_archive' == '__init__' else _il.import_module('.test_video_archive', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _encrypt_aes_cbc_pkcs7(plain: bytes, key: bytes, iv: bytes) -> bytes:
    pad_len = 16 - (len(plain) % 16)
    padded = plain + bytes([pad_len]) * pad_len
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return enc.update(padded) + enc.finalize()
def _make_fake_hass(config_dir: Path) -> Any:
    fired_events: list[tuple[str, dict[str, Any]]] = []
    entries: list[Any] = []

    async def _async_add_executor_job(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    return SimpleNamespace(
        config=SimpleNamespace(
            config_dir=str(config_dir),
            path=lambda *parts: str(config_dir.joinpath(*parts)),
            media_dirs={"local": str(config_dir / "media")},
        ),
        data={},
        bus=SimpleNamespace(async_fire=lambda name, data: fired_events.append((name, dict(data)))),
        fired_events=fired_events,
        config_entries=SimpleNamespace(
            async_loaded_entries=lambda _domain: list(entries),
            _entries=entries,
            async_update_entry=lambda entry, options=None: setattr(entry, "options", dict(options or {})),
        ),
        async_add_executor_job=_async_add_executor_job,
    )
def test_normalize_archive_options_bounds_and_dedup() -> None:
    norm0 = normalize_archive_options(None)
    assert norm0 == DEFAULT_ARCHIVE_OPTIONS
    assert norm0["enabled"] is False

    norm = normalize_archive_options({
        "enabled": True,
        "storage_dir": "  /Volumes/Cache/clips\x00  ",
        "max_mb": 10,
        "max_days": 99999,
        "max_files": -5,
        "poll_interval_s": 12,
        "devices": ["397000173", "", "397000173", "1002"],
        "save_thumbnail": False,
    })
    assert norm["enabled"] is True
    assert norm["storage_dir"] == "/Volumes/Cache/clips"
    assert norm["max_mb"] == 50
    assert norm["max_days"] == 3650
    assert norm["max_files"] == 0
    assert norm["poll_interval_s"] == 60
    assert norm["devices"] == ["397000173", "1002"]
    assert norm["save_thumbnail"] is False
def test_resolve_archive_dir_rejects_unsafe_paths(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "ha_cfg"
    cfg_dir.mkdir()
    (cfg_dir / ".storage").mkdir()
    hass = _make_fake_hass(cfg_dir)

    assert resolve_archive_dir(hass, "") == (cfg_dir / "media" / "unihome_clips").resolve()

    custom = tmp_path / "sd_clips"
    resolved = resolve_archive_dir(hass, str(custom), validate_writable=True)
    assert resolved == custom.resolve()
    assert resolved.is_dir()

    for bad in ("/", "/etc", str(cfg_dir), str(cfg_dir / ".storage"), str(cfg_dir / ".storage" / "clips")):
        with pytest.raises(ValueError):
            resolve_archive_dir(hass, bad)
def test_parse_hls_playlist_and_aes_cbc_roundtrip() -> None:
    key1 = b"0123456789abcdef"
    key1_b64 = base64.b64encode(key1).decode("ascii")
    iv_hex = "00112233445566778899aabbccddeeff"
    m3u8 = (
        "#EXTM3U\n"
        "#EXT-X-VERSION:7\n"
        "#EXT-X-MEDIA-SEQUENCE:5\n"
        f'#EXT-X-KEY:METHOD=AES-128,URI="https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/key?did=1",IV=0x{iv_hex}\n'
        "#EXTINF:1.4,\n"
        "https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/file.mp4?s=1\n"
        "#EXT-X-DISCONTINUITY\n"
        f'#EXT-X-KEY:METHOD=AES-128,URI="data:text/plain;base64,{key1_b64}"\n'
        "#EXTINF:4.2,\n"
        "/common/app/play/v1/file.mp4?s=2\n"
        "#EXT-X-ENDLIST\n"
    )
    segs = parse_hls_playlist(m3u8, base_url="https://app.processor.smartcamera.api.io.mi.com")
    assert len(segs) == 2
    assert segs[0].key_method == "AES-128"
    assert segs[0].iv == bytes.fromhex(iv_hex)
    assert segs[1].sequence == 6
    assert segs[1].iv == (6).to_bytes(16, "big")
    assert segs[1].url == "https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/file.mp4?s=2"

    payload = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00" + b"abcd" * 5
    enc = _encrypt_aes_cbc_pkcs7(payload, key1, bytes.fromhex(iv_hex))
    assert decrypt_aes_cbc_pkcs7(enc, key1, bytes.fromhex(iv_hex)) == payload

    with pytest.raises(ValueError):
        decrypt_aes_cbc_pkcs7(enc, b"short", bytes.fromhex(iv_hex))
    with pytest.raises(ValueError):
        decrypt_aes_cbc_pkcs7(enc[:-1], key1, bytes.fromhex(iv_hex))
def test_is_xiaomi_archive_candidate_filters_plain_locks() -> None:
    cateye = DeviceInfo(did="397000173", model="loock.cateye.v02", name="智能猫眼", online=True)
    lock_only = DeviceInfo(did="1084760744", model="lumi.lock.bmcn04", name="入户门锁", online=True)
    lock_v5 = DeviceInfo(did="blt.3.fcl201abc", model="loock.lock.fcl201", name="鹿客智能锁V5 Max", online=True)
    fcl201_spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:lock:0000A038:loock-fcl201:1"),
        services={
            2: SpecService(siid=2, urn=Urn.parse("urn:miot-spec-v2:service:lock:00007855:loock-fcl201:1")),
            7: SpecService(siid=7, urn=Urn.parse("urn:miot-spec-v2:service:video-doorbell:00007863:loock-fcl201:1")),
            9: SpecService(siid=9, urn=Urn.parse("urn:miot-spec-v2:service:p2p-stream:00007881:loock-fcl201:1")),
        },
    )
    assert not hasattr(fcl201_spec.services[7], "type")

    assert is_xiaomi_archive_candidate("397000173", cateye, [TransportKind.CLOUD_HTTP], None) is True
    assert is_xiaomi_archive_candidate("1084760744", lock_only, [TransportKind.CLOUD_HTTP], None) is False
    assert is_xiaomi_archive_candidate("blt.3.plainlock", lock_only, [TransportKind.CLOUD_HTTP], None) is False
    # BLE+Wi-Fi video smart lock with real DeviceSpec (SpecService has .name/.urn, no .type)
    assert is_xiaomi_archive_candidate("1099001122", lock_v5, [TransportKind.CLOUD_HTTP], fcl201_spec) is True
    assert is_xiaomi_archive_candidate("blt.3.fcl201abc", lock_v5, [TransportKind.CLOUD_HTTP], fcl201_spec) is True
    # Pure BLE-only device (no cloud transport) must remain excluded
    assert is_xiaomi_archive_candidate("blt.3.fcl201abc", lock_v5, [TransportKind.BLE], fcl201_spec) is False
    assert is_xiaomi_archive_candidate("blt.3.abc", cateye, [TransportKind.BLE], None) is False
    # Non-Xiaomi ecosystem prefixes must remain excluded
    assert is_xiaomi_archive_candidate("esphome:cam1", cateye, [TransportKind.CLOUD_HTTP], fcl201_spec) is False
    assert is_xiaomi_archive_candidate("haier:cam1", cateye, [TransportKind.CLOUD_HTTP], fcl201_spec) is False
def test_prune_and_delete_archive_preserve_user_files(tmp_path: Path) -> None:
    root = tmp_path / "clips"
    d_dir = root / "397000173"
    d_dir.mkdir(parents=True)

    # Unrelated user file & symlink must never be deleted by prune_archive_sync
    user_note = d_dir / "notes.txt"
    user_note.write_text("keep me", encoding="utf-8")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"X" * 1024)
    sym = d_dir / "20261218_120000_sym1.mp4"
    os.symlink(outside, sym)

    now_ms = int(time.time() * 1000)
    stems = [
        (now_ms - 40 * 86_400_000, build_clip_stem(now_ms - 40 * 86_400_000, "old1")),
        (now_ms - 3 * 3600_000, build_clip_stem(now_ms - 3 * 3600_000, "mid1")),
        (now_ms - 2 * 3600_000, build_clip_stem(now_ms - 2 * 3600_000, "mid2")),
        (now_ms - 1 * 3600_000, build_clip_stem(now_ms - 1 * 3600_000, "new1")),
    ]
    for c_ms, stem in stems:
        (d_dir / f"{stem}.mp4").write_bytes(b"M" * (600 * 1024))
        (d_dir / f"{stem}.jpg").write_bytes(b"\xff\xd8JPG")
        (d_dir / f"{stem}.json").write_text(json.dumps({"create_time_ms": c_ms, "file_id": stem}), encoding="utf-8")

    # Enforce max_days=30 and max_mb=1 (~1024 KB cap -> drops old1 by age, then mid1/mid2 by size, keeping new1)
    res = prune_archive_sync(root, max_mb=1, max_days=30, max_files=0)
    assert res["deleted"] == 3
    assert res["clip_count"] == 1
    assert (d_dir / f"{stems[-1][1]}.mp4").is_file()
    assert user_note.is_file()
    assert sym.is_symlink()
    assert outside.is_file()

    # Traversal / invalid filename rejected; valid clip deleted
    with pytest.raises(ValueError):
        delete_clip_sync(root, "../etc", f"{stems[-1][1]}.mp4")
    with pytest.raises(ValueError):
        delete_clip_sync(root, "397000173", "notes.txt")
    assert delete_clip_sync(root, "397000173", f"{stems[-1][1]}.mp4") is True
    assert not (d_dir / f"{stems[-1][1]}.mp4").exists()
    assert not (d_dir / f"{stems[-1][1]}.jpg").exists()
@pytest.mark.asyncio
async def test_video_archive_sync_downloads_decrypts_dedups_and_fires_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    clip_dir = tmp_path / "sd_clips"
    hass = _make_fake_hass(cfg_dir)

    opts = {
        "video": {
            "enabled": True,
            "idle_ttl_s": 45,
            "sources": {},
            "lock_cameras": {},
            "archive": {
                "enabled": True,
                "storage_dir": str(clip_dir),
                "max_mb": 512,
                "max_days": 30,
                "max_files": 0,
                "devices": [],
                "poll_interval_s": 300,
                "save_thumbnail": True,
            },
        }
    }
    entry = SimpleNamespace(entry_id="e1", options=opts)
    cateye = DeviceInfo(did="397000173", model="loock.cateye.v02", name="智能猫眼", online=True)
    hub = SimpleNamespace(
        devices={"397000173": cateye},
        sources=lambda _d: [TransportKind.CLOUD_HTTP],
        spec_for=lambda _d: None,
    )
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        hub=hub,
        excluded=set(),
        manager=SimpleNamespace(
            known={"397000173_camera"},
            _known_by_did={"397000173": {"397000173_camera"}},
            objects={"397000173_camera": SimpleNamespace(did="397000173", entity_id="camera.cat")},
        ),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    rt.attached_video = mgr
    hass.config_entries._entries.append(SimpleNamespace(entry_id="e1", runtime_data=rt))

    key = b"1234567890abcdef"
    iv = bytes.fromhex("11112222333344445555666677778888")
    seg0_plain = b"\x00\x00\x00\x20ftypisomseg0data"
    seg1_plain = b"\x00\x00\x00\x20ftypisomseg1data"
    seg0_enc = _encrypt_aes_cbc_pkcs7(seg0_plain, key, iv)
    seg1_enc = _encrypt_aes_cbc_pkcs7(seg1_plain, key, iv)

    key_url = "https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/key?did=397000173"
    seg0_url = "https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/file.mp4?s=0"
    seg1_url = "https://app.processor.smartcamera.api.io.mi.com/common/app/play/v1/file.mp4?s=1"
    m3u8_text = (
        "#EXTM3U\n"
        f'#EXT-X-KEY:METHOD=AES-128,URI="{key_url}",IV=0x{iv.hex()}\n'
        "#EXTINF:2.0,\n"
        f"{seg0_url}\n"
        "#EXT-X-DISCONTINUITY\n"
        "#EXTINF:3.0,\n"
        f"{seg1_url}\n"
        "#EXT-X-ENDLIST\n"
    )

    now_ms = int(time.time() * 1000)
    mgr.xiaomi.is_ready = lambda: True  # type: ignore[method-assign]
    mgr.xiaomi.async_list_cloud_events = AsyncMock(  # type: ignore[method-assign]
        return_value=[
            {
                "did": "397000173",
                "model": "loock.cateye.v02",
                "file_id": "fid_incomplete",
                "img_store_id": "img0",
                "event_type": "Pass",
                "create_time_ms": now_ms - 5_000,
                "duration_s": 1.0,
                "is_alarm": True,
                "is_over": False,
                "expire_time_ms": now_ms + 86_400_000,
            },
            {
                "did": "397000173",
                "model": "loock.cateye.v02",
                "file_id": "fid_done_1",
                "img_store_id": "img1",
                "event_type": "Pass:Stay",
                "create_time_ms": now_ms - 60_000,
                "duration_s": 5.0,
                "is_alarm": True,
                "is_over": True,
                "expire_time_ms": now_ms + 86_400_000,
            },
        ]
    )
    mgr.xiaomi.async_fetch_cloud_event_m3u8 = AsyncMock(return_value=m3u8_text)  # type: ignore[method-assign]
    mgr.xiaomi.async_download_cloud_still_by_id = AsyncMock(return_value=b"\xff\xd8JPEG\xff\xd9")  # type: ignore[method-assign]

    # Mock ffmpeg availability + subprocess_exec so test works even without ffmpeg on PATH
    mgr.supervisor._ffmpeg_checked = True
    mgr.supervisor._ffmpeg = "/usr/bin/ffmpeg"

    async def _fake_exec(*cmd: str, **_kw: Any) -> Any:
        out_path = Path(cmd[-1])
        list_idx = cmd.index("-i") + 1
        list_path = Path(cmd[list_idx])
        combined = bytearray()
        for line in list_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("file '") and line.endswith("'"):
                combined.extend((list_path.parent / line[6:-1]).read_bytes())
        out_path.write_bytes(bytes(combined))

        class _Proc:
            returncode = 0

            async def communicate(self) -> tuple[bytes, bytes]:
                return b"", b""

            def kill(self) -> None:
                pass

            async def wait(self) -> int:
                return 0

        return _Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)

    class _Resp:
        def __init__(self, body: bytes) -> None:
            self.status = 200
            self.headers: dict[str, str] = {}
            self.content = SimpleNamespace(read=AsyncMock(side_effect=[body, b""]))

        async def __aenter__(self) -> _Resp:
            return self

        async def __aexit__(self, *_a: Any) -> bool:
            return False

    blobs = {key_url: key, seg0_url: seg0_enc, seg1_url: seg1_enc}
    fake_session = SimpleNamespace(get=lambda url, **_kw: _Resp(blobs[url]))

    res1 = await mgr.archive.async_sync(session=fake_session)
    assert res1["ok"] is True
    assert res1["saved"] == 1
    assert res1["skipped"] == 1  # recent is_over=False event deferred
    assert res1["errors"] == 0

    clips = await mgr.archive.async_list_clips(signed=False)
    assert len(clips) == 1
    assert clips[0]["did"] == "397000173"
    assert clips[0]["event_type"] == "Pass:Stay"
    assert clips[0]["has_thumb"] is True
    assert Path(clip_dir / "397000173" / clips[0]["filename"]).read_bytes() == seg0_plain + seg1_plain

    assert len(hass.fired_events) == 1
    ev_name, ev_data = hass.fired_events[0]
    assert ev_name == EVENT_CLIP_SAVED
    assert ev_data["entity_id"] == "camera.cat"
    assert ev_data["media_content_id"].startswith("media-source://unihome/clips/397000173/")
    assert "ssecurity" not in json.dumps(ev_data)

    lc = mgr.archive.last_clip("397000173")
    assert lc is not None and lc["media_content_id"] == ev_data["media_content_id"]

    # Second run deduplicates fid_done_1 without re-downloading
    res2 = await mgr.archive.async_sync(session=fake_session)
    assert res2["saved"] == 0
    assert res2["skipped"] == 2

    await mgr.archive.async_stop()
    await mgr.xiaomi.async_close()
@pytest.mark.asyncio
async def test_unihome_media_source_browse_and_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    clip_dir = tmp_path / "sd_clips"
    hass = _make_fake_hass(cfg_dir)

    opts = {
        "video": {
            "enabled": True,
            "idle_ttl_s": 45,
            "sources": {},
            "lock_cameras": {},
            "archive": {
                "enabled": True,
                "storage_dir": str(clip_dir),
                "max_mb": 512,
                "max_days": 30,
                "max_files": 0,
                "devices": [],
                "poll_interval_s": 300,
                "save_thumbnail": True,
            },
        }
    }
    entry = SimpleNamespace(entry_id="e1", options=opts)
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        hub=SimpleNamespace(devices={}, sources=lambda _d: (), spec_for=lambda _d: None),
        excluded=set(),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    rt.attached_video = mgr
    hass.config_entries._entries.append(SimpleNamespace(entry_id="e1", runtime_data=rt))

    c_ms = 1797554419000
    stem = build_clip_stem(c_ms, "clip42")
    d_dir = clip_dir / "397000173"
    d_dir.mkdir(parents=True)
    (d_dir / f"{stem}.mp4").write_bytes(b"MP4DATA")
    (d_dir / f"{stem}.jpg").write_bytes(b"\xff\xd8JPG\xff\xd9")
    (d_dir / f"{stem}.json").write_text(
        json.dumps({"name": "智能猫眼", "event_type": "Pass", "create_time_ms": c_ms, "duration_s": 6.5}),
        encoding="utf-8",
    )

    # Stub HA media_source + media_player classes cleanly for offline unit test
    import homeassistant.components.media_player as mp_mod
    monkeypatch.setattr(mp_mod, "BrowseError", RuntimeError, raising=False)
    monkeypatch.setattr(mp_mod, "MediaClass", SimpleNamespace(DIRECTORY="directory", VIDEO="video"), raising=False)
    monkeypatch.setattr(mp_mod, "MediaType", SimpleNamespace(VIDEO="video"), raising=False)

    ms_mod = ModuleType("homeassistant.components.media_source")

    class _Unresolvable(Exception):
        pass

    class _BrowseMediaSource:
        def __init__(self, **kw: Any) -> None:
            for k, v in kw.items():
                setattr(self, k, v)

    class _MediaSource:
        def __init__(self, domain: str) -> None:
            self.domain = domain

    @dataclass
    class _PlayMedia:
        url: str
        mime_type: str
        path: Path | None = field(kw_only=True, default=None)

    class _MediaSourceItem:
        def __init__(self, identifier: str) -> None:
            self.identifier = identifier

    ms_mod.BrowseMediaSource = _BrowseMediaSource  # type: ignore[attr-defined]
    ms_mod.MediaSource = _MediaSource  # type: ignore[attr-defined]
    ms_mod.MediaSourceItem = _MediaSourceItem  # type: ignore[attr-defined]
    ms_mod.PlayMedia = _PlayMedia  # type: ignore[attr-defined]
    ms_mod.Unresolvable = _Unresolvable  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "homeassistant.components.media_source", ms_mod)

    sys.modules.pop("custom_components.unihome.media_source", None)
    uh_ms = importlib.import_module("custom_components.unihome.media_source")
    source = await uh_ms.async_get_media_source(hass)

    root_browse = await source.async_browse_media(_MediaSourceItem(""))
    assert len(root_browse.children) == 1
    assert root_browse.children[0].identifier == "clips/397000173"
    assert root_browse.children[0].title == "智能猫眼"

    dev_browse = await source.async_browse_media(_MediaSourceItem("clips/397000173"))
    assert len(dev_browse.children) == 1
    assert dev_browse.children[0].can_play is True
    assert dev_browse.children[0].identifier == f"clips/397000173/{stem}.mp4"

    play = await source.async_resolve_media(_MediaSourceItem(f"clips/397000173/{stem}.mp4"))
    assert play.url == f"/api/unihome/video/clip/397000173/{stem}.mp4"
    assert play.mime_type == "video/mp4"
    assert play.path == (d_dir / f"{stem}.mp4").resolve()

    with pytest.raises(_Unresolvable):
        await source.async_resolve_media(_MediaSourceItem("clips/397000173/../../etc/passwd"))
    with pytest.raises(_Unresolvable):
        await source.async_resolve_media(_MediaSourceItem("clips/397000173/20261218_000000_missing.mp4"))

    await mgr.xiaomi.async_close()
def test_normalize_archive_selection_mode_and_overrides() -> None:
    d_all = normalize_archive_options({"enabled": True, "devices": []})
    assert d_all["selection_mode"] == "all"
    assert d_all["device_overrides"] == {}

    d_sel = normalize_archive_options({"enabled": True, "devices": ["cam1"]})
    assert d_sel["selection_mode"] == "selected"
    assert d_sel["devices"] == ["cam1"]

    d_empty_sel = normalize_archive_options({"enabled": True, "selection_mode": "selected", "devices": []})
    assert d_empty_sel["selection_mode"] == "selected"
    assert d_empty_sel["devices"] == []

    d_ov = normalize_archive_options({
        "device_overrides": {
            "cam1": {"max_mb": 10, "max_days": 5, "max_files": 20},
            "cam_blank": {"max_mb": "", "max_days": "", "max_files": ""},
            "": {"max_mb": 500},
        }
    })
    assert d_ov["device_overrides"] == {"cam1": {"max_mb": 50, "max_days": 5, "max_files": 20}}
def test_prune_archive_sync_per_device_overrides_and_global_cap(tmp_path: Path) -> None:
    root = tmp_path / "clips"
    now_ms = int(time.time() * 1000)

    def _mk(did: str, age_days: int, size_bytes: int, fid: str) -> Path:
        d = root / did
        d.mkdir(parents=True, exist_ok=True)
        ts = now_ms - age_days * 86_400_000
        stem = build_clip_stem(ts, fid)
        p = d / f"{stem}.mp4"
        p.write_bytes(b"x" * size_bytes)
        (d / f"{stem}.json").write_text(json.dumps({"create_time_ms": ts, "file_id": fid}), encoding="utf-8")
        return p

    old_a = _mk("cam_a", 10, 100, "a1")  # dropped by cam_a max_days=3
    mid_a = _mk("cam_a", 1, 100, "a2")   # dropped by cam_a max_files=1
    new_a = _mk("cam_a", 0, 100, "a3")   # kept
    old_b = _mk("cam_b", 10, 100, "b1")  # global max_days=30 allows, kept after pass 1
    new_b = _mk("cam_b", 0, 100, "b2")   # kept

    res = prune_archive_sync(
        root,
        max_mb=2048,
        max_days=30,
        max_files=2,
        device_overrides={"cam_a": {"max_days": 3, "max_files": 1}},
    )
    assert res["deleted"] == 3
    assert not old_a.exists() and not mid_a.exists() and new_a.exists()
    assert not old_b.exists() and new_b.exists()

    # Per-device max_mb cap
    root2 = tmp_path / "clips_mb"
    (root2 / "cam_c").mkdir(parents=True)
    for i, age in enumerate((3, 2, 1)):
        ts = now_ms - age * 1000
        stem = build_clip_stem(ts, f"c{i}")
        (root2 / "cam_c" / f"{stem}.mp4").write_bytes(b"y" * (700 * 1024))
        (root2 / "cam_c" / f"{stem}.json").write_text(json.dumps({"create_time_ms": ts, "file_id": f"c{i}"}))
    # max_mb=50 global, no override drops; with 1 MB override on cam_c, keep newest 1 clip (<1 MB vs 2*700 KB)
    # Since minimum clamped MB is 50 MB in normalize, direct prune_archive_sync accepts arbitrary MB=1
    res_mb = prune_archive_sync(root2, max_mb=2048, max_days=30, max_files=0, device_overrides={"cam_c": {"max_mb": 1}})
    assert res_mb["deleted"] == 2
    assert res_mb["clip_count"] == 1
