# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_video_subsystem' == '__init__' else _il.import_module('.test_video_subsystem', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_g2h_ir_led_switch_and_ws_action(monkeypatch):
    from custom_components.unihome.switch import UniHomeG2hIrSwitch

    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_120": {
                    "id": "g2h_120",
                    "kind": "g2h_ram",
                    "name": "儿童房摄像头",
                    "host": "10.0.0.120",
                    "port": 554,
                    "path": "/14",
                    "mac": "54:ef:44:20:51:f7",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    pushed: list[tuple[str, Any]] = []
    rt = SimpleNamespace(
        options=opts,
        language="zh-Hans",
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        panel_push=lambda ev, data: pushed.append((ev, data)),
    )
    hass = SimpleNamespace(data={}, async_create_task=lambda c: asyncio.create_task(c))
    mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    rt.video = mgr

    added_switches: list[Any] = []
    mgr.attach_switch_platform(added_switches.extend)
    assert len(added_switches) == 1
    sw = added_switches[0]
    assert isinstance(sw, UniHomeG2hIrSwitch)
    assert sw.name == "红外夜视补光"
    sw.entity_id = "switch.er_tong_fang_ir"

    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_host_ports", lambda _h, _p, timeout=0.35: asyncio.sleep(0, result={23}))
    monkeypatch.setattr("custom_components.unihome.video.manager.async_get_g2h_ir_led", lambda h, **_kw: asyncio.sleep(0, result={"ok": True, "host": h, "ir_on": False, "night_mode": True}))

    async def _fake_set(h: str, enabled: bool, **_kw: Any):
        calls.append((h, enabled))
        return {"ok": True, "host": h, "ir_on": enabled, "night_mode": True}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_set_g2h_ir_led", _fake_set)
    monkeypatch.setattr(mgr.xiaomi, "async_status", lambda: asyncio.sleep(0, result={"ready": False, "source": None}))
    mgr._scan_done = True

    async def _run() -> dict[str, Any]:
        await sw.async_sync_state()
        assert sw.is_on is False
        await sw.async_turn_on()
        assert sw.is_on is True
        return await mgr.async_handle_ws_action("g2h_ir_led", {"config": {"id": "g2h_120", "enabled": True}})

    res = asyncio.run(_run())
    assert calls == [("10.0.0.120", True), ("10.0.0.120", True)]
    assert res["ir_on"] is True
    rows = mgr.collect_panel_device_rows(allow_recheck=False)
    assert any(e["key"] == "ir_led" and e["entity_id"] == "switch.er_tong_fang_ir" for e in rows[0]["entities"])
def test_g2h_panel_row_reports_disabled_ir_switch_and_video_sid(monkeypatch):
    import sys
    import types
    from custom_components.unihome.core.ha_entity_cards import build_ha_entity_card_row
    from custom_components.unihome.ecosystems.appliances import _extract_ha_device_entities

    reg_entries = {
        "camera.ke_ting_she_xiang_tou": SimpleNamespace(entity_id="camera.ke_ting_she_xiang_tou", disabled_by=None),
        "switch.ke_ting_ir": SimpleNamespace(entity_id="switch.ke_ting_ir", disabled_by="user"),
        "switch.ha_card_disabled": SimpleNamespace(entity_id="switch.ha_card_disabled", disabled_by="user", domain="switch", name="Disabled Switch"),
    }

    class _FakeEntityReg:
        def async_get(self, entity_id: str):
            return reg_entries.get(entity_id)

        def async_get_entity_id(self, domain: str, platform: str, unique_id: str):
            if domain == "camera" and unique_id.endswith("g2h_120"):
                return "camera.ke_ting_she_xiang_tou"
            if domain == "switch" and unique_id == "unihome_video_ir_g2h_120":
                return "switch.ke_ting_ir"
            return None

    fake_er = types.ModuleType("homeassistant.helpers.entity_registry")
    fake_er.async_get = lambda _hass: _FakeEntityReg()
    fake_dr = types.ModuleType("homeassistant.helpers.device_registry")
    fake_dr.async_get = lambda _hass: SimpleNamespace(async_get_device=lambda **_kw: None, async_get=lambda _id: None)
    fake_ar = types.ModuleType("homeassistant.helpers.area_registry")
    fake_ar.async_get = lambda _hass: SimpleNamespace(async_list_areas=lambda: [], async_get_area=lambda _id: None)
    fake_helpers = types.ModuleType("homeassistant.helpers")
    fake_helpers.entity_registry = fake_er
    fake_helpers.device_registry = fake_dr
    fake_helpers.area_registry = fake_ar
    monkeypatch.setitem(sys.modules, "homeassistant.helpers", fake_helpers)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.entity_registry", fake_er)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.device_registry", fake_dr)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.area_registry", fake_ar)

    opts: dict[str, Any] = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_120": {
                    "id": "g2h_120",
                    "kind": "g2h_ram",
                    "name": "客厅摄像头",
                    "host": "10.0.0.120",
                    "port": 554,
                    "path": "/14",
                    "mac": "54:ef:44:20:51:f7",
                    "enabled": True,
                }
            },
            "lock_cameras": {},
        }
    }
    rt = SimpleNamespace(
        options=opts,
        language="zh-Hans",
        option=lambda k, d=None: opts.get(k, d),
        excluded=set(),
        _bridged_ha_cache={},
        panel_push=lambda _ev, _data: None,
    )
    hass = SimpleNamespace(data={}, states={})
    mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    mgr._direct_entities["g2h_120"] = SimpleNamespace(entity_id="camera.ke_ting_she_xiang_tou")
    mgr._ir_switches["g2h_120"] = SimpleNamespace(entity_id="switch.ke_ting_ir")
    mgr._ir_state_by_sid["g2h_120"] = False

    rows = mgr.collect_panel_device_rows(allow_recheck=False)
    assert len(rows) == 1
    by_key = {e["key"]: e for e in rows[0]["entities"]}
    assert by_key["camera"]["disabled"] is False
    assert by_key["ir_led"]["disabled"] is True
    assert by_key["ir_led"]["video_sid"] == "g2h_120"

    card = build_ha_entity_card_row(hass, "switch.ha_card_disabled")
    assert card["entities"][0]["disabled"] is True

    extracted, _avail = _extract_ha_device_entities([reg_entries["switch.ha_card_disabled"]], hass.states)
    assert extracted[0]["disabled"] is True
def test_camera_action_method_resolves_p2p_stream_safely():
    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:video-doorbell:0000A03A:loock-v02:1",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:p2p-stream:00007881:loock-v02:1",
            "actions": [
                {"iid": 1, "type": "urn:miot-spec-v2:action:start-p2p-stream:00002839:loock-v02:1", "in": []},
                {"iid": 2, "type": "urn:miot-spec-v2:action:stop-stream:00002822:loock-v02:1", "in": []},
            ],
        }],
    })
    cam_desc = next(d for d in build_entities(spec) if d.platform == Platform.CAMERA)
    info = DeviceInfo(did="9001", model="loock.cateye.v02", name="客厅猫眼", ip="10.0.0.91")
    rt = SimpleNamespace(
        value=lambda *_a: None,
        has_state=lambda *_a: False,
        last_seen={},
        device_info=lambda _info: {},
        option=lambda _k, d=None: d,
        hub=SimpleNamespace(spec_for=lambda _did: spec, device=lambda _did: info),
        video=None,
    )
    cam = UniHomeCamera(rt, info, cam_desc)
    act = cam.action("start_p2p_stream")
    assert act is not None and (act.siid, act.aiid) == (2, 1)

    mgr = VideoManager(SimpleNamespace(data={}), SimpleNamespace(options={}, entry_id="e1"), rt, token_store=MemoryTokenStore())
    captured: list[Any] = []

    async def _fake_p2p(*, did: str, model: str, host: str, p2p_start_action=None):
        captured.append((did, model, host, p2p_start_action))
        return "xiaomi://9001"

    mgr.xiaomi.async_build_live_p2p_url = _fake_p2p  # type: ignore[method-assign]
    urls = asyncio.run(mgr.async_resolve_live_stream(cam))
    assert urls == ["xiaomi://9001"]
    assert captured == [("9001", "loock.cateye.v02", "10.0.0.91", (2, 1))]
def test_ezviz_subpath_fallback_and_ha_autodiscovery(monkeypatch):
    from custom_components.unihome.video.g2h import ezviz_fallback_path, infer_rtsp_sub_path

    assert infer_rtsp_sub_path("/Streaming/Channels/101", "EZVIZ") == "/Streaming/Channels/102"
    assert infer_rtsp_sub_path("/Streaming/Channels/201?transportmode=unicast") == "/Streaming/Channels/202?transportmode=unicast"
    assert infer_rtsp_sub_path("/h264/ch1/main/av_stream") == "/h264/ch1/sub/av_stream"
    assert ezviz_fallback_path("/Streaming/Channels/101") == "/h264/ch1/main/av_stream"

    entries = [
        SimpleNamespace(
            domain="ezviz",
            entry_id="ez_cloud",
            source="user",
            disabled_by=None,
            title="EZVIZ Cloud",
            data={"type": "EZVIZ_CLOUD_ACCOUNT"},
            options={},
            runtime_data=SimpleNamespace(
                data={
                    "C12345678": {
                        "name": "阳台萤石",
                        "local_ip": "10.0.0.55",
                        "local_rtsp_port": 554,
                        "device_sub_category": "CS-C6C",
                    }
                }
            ),
        ),
        SimpleNamespace(
            domain="ezviz",
            entry_id="ez_cam",
            source="user",
            disabled_by=None,
            unique_id="C12345678",
            title="C12345678",
            data={"type": "CAMERA_ACCOUNT", "username": "admin", "password": "ABCDEF"},
            options={"ffmpeg_arguments": ""},
        ),
    ]
    hass = SimpleNamespace(data={}, config_entries=SimpleNamespace(async_entries=lambda: entries))
    rows = discover_local_video_candidates(hass, {}, None)
    assert len(rows) == 1
    ez = rows[0]
    assert ez["brand"] == "EZVIZ"
    assert ez["host"] == "10.0.0.55"
    assert ez["path"] == "/Streaming/Channels/101"
    assert ez["sub_path"] == "/Streaming/Channels/102"
    assert ez["username"] == "admin"
    assert ez["password"] == "ABCDEF"

    opts: dict[str, Any] = {"video": {"enabled": True, "sources": {}, "lock_cameras": {}}}
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set())
    mgr = VideoManager(hass, SimpleNamespace(options=opts, entry_id="e1"), rt, token_store=MemoryTokenStore())
    mgr._scan_done = True
    monkeypatch.setattr(mgr.xiaomi, "async_status", lambda: asyncio.sleep(0, result={"ready": False, "source": None}))
    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_host_ports", lambda *_a, **_kw: asyncio.sleep(0, result={554}))

    summary = asyncio.run(mgr.async_build_panel_summary())
    s_row = summary["sources"][0]
    assert "password" not in s_row
    assert s_row["has_password"] is True

    async def _fake_probe(url: str, timeout: float = 2.5, method: str = "DESCRIBE"):
        if "/Streaming/Channels/101" in url:
            return {"ok": False, "reachable": True, "status": 404, "reason": "Not Found", "codecs": [], "auth_required": False}
        assert "admin:ABCDEF@10.0.0.55:554/h264/ch1/main/av_stream" in url
        return {"ok": True, "reachable": True, "status": 200, "reason": "OK", "codecs": ["H264", "PCMA"], "auth_required": False}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_rtsp", _fake_probe)
    probe_res = asyncio.run(mgr.async_handle_ws_action("probe_source", {"config": {"id": ez["id"]}}))
    assert probe_res["ok"] is True
    assert probe_res["resolved_path"] == "/h264/ch1/main/av_stream"
    assert "ABCDEF" not in probe_res["url"]

    cam_stub = SimpleNamespace(
        entity_id="camera.ezviz",
        source_id=ez["id"],
        stream_source=lambda: asyncio.sleep(0, result="rtsp://admin:ABCDEF@10.0.0.55:554/Streaming/Channels/101"),
    )
    opts["video"]["sources"][ez["id"]] = {
        "kind": "rtsp",
        "brand": "EZVIZ",
        "host": "10.0.0.55",
        "port": 554,
        "path": "/Streaming/Channels/101",
        "username": "admin",
        "password": "ABCDEF",
        "enabled": True,
    }
    norm_urls = mgr.build_source_stream_urls(normalize_video_options(opts["video"])["sources"][ez["id"]])
    assert norm_urls == [
        "rtsp://admin:ABCDEF@10.0.0.55:554/Streaming/Channels/101",
        "rtsp://admin:ABCDEF@10.0.0.55:554/Streaming/Channels/102",
    ]

    async def _fake_probe_codecs(url: str, timeout: float = 2.5, method: str = "DESCRIBE"):
        if "/Streaming/Channels/101" in url:
            return {"ok": True, "status": 200, "codecs": ["H265", "PCMA"]}
        return {"ok": True, "status": 200, "codecs": ["H264", "PCMA"]}

    monkeypatch.setattr("custom_components.unihome.video.manager.async_probe_rtsp", _fake_probe_codecs)
    picked = asyncio.run(mgr.async_resolve_live_stream(cam_stub, offer_sdp="m=video 9 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"))
    assert picked == ["rtsp://admin:ABCDEF@10.0.0.55:554/Streaming/Channels/102"]
def test_xiaomi_qr_background_longpoll_and_2fa_login(monkeypatch):
    from custom_components.unihome.video.xiaomi import XiaomiVideoAuth
    from unihome.transports.cloud import LegacyAuth, TwoFactorRequired

    async def _run():
        store = MemoryTokenStore()
        xv = XiaomiVideoAuth(None, None, token_store=store, fetch_qr=lambda _u: asyncio.sleep(0, result="data:image/png;base64,QQ=="))

        poll_timeouts: list[float] = []
        gate = asyncio.Event()

        async def _fake_qr_start(self):
            return {
                "qr": "https://account.xiaomi.com/pass/qr/login?ticket=t1",
                "login_url": "https://c3.account.xiaomi.com/longPolling/login?ticket=t1",
                "lp": "https://c3.lp.account.xiaomi.com/lp/s?k=t1",
            }

        async def _fake_qr_wait(self, _lp: str, *, deadline: float, poll_timeout: float = 30.0):
            poll_timeouts.append(poll_timeout)
            assert deadline - time.monotonic() > 100.0
            await gate.wait()
            self._token = {"kind": "legacy", "user_id": "12345", "ssecurity": "c2Vj", "service_token": "c3Q="}
            await self.store.save(self._token)

        monkeypatch.setattr(LegacyAuth, "qr_start", _fake_qr_start)
        monkeypatch.setattr(LegacyAuth, "qr_wait", _fake_qr_wait)

        started = await xv.async_qr_start("cn")
        assert started["ok"] is True
        assert started["expires_in"] == 240
        res1 = await xv.async_qr_poll(started["login_id"])
        assert res1["status"] == "pending"
        assert res1["expires_in"] > 100
        assert poll_timeouts == [30.0]

        gate.set()
        res2 = await xv.async_qr_poll(started["login_id"])
        assert res2["ok"] is True
        assert res2["status"] == "confirmed"
        assert res2["ready"] is True
        assert res2["source"] == "video_qr"

        # Password login hitting TwoFactorRequired keeps password out of memory and resolves via async_verify_2fa.
        async def _fake_pwd_login(self):
            raise TwoFactorRequired("https://account.xiaomi.com/fe/service/identity/authStart?x=1")

        class _FakeResp:
            def __init__(self, body: str, *, cookies=None, headers=None, status: int = 200):
                self._body = body
                self.cookies = cookies or {}
                self.headers = headers or {}
                self.status = status
                self.url = "https://account.xiaomi.com/"

            async def text(self):
                return self._body

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_a):
                return False

        class _FakeCookie:
            def __init__(self, value: str):
                self.value = value

        class _FakeJar:
            @staticmethod
            def filter_cookies(_url):
                return {}

        class _FakeSess:
            closed = False
            cookie_jar = _FakeJar()

            def get(self, url: str, **_kw):
                if "/identity/list" in url:
                    return _FakeResp('&&&START&&&{"code":0,"flag":4}', cookies={"identity_session": _FakeCookie("id_1")})
                if "/identity/auth/verifyPhone" in url:
                    return _FakeResp('&&&START&&&{"code":0,"maskedPhone":"+86 138****0000"}')
                if "sts.api.io.mi.com" in url:
                    return _FakeResp(
                        "ok",
                        cookies={
                            "userId": _FakeCookie("9988"),
                            "cUserId": _FakeCookie("c9988"),
                            "passToken": _FakeCookie("pt_ok"),
                            "serviceToken": _FakeCookie("st_ok"),
                        },
                        headers={"Extension-Pragma": '{"ssecurity":"ssec_ok"}'},
                    )
                raise AssertionError(f"unexpected GET {url}")

            def post(self, url: str, **_kw):
                if "sendPhoneTicket" in url:
                    return _FakeResp('&&&START&&&{"code":0}')
                if "/identity/auth/verifyPhone" in url:
                    assert "ticket=123456" in url
                    return _FakeResp('&&&START&&&{"code":0,"location":"https://sts.api.io.mi.com/sts?d=1"}')
                raise AssertionError(f"unexpected POST {url}")

            async def close(self):
                self.closed = True

        monkeypatch.setattr(LegacyAuth, "login", _fake_pwd_login)
        monkeypatch.setattr(LegacyAuth, "session", lambda self: _FakeSess())

        p_res = await xv.async_password_login("13800000000", "secret-pass", "cn")
        assert p_res["ok"] is True
        assert p_res["status"] == "2fa_required"
        assert p_res["channel"] == "sms"
        assert p_res["target"] == "+86 138****0000"
        flow_obj = xv._2fa_sessions[p_res["verify_id"]]
        assert flow_obj.auth._password is None

        v_res = await xv.async_verify_2fa(p_res["verify_id"], "123456")
        assert v_res["ok"] is True
        assert v_res["status"] == "confirmed"
        assert (await store.load())["service_token"] == "st_ok"
        await xv.async_close()

    asyncio.run(_run())
def test_xiaomi_video_sleeping_cateye_wakes_and_retries_miss_get_vendor():
    from unihome.transports.cloud.api import CloudError
    from custom_components.unihome.video.xiaomi import XiaomiVideoAuth

    calls: list[tuple[str, dict[str, Any]]] = []
    miss_attempts = 0

    class _FakeApi:
        async def request_base(self, path: str, payload: dict[str, Any], **_kw) -> dict[str, Any]:
            nonlocal miss_attempts
            calls.append((path, dict(payload)))
            if path == "/home/rpc/397000173" or path == "/miotspec/action":
                return {"code": 0, "result": {}}
            if path == "/v2/device/miss_get_vendor":
                miss_attempts += 1
                if miss_attempts <= 2:
                    raise CloudError("xiaomi p2p error: rpc response code error", code=-3)
                return {
                    "code": 0,
                    "result": {
                        "public_key": "devpubhex",
                        "sign": "signhex",
                        "vendor": {"vendor": 1, "vendor_params": {"p2p_id": "TUTK_CATEYE_1"}},
                    },
                }
            raise AssertionError(f"unexpected path {path}")

    async def _run() -> None:
        xv = XiaomiVideoAuth(None, None)
        xv._api = _FakeApi()
        xv._loaded = True
        xv._wake_retry_interval_s = 0.01
        xv._post_wake_settle_s = 0.01
        url = await xv.async_build_live_p2p_url(
            did="397000173",
            model="loock.cateye.v02",
            p2p_start_action=(2, 1),
        )
        assert url.startswith("xiaomi://397000173?")
        assert "vendor=tutk" in url
        assert "uid=TUTK_CATEYE_1" in url
        assert "sign=signhex" in url
        assert miss_attempts == 3
        paths = [p for p, _ in calls]
        assert "/home/rpc/397000173" in paths
        assert "/miotspec/action" in paths

    asyncio.run(_run())
def test_g2h_dtim_sleep_probe_retries_before_raising_telnet_error(monkeypatch):
    from custom_components.unihome.video import manager as mgr_mod

    probe_calls: list[tuple[str, tuple[int, ...], float]] = []

    async def _fake_probe(host: str, ports: tuple[int, ...], timeout: float = 0.8) -> set[int]:
        probe_calls.append((host, tuple(ports), timeout))
        if len(probe_calls) == 1:
            return set()
        return {23, 554}

    monkeypatch.setattr(mgr_mod, "async_probe_host_ports", _fake_probe)

    opts = {
        "video": {
            "enabled": True,
            "sources": {
                "g2h_54_ef_44_c8_f3_0a": {
                    "kind": "g2h_ram",
                    "name": "儿童房摄像头",
                    "host": "192.0.2.76",
                    "port": 554,
                    "path": "/14",
                    "enabled": True,
                }
            },
        }
    }
    rt = SimpleNamespace(options=opts, option=lambda k, d=None: opts.get(k, d), excluded=set(), hub=SimpleNamespace(devices={}))
    mgr = VideoManager(None, SimpleNamespace(options=opts, entry_id="e1"), rt)

    class _FakeCam:
        entity_id = "camera.er_tong_fang_she_xiang_tou"
        source_id = "g2h_54_ef_44_c8_f3_0a"

        async def stream_source(self) -> str:
            return "unihome-g2h://192.0.2.76/14"

    urls = asyncio.run(mgr.async_resolve_live_stream(_FakeCam()))
    assert urls == ["rtsp://192.0.2.76:554/14"]
    assert len(probe_calls) == 2
def test_go2rtc_supervisor_uses_yaml_config_file_and_cleans_up_on_hibernate(monkeypatch):
    import aiohttp
    import stat

    launched: list[tuple[Any, ...]] = []

    class _FakeProc:
        returncode = None
        stderr = None

        def terminate(self) -> None:
            self.returncode = 0

        async def wait(self) -> int:
            return 0

    async def _fake_exec(*args: Any, **_kw: Any) -> _FakeProc:
        launched.append(args)
        return _FakeProc()

    class _FakeResp:
        status = 200

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

    class _FakeSession:
        closed = False

        def get(self, *_a: Any, **_kw: Any) -> _FakeResp:
            return _FakeResp()

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    monkeypatch.setattr(aiohttp, "UnixConnector", lambda **_kw: object())
    monkeypatch.setattr(aiohttp, "ClientSession", lambda **_kw: _FakeSession())

    sup = Go2RtcSupervisor(
        SimpleNamespace(async_create_task=asyncio.create_task, bus=None),
        binary_path="/usr/bin/go2rtc",
        ffmpeg_path="",
    )

    async def _run() -> None:
        await sup.ensure_started()
        assert len(launched) == 1
        cmd = launched[0]
        assert cmd[1] == "-c"
        cfg_arg = str(cmd[2])
        assert not cfg_arg.startswith("{")
        assert cfg_arg.endswith("go2rtc.yaml")
        cfg_path = Path(cfg_arg)
        assert cfg_path.is_file()
        assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
        assert "unix_listen:" in cfg_path.read_text(encoding="utf-8")

        temp_dir = Path(sup._temp_dir or "")
        await sup._cleanup_process(remove_dir=False)
        assert not cfg_path.exists()
        assert temp_dir.is_dir()

        await sup.async_stop()
        assert not temp_dir.exists()

    asyncio.run(_run())
