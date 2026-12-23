# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_archive' == '__init__' else _il.import_module('.test_video_archive', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.mark.asyncio
async def test_per_device_target_ws_actions_hydration_delete_and_entity_lookup(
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
                "enabled": False,
                "storage_dir": str(clip_dir),
                "max_mb": 512,
                "max_days": 30,
                "max_files": 0,
                "selection_mode": "selected",
                "devices": [],
                "poll_interval_s": 300,
                "save_thumbnail": True,
            },
        }
    }
    entry = SimpleNamespace(entry_id="e1", options=opts)
    cam1 = DeviceInfo(did="397000173", model="loock.cateye.v02", name="猫眼", online=True)
    cam2 = DeviceInfo(did="1002", model="isa.camera.hlc7", name="客厅", online=True)
    non_xm = DeviceInfo(did="esphome:abc", model="g2h", name="ESP", online=True)

    writes: list[str] = []
    ent_cat = SimpleNamespace(did="397000173", entity_id="camera.cat", async_write_ha_state=lambda: writes.append("cat"))
    hub = SimpleNamespace(
        devices={"397000173": cam1, "1002": cam2, "esphome:abc": non_xm},
        sources=lambda _d: [TransportKind.CLOUD_HTTP],
        spec_for=lambda _d: None,
    )
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: entry.options.get(k, d),
        hub=hub,
        excluded=set(),
        manager=SimpleNamespace(
            known={"397000173_camera"},
            _known_by_did={"397000173": {"397000173_camera"}},
            objects={"397000173_camera": ent_cat},
        ),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    rt.attached_video = mgr
    hass.config_entries._entries.append(SimpleNamespace(entry_id="e1", runtime_data=rt))

    # _target_entries: selected + [] => empty; only_did rejects non-Xiaomi
    assert mgr.archive._target_entries() == []
    assert mgr.archive._target_entries(only_did="esphome:abc") == []
    assert mgr.archive._find_camera_entity_id("397000173") == "camera.cat"

    # Seed clips for cam1 + removed cam99 to test startup hydration & archived_only_devices
    now_ms = int(time.time() * 1000)
    for idx, (did, name, fid, ts) in enumerate([
        ("397000173", "猫眼", "f_old", now_ms - 10_000),
        ("397000173", "猫眼", "f_new", now_ms - 5_000),
        ("99999", "旧门铃", "f_gone", now_ms - 8_000),
    ]):
        dd = clip_dir / did
        dd.mkdir(parents=True, exist_ok=True)
        stem = build_clip_stem(ts, fid)
        (dd / f"{stem}.mp4").write_bytes(b"MP4" * (idx + 1))
        (dd / f"{stem}.json").write_text(
            json.dumps({"did": did, "name": name, "file_id": fid, "event_type": "Pass", "create_time_ms": ts, "duration_s": 4.0}),
            encoding="utf-8",
        )

    await mgr.archive._ensure_seen_loaded(clip_dir)
    lc0 = mgr.archive.last_clip("397000173")
    assert lc0 is not None
    assert "f_new" in str(lc0["media_content_id"])

    # Delete newest clip promotes f_old and remembers ("397000173", "f_new") in _deleted_fids
    new_fn = f"{build_clip_stem(now_ms - 5_000, 'f_new')}.mp4"
    deleted = await mgr.archive.async_delete_clip("397000173", new_fn)
    assert deleted is True
    assert ("397000173", "f_new") in mgr.archive._deleted_fids
    assert ("397000173", "f_new") not in mgr.archive._seen
    assert "f_old" in str(mgr.archive.last_clip("397000173")["media_content_id"])
    assert writes  # _notify_camera_state invoked

    # WS archive_device_save: turn on cam1 from off + selected=[] -> enables & selects cam1
    # First switch to all+off to verify the "turn on 1 cam from off selects just that cam" UX
    await mgr.async_handle_ws_action("archive_save", {
        "config": {"enabled": False, "storage_dir": str(clip_dir), "selection_mode": "all", "devices": []}
    })
    res_on = await mgr.async_handle_ws_action("archive_device_save", {
        "config": {"did": "397000173", "selected": True, "max_days": 7}
    })
    assert res_on["ok"] is True
    assert res_on["device"]["selected"] is True
    assert res_on["device"]["override"] == {"max_days": 7}
    assert mgr.archive.config()["selection_mode"] == "selected"
    assert mgr.archive.config()["devices"] == ["397000173"]

    # Reject enabling ineligible device
    with pytest.raises(ValueError, match="not eligible"):
        await mgr.async_handle_ws_action("archive_device_save", {"config": {"did": "esphome:abc", "selected": True}})

    # Turning off 1 camera while in "all" mode materializes remaining eligible devices
    await mgr.async_handle_ws_action("archive_save", {
        "config": {"enabled": True, "storage_dir": str(clip_dir), "selection_mode": "all", "devices": []}
    })
    res_off = await mgr.async_handle_ws_action("archive_device_save", {
        "config": {"did": "397000173", "selected": False}
    })
    assert res_off["device"]["selected"] is False
    assert mgr.archive.config()["selection_mode"] == "selected"
    assert mgr.archive.config()["devices"] == ["1002"]

    # archive_list filter_did + archived_only_devices in status
    res_list = await mgr.async_handle_ws_action("archive_list", {"config": {"filter_did": "397000173", "limit": 10}})
    assert len(res_list["clips"]) == 1
    assert res_list["clips"][0]["did"] == "397000173"
    assert res_list["device"]["did"] == "397000173"

    st = await mgr.archive.async_status()
    assert [d["did"] for d in st["archived_only_devices"]] == ["99999"]

    # Fallback lookup via HA registries (dr/er) when manager has no entry
    rt.manager = SimpleNamespace(known=set(), _known_by_did={}, objects={})
    fake_dr = ModuleType("homeassistant.helpers.device_registry")
    fake_er = ModuleType("homeassistant.helpers.entity_registry")
    fake_dr.async_get = lambda _h: SimpleNamespace(  # type: ignore[attr-defined]
        async_get_devices=lambda identifiers=None: [SimpleNamespace(id="dev1", config_entries={"e1"})]
        if identifiers == {("unihome", "1002")}
        else []
    )
    fake_er.async_get = lambda _h: SimpleNamespace(  # type: ignore[attr-defined]
        entities={"camera.ke_ting": SimpleNamespace(entity_id="camera.ke_ting", device_id="dev1")}
    )
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.device_registry", fake_dr)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.entity_registry", fake_er)
    import custom_components.unihome.video.archive as arc_mod
    monkeypatch.setattr(arc_mod, "dr", fake_dr)
    monkeypatch.setattr(arc_mod, "er", fake_er)
    assert mgr.archive._find_camera_entity_id("1002") == "camera.ke_ting"

    await mgr.archive.async_stop()
    await mgr.xiaomi.async_close()
