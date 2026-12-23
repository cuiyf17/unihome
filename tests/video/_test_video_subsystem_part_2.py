# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_subsystem' == '__init__' else _il.import_module('.test_video_subsystem', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_webrtc_provider_paces_early_candidates_after_answer(monkeypatch):
    import sys
    import time
    import types

    class _FakeAns:
        def __init__(self, sdp: str) -> None:
            self.sdp = sdp

    class _FakeCand:
        def __init__(self, candidate: str) -> None:
            self.candidate = candidate

    class _FakeWsClient:
        def __init__(self, *_a, **_kw) -> None:
            self._cb = None
            self.closed = False

        def subscribe(self, cb) -> None:
            self._cb = cb

        async def send(self, _msg) -> None:
            assert self._cb is not None
            self._cb(_FakeAns("v=0\r\nm=video 9\r\n"))
            self._cb(_FakeCand("candidate:1 1 udp 2130706431 10.0.0.10 50000 typ host"))
            self._cb(_FakeCand("candidate:2 1 udp 2130706431 10.0.0.10 50001 typ host"))

        async def close(self) -> None:
            self.closed = True

    fake_ws_mod = types.ModuleType("go2rtc_client.ws")
    fake_ws_mod.Go2RtcWsClient = _FakeWsClient
    fake_ws_mod.ReceiveMessages = object
    fake_ws_mod.WebRTCAnswer = _FakeAns
    fake_ws_mod.WebRTCCandidate = _FakeCand
    fake_ws_mod.WebRTCOffer = lambda sdp, ice: (sdp, ice)
    fake_ws_mod.WsError = object
    monkeypatch.setitem(sys.modules, "go2rtc_client", types.ModuleType("go2rtc_client"))
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", fake_ws_mod)

    class _FakeSup:
        _ffmpeg = None
        _registered_streams: dict[str, tuple[str, ...]] = {}

        def acquire_stream_ref(self):
            pass

        def release_stream_ref(self):
            pass

        async def ensure_started(self):
            return object(), "http://localhost"

        async def async_set_stream(self, stream_id: str, sources: list[str]):
            self._registered_streams[stream_id] = tuple(sources)

        async def async_delete_stream(self, stream_id: str):
            self._registered_streams.pop(stream_id, None)

    async def _resolve(_cam):
        return ["rtsp://10.0.0.143:554/stream2"]

    async def _noop(*_a):
        pass

    cam = SimpleNamespace(
        entity_id="camera.chu_fang_she_xiang_tou",
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(configuration=SimpleNamespace(ice_servers=[])),
    )
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c), bus=None)
    prov = UniHomeWebRTCProvider(hass, _FakeSup(), resolve_stream=_resolve, on_close=_noop)  # type: ignore[arg-type]

    sent: list[tuple[float, Any]] = []

    async def _run():
        await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\n", "sess_pace", lambda m: sent.append((time.monotonic(), m)))
        assert len(sent) == 1
        assert type(sent[0][1]).__name__ in ("WebRTCAnswer", "HAWebRTCAnswer")
        await asyncio.sleep(0.08)
        assert len(sent) == 3
        assert (sent[1][0] - sent[0][0]) >= 0.04
        assert sent[1][1].candidate.candidate.startswith("candidate:1 ")
        assert sent[2][1].candidate.candidate.startswith("candidate:2 ")

        # Session close before flush cancels pending candidate timer cleanly.
        sent.clear()
        await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\n", "sess_cancel", lambda m: sent.append((time.monotonic(), m)))
        assert len(sent) == 1
        prov.async_close_session("sess_cancel")
        await asyncio.sleep(0.08)
        assert len(sent) == 1

    asyncio.run(_run())
def test_video_manager_selects_h264_pcma_substream_with_zero_ffmpeg(monkeypatch):
    import sys
    import types

    registered: list[tuple[str, list[str]]] = []

    class _FakeWsClient:
        def __init__(self, *_a, **_kw) -> None:
            pass

        def subscribe(self, _cb) -> None:
            pass

        async def send(self, _msg) -> None:
            pass

    fake_ws_mod = types.ModuleType("go2rtc_client.ws")
    fake_ws_mod.Go2RtcWsClient = _FakeWsClient
    fake_ws_mod.ReceiveMessages = object
    fake_ws_mod.WebRTCAnswer = object
    fake_ws_mod.WebRTCCandidate = object
    fake_ws_mod.WebRTCOffer = lambda sdp, ice: (sdp, ice)
    fake_ws_mod.WsError = object
    monkeypatch.setitem(sys.modules, "go2rtc_client", types.ModuleType("go2rtc_client"))
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", fake_ws_mod)

    async def fake_probe(url: str, **_kw):
        if url.endswith("/stream1"):
            return {"ok": True, "codecs": ["H265", "PCMA"]}
        return {"ok": True, "codecs": ["H264", "PCMA"]}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_rtsp", fake_probe)

    opts = {
        "video": {
            "enabled": True,
            "idle_ttl_s": 45,
            "sources": {
                "rtsp_kitchen": {
                    "kind": "rtsp",
                    "name": "厨房摄像头",
                    "host": "10.0.0.143",
                    "port": 554,
                    "path": "/stream1",
                    "sub_path": "/stream2",
                    "enabled": True,
                }
            },
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c), bus=None)
    mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt)

    async def _fake_start():
        return object(), "http://localhost"

    async def _fake_set(stream_id: str, sources: list[str]):
        registered.append((stream_id, list(sources)))
        mgr.supervisor._registered_streams[stream_id] = tuple(sources)

    mgr.supervisor._ffmpeg = "/opt/homebrew/bin/ffmpeg"
    mgr.supervisor.ensure_started = _fake_start  # type: ignore[method-assign]
    mgr.supervisor.async_set_stream = _fake_set  # type: ignore[method-assign]

    prov = mgr.ensure_provider()
    cam = SimpleNamespace(
        entity_id="camera.chu_fang_she_xiang_tou",
        source_id="rtsp_kitchen",
        stream_source=lambda: asyncio.sleep(0, result="rtsp://10.0.0.143:554/stream1"),
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(configuration=SimpleNamespace(ice_servers=[])),
    )

    chrome_offer = (
        "v=0\r\nm=video 9\r\na=rtpmap:96 H264/90000\r\n"
        "m=audio 9\r\na=rtpmap:111 opus/48000/2\r\na=rtpmap:8 PCMA/8000\r\n"
    )
    safari_offer = (
        "v=0\r\nm=video 9\r\na=rtpmap:98 H265/90000\r\na=rtpmap:96 H264/90000\r\n"
        "m=audio 9\r\na=rtpmap:8 PCMA/8000\r\n"
    )

    async def _run():
        await prov.async_handle_async_webrtc_offer(cam, chrome_offer, "s_chrome", lambda _m: None)
        await prov.async_handle_async_webrtc_offer(cam, safari_offer, "s_safari", lambda _m: None)

    asyncio.run(_run())
    assert registered[0][1] == ["rtsp://10.0.0.143:554/stream2"]
    assert registered[1][1] == ["rtsp://10.0.0.143:554/stream1", "rtsp://10.0.0.143:554/stream2"]
def test_scrub_media_url_redacts_query_secrets():
    from custom_components.unihome.video.go2rtc import scrub_media_url

    raw = "xiaomi://user1:pw123@10.0.0.5:8080/live?did=d1&private_key=SEC_PRIV&sign=SIG_ABC&token=TOK_1&sid=S99"
    cleaned = scrub_media_url(raw)
    assert "pw123" not in cleaned
    assert "SEC_PRIV" not in cleaned
    assert "SIG_ABC" not in cleaned
    assert "TOK_1" not in cleaned
    assert "S99" not in cleaned
    assert "://***@" in cleaned
    assert "private_key=***" in cleaned
    assert "sign=***" in cleaned
def test_webrtc_early_close_during_resolve_leaves_zero_refs():
    sup = Go2RtcSupervisor(SimpleNamespace(async_create_task=asyncio.create_task))
    closed_cams: list[Any] = []
    started_evt = asyncio.Event()
    allow_finish = asyncio.Event()

    async def _slow_resolve(_cam: Any) -> list[str]:
        started_evt.set()
        await allow_finish.wait()
        return ["rtsp://10.0.0.50:554/stream1"]

    async def _on_close(cam: Any) -> None:
        closed_cams.append(cam)

    prov = UniHomeWebRTCProvider(
        SimpleNamespace(async_create_task=asyncio.create_task, data={}),
        sup,
        resolve_stream=_slow_resolve,
        on_close=_on_close,
    )
    cam = SimpleNamespace(
        entity_id="camera.early_close",
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(configuration=SimpleNamespace(ice_servers=[])),
    )

    async def _run() -> None:
        task = asyncio.create_task(prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\n", "sess_early", lambda _m: None))
        await started_evt.wait()
        assert sup.active_count == 1
        prov.async_close_session("sess_early")
        allow_finish.set()
        await task

    asyncio.run(_run())
    assert len(prov._sessions) == 0
    assert sup.active_count == 0
    assert closed_cams == [cam]
def test_go2rtc_client_missing_uses_builtin_ws_fallback(monkeypatch):
    import aiohttp
    from custom_components.unihome.video.go2rtc import _FallbackGo2RtcWsClient, _get_ws_primitives

    monkeypatch.setitem(sys.modules, "go2rtc_client", None)
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", None)
    WsCls, AnsCls, CandCls, OfferCls, ErrCls = _get_ws_primitives()
    assert WsCls is _FallbackGo2RtcWsClient

    sent_payloads: list[dict[str, Any]] = []
    received: list[Any] = []

    class _FakeWs:
        closed = False

        async def send_json(self, payload: dict[str, Any]) -> None:
            sent_payloads.append(payload)

        async def close(self) -> None:
            self.closed = True

        def __aiter__(self):
            async def _gen():
                yield SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    json=lambda: {"type": "webrtc", "value": {"type": "answer", "sdp": "v=0\r\nanswer"}},
                )
                yield SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    json=lambda: {"type": "webrtc/candidate", "value": "candidate:1 1 udp 1 10.0.0.1 9 typ host"},
                )
                yield SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    json=lambda: {"type": "error", "value": "boom"},
                )
            return _gen()

    fake_ws = _FakeWs()

    class _FakeSession:
        async def ws_connect(self, _url: str, **_kw: Any) -> _FakeWs:
            return fake_ws

    async def _run() -> None:
        client = WsCls(_FakeSession(), "http://localhost", source="cam1")
        client.subscribe(received.append)
        await client.send(OfferCls("v=0\r\noffer", []))
        await client.send(CandCls("candidate:local"))
        await asyncio.sleep(0.02)
        await client.close()

    asyncio.run(_run())
    assert sent_payloads[0]["type"] == "webrtc"
    assert sent_payloads[1] == {"type": "webrtc/candidate", "value": "candidate:local"}
    assert any(isinstance(m, AnsCls) and "answer" in m.sdp for m in received)
    assert any(isinstance(m, CandCls) and "candidate:1" in m.candidate for m in received)
    assert any(isinstance(m, ErrCls) and m.error == "boom" for m in received)
def test_scan_does_not_auto_enable_or_patch_g2h(monkeypatch):
    norm = normalize_video_options({"sources": {"g2h_a": {"kind": "g2h_ram", "host": "10.0.0.76"}}})
    assert norm["sources"]["g2h_a"]["auto_ram_rtsp"] is False

    monkeypatch.setattr(
        "custom_components.unihome.video.manager.async_scan_lan_video_candidates",
        lambda _hass, timeout=1.6: asyncio.sleep(
            0,
            result=[{
                "id": "g2h_aabbccddeeff",
                "kind": "g2h_ram",
                "name": "主卧G2H",
                "host": "10.0.0.76",
                "port": 554,
                "path": "/14",
                "mac": "AA:BB:CC:DD:EE:FF",
                "telnet_open": True,
                "rtsp_open": False,
                "auto_ram_rtsp": False,
            }],
        ),
    )
    called_ram: list[str] = []

    async def _fail_ram(host: str, **_kw: Any):
        called_ram.append(host)
        return {"ok": True}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_enable_g2h_ram_rtsp", _fail_ram)
    monkeypatch.setattr(
        "custom_components.unihome.video.manager.async_probe_host_ports",
        lambda _h, ports, timeout=0.35: asyncio.sleep(0, result={23}),
    )

    opts: dict[str, Any] = {"video": {"enabled": True, "sources": {}, "lock_cameras": {}}}
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(options=opts, entry_id="e1")
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(async_update_entry=lambda e, options=None, **_kw: e.options.update(options or {})),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())

    async def _run() -> dict[str, Any]:
        await mgr.async_scan(timeout=0.5)
        await asyncio.sleep(0.02)
        return await mgr.async_build_panel_summary()

    summary = asyncio.run(_run())
    assert called_ram == []
    assert opts["video"]["sources"] == {}
    g2h_row = next(r for r in summary["sources"] if r["id"] == "g2h_aabbccddeeff")
    assert g2h_row["configured"] is False
    assert g2h_row["enabled"] is False
    assert g2h_row["auto_ram_rtsp"] is False
def test_save_source_multiple_streams_same_host(monkeypatch):
    opts: dict[str, Any] = {"video": {"enabled": True, "sources": {}, "lock_cameras": {}}}
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(options=opts, entry_id="e1")

    def _upd(e, options=None, **_kw):
        if options:
            e.options.update(options)
            opts.update(options)

    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(async_update_entry=_upd),
    )
    monkeypatch.setattr(
        "custom_components.unihome.video.manager.async_scan_lan_video_candidates",
        lambda _h, timeout=1.6: asyncio.sleep(0, result=[]),
    )
    monkeypatch.setattr(
        "custom_components.unihome.video.manager.async_probe_host_ports",
        lambda _h, ports, timeout=0.35: asyncio.sleep(0, result=set()),
    )
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    monkeypatch.setattr(mgr.xiaomi, "async_status", lambda: asyncio.sleep(0, result={"ready": False, "source": None}))
    mgr._scan_done = True

    async def _run():
        r1 = await mgr.async_handle_ws_action(
            "save_source",
            {"config": {"kind": "rtsp", "host": "10.0.0.50", "port": 554, "path": "/ch1", "name": "NVR Ch1"}},
        )
        r2 = await mgr.async_handle_ws_action(
            "save_source",
            {"config": {"kind": "rtsp", "host": "10.0.0.50", "port": 8554, "path": "/ch2", "name": "NVR Ch2"}},
        )
        return r1, r2

    r1, r2 = asyncio.run(_run())
    assert r1["source_id"] != r2["source_id"]
    assert len(opts["video"]["sources"]) == 2
def test_disable_source_preserves_ha_registries(monkeypatch):
    import homeassistant.helpers.area_registry as ha_ar
    import homeassistant.helpers.device_registry as ha_dr
    import homeassistant.helpers.entity_registry as ha_er

    removed_entities: list[str] = []
    removed_devices: list[str] = []
    ent_entry = SimpleNamespace(
        entity_id="camera.my_custom_name",
        platform="unihome",
        config_entry_id="e1",
        unique_id="unihome_video_rtsp_cam1",
        name="Custom Name",
    )
    dev_entry = SimpleNamespace(
        id="dev_1",
        config_entries={"e1"},
        identifiers={("unihome", "video_rtsp_cam1")},
        name="Cam 1",
        area_id="living",
    )
    fake_ereg = SimpleNamespace(
        entities={"camera.my_custom_name": ent_entry},
        async_remove=lambda eid: removed_entities.append(eid),
        async_get_entity_id=lambda _d, _p, uid: "camera.my_custom_name" if uid == "unihome_video_rtsp_cam1" else None,
        async_get=lambda eid: ent_entry if eid == "camera.my_custom_name" else None,
        async_update_entity=lambda *_a, **_kw: None,
    )
    fake_dreg = SimpleNamespace(
        devices={"dev_1": dev_entry},
        async_remove_device=lambda did: removed_devices.append(did),
        async_get_device=lambda identifiers=None: dev_entry if identifiers == {("unihome", "video_rtsp_cam1")} else None,
        async_update_device=lambda *_a, **_kw: None,
    )
    fake_areg = SimpleNamespace(areas={})
    monkeypatch.setattr(ha_er, "async_get", lambda _h: fake_ereg)
    monkeypatch.setattr(ha_dr, "async_get", lambda _h: fake_dreg)
    monkeypatch.setattr(ha_ar, "async_get", lambda _h: fake_areg)
    monkeypatch.setattr(
        ha_er,
        "async_entries_for_config_entry",
        lambda reg, eid: [e for e in reg.entities.values() if getattr(e, "config_entry_id", None) == eid],
        raising=False,
    )
    monkeypatch.setattr(
        ha_dr,
        "async_entries_for_config_entry",
        lambda reg, eid: [d for d in reg.devices.values() if eid in (getattr(d, "config_entries", ()) or ())],
        raising=False,
    )

    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "rtsp_cam1": {"id": "rtsp_cam1", "kind": "rtsp", "host": "10.0.0.51", "port": 554, "path": "/s1", "enabled": True}
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    entry = SimpleNamespace(options=opts, entry_id="e1")
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda c: asyncio.create_task(c),
        config_entries=SimpleNamespace(async_update_entry=lambda e, options=None, **_kw: (opts.update(options or {}), e.options.update(options or {}))),
    )
    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_host_ports", lambda _h, _p, timeout=0.35: asyncio.sleep(0, result=set()))
    mgr = VideoManager(hass, entry, rt, token_store=MemoryTokenStore())
    monkeypatch.setattr(mgr.xiaomi, "async_status", lambda: asyncio.sleep(0, result={"ready": False, "source": None}))
    mgr._scan_done = True
    mgr._camera_adder = lambda _ents: None

    async def _run():
        await mgr.async_handle_ws_action("save_source", {"config": {"id": "rtsp_cam1", "host": "10.0.0.51", "enabled": False}})
        assert removed_entities == []
        assert removed_devices == []
        await mgr.async_handle_ws_action("delete_source", {"config": {"id": "rtsp_cam1"}})

    asyncio.run(_run())
    assert removed_entities == ["camera.my_custom_name"]
    assert removed_devices == ["dev_1"]
def test_xiaomi_qr_poll_preserves_240s_session():
    from custom_components.unihome.video.xiaomi import XiaomiVideoAuth
    from unihome.transports.cloud import AuthError

    xv = XiaomiVideoAuth(SimpleNamespace(async_create_task=asyncio.create_task), MemoryTokenStore())

    class _FakeAuth:
        async def qr_wait(self, _lp: Any, *, deadline: float, poll_timeout: float = 1.5):
            assert deadline - time.monotonic() > 100.0
            await asyncio.sleep(3.0)
            if time.monotonic() >= deadline:
                raise AuthError("QR login expired")

    xv._qr_sessions["lid_1"] = (_FakeAuth(), SimpleNamespace(qr_id="q1"), time.monotonic() + 240.0)
    res = asyncio.run(xv.async_qr_poll("lid_1"))
    assert res == {"ok": True, "status": "pending"}
    assert "lid_1" in xv._qr_sessions
def test_panel_summary_probes_custom_rtsp_port(monkeypatch):
    probed_ports: list[tuple[int, ...]] = []

    async def _fake_probe(_h: str, ports: tuple[int, ...], timeout: float = 0.35) -> set[int]:
        probed_ports.append(tuple(ports))
        return {9554} if 9554 in ports else set()

    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_host_ports", _fake_probe)
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "rtsp_custom": {"id": "rtsp_custom", "kind": "rtsp", "host": "10.0.0.88", "port": 9554, "path": "/s1", "enabled": True}
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    mgr = VideoManager(None, SimpleNamespace(options=opts, entry_id="e1"), rt)
    mgr._scan_done = True
    summary = asyncio.run(mgr.async_build_panel_summary())
    assert 9554 in probed_ports[0]
    row = next(r for r in summary["sources"] if r["id"] == "rtsp_custom")
    assert row["rtsp_open"] is True
def test_xg3_catalog_is_loaded_lifecycle(monkeypatch):
    from unihome.transports.gateway_root.converters import catalog as xg3_catalog

    xg3_catalog.clear_cache()
    assert xg3_catalog.is_loaded() is True
    monkeypatch.setattr(xg3_catalog, "_use_rodata", lambda: False)
    assert xg3_catalog.is_loaded() is False
    cat = xg3_catalog.load()
    assert xg3_catalog.is_loaded() is True
    assert cat is xg3_catalog.load()
    assert xg3_catalog.model_kind("lumi.sensor_ht.v1") != ""
    xg3_catalog.clear_cache()
    assert xg3_catalog.is_loaded() is False
def test_g2h_stale_telnet_badge_refreshes_on_live_ports():
    pushed: list[tuple[str, Any]] = []
    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_47": {
                    "id": "g2h_47",
                    "kind": "g2h_ram",
                    "name": "走廊摄像头",
                    "host": "10.0.0.47",
                    "port": 554,
                    "path": "/14",
                    "mac": "54:ef:44:c8:ef:c0",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        panel_push=lambda ev, data: pushed.append((ev, data)),
    )
    mgr = VideoManager(SimpleNamespace(data={}), SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    # Simulate an earlier boot-time mDNS scan when Telnet (:23) and RTSP (:554) were closed.
    mgr._mdns_cache = [{"id": "g2h_47", "kind": "g2h_ram", "host": "10.0.0.47", "port": 554, "telnet_open": False, "rtsp_open": False}]
    assert mgr.collect_panel_device_rows(allow_recheck=False)[0]["path"] == "G2H (待开启 Telnet)"

    # Once Telnet/RTSP ports become open on a subsequent probe, the device card badge flips and pushes live.
    mgr._record_host_ports("10.0.0.47", {23, 554}, replace_ports=(23, 554, 8554))
    rows = mgr.collect_panel_device_rows(allow_recheck=False)
    assert rows[0]["path"] == "G2H 内存直通"
    assert rt._bridged_ha_cache["video_g2h_47"]["path"] == "G2H 内存直通"
    assert pushed[-1][0] == "device"
    assert pushed[-1][1]["path"] == "G2H 内存直通"
