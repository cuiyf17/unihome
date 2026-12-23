# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r14_bug_audit' == '__init__' else _il.import_module('.test_r14_bug_audit', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@pytest.fixture(autouse=True)
def _loopback_only(monkeypatch):
    guard_loopback(monkeypatch, sendto=True)
class _MemStore:
    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] | None = dict(initial) if initial is not None else None

    async def async_load(self) -> dict[str, Any] | None:
        return dict(self.data) if self.data is not None else None

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = dict(data)

    async def async_remove(self) -> None:
        self.data = None
class _WsConn:
    def __init__(self) -> None:
        self.results: dict[int, Any] = {}
        self.errors: dict[int, tuple[str, str]] = {}
        self.tasks: list[asyncio.Task[Any]] = []
        self.user = SimpleNamespace(is_admin=True)

    def send_result(self, msg_id: int, payload: Any = None) -> None:
        self.results[msg_id] = payload

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        self.errors[msg_id] = (code, message)

    async def flush(self) -> None:
        while self.tasks:
            await self.tasks.pop(0)
# ------------------------------------------------------------------ 1. Cloud QR login preserves central cert


async def test_qr_login_preserves_central_cert_for_same_uid_and_blocks_other_uid():
    from custom_components.unihome.core.cloud import CloudAccountManager
    from unihome.transports.cloud.account import AccountSnapshot, CentralCert
    from unihome.transports.cloud.login import LoginStatus

    stores: dict[str, _MemStore] = {}

    def make_store(key: str) -> _MemStore:
        stores.setdefault(key, _MemStore())
        return stores[key]

    central_seed = {
        "cn": "mips.10001.deadbeef.2",
        "cert_pem": "-----BEGIN CERTIFICATE-----\nSEED\n-----END CERTIFICATE-----\n",
        "key_pem": "-----BEGIN PRIVATE KEY-----\nSEEDKEY\n-----END PRIVATE KEY-----\n",
        "ca_pem": "-----BEGIN CERTIFICATE-----\nSEEDCA\n-----END CERTIFICATE-----\n",
        "client_id": "9876543210",
    }

    next_snap: list[AccountSnapshot] = []

    class _StubApi:
        def __init__(self, style: str) -> None:
            self.style = style
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    flow_seq = iter([("f-qr-same", "legacy"), ("f-qr-renew-ca", "oauth"), ("f-qr-other", "legacy")])

    class _StubLoginMgr:
        methods = ["qr", "oauth"]

        def __init__(self) -> None:
            self._fid = ""
            self._style = "legacy"

        async def start(self, method: str) -> Any:
            self._fid, self._style = next(flow_seq)
            return SimpleNamespace(
                flow_id=self._fid,
                method=method,
                url="https://login.example/qr",
                qr_image_url="",
                expires_in=60,
            )

        async def poll(self, flow_id: str) -> LoginStatus:
            return LoginStatus(flow_id=flow_id, method="qr", state="done")

        def take_api(self, flow_id: str) -> _StubApi:
            return _StubApi(self._style)

        async def close(self) -> None:
            return None

    async def fake_sync(api: Any, region: str, **_kw: Any) -> AccountSnapshot:
        return next_snap.pop(0)

    mgr = CloudAccountManager(
        None,
        store_factory=make_store,
        login_factory=lambda _region, _ts: _StubLoginMgr(),
        sync=fake_sync,
        client_id="",
    )
    mgr.data = {
        "region": "cn",
        "auth_style": "oauth",
        "user_id": "10001",
        "devices": [],
        "scenes": [],
        "bindkeys": {},
        "central": dict(central_seed),
        "warnings": [],
        "fetched_at": 1.0,
    }

    # 1) Same user_id via QR ("legacy") -> snap.central_cert is None, existing central cert + client_id kept
    next_snap.append(
        AccountSnapshot(
            region="cn",
            auth_style="legacy",
            user_id="10001",
            devices=[DeviceInfo(did="12345", model="yeelink.light.lamp4", name="Desk Lamp")],
            central_cert=None,
        )
    )
    s1 = await mgr.async_login_start("cn", "qr")
    r1 = await mgr.async_login_poll(s1["flow_id"])
    assert r1["state"] == "done"
    assert mgr.data["auth_style"] == "legacy"
    assert mgr.data["central"] == central_seed
    assert mgr.client_id == "9876543210"
    assert mgr.central_cert() is not None

    # 2) Same user_id receives new central_cert without ca_pem -> old ca_pem preserved even via poll
    next_snap.append(
        AccountSnapshot(
            region="cn",
            auth_style="oauth",
            user_id="10001",
            devices=[],
            central_cert=CentralCert(
                cn="mips.10001.deadbeef.2",
                key_pem=b"-----BEGIN PRIVATE KEY-----\nNEWKEY\n-----END PRIVATE KEY-----\n",
                cert_pem="-----BEGIN CERTIFICATE-----\nNEWCERT\n-----END CERTIFICATE-----\n",
                client_id="9876543210",
            ),
        )
    )
    s2 = await mgr.async_login_start("cn", "qr")
    r2 = await mgr.async_login_poll(s2["flow_id"])
    assert r2["state"] == "done"
    assert mgr.data["central"]["cert_pem"].startswith("-----BEGIN CERTIFICATE-----\nNEWCERT")
    assert mgr.data["central"]["ca_pem"] == central_seed["ca_pem"]

    # 3) Different user_id ("20002") via QR -> previous account's central cert MUST NOT leak
    next_snap.append(
        AccountSnapshot(
            region="cn",
            auth_style="legacy",
            user_id="20002",
            devices=[DeviceInfo(did="99999", model="lumi.plug.v1", name="Other Plug")],
            central_cert=None,
        )
    )
    s3 = await mgr.async_login_start("cn", "qr")
    r3 = await mgr.async_login_poll(s3["flow_id"])
    assert r3["state"] == "done"
    assert mgr.data["user_id"] == "20002"
    assert mgr.data["central"] is None
    assert mgr.central_cert() is None
# ------------------------------------------------------------------ 2. Cloud LoginManager & token edge cases


async def test_login_manager_closes_sessions_on_qr_start_failure_done_cancel_and_gc():
    from unihome.transports.cloud.api import AuthError, CloudError
    from unihome.transports.cloud.login import LoginManager

    now = [10.0]
    events: list[str] = []
    qr_done = asyncio.Event()
    fail_start = True

    class _FakeLegacy:
        def __init__(self) -> None:
            self.closed = False

        async def qr_start(self) -> dict[str, str]:
            if fail_start:
                raise CloudError("QR endpoint HTTP 503", status=503)
            return {"lp": "http://127.0.0.1:9/lp", "login_url": "http://127.0.0.1:9/l", "qr": ""}

        async def qr_wait(self, _lp: str, *, deadline: float, poll_timeout: float) -> None:
            qr_done.set()
            return None

        async def close(self) -> None:
            self.closed = True
            events.append("legacy_closed")

    class _FakeOAuth:
        def authorize_url(self, *, state: str | None = None) -> str:
            return f"http://127.0.0.1:9/auth?state={state}"

        async def exchange_code(self, code: str, *, state: str | None = None) -> None:
            return None

        async def close(self) -> None:
            events.append("oauth_closed")

    mgr = LoginManager(make_legacy=_FakeLegacy, make_oauth=_FakeOAuth, ttl=5.0, clock=lambda: now[0])

    # A) qr_start failure closes LegacyAuth immediately
    with pytest.raises(CloudError):
        await mgr.start("qr")
    assert events == ["legacy_closed"]
    events.clear()

    # B) Completed QR flow (state == "done", f.api populated) cancelled via close() closes f.api
    fail_start = False
    s_done = await mgr.start("qr")
    await qr_done.wait()
    st = await mgr.poll(s_done.flow_id)
    assert st.state == "done"
    await mgr.close()
    assert events == ["legacy_closed"]
    events.clear()

    # C) OAuth state mismatch closes OAuthClient immediately
    s_oa = await mgr.start("oauth")
    bad = await mgr.submit_oauth_code(s_oa.flow_id, "code123", "wrong-state")
    assert bad.state == "error"
    assert events == ["oauth_closed"]
    events.clear()

    # D) Unclaimed completed flow evicted by _gc closes its API session
    qr_done.clear()
    s_evict = await mgr.start("qr")
    await qr_done.wait()
    assert (await mgr.poll(s_evict.flow_id)).state == "done"
    now[0] += 20.0  # past deadline + ttl
    assert (await mgr.poll(s_evict.flow_id)).state == "expired"
    assert events == ["legacy_closed"]

    # E) Unknown flow rejected
    with pytest.raises(AuthError):
        mgr.take_api(s_evict.flow_id)
async def test_token_store_corruption_and_oauth_malformed_token_recovery(tmp_path: Path):
    from unihome.transports.cloud.api import AuthError
    from unihome.transports.cloud.oauth import OAuthClient
    from unihome.transports.cloud.regions import CloudEndpoints
    from unihome.transports.cloud.tokens import JsonFileTokenStore, MemoryTokenStore

    tok_file = tmp_path / "cloud_tok.json"
    store = JsonFileTokenStore(tok_file)

    # Truncated JSON and non-dict JSON return None instead of crashing
    tok_file.write_text("{truncated", encoding="utf-8")
    assert await store.load() is None
    tok_file.write_text('["not", "a", "dict"]', encoding="utf-8")
    assert await store.load() is None

    # Pre-existing 0644 .tmp file still lands as 0600 on save
    tmp_file = tok_file.with_suffix(".json.tmp")
    tmp_file.write_text("{}", encoding="utf-8")
    os.chmod(tmp_file, 0o644)
    await store.save({"kind": "oauth", "access_token": "a", "refresh_token": "r", "expires_at": 9999.0})
    mode = stat.S_IMODE(tok_file.stat().st_mode)
    assert mode == 0o600

    ep = CloudEndpoints(
        region="cn",
        account_base="http://127.0.0.1:9",
        legacy_api_base="http://127.0.0.1:9/app",
        oauth_api_base="http://127.0.0.1:9/app",
        mqtt_host="127.0.0.1",
        mqtt_port=9,
    )

    # Missing access_token raises AuthError instead of KeyError
    c_no_acc = OAuthClient(ep, MemoryTokenStore({"kind": "oauth"}), client_id="cid", redirect_uri="http://127.0.0.1")
    with pytest.raises(AuthError):
        await c_no_acc.access_token()
    await c_no_acc.close()

    # NaN expires_at is treated as stale -> requires refresh_token -> raises AuthError cleanly when missing
    c_nan = OAuthClient(
        ep,
        MemoryTokenStore({"kind": "oauth", "access_token": "tok1", "expires_at": float("nan")}),
        client_id="cid",
        redirect_uri="http://127.0.0.1",
    )
    with pytest.raises(AuthError, match="refresh token"):
        await c_nan.access_token()
    await c_nan.close()
# ------------------------------------------------------------------ 3. miio LAN frame / rehome / Roborock


async def test_miio_lan_malformed_batch_items_null_error_code_and_dhcp_rehome():
    from unihome.transports.miio_lan.protocol import PORT, build_hello_reply
    from unihome.transports.miio_lan.roborock import decode_roborock_status, encode_roborock_set
    from unihome.transports.miio_lan.transport import CODE_MISSING, MiioError, MiioLanTransport

    bus = EventBus()
    tok = "00112233445566778899aabbccddeeff"
    dev_info = DeviceInfo(did="123456", model="yeelink.light.lamp4", name="Lamp", ip="127.0.0.1", token=tok,
                          extra={"miio_port": 59991})
    tr = MiioLanTransport(bus, [dev_info], bind_host="127.0.0.1", timeout=0.5, retries=0)
    await tr.start()
    try:
        dev = tr._devs["123456"]
        keys = [PropKey("123456", 2, 1), PropKey("123456", 2, 2), PropKey("123456", 2, 3)]
        malformed_result = [
            {"siid": None, "piid": 1, "value": True},
            {"siid": "bad", "piid": 1, "value": True},
            {"siid": True, "piid": 1, "value": True},
            {"siid": 2, "piid": 1, "value": True, "code": 0},
            {"siid": 2, "piid": 2, "value": 50, "code": "bad_code"},
        ]
        matched = tr._match(dev, keys, malformed_result, with_value=True)
        assert matched[keys[0]].code == 0 and matched[keys[0]].value is True
        assert matched[keys[1]].code == -1
        assert matched[keys[2]].code == CODE_MISSING

        # DHCP re-home while _hello is waiting on old_addr resolves immediately from new_addr
        probe_sent = asyncio.Event()
        sent_probes: list[tuple[str, int]] = []

        def record_probe(_pkt: bytes, addr: tuple[str, int]) -> None:
            sent_probes.append(addr)
            probe_sent.set()

        tr._send = record_probe  # type: ignore[method-assign]

        hello_task = asyncio.create_task(tr._hello(dev, timeout=2.0))
        await probe_sent.wait()
        assert (dev.addr, "123456") in tr._hello_wait
        new_addr = ("127.0.0.1", PORT)
        tr._on_datagram(build_hello_reply(123456, 777), new_addr)
        await asyncio.wait_for(hello_task, timeout=1.0)
        assert dev.addr == new_addr
        assert dev.dev_stamp == 777

        # Error object with null or non-numeric code raises MiioError(-1, ...) instead of TypeError/ValueError
        def fake_send_err(pkt: bytes, addr: tuple[str, int]) -> None:
            _d, _st, plain = dev.codec.unpack(pkt)
            req = json.loads(plain.decode("utf-8"))
            reply = dev.codec.pack(
                123456,
                778,
                json.dumps({"id": req["id"], "error": {"code": None, "message": "busy"}}).encode(),
            )
            tr._on_datagram(reply, addr)

        tr._send = fake_send_err  # type: ignore[method-assign]
        with pytest.raises(MiioError) as exc_info:
            await tr.request("123456", "get_properties", [])
        assert exc_info.value.code == -1
    finally:
        await tr.stop()

    # Roborock NaN/Inf/invalid set safety
    rk = [PropKey("r1", 2, 2), PropKey("r1", 3, 1)]
    st = decode_roborock_status({"state": 5, "fan_power": float("nan"), "battery": float("inf")}, rk)
    assert st[rk[0]].value is None and st[rk[1]].value is None
    assert encode_roborock_set(PropValue(PropKey("r1", 2, 2), True)) is None
    assert encode_roborock_set(PropValue(PropKey("r1", 2, 2), "turbo")) is None
    assert encode_roborock_set(PropValue(PropKey("r1", 2, 2), float("nan"))) is None
    assert encode_roborock_set(PropValue(PropKey("r1", 2, 2), 102)) == ("set_custom_mode", [102])
# ------------------------------------------------------------------ 4. central_mips certs / mdns / protocol


def test_central_mips_multi_cert_sha256_mdns_bounds_and_protocol_nulls():
    from unihome.transports.central_mips.certs import (
        CertBundle,
        build_ssl_context_with_pin,
        cert_der_sha256,
    )
    from unihome.transports.central_mips.mdns import DnsError, T_A, T_PTR, parse_message, parse_txt
    from unihome.transports.central_mips.protocol import pack_frame, parse_notify, result_code

    leaf_pem, leaf_key = self_signed("mips.1.aa.1", valid_for=_dt.timedelta(days=1), ca=False)
    other_pem, _ = self_signed("mips.2.bb.1", valid_for=_dt.timedelta(days=1), ca=False)
    expected_fp = cert_der_sha256(leaf_pem)
    chained = b"# Bag Attributes\n" + leaf_pem + b"\n" + other_pem
    assert cert_der_sha256(chained) == expected_fp
    _ctx, pin = build_ssl_context_with_pin(CertBundle(ca_pem=chained, cert_pem=leaf_pem, key_pem=leaf_key))
    assert pin == expected_fp

    # mDNS: truncated TXT piece is ignored rather than parsed partially
    assert parse_txt(b"\x05a=123\x10trunc=val") == {"a": "123"}

    # mDNS: PTR with rdlen=0 is skipped without reading into the following A record's name
    hdr = struct.pack(">6H", 0, 0x8400, 0, 2, 0, 0)
    rr_bad_ptr = b"\x04_svc\x00" + struct.pack(">HHIH", T_PTR, 1, 120, 0)
    rr_a = b"\x03hub\x00" + struct.pack(">HHIH", T_A, 1, 120, 4) + b"\x7f\x00\x00\x01"
    recs = parse_message(hdr + rr_bad_ptr + rr_a)
    assert len(recs) == 1 and recs[0].rtype == T_A and recs[0].data == "127.0.0.1"

    # mDNS: PTR whose uncompressed name overruns rdlen raises DnsError
    rr_overrun_ptr = b"\x04_svc\x00" + struct.pack(">HHIH", T_PTR, 1, 120, 2) + b"\x04long\x00"
    with pytest.raises(DnsError):
        parse_message(struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + rr_overrun_ptr)

    # mDNS: truncated question raises DnsError
    with pytest.raises(DnsError):
        parse_message(struct.pack(">6H", 0, 0, 1, 0, 0, 0) + b"\x03abc\x00\x00")

    # MIPS protocol: null did/siid/piid in body falls back to topic values; bool code ignored
    raw = pack_frame(1, json.dumps({"did": None, "siid": None, "piid": None, "value": 42}))
    note = parse_notify("cid1", "cid1/appMsg/notify/iot/8888/property/2.5", raw)
    assert note is not None and (note.did, note.siid, note.iid, note.body["value"]) == ("8888", 2, 5, 42)

    raw_bool = pack_frame(2, json.dumps({"did": "8888", "siid": True, "piid": 5, "value": 1}))
    assert parse_notify("cid1", "cid1/appMsg/notify/iot/8888/property/2.5", raw_bool) is None
    assert result_code({"code": True}) == 0
    assert result_code({"error": {"code": False}}) == 0
    assert result_code({"error": {"code": -10006}}) == -10006
# ------------------------------------------------------------------ 5. gateway_root converters


def test_gateway_root_ble_empty_edata_nan_float_and_zigbee_event_args():
    from unihome.transports.gateway_root.converters import ble, semantics, zigbee
    from unihome.transports.gateway_root.converters.catalog import Conv

    # Empty edata on sensor props / button does NOT fabricate 0.0 C or 0% battery
    frame = {
        "method": "_async.ble_event",
        "params": {
            "dev": {"did": "blt.3.sensor1"},
            "evt": [
                {"eid": 0x1004, "edata": ""},
                {"eid": 0x100A, "edata": ""},
                {"eid": 0x1001, "edata": ""},
                {"eid": True, "edata": "01"},
                {"eid": 0x1004, "edata": "fa00"},  # 25.0 C
                {"eid": 0x0003, "edata": ""},      # motion without payload is still valid
            ],
        },
    }
    props, events = ble.decode_ble_event(frame)
    assert [(p.key.siid, p.key.piid, p.value) for p in props] == [(2, 1, 25.0), (90, 1, 25.0)]
    assert len(events) == 1 and (events[0].siid, events[0].eiid) == (8, 2)

    # IEEE-754 NaN / Inf in BLEFloatConv are dropped rather than emitted as NaN/Inf
    fconv = Conv("BLEFloatConv", "temperature", "sensor", 0x4C01, {"round": 1})
    assert semantics.decode(fconv, "ffffffff") == {}
    assert semantics.decode(fconv, "0000807f") == {}  # +Inf LE
    assert semantics.decode(fconv, struct.pack("<f", 23.45).hex()) == {"temperature": 23.5}

    # MathConv multiply=0 and BrightnessConv NaN do not raise in encode()
    mconv = Conv("MathConv", "val", "number", "2.p.1", {"multiply": 0})
    bconv = Conv("BrightnessConv", "brightness", "light", "2.p.2", {"max": 100})
    assert semantics.encode(mconv, 10) == 10
    assert math_isnan(semantics.encode(bconv, float("nan")))

    # Zigbee mi_spec_event with null or non-list args preserves the event with args=[]
    zb_payload = {
        "cmd": "report",
        "did": "lumi.158d0001234567",
        "mi_spec_event": [
            {"siid": 2, "eiid": 1, "args": None},
            {"siid": 2, "eiid": 2, "args": "not-a-list"},
            {"siid": True, "eiid": 3, "args": []},
        ],
    }
    z_events = zigbee.decode_event(zb_payload)
    assert [(e.siid, e.eiid, e.args) for e in z_events] == [(2, 1, []), (2, 2, [])]
def math_isnan(v: Any) -> bool:
    return isinstance(v, float) and v != v
# ------------------------------------------------------------------ 6. xiaomihub transport status / TLS / cancel


async def test_xiaomihub_non_dict_bridge_status_bad_ca_and_cancelled_set_cleanup(tmp_path: Path):
    from unihome.transports.xiaomihub.config import XhubConfig
    from unihome.transports.xiaomihub.discovery import Candidate
    from unihome.transports.xiaomihub.protocol import node_id_for_did
    from unihome.transports.xiaomihub.transport import XiaomiHubTransport, _Node

    bus = EventBus()
    cfg = XhubConfig(ca_file=str(tmp_path / "missing-ca.pem"), confirm_timeout_s=5.0)
    tr = XiaomiHubTransport(bus, cfg)

    # 1) Non-dict status from /api/ha-bridge does not crash status()
    tr._hub_bridge = {"topic_prefix": "xiaomihub", "status": "online"}
    st = tr.status()
    assert st["hub_bridge_connected"] is None

    # 2) Missing TLS ca_file in _try() returns None cleanly instead of raising FileNotFoundError
    cand = Candidate("127.0.0.1", 8883, tls=True, trusted=True)
    assert await tr._try(cand) is None

    # 3) Cancelling set_props() while awaiting write confirmation cleans up _inflight
    published = asyncio.Event()
    publish_gate = asyncio.Event()

    class _FakeMqtt:
        is_open = True

        async def publish(self, _topic: str, _payload: bytes) -> None:
            published.set()
            await publish_gate.wait()

    did = "100200"
    nid = node_id_for_did(did)
    tr._client = _FakeMqtt()  # type: ignore[assignment]
    tr._nodes[nid] = _Node(nid=nid, did=did, mesh=True, online=True)

    task = asyncio.create_task(tr.set_props([PropValue(PropKey(did, 2, 1), True)]))
    await published.wait()
    publish_gate.set()
    # Yield once via a pre-resolved future so set_props enters asyncio.wait on w.fut
    done_turn = asyncio.get_running_loop().create_future()
    asyncio.get_running_loop().call_soon(done_turn.set_result, None)
    await done_turn
    assert (nid, 2, 1) in tr._inflight
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tr._inflight == {}
