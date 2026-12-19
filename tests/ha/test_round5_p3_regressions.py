"""Targeted regression tests for Round 5 P3 cleanup items and Round 6 catches."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.unihome.bridges.omni_bridge import SmartCoreOmniManager
from custom_components.unihome.core.light_groups import LightGroupManager
from custom_components.unihome.runtime import UniHomeRuntime
from custom_components.unihome.video import archive as arc_mod
from unihome.ble.mesh import sig_lightness_to_miot
from unihome.core.types import PropKey, PropValue
from unihome.net.mqtt import _native_close_exc
from unihome.transports.esphome_mesh.api import EspHomeApiError, EspHomeProxyClient


def _load_build_release_zip():
    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / "scripts" / "build_release_zip.py"
    spec = importlib.util.spec_from_file_location("build_release_zip_r5", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_fake_resp(body: bytes | None, status: int = 200) -> SimpleNamespace:
    async def _read(_n: int = -1) -> bytes | None:
        return body

    return SimpleNamespace(status=status, content=SimpleNamespace(read=_read))


class _FakeAsyncCtx:
    def __init__(self, resp: Any) -> None:
        self._resp = resp

    async def __aenter__(self) -> Any:
        return self._resp

    async def __aexit__(self, *_exc: object) -> bool:
        return False


@pytest.mark.asyncio
async def test_r5_21_fast_path_resolves_empty_did_and_forwards_to_confirm_and_readback() -> None:
    did = "did.vrf.1"
    eid = "climate.test_vrf"
    ref = SimpleNamespace(siid=2, piid=1)
    desc = SimpleNamespace(key="climate", props={"on": ref}, options={})
    ent = SimpleNamespace(entity_id=eid, did=did, desc=desc)
    pk = PropKey(did, 2, 1)

    hub = SimpleNamespace(
        set_props=AsyncMock(return_value=[PropValue(pk, True, code=0)]),
        get_props=AsyncMock(return_value=[]),
        spec_for=lambda _d: None,
        cached=lambda k: PropValue(k, True, code=0),
        _unconfirmed_writes={},
    )
    confirm_calls: list[tuple[str, dict[tuple[int, int], object]]] = []
    rt = SimpleNamespace(
        hub=hub,
        manager=SimpleNamespace(objects={"id": ent}),
        schedule_vrf_write_confirm=lambda d, kv: confirm_calls.append((d, dict(kv))),
    )
    mgr = SmartCoreOmniManager(SimpleNamespace(), rt)

    status, key, resolved = await mgr._try_hub_fast_path("", eid, "turn_on", {})
    assert (status, key, resolved) == ("ok", (2, 1), did)

    await mgr._execute_outbound_command({
        "entity_id": eid,
        "did": "",
        "domain": "climate",
        "service": "turn_on",
        "params": {},
    })
    assert confirm_calls == [(did, {(2, 1): True})]

    hub.set_props = AsyncMock(side_effect=TimeoutError("write timeout"))
    await mgr._execute_outbound_command({
        "entity_id": eid,
        "did": "",
        "domain": "climate",
        "service": "turn_on",
        "params": {},
    })
    await asyncio.sleep(0)
    hub.get_props.assert_awaited_once_with([pk])


@pytest.mark.asyncio
async def test_r5_22_light_group_sync_store_none_schedules_backoff() -> None:
    scheduled: list[tuple[str, float]] = []
    created_tasks: list[asyncio.Task[object]] = []

    def _create_task(coro: object) -> asyncio.Task[object]:
        t = asyncio.create_task(coro)  # type: ignore[arg-type]
        created_tasks.append(t)
        return t

    hass = SimpleNamespace(async_create_task=_create_task, data={})
    rt = SimpleNamespace(_stopped=False)
    mgr = LightGroupManager(hass, SimpleNamespace(entry_id="entry-1", options={}), rt)
    mgr._hidden_store_dirty = True
    mgr._get_hidden_store = lambda _eid: None  # type: ignore[method-assign]
    mgr._schedule_hidden_store_retry = lambda *, entry_id, delay_s: scheduled.append((entry_id, delay_s))  # type: ignore[method-assign]

    mgr._schedule_hidden_store_sync(entry_id="entry-1", wanted_hidden=set(), changed=True)
    assert len(created_tasks) == 1
    await created_tasks[0]

    assert mgr._hidden_store_dirty is True
    assert mgr._hidden_store_retry_attempts == 1
    assert scheduled == [("entry-1", 2.0)]


def test_r5_23_vrf_prechecks_do_not_stamp_heavy_read_at(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.excluded = set()
    rt._heavy_read_at = {}
    rt._vrf_poll_tracker = None

    k_diag = PropKey("d1", 9, 1)
    desc = SimpleNamespace(
        key="diag",
        platform="text",
        entity_category=SimpleNamespace(value="diagnostic"),
        props={"info": SimpleNamespace(siid=9, piid=1)},
        options={},
    )
    prop_spec = SimpleNamespace(siid=9, piid=1, format="string", access=("read",))
    spec = SimpleNamespace(prop=lambda _s, _p: prop_spec)

    class _Mgr:
        descs = {"d1": (desc,)}

        def is_disabled(self, _did: str, _key: str) -> bool:
            return False

    rt.manager = _Mgr()
    rt._ent_reg_lookup = lambda: None
    rt.hub = SimpleNamespace(
        cached=lambda k: PropValue(k, "ok", code=0) if k == k_diag else None,
        spec_for=lambda _d: spec,
    )
    monkeypatch.setattr(
        rt,
        "_active_refresh_keys",
        rt._active_refresh_keys,
    )

    out_peek = rt._active_refresh_keys("d1", [k_diag], stamp_heavy=False)
    assert out_peek == [k_diag]
    assert rt._heavy_read_at == {}

    out_stamp = rt._active_refresh_keys("d1", [k_diag], stamp_heavy=True)
    assert out_stamp == [k_diag]
    assert ("d1", 9, 1) in rt._heavy_read_at

    # Verify _has_fast_vrf_targets and _next_fast_vrf_delay pass stamp_heavy=False.
    seen_flags: list[bool] = []

    def _fake_collect(_lt: object, _router: object, *, poll_only_if_no_local: bool | None = None, stamp_heavy: bool = True):
        seen_flags.append(stamp_heavy)
        return []

    monkeypatch.setattr(rt, "_vrf_collect_targets", _fake_collect)
    rt.stack = object()
    rt._poll_interval = 30
    rt._vrf_pilot = SimpleNamespace()
    rt.hub = SimpleNamespace(
        cached=lambda k: PropValue(k, "ok", code=0) if k == k_diag else None,
        spec_for=lambda _d: spec,
        devices={"proxy.646334820.00001": SimpleNamespace(model="090615.aircondition.ktp")},
    )
    monkeypatch.setattr(rt, "_poll_transport_context", lambda: (None, None, None, [object()], object(), False))
    assert rt._has_fast_vrf_targets() is False
    assert rt._next_fast_vrf_delay() > 0
    assert seen_flags == [False, False]


@pytest.mark.asyncio
async def test_r5_24_25_26_archive_rejects_none_oversized_and_empty_segments(tmp_path: Path) -> None:
    hass = SimpleNamespace(
        async_add_executor_job=lambda fn, *args, **kw: asyncio.sleep(0, result=fn(*args, **kw)),
        config=SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p))),
        data={},
    )
    mgr = SimpleNamespace(xiaomi=SimpleNamespace(_endpoints=lambda: SimpleNamespace(
        smartcamera_api_base="https://api.io.mi.com",
        allowed_hosts=("api.io.mi.com",),
    )))
    arc = arc_mod.VideoClipArchive(hass, mgr, SimpleNamespace())
    ep = mgr.xiaomi._endpoints()
    orig_allow = arc_mod._is_allowed_xiaomi_url
    arc_mod._is_allowed_xiaomi_url = lambda _url, _ep: True
    try:
        # None HLS key
        sess_key_none = SimpleNamespace(get=lambda *_a, **_kw: _FakeAsyncCtx(_make_fake_resp(None)))
        with pytest.raises(ValueError, match="empty or unreadable HLS key"):
            await arc._resolve_key_bytes(sess_key_none, "https://api.io.mi.com/key", ep, {})

        async def _run_dl(seg_body: bytes | None):
            m3u8 = "#EXTM3U\n#EXTINF:1.0,\nhttps://api.io.mi.com/seg0.ts\n"
            calls = {"n": 0}

            def _get(_url: str, **_kw: object) -> _FakeAsyncCtx:
                calls["n"] += 1
                if calls["n"] == 1:
                    return _FakeAsyncCtx(_make_fake_resp(seg_body))
                return _FakeAsyncCtx(_make_fake_resp(b""))

            mgr.xiaomi.async_fetch_cloud_event_m3u8 = AsyncMock(return_value=m3u8)
            return await arc._download_and_save_clip(
                root=tmp_path,
                ev={
                    "did": "cam.1",
                    "model": "chuangmi.camera.test",
                    "file_id": "f1",
                    "create_time_ms": 1_700_000_000_000,
                    "duration_s": 1.0,
                    "is_over": True,
                },
                name="Cam",
                endpoints=ep,
                ffmpeg_bin=None,
                max_clip_bytes=64 * 1024 * 1024,
                save_thumb=False,
                sess=SimpleNamespace(get=_get),
            )

        with pytest.raises(RuntimeError, match="unreadable"):
            await _run_dl(None)
        with pytest.raises(ValueError, match="exceeded max segment size"):
            await _run_dl(b"x" * (arc_mod._MAX_SEGMENT_BYTES + 1))
        with pytest.raises(ValueError, match="is empty"):
            await _run_dl(b"")
    finally:
        arc_mod._is_allowed_xiaomi_url = orig_allow


@pytest.mark.asyncio
async def test_r5_27_esphome_bare_timeout_error_preserves_type_name(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _raise_bare_timeout(*_a: object, **_kw: object) -> None:
        raise TimeoutError()

    monkeypatch.setattr(asyncio, "open_connection", _raise_bare_timeout)
    client = EspHomeProxyClient("127.0.0.1", 6053)
    with pytest.raises(EspHomeApiError, match="TimeoutError"):
        await client.connect(timeout=1.0)
    assert client.last_error == "TimeoutError"


def test_r5_30_sig_lightness_pct_scale_floor_at_one() -> None:
    assert sig_lightness_to_miot(101, None, {(2, 2): (0.0, 100.0)}, pct_scale=True) == 1
    assert sig_lightness_to_miot(300, None, {(2, 2): (0.0, 100.0)}, pct_scale=True) == 1
    assert sig_lightness_to_miot(0, None, {(2, 2): (0.0, 100.0)}, pct_scale=True) == 0


def test_r5_36_release_zip_normalizes_gzip_os_header_byte(tmp_path: Path) -> None:
    mod = _load_build_release_zip()
    name = next(iter(mod._GZ_CONVERT_JSON))
    src = tmp_path / "sample.json"
    src.write_text('{"a": 1}', encoding="utf-8")
    out_name, data, _comp = mod._transform_entry(src, name, "{}")
    assert out_name == f"{name}.gz"
    assert data[:2] == b"\x1f\x8b"
    assert data[9] == 0xFF


@pytest.mark.asyncio
async def test_r5_37_archive_cleanup_on_cancel_and_io_lock_serializes_delete(tmp_path: Path) -> None:
    work_dirs: list[Path] = []
    real_mkdtemp = arc_mod.tempfile.mkdtemp

    def _track_mkdtemp(*args: object, **kw: object) -> str:
        p = real_mkdtemp(*args, **kw)
        work_dirs.append(Path(p))
        return p

    hass = SimpleNamespace(
        async_add_executor_job=lambda fn, *args, **kw: asyncio.sleep(0, result=fn(*args, **kw)),
        config=SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p))),
        data={},
    )
    ep = SimpleNamespace(smartcamera_api_base="https://api.io.mi.com", allowed_hosts=("api.io.mi.com",))
    arc = arc_mod.VideoClipArchive(
        hass,
        SimpleNamespace(
            config=lambda: {"archive": {"storage_dir": str(tmp_path / "archive")}},
            xiaomi=SimpleNamespace(_endpoints=lambda: ep),
        ),
        SimpleNamespace(),
    )
    orig_mk = arc_mod.tempfile.mkdtemp
    orig_allow = arc_mod._is_allowed_xiaomi_url
    orig_rb = arc_mod.run_blocking
    arc_mod.tempfile.mkdtemp = _track_mkdtemp
    arc_mod._is_allowed_xiaomi_url = lambda _u, _e: True

    rmtree_started = asyncio.Event()
    allow_rmtree = asyncio.Event()

    async def _delayed_rmtree(h: object, fn: object, *args: object, **kw: object) -> object:
        if fn is arc_mod.shutil.rmtree:
            rmtree_started.set()
            await allow_rmtree.wait()
        return await orig_rb(h, fn, *args, **kw)

    arc_mod.run_blocking = _delayed_rmtree
    try:
        m3u8 = "#EXTM3U\n#EXTINF:1.0,\nhttps://api.io.mi.com/seg0.ts\n"
        arc.manager.xiaomi.async_fetch_cloud_event_m3u8 = AsyncMock(return_value=m3u8)
        dl_task = asyncio.create_task(
            arc._download_and_save_clip(
                root=tmp_path,
                ev={
                    "did": "cam.1",
                    "model": "chuangmi.camera.test",
                    "file_id": "fc",
                    "create_time_ms": 1_700_000_000_000,
                    "duration_s": 1.0,
                    "is_over": True,
                },
                name="Cam",
                endpoints=ep,
                ffmpeg_bin=None,
                max_clip_bytes=1024 * 1024,
                save_thumb=False,
                sess=SimpleNamespace(get=lambda *_a, **_kw: _FakeAsyncCtx(_make_fake_resp(b"boom", status=500))),
            )
        )
        await rmtree_started.wait()
        dl_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await dl_task
        allow_rmtree.set()
        for _ in range(4):
            await asyncio.sleep(0)
            if work_dirs and not work_dirs[0].exists():
                break
        assert work_dirs and not work_dirs[0].exists()
    finally:
        arc_mod.tempfile.mkdtemp = orig_mk
        arc_mod._is_allowed_xiaomi_url = orig_allow
        arc_mod.run_blocking = orig_rb

    # Concurrent async_delete_clip must wait on _io_lock while a replace holds it.
    del_started = asyncio.Event()
    orig_del = arc_mod._delete_clip_with_meta_sync

    def _spy_del(root: Path, did: str, filename: str):
        del_started.set()
        return orig_del(root, did, filename)

    arc_mod._delete_clip_with_meta_sync = _spy_del
    try:
        async with arc._io_lock:
            task = asyncio.create_task(arc.async_delete_clip("cam.1", "20261219_000000_fc.mp4"))
            await asyncio.sleep(0.02)
            assert not del_started.is_set()
        res = await task
        assert res is False
        assert del_started.is_set()
    finally:
        arc_mod._delete_clip_with_meta_sync = orig_del


def test_r5_38_ws_send_error_scrubs_secrets_and_caps_length() -> None:
    from custom_components.unihome.ws import ai as ws_ai, xiaoai as ws_xiaoai
    from unihome.voice.xiaoai_bridge import BridgeSettingsError

    secret = "supersecretvalue1234567890"
    tail = "x" * 260

    conn = MagicMock()
    ws_xiaoai._fail(conn, {"id": 1}, BridgeSettingsError(f"bad token={secret} {tail}"))
    sent = conn.send_error.call_args.args[2]
    assert secret not in sent
    assert len(sent) <= 200

    conn2 = MagicMock()

    class _AiErr(Exception):
        code = "ai_bad"

    ws_ai._fail(conn2, {"id": 2}, _AiErr(f"api_key={secret} {tail}"))
    sent2 = conn2.send_error.call_args.args[2]
    assert secret not in sent2
    assert len(sent2) <= 200


def test_round6_native_close_exc_excludes_io_hub_closed() -> None:
    exc = _native_close_exc("io_hub closed")
    assert isinstance(exc, ConnectionError)
    assert not isinstance(exc, (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError))
