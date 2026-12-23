# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_subsystem' == '__init__' else _il.import_module('.test_video_subsystem', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _make_synthetic_g2h_elf() -> bytes:
    """Build a minimal 32-bit ARM ELF carrying the G2H task-table & irled_proc signatures."""
    buf = bytearray(b"\x7fELF\x01\x01\x01" + b"\x00" * 8192)
    task_blob = b"gpio_task\x00\x00\x00miio_task\x00\x00\x00aiot_task\x00"
    buf[0x1200 : 0x1200 + len(task_blob)] = task_blob
    # irled_proc prologue + +0x34 tail marker
    ir_off = 0x1800
    buf[ir_off : ir_off + 6] = b"\x13\x48\x38\xb5\x78\x44"
    buf[ir_off + 0x34 : ir_off + 0x34 + 8] = b"\x20\x46\x01\x21\xbd\xe8\x38\x40"
    return bytes(buf)
def test_patch_g2h_camera_binary_idempotent_and_safe():
    raw = _make_synthetic_g2h_elf()
    patched, meta = patch_g2h_camera_binary(raw)
    assert meta["task_offset"] == 0x1200 + len(b"gpio_task\x00\x00\x00")
    assert meta["irled_offset"] == 0x1800
    assert patched[meta["task_offset"] : meta["task_offset"] + 9] == b"rtsp_task"
    assert patched[meta["irled_offset"] : meta["irled_offset"] + 4] == b"\x00\x20\x70\x47"
    assert patched[:4] == b"\x7fELF"

    # Re-patching an already patched RAM image remains valid & idempotent.
    patched2, meta2 = patch_g2h_camera_binary(patched)
    assert patched2 == patched
    assert meta2["task_patched"] is True
    assert meta2["irled_patched"] is True

    # Invalid / non-G2H ELF binaries must be rejected cleanly.
    with pytest.raises(ValueError):
        patch_g2h_camera_binary(b"NOT_AN_ELF" * 600)
def test_build_g2h_busybox_patch_cmd_dd_free():
    cmd = build_g2h_busybox_patch_cmd(0x32B7B0, 0x1754E4, expected_md5="600d0725697d9f89e718e0f14b9405ce")
    assert "dd " not in cmd
    assert "truncate -s 1529060" in cmd
    assert "truncate -s 3323824" in cmd
    assert "600d0725697d9f89e718e0f14b9405ce" in cmd
    with pytest.raises(ValueError):
        build_g2h_busybox_patch_cmd(100, 98)
def test_real_g2h_binary_if_present_matches_228_offsets():
    env_path = os.environ.get("UNIHOME_G2H_TEST_ELF", "").strip()
    scratch_bin = Path(env_path) if env_path else None
    if scratch_bin is None or not scratch_bin.is_file():
        pytest.skip("G2H scratch dump not present")
    patched, meta = patch_g2h_camera_binary(scratch_bin.read_bytes())
    assert meta["task_offset"] == 0x32B7B0
    assert meta["irled_offset"] == 0x1754E4
    assert len(patched) == scratch_bin.stat().st_size
def test_video_options_normalization_and_redaction():
    assert "video" in DEFAULT_OPTIONS
    assert "video" in LIVE_KEYS
    norm = normalize_video_options({
        "enabled": True,
        "idle_ttl_s": 9999,
        "sources": {
            "cam1": {
                "kind": "rtsp",
                "host": "10.0.0.10",
                "port": 554,
                "path": "stream1",
                "username": "admin",
                "password": "super-secret-password",
            }
        },
        "lock_cameras": {"lock_1": "camera.doorbell"},
    })
    assert norm["idle_ttl_s"] == 3600
    assert norm["sources"]["cam1"]["path"] == "/stream1"

    safe = redact_video_options(norm)
    assert "password" not in safe["sources"]["cam1"]
    assert safe["sources"]["cam1"]["has_password"] is True

    diag = redact({"video": norm})
    assert diag["video"]["sources"]["cam1"]["password"] == "**REDACTED**"
def test_cateye_miot_spec_builds_p2p_camera_and_zero_wake_stream():
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v02:1",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:p2p-stream:00007881:loock-v02:1",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:video-attribute:00000001:loock-v02:1", "format": "string", "access": []},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:audio-attribute:00000002:loock-v02:1", "format": "string", "access": []},
                ],
                "actions": [
                    {"iid": 1, "type": "urn:miot-spec-v2:action:start-p2p-stream:00002839:loock-v02:1", "in": [1]},
                    {"iid": 2, "type": "urn:miot-spec-v2:action:stop-stream:00002822:loock-v02:1", "in": [2]},
                ],
            },
            {
                "iid": 4,
                "type": "urn:miot-spec-v2:service:video-doorbell:0000786B:loock-v02:1",
                "properties": [
                    {"iid": 4, "type": "urn:miot-spec-v2:property:cloud-video-id:00000004:loock-v02:1", "format": "string", "access": ["read", "notify"]},
                ],
            },
        ],
    })
    descs = build_entities(spec)
    cam_descs = [d for d in descs if d.platform == Platform.CAMERA]
    assert len(cam_descs) == 1
    cd = cam_descs[0]
    assert "start_p2p_stream" in cd.actions
    assert "stop_stream" in cd.actions

    # Zero-wake check: stream_source() returns static unihome-xiaomi:// URI with zero RPCs.
    called: list[str] = []
    rt = SimpleNamespace(
        hass=None,
        hub=SimpleNamespace(spec_for=lambda _did: spec),
        video=SimpleNamespace(xiaomi=SimpleNamespace(is_ready=lambda: False)),
        device_info=lambda _info: {"identifiers": {("unihome", _info.did)}},
        async_action=lambda *a, **kw: called.append("action"),
    )
    info = DeviceInfo(did="397000173", model="loock.cateye.v02", name="智能猫眼", urn=str(spec.urn))
    cam = UniHomeCamera(rt, info, cd, False)
    assert cam.use_stream_for_stills is False
    assert cam.is_on is True
    assert cam._supports_native_async_webrtc is True
    uri = asyncio.run(cam.stream_source())
    assert uri == "unihome-xiaomi://397000173"
    assert called == []
def test_x25519_keypair_and_p2p_url_builder():
    pub, priv = generate_x25519_keypair_hex()
    assert len(bytes.fromhex(pub)) == 32
    assert len(bytes.fromhex(priv)) == 32
    url = build_xiaomi_p2p_url(
        host="10.0.0.87",
        did="397000173",
        model="loock.cateye.v02",
        vendor_id=4,
        client_public=pub,
        client_private=priv,
        device_public="abcd",
        sign="ef01",
    )
    assert url.startswith("xiaomi://10.0.0.87?")
    assert "vendor=cs2" in url
    assert "did=397000173" in url
def test_go2rtc_supervisor_zero_idle_and_webrtc_provider():
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c), bus=None)
    sup = Go2RtcSupervisor(hass, idle_ttl_s=60.0, binary_path="")
    assert sup.running is False
    assert sup.status_dict()["idle_hibernated"] is True

    async def _noop(*_a):
        return []

    prov = UniHomeWebRTCProvider(hass, sup, resolve_stream=_noop, on_close=_noop)
    assert prov.domain == "unihome"
    assert prov.async_is_supported("unihome-xiaomi://397000173") is True
    assert prov.async_is_supported("unihome-g2h://10.0.0.76:554/14") is True
    assert prov.async_is_supported("ftp://example.com") is False
def test_legacy_auth_pass_token_refresh():
    async def _run():
        store = MemoryTokenStore({
            "kind": "legacy",
            "user_id": "424242",
            "pass_token": "valid-pass-token",
            "ssecurity": "ZmFrZS1zc2VjdXJpdHktMTY=",
            "service_token": "expired-token",
        })
        auth = LegacyAuth(CloudEndpoints.for_region("cn"), store)
        called_pt: list[tuple[str, str]] = []

        async def fake_pt(uid: str, pt: str) -> bool:
            called_pt.append((uid, pt))
            tok = {
                "kind": "legacy",
                "user_id": uid,
                "c_user_id": "fake-c",
                "ssecurity": "ZmFrZS1zc2VjdXJpdHktMTY=",
                "service_token": "fresh-svc-token",
                "pass_token": pt,
            }
            auth._token = tok
            await store.save(tok)
            return True

        auth._login_with_pass_token = fake_pt  # type: ignore[method-assign]
        api = LegacyApi(auth)

        async def ok_post_to(path, payload, tok, **_kw):
            if tok["service_token"] == "expired-token":
                return 426, None
            return 200, {"code": 0, "result": {"ok": True}}

        api._post_to = ok_post_to  # type: ignore[method-assign]
        res = await api.request_base("/v2/device/miss_get_vendor", {"did": "123"}, plain_headers=True)
        assert res["result"]["ok"] is True
        assert called_pt == [("424242", "valid-pass-token")]
        await auth.close()

    asyncio.run(_run())
def test_discover_local_video_candidates_from_disabled_onvif_and_gateways():
    entries = [
        SimpleNamespace(
            domain="onvif",
            entry_id="onv_1",
            source="user",
            disabled_by="user",
            title="厨房摄像头",
            data={"host": "10.0.0.143"},
        ),
        SimpleNamespace(
            domain="aqara_gateway",
            entry_id="aq_1",
            source="user",
            disabled_by=None,
            title="Camera-Hub-G2HPro-7045",
            data={"host": "10.0.0.33", "model": "lumi.camera.agl001"},
        ),
    ]
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda: entries))
    opts = {
        "gateways": [{"host": "10.0.0.76", "model": "lumi.camera.gwagl02", "name": "主卧G2H", "mac": "54:ef:44:c8:f3:0a"}],
    }
    rows = discover_local_video_candidates(hass, opts, None)
    kinds = {r["kind"]: r for r in rows}
    assert "g2h_ram" in kinds and kinds["g2h_ram"]["host"] == "10.0.0.76"
    assert "aqara_rtsp" in kinds and kinds["aqara_rtsp"]["port"] == 8554
    assert "rtsp" in kinds and kinds["rtsp"]["ha_disabled"] is True
def test_cateye_suppresses_p2p_buttons_and_deduplicates_entity_labels():
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v02:1",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:p2p-stream:00007881:loock-v02:1",
                "description": "P2P视频流",
                "actions": [
                    {"iid": 1, "type": "urn:miot-spec-v2:action:start-p2p-stream:00002839:loock-v02:1", "description": "开始实时视频流", "in": []},
                    {"iid": 2, "type": "urn:miot-spec-v2:action:stop-stream:00002822:loock-v02:1", "description": "停止流", "in": []},
                ],
            },
            {
                "iid": 4,
                "type": "urn:miot-spec-v2:service:video-doorbell:0000786B:loock-v02:1",
                "description": "可视门铃",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:night-shot:00000057:loock-v02:1", "description": "夜视功能", "format": "uint8", "access": ["read"]},
                    {"iid": 4, "type": "urn:miot-spec-v2:property:cloud-video-id:00000004:loock-v02:1", "format": "string", "access": ["read", "notify"]},
                ],
                "events": [
                    {"iid": 1, "type": "urn:miot-spec-v2:event:doorbell-ring:00005013:loock-v02:1", "description": "门铃响了", "arguments": []},
                ],
            },
            {
                "iid": 5,
                "type": "urn:miot-spec-v2:service:motion-detection:0000784F:loock-v02:1",
                "description": "移动侦测",
                "properties": [
                    {"iid": 2, "type": "urn:miot-spec-v2:property:detection-sensitivity:00000090:loock-v02:1", "description": "侦测灵敏度", "format": "uint8", "access": ["read"]},
                ],
            },
        ],
    })
    descs = build_entities(spec)
    assert not any(d.platform == Platform.BUTTON and d.siid == 2 for d in descs)
    names = {d.key: d.name for d in descs}
    assert names["sensor_4_1"] == "夜视功能"
    assert names["event_4_1"] == "门铃响了"
    assert names["sensor_5_2"] == "移动侦测灵敏度"
def test_rtsp_probe_handles_rfc2617_digest_auth(monkeypatch):
    reqs: list[str] = []
    realm = "LIVE555 Streaming Media"
    nonce = "abcdef123456"

    async def fake_send(host: str, port: int, raw_req: bytes, timeout: float) -> str:
        txt = raw_req.decode()
        reqs.append(txt)
        if "Authorization:" not in txt:
            return (
                "RTSP/1.0 401 Unauthorized\r\n"
                "CSeq: 1\r\n"
                f'WWW-Authenticate: Digest realm="{realm}", nonce="{nonce}"\r\n\r\n'
            )
        ha1 = hashlib.md5(f"admin:{realm}:secret_pw".encode()).hexdigest()
        ha2 = hashlib.md5(f"DESCRIBE:rtsp://{host}:{port}/1080p".encode()).hexdigest()
        expected = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
        assert f'response="{expected}"' in txt
        return (
            "RTSP/1.0 200 OK\r\nCSeq: 2\r\n\r\n"
            "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=rtpmap:97 PCMA/8000\r\n"
        )

    monkeypatch.setattr("custom_components.unihome.video.g2h._send_rtsp_once", fake_send)
    res = asyncio.run(async_probe_rtsp("rtsp://admin:secret_pw@10.0.0.33:8554/1080p"))
    assert res["ok"] is True
    assert res["codecs"] == ["H264", "PCMA"]
    assert len(reqs) == 2
def test_clean_camera_name_and_mac_dedup():
    assert clean_camera_name("厨房摄像头 - 68-77-24-83-2F-D9") == "厨房摄像头"
    assert clean_camera_name("Camera-Hub-G2H-2", kind="g2h_ram", mac="54:ef:44:c8:f3:0a") == "Aqara G2H (F30A)"
    assert clean_camera_name("Camera-Hub-G2HPro-7045", kind="aqara_rtsp", mac="54:ef:44:56:70:45") == "Aqara G2H Pro (7045)"

    extra = [
        {"id": "g2h_54_ef_44_c8_f3_0a", "kind": "g2h_ram", "name": "Aqara G2H (F30A)", "host": "10.0.0.76", "port": 554, "path": "/14", "mac": "54:EF:44:C8:F3:0A"},
        {"id": "g2h_54_ef_44_c8_ef_c0", "kind": "g2h_ram", "name": "Aqara G2H (EFC0)", "host": "10.0.0.47", "port": 554, "path": "/14", "mac": "54:EF:44:C8:EF:C0"},
        {"id": "g2h_54_ef_44_20_51_f7", "kind": "g2h_ram", "name": "Aqara G2H (51F7)", "host": "10.0.0.120", "port": 554, "path": "/14", "mac": "54:EF:44:20:51:F7"},
    ]
    rows = discover_local_video_candidates(
        None,
        {"gateways": [{"host": "10.0.0.76", "model": "lumi.camera.gwagl02", "name": "Camera-Hub-G2H-2"}]},
        None,
        extra_candidates=extra,
    )
    g2hs = [r for r in rows if r["kind"] == "g2h_ram"]
    assert len(g2hs) == 3
    assert {r["mac"] for r in g2hs} == {"54:EF:44:C8:F3:0A", "54:EF:44:C8:EF:C0", "54:EF:44:20:51:F7"}
def test_video_manager_collect_panel_device_rows():
    opts = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_54_ef_44_c8_f3_0a": {
                    "kind": "g2h_ram",
                    "name": "主卧G2H",
                    "room": "主卧",
                    "brand": "Aqara",
                    "model": "lumi.camera.gwagl02",
                    "host": "10.0.0.76",
                    "port": 554,
                    "path": "/14",
                    "mac": "54:EF:44:C8:F3:0A",
                    "enabled": True,
                },
            },
        },
    }
    rt = SimpleNamespace(
        options=opts,
        option=lambda k, default=None: opts.get(k, default),
        excluded=set(),
        hub=SimpleNamespace(devices={}),
    )
    mgr = VideoManager(None, SimpleNamespace(options=opts, entry_id="e1"), rt)
    mgr._direct_entities["g2h_54_ef_44_c8_f3_0a"] = SimpleNamespace(entity_id="camera.zhu_wo_g2h")
    panel_rows = mgr.collect_panel_device_rows()
    assert len(panel_rows) == 1
    row = panel_rows[0]
    assert row["did"] == "video_g2h_54_ef_44_c8_f3_0a"
    assert row["name"] == "主卧G2H"
    assert row["room"] == "主卧"
    assert row["category"] == "camera"
    assert row["entities"][0]["entity_id"] == "camera.zhu_wo_g2h"
def test_aqara_pro_rtsp_url_reader_and_auto_onboard(monkeypatch):
    class FakeTelnet:
        def __init__(self, host, **_kw):
            self.host = host

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        async def login(self, **_kw):
            return None

        async def run(self, cmd, **_kw):
            assert "sys.camera_rtsp_url" in cmd
            return (
                '{"1080p":"rtsp://u1:p1@127.0.0.1:8554/1080p",'
                '"720p":"rtsp://u1:p1@127.0.0.1:8554/720p"}'
            )

    monkeypatch.setattr("custom_components.unihome.video.g2h._G2HTelnetClient", FakeTelnet)
    urls = asyncio.run(async_fetch_aqara_pro_rtsp_urls("10.0.0.33", channel="1080p"))
    assert urls[0] == "rtsp://u1:p1@10.0.0.33:8554/1080p"
    assert urls[1] == "rtsp://u1:p1@10.0.0.33:8554/720p"
def test_webrtc_provider_adds_h264_fallback_only_without_h265_offer(monkeypatch):
    import sys
    import types

    registered: list[tuple[str, list[str]]] = []

    class FakeWsClient:
        def __init__(self, *_a, **_kw):
            pass

        def subscribe(self, _cb):
            pass

        async def send(self, _msg):
            pass

    fake_ws_mod = types.ModuleType("go2rtc_client.ws")
    fake_ws_mod.Go2RtcWsClient = FakeWsClient
    fake_ws_mod.ReceiveMessages = object
    fake_ws_mod.WebRTCAnswer = object
    fake_ws_mod.WebRTCCandidate = object
    fake_ws_mod.WebRTCOffer = lambda sdp, ice: (sdp, ice)
    fake_ws_mod.WsError = object
    monkeypatch.setitem(sys.modules, "go2rtc_client", types.ModuleType("go2rtc_client"))
    monkeypatch.setitem(sys.modules, "go2rtc_client.ws", fake_ws_mod)

    class FakeSup:
        _ffmpeg = "/opt/homebrew/bin/ffmpeg"

        def acquire_stream_ref(self):
            pass

        def release_stream_ref(self):
            pass

        async def ensure_started(self):
            return object(), "http://localhost"

        async def async_set_stream(self, stream_id: str, sources: list[str]):
            registered.append((stream_id, sources))

    async def _resolve(_cam):
        return ["rtsp://10.0.0.143:554/stream1"]

    async def _noop(*_a):
        pass

    cam = SimpleNamespace(
        entity_id="camera.chu_fang_she_xiang_tou",
        async_get_webrtc_client_configuration=lambda: SimpleNamespace(configuration=SimpleNamespace(ice_servers=[])),
    )
    prov = UniHomeWebRTCProvider(None, FakeSup(), resolve_stream=_resolve, on_close=_noop)  # type: ignore[arg-type]

    async def _run():
        # 1. Video-only H264 offer omits #audio=opus
        await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\na=rtpmap:96 H264/90000\r\n", "s1", lambda _m: None)
        # 2. Video-only H265 offer registers 0 ffmpeg fallbacks (100% passthrough)
        await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\na=rtpmap:98 H265/90000\r\n", "s2", lambda _m: None)
        # 3. Video + Audio H265 offer adds #audio=opus only
        await prov.async_handle_async_webrtc_offer(cam, "v=0\r\nm=video 9\r\na=rtpmap:98 H265/90000\r\nm=audio 9\r\n", "s3", lambda _m: None)

    asyncio.run(_run())
    assert registered[0][1] == [
        "rtsp://10.0.0.143:554/stream1",
        "ffmpeg:camera.chu_fang_she_xiang_tou#video=h264#query=log_level=error",
    ]
    assert registered[1][1] == ["rtsp://10.0.0.143:554/stream1"]
    assert registered[2][1] == [
        "rtsp://10.0.0.143:554/stream1",
        "ffmpeg:camera.chu_fang_she_xiang_tou#audio=opus#query=log_level=error",
    ]
def test_video_manager_caches_g2h_rtsp_readiness(monkeypatch):
    probe_calls: list[tuple[str, tuple[int, ...]]] = []

    async def fake_probe(host: str, ports: tuple[int, ...] = (23, 554, 8554), **_kw):
        probe_calls.append((host, ports))
        return {23, 554}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_host_ports", fake_probe)

    opts = {
        "video": {
            "enabled": True,
            "idle_ttl_s": 45,
            "sources": {
                "g2h_1": {
                    "kind": "g2h_ram",
                    "name": "主卧G2H",
                    "host": "10.0.0.76",
                    "port": 554,
                    "path": "/14",
                    "enabled": True,
                }
            },
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    mgr = VideoManager(None, SimpleNamespace(options=opts, entry_id="e1"), rt)
    cam = SimpleNamespace(source_id="g2h_1", stream_source=lambda: asyncio.sleep(0, result="unihome-g2h://10.0.0.76:554/14"))

    async def _run():
        u1 = await mgr.async_resolve_live_stream(cam)
        u2 = await mgr.async_resolve_live_stream(cam)
        return u1, u2

    u1, u2 = asyncio.run(_run())
    assert u1 == ["rtsp://10.0.0.76:554/14"]
    assert u2 == ["rtsp://10.0.0.76:554/14"]
    assert len(probe_calls) == 1
