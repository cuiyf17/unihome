# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_subsystem' == '__init__' else _il.import_module('.test_video_subsystem', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_go2rtc_real_binary_put_multi_source_and_delete():
    from custom_components.unihome.video.go2rtc import _find_binary

    binary = _find_binary("go2rtc", ("/opt/homebrew/bin/go2rtc", "/usr/local/bin/go2rtc", "/usr/bin/go2rtc"))
    if not binary:
        pytest.skip("go2rtc binary not installed locally")

    sup = Go2RtcSupervisor(
        SimpleNamespace(async_create_task=asyncio.create_task, bus=None),
        binary_path=binary,
        ffmpeg_path="",
    )

    async def _run() -> None:
        try:
            sources = ["rtsp://127.0.0.1:554/main", "rtsp://127.0.0.1:554/sub"]
            await sup.async_set_stream("cam_regression", sources)
            session, base_url = await sup.ensure_started()
            async with session.get(f"{base_url}/api/streams") as resp:
                assert resp.status == 200
                streams = await resp.json()
            assert "cam_regression" in streams
            producers = [p.get("url") for p in streams["cam_regression"].get("producers") or []]
            assert producers == sources

            await sup.async_delete_stream("cam_regression")
            async with session.get(f"{base_url}/api/streams") as resp:
                assert resp.status == 200
                streams_after = await resp.json()
            assert "cam_regression" not in streams_after
        finally:
            await sup.async_stop()

    asyncio.run(_run())
