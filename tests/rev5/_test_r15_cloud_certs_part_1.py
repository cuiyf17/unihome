# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r15_cloud_certs' == '__init__' else _il.import_module('.test_r15_cloud_certs', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# Public Xiaomi CA certificates (same public X.509 CAs embedded in official xiaomi_home).
_MIJIA_ROOT_PEM = (
    b"-----BEGIN CERTIFICATE-----\n"
    b"MIIBazCCAQ+gAwIBAgIEA/UKYDAMBggqhkjOPQQDAgUAMCIxEzARBgNVBAoTCk1p\n"
    b"amlhIFJvb3QxCzAJBgNVBAYTAkNOMCAXDTE2MTEyMzAxMzk0NVoYDzIwNjYxMTEx\n"
    b"MDEzOTQ1WjAiMRMwEQYDVQQKEwpNaWppYSBSb290MQswCQYDVQQGEwJDTjBZMBMG\n"
    b"ByqGSM49AgEGCCqGSM49AwEHA0IABL71iwLa4//4VBqgRI+6xE23xpovqPCxtv96\n"
    b"2VHbZij61/Ag6jmi7oZ/3Xg/3C+whglcwoUEE6KALGJ9vccV9PmjLzAtMAwGA1Ud\n"
    b"EwQFMAMBAf8wHQYDVR0OBBYEFJa3onw5sblmM6n40QmyAGDI5sURMAwGCCqGSM49\n"
    b"BAMCBQADSAAwRQIgchciK9h6tZmfrP8Ka6KziQ4Lv3hKfrHtAZXMHPda4IYCIQCG\n"
    b"az93ggFcbrG9u2wixjx1HKW4DUA5NXZG0wWQTpJTbQ==\n"
    b"-----END CERTIFICATE-----\n"
)
_MIOT_CENTRAL_GW_PEM = (
    b"-----BEGIN CERTIFICATE-----\n"
    b"MIIBjzCCATWgAwIBAgIBATAKBggqhkjOPQQDAjAiMRMwEQYDVQQKEwpNaWppYSBS\n"
    b"b290MQswCQYDVQQGEwJDTjAgFw0yMjA2MDkxNDE0MThaGA8yMDcyMDUyNzE0MTQx\n"
    b"OFowLDELMAkGA1UEBhMCQ04xHTAbBgNVBAoMFE1JT1QgQ0VOVFJBTCBHQVRFV0FZ\n"
    b"MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEdYrzbnp/0x/cZLZnuEDXTFf8mhj4\n"
    b"CVpZPwgj9e9Ve5r3K7zvu8Jjj7JF1JjQYvEC6yhp1SzBgglnK4L8xQzdiqNQME4w\n"
    b"HQYDVR0OBBYEFCf9+YBU7pXDs6K6CAQPRhlGJ+cuMB8GA1UdIwQYMBaAFJa3onw5\n"
    b"sblmM6n40QmyAGDI5sURMAwGA1UdEwQFMAMBAf8wCgYIKoZIzj0EAwIDSAAwRQIh\n"
    b"AKUv+c8v98vypkGMTzMwckGjjVqTef8xodsy6PhcSCq+AiA/n9mDs62hAo5zXyJy\n"
    b"Bs1s7mqXPf1XgieoxIvs1MqyiA==\n"
    b"-----END CERTIFICATE-----\n"
)
@pytest.fixture(autouse=True)
def _loopback_only(monkeypatch):
    guard_loopback(monkeypatch, sendto=True)
@pytest.fixture
async def hass(tmp_path):
    from homeassistant.core import HomeAssistant
    from tests.ha.conftest import FakeConfigEntries, FakeHttp

    h = HomeAssistant(str(tmp_path))
    h.config_entries = FakeConfigEntries(h)
    h.http = FakeHttp()
    yield h
class _MemStore:
    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] | None = dict(initial) if initial is not None else None

    async def async_load(self) -> dict[str, Any] | None:
        return dict(self.data) if self.data is not None else None

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = dict(data)

    async def async_remove(self) -> None:
        self.data = None
# ------------------------------------------------------------------ 1. Mijia Root + 2-cert CA bundle


def test_mijia_root_asn1_null_is_ca_cert_and_2cert_bundle_retained(tmp_path: Path, monkeypatch):
    from unihome.account_providers import (
        MIJIA_ROOT_DER_SHA256,
        MIOT_CENTRAL_GW_DER_SHA256,
        PinningCertProvider,
        mijia_ca_bundle_from,
        mijia_root_from,
    )
    from unihome.transports.central_mips.certs import (
        CertBundle,
        build_ssl_context_with_pin,
        cert_common_name,
        is_ca_cert,
        peer_common_name_der,
    )

    assert hashlib.sha256(ssl.PEM_cert_to_DER_cert(_MIJIA_ROOT_PEM.decode())).hexdigest() == MIJIA_ROOT_DER_SHA256
    assert hashlib.sha256(ssl.PEM_cert_to_DER_cert(_MIOT_CENTRAL_GW_PEM.decode())).hexdigest() == MIOT_CENTRAL_GW_DER_SHA256

    with pytest.raises(ValueError):
        x509.load_pem_x509_certificate(_MIJIA_ROOT_PEM)

    assert is_ca_cert(_MIJIA_ROOT_PEM) is True
    assert is_ca_cert(_MIOT_CENTRAL_GW_PEM) is True
    bundle_pem = _MIJIA_ROOT_PEM + _MIOT_CENTRAL_GW_PEM
    assert is_ca_cert(bundle_pem) is True

    # Extracted bundle retains both Mijia Root and MIOT CENTRAL GATEWAY
    assert mijia_root_from(bundle_pem) == bundle_pem
    assert mijia_ca_bundle_from(bundle_pem) == bundle_pem
    assert mijia_root_from(_MIOT_CENTRAL_GW_PEM) == b""
    assert mijia_ca_bundle_from(_MIOT_CENTRAL_GW_PEM) == _MIOT_CENTRAL_GW_PEM

    # SSLContext verifies via CA bundle (pin_sha256 is None, not treated as a leaf pin!)
    client_pem, client_key = self_signed("mips.10001.deadbeef.2", valid_for=datetime.timedelta(days=1), ca=False)
    ctx, pin = build_ssl_context_with_pin(CertBundle(ca_pem=bundle_pem, cert_pem=client_pem, key_pem=client_key))
    assert ctx.verify_mode == ssl.CERT_REQUIRED and pin is None

    # PinningCertProvider._known_root retains both certs from local mihome_ca.cert
    ca_file = tmp_path / "mihome_ca.cert"
    ca_file.write_bytes(bundle_pem)
    prov = PinningCertProvider(
        SimpleNamespace(central_cert=lambda: CertBundle(b"", client_pem, client_key, "99")),
        root_paths=[str(ca_file)],
    )
    loaded = asyncio.run(prov.get_certs())
    assert loaded.ca_pem == bundle_pem

    # OpenSSL fallback in is_ca_cert & DER Subject-CN fallback when cryptography raises ValueError
    gen_ca, _ = self_signed("FakeCA", valid_for=datetime.timedelta(days=1), ca=True)
    gen_leaf, _ = self_signed("mips.42.cafe.2", valid_for=datetime.timedelta(days=1), ca=False)
    gen_leaf_der = ssl.PEM_cert_to_DER_cert(gen_leaf.decode())

    def _boom(*_a, **_kw):
        raise ValueError("ExtraData")

    monkeypatch.setattr(x509, "load_pem_x509_certificate", _boom)
    monkeypatch.setattr(x509, "load_der_x509_certificate", _boom)
    assert is_ca_cert(gen_ca) is True
    assert is_ca_cert(gen_leaf) is False
    assert cert_common_name(gen_leaf) == "mips.42.cafe.2"
    assert peer_common_name_der(gen_leaf_der) == "mips.42.cafe.2"
    assert cert_common_name(_MIJIA_ROOT_PEM) == ""
# ------------------------------------------------------------------ 2. PinningCertProvider port fix


async def test_pinning_cert_provider_port_fallback_and_cross_port_lookup():
    from unihome.account_providers import CertPinMismatchError, PinningCertProvider
    from unihome.transports.central_mips.certs import CertBundle, cert_der_sha256

    c_pem, c_key = self_signed("mips.1.ab.2", valid_for=datetime.timedelta(days=1), ca=False)
    leaf1, _ = self_signed("hub-leaf-1", valid_for=datetime.timedelta(days=1), ca=False)
    leaf2, _ = self_signed("hub-leaf-2", valid_for=datetime.timedelta(days=1), ca=False)

    base = SimpleNamespace(central_cert=lambda: CertBundle(b"", c_pem, c_key, "101"))

    async def fetch_tuple(host: str, port: int, bundle: Any, timeout: float):
        if port == 8883:
            raise ConnectionRefusedError("8883 closed")
        return leaf1, 18883

    persisted: list[dict[str, Any]] = []
    prov = PinningCertProvider(
        base,
        hubs=[{"host": "10.0.0.2", "port": 8883}],
        fetch=fetch_tuple,
        persist=lambda _k, v: persisted.append(dict(v)),
    )
    b = await prov.get_certs()
    assert b.ca_pem == leaf1
    assert prov.pins["10.0.0.2"]["port"] == 18883
    assert "10.0.0.2:18883" in prov.pins

    # Looking up on 8883 finds the pin saved on 18883 and detects mismatch
    with pytest.raises(CertPinMismatchError):
        await prov.verify_or_pin({"host": "10.0.0.2", "port": 8883}, pem=leaf2)

    # Matching cert on 8883 succeeds via saved 18883 pin
    got = await prov.verify_or_pin({"host": "10.0.0.2", "port": 8883}, pem=leaf1)
    assert got == leaf1

    # Non-8883/18883 port (e.g. 9999) does NOT cross-match 18883
    k_miss, p_miss = prov._lookup_pin({"host": "10.0.0.2", "port": 9999})
    assert k_miss is None and p_miss is None
    assert prov.pins["10.0.0.2:18883"]["sha256"] == cert_der_sha256(leaf1)
# ------------------------------------------------------------------ 3. Fold split devices & miwifi


async def test_fold_split_devices_and_mqtt_watch_exclusions():
    from unihome.core.types import DeviceInfo
    from unihome.transports.cloud.api import fold_split_devices
    from unihome.transports.cloud.legacy import LegacyApi, LegacyAuth
    from unihome.transports.cloud.mqtt_transport import _is_cloud_watchable_did
    from unihome.transports.cloud.oauth import OAuthApi
    from unihome.transports.cloud.tokens import MemoryTokenStore

    orig_extra = {"fw_version": "1.0.0"}
    devs = [
        DeviceInfo(did="1001", model="lumi.switch.b2lacn02", name="Wall Switch", extra=orig_extra),
        DeviceInfo(did="1001.s2", model="lumi.switch.b2lacn02", name="Left Key"),
        DeviceInfo(did="1001.s3", model="lumi.switch.b2lacn02", name="Right Key"),
        DeviceInfo(did="miwifi.999", model="xiaomi.router.ax3000", name="Router"),
    ]
    folded = fold_split_devices(devs)
    assert [d.did for d in folded] == ["1001"]
    assert folded[0].extra["split_names"] == {2: "Left Key", 3: "Right Key"}
    assert "split_names" not in orig_extra  # caller's dict not mutated

    assert _is_cloud_watchable_did("1001") is True
    assert _is_cloud_watchable_did("1001.s2") is False
    assert _is_cloud_watchable_did("miwifi.999") is False

    cloud = await FakeCloud().start()
    try:
        cloud.devices.extend([
            {"did": "2001", "model": "lumi.switch.fake", "name": "Switch"},
            {"did": "2001.s2", "model": "lumi.switch.fake", "name": "Gang 2"},
            {"did": "miwifi.abc", "model": "xiaomi.router.r1", "name": "MiWiFi"},
        ])
        oauth = await logged_in(cloud)
        o_devs = await OAuthApi(oauth).device_list()
        assert all(not d.did.endswith(".s2") and not d.did.startswith("miwifi.") for d in o_devs)
        sw = next(d for d in o_devs if d.did == "2001")
        assert sw.extra["split_names"] == {2: "Gang 2"}

        leg_api = LegacyApi(LegacyAuth(cloud.endpoints(), MemoryTokenStore(), username="fake-user@example.invalid", password="fake-password"))
        l_devs = await leg_api.device_list()
        assert all(not d.did.endswith(".s2") and not d.did.startswith("miwifi.") for d in l_devs)
        assert next(d for d in l_devs if d.did == "2001").extra["split_names"] == {2: "Gang 2"}
        await oauth.close()
        await leg_api.close()
    finally:
        await cloud.close()
# ------------------------------------------------------------------ 4. Shared homes, room pagination, headers, probes, additive sync


async def test_shared_homes_room_pagination_headers_and_shared_devices():
    from unihome.account_providers import AccountProviders
    from unihome.transports.cloud.account import CloudAccount
    from unihome.transports.cloud.api import CloudError
    from unihome.transports.cloud.oauth import OAuthApi, OAuthClient
    from unihome.transports.cloud.regions import CloudEndpoints
    from unihome.transports.cloud.tokens import MemoryTokenStore

    seen_headers: list[dict[str, str]] = []
    seen_payloads: list[tuple[str, dict[str, Any]]] = []

    class _FakeResp:
        def __init__(self, status: int, body: dict[str, Any]) -> None:
            self.status = status
            self._body = body

        async def json(self, content_type: Any = None) -> dict[str, Any]:
            return self._body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _FakeSess:
        closed = False

        def post(self, url: str, json: dict[str, Any], headers: dict[str, str]):
            seen_headers.append(dict(headers))
            path = "/" + url.split("/app/", 1)[-1]
            seen_payloads.append((path, dict(json)))
            if path == "/v2/home/device_list_page":
                if json.get("dids"):
                    return _FakeResp(200, {"code": 0, "result": {"list": [
                        {"did": "shared-1", "model": "lumi.plug.fake", "name": "Shared Plug",
                         "owner": {"userid": "999"}, "uid": "999"}
                    ]}})
                return _FakeResp(200, {"code": 0, "result": {"list": [
                    {"did": "own-1", "model": "yeelink.light.fake", "name": "Own Light", "uid": "777777"},
                    {"did": "blt.3.a", "model": "miaomiaoce.sensor_ht.fake", "name": "BT1", "mac": "AA:BB:CC:DD:EE:01"},
                    {"did": "blt.3.b", "model": "miaomiaoce.sensor_ht.fake", "name": "BT2", "mac": "AA:BB:CC:DD:EE:02"},
                ], "has_more": False}})
            if path == "/v2/homeroom/gethome":
                return _FakeResp(200, {"code": 0, "result": {
                    "homelist": [{"id": "h1", "name": "Main", "uid": "", "dids": ["own-1"], "roomlist": []}],
                    "share_home_list": [{"id": "h2", "name": "SharedHome", "uid": "999", "dids": [], "roomlist": [
                        {"id": "r2", "name": "Guest", "dids": []}
                    ]}],
                    "has_more": True,
                    "max_id": "page-2",
                }})
            if path == "/v2/homeroom/get_dev_room_page":
                assert json == {"start_id": "page-2", "limit": 150}
                return _FakeResp(200, {"code": 0, "result": {
                    "info": [{"id": "h2", "dids": [], "roomlist": [{"id": "r2", "name": "Guest", "dids": ["shared-1"]}]}],
                    "has_more": False,
                }})
            if path in ("/v2/appgateway/miot/appsceneservice/AppSceneService/GetSceneList",
                        "/v2/device/blt_get_beaconkey"):
                return _FakeResp(403, {})
            return _FakeResp(200, {"code": 0, "result": {}})

    ep = CloudEndpoints.for_region("cn")
    tok_store = MemoryTokenStore({"kind": "oauth", "access_token": "tok-1", "refresh_token": "ref-1",
                                  "expires_at": 4_000_000_000.0, "user_id": "777777"})
    client = OAuthClient(ep, tok_store, client_id="cid1", redirect_uri="http://127.0.0.1/cb",
                         device_id="ha.testdev01", session=_FakeSess())
    api = OAuthApi(client)
    snap = await CloudAccount(api, region="cn", want_central_cert=False).sync_account()
    assert snap.user_id == "777777"
    assert [d.did for d in snap.devices] == ["own-1", "blt.3.a", "blt.3.b", "shared-1"]
    assert any(h.get("User-Agent") == "ha_xiaomi_home/0.5.0 client/ha.testdev01" for h in seen_headers)
    assert any(p == "/v2/home/device_list_page" and pl.get("get_third_device") is True for p, pl in seen_payloads)
    # 403 stopped scenes & bindkeys after first probe with zero warnings
    assert [p for p, _ in seen_payloads].count("/v2/device/blt_get_beaconkey") == 1
    assert snap.warnings == []

    # AccountProviders maps home.dids -> home for roomless devices
    ap = AccountProviders(snap)
    by_did = {d.did: d for d in ap.devices()}
    assert by_did["own-1"].extra["home"] == "Main"
    assert "room" not in by_did["own-1"].extra
    assert by_did["shared-1"].extra["home"] == "SharedHome"
    assert by_did["shared-1"].extra["room"] == "Guest"

    # Non-403/404 CloudError on OAuth still stops bindkeys after 1 probe
    class _ErrOAuthApi(OAuthApi):
        async def _call(self, path: str, payload: dict[str, Any]) -> Any:
            if path == self.path_beaconkey:
                raise CloudError("gateway hiccup", code=-1)
            return await super()._call(path, payload)

    snap2 = await CloudAccount(_ErrOAuthApi(client), region="cn", want_central_cert=False).sync_account()
    assert len([w for w in snap2.warnings if w.startswith("bindkey")]) == 1
    await api.close()
async def test_cloud_account_manager_additive_sync_key_cache_and_logout(hass, tmp_path: Path):
    from custom_components.unihome.core.cloud import CloudAccountManager
    from unihome.transports.cloud.account import AccountSnapshot, CentralCert, CloudScene, Home
    from unihome.core.types import DeviceInfo

    stores: dict[str, _MemStore] = {}
    snaps: list[AccountSnapshot] = [
        AccountSnapshot(
            region="cn",
            auth_style="legacy",
            user_id="10001",
            devices=[DeviceInfo(did="1", model="m1", name="Plug", ip="10.0.0.5", mac="AA:BB:CC:DD:EE:01", token="t1")],
            homes=[Home(id="h1", name="Main", uid="10001", dids=["1"])],
            scenes=[CloudScene(id="sc1", name="Morning", home_id="h1")],
            ble_bindkeys={"blt.1": "00112233445566778899aabbccddeeff"},
        ),
        AccountSnapshot(
            region="cn",
            auth_style="oauth",
            user_id="10001",
            devices=[
                DeviceInfo(did="1", model="m1", name="Plug"),
                DeviceInfo(did="blt.1", model="m2", name="TH", mac="AA:BB:CC:DD:EE:02"),
            ],
            homes=[Home(id="h1", name="Main", uid="10001", dids=["1"])],
            scenes=[],
            ble_bindkeys={},
            central_cert=CentralCert(cn="mips.10001.abc.2", key_pem=b"KEY", cert_pem="CERT", client_id="cid1"),
        ),
    ]

    class _StubMgr:
        methods = ["qr", "oauth"]
        _seq = 0

        def __init__(self, *_a):
            type(self)._seq += 1
            self._fid = f"f-{type(self)._seq}"

        async def start(self, method="qr"):
            return SimpleNamespace(flow_id=self._fid, method=method, url="https://x/auth?state=s1", qr_image_url="", expires_in=60)

        async def poll(self, fid):
            return SimpleNamespace(flow_id=fid, method="qr", state="done", error="")

        async def submit_oauth_code(self, fid, code, state):
            return SimpleNamespace(flow_id=fid, method="oauth", state="done", error="")

        def take_api(self, fid):
            return SimpleNamespace(style="oauth", auth=SimpleNamespace(device_id="ha.1"), close=lambda: asyncio.sleep(0))

        async def close(self):
            pass

    acc = CloudAccountManager(
        hass,
        store_factory=lambda k: stores.setdefault(k, _MemStore()),
        login_factory=lambda r, s: _StubMgr(),
        sync=lambda api, region, **kw: asyncio.sleep(0, result=snaps.pop(0)),
        client_id="cid1",
    )
    kp = acc.key_provider()
    cert_events: list[int] = []
    acc.cert_listeners.append(lambda: cert_events.append(1))

    # 1) QR login populates devices, roomless home, scenes, bindkeys
    s1 = await acc.async_login_start("cn", "qr")
    await acc.async_login_poll(s1["flow_id"])
    assert acc.data["devices"][0]["home"] == "Main"

    # 2) OAuth login for same_user preserves bindkeys, scenes, ip/mac/token and refreshes cached key_provider
    s2 = await acc.async_login_start("cn", "oauth")
    await acc.async_oauth_submit(s2["flow_id"], "http://127.0.0.1/?code=c1&state=s1")
    assert acc.key_provider() is kp
    assert kp.lookup("AA:BB:CC:DD:EE:02") is not None
    assert acc.data["bindkeys"] == {"blt.1": "00112233445566778899aabbccddeeff"}
    assert [s["id"] for s in acc.data["scenes"]] == ["sc1"]
    dev1 = next(d for d in acc.data["devices"] if d["did"] == "1")
    assert (dev1["ip"], dev1["mac"], dev1["token"]) == ("10.0.0.5", "AA:BB:CC:DD:EE:01", "t1")
    assert len(cert_events) >= 2

    # 3) Logout persists logged_out=True and clears cached keys; async_load skips auto_import
    await acc.async_logout()
    assert stores["unihome.cloud_account"].data == {"logged_out": True}
    assert kp.lookup("AA:BB:CC:DD:EE:02") is None

    imported_called = []
    acc2 = CloudAccountManager(
        hass,
        store_factory=lambda k: stores.setdefault(k, _MemStore()),
        login_factory=lambda r, s: _StubMgr(),
        sync=lambda *a, **kw: None,
    )
    acc2.async_import_xiaomi_home = lambda *a, **kw: imported_called.append(True)  # type: ignore[method-assign]
    await acc2.async_load(auto_import=True)
    assert not acc2.logged_in and imported_called == []
    await acc.async_close()
    await acc2.async_close()
    assert acc.cert_listeners == [] and acc.on_oauth_webhook_done is None
# ------------------------------------------------------------------ 5. MQTTv5, auth errors, import_xh, login/reauth/config_flow


async def test_cloud_mqtt_v5_props_list_and_auth_errors():
    from unihome.core import bus as topics
    from unihome.core.bus import EventBus
    from unihome.core.types import PropKey
    from unihome.net.mqtt import DISCONNECT, packet
    from unihome.transports.cloud import create_transport
    from unihome.transports.cloud.api import AuthError
    from unihome.transports.cloud.mqtt_client import MqttClient
    from unihome.transports.cloud.mqtt_transport import CloudMqttTransport

    cloud = await FakeCloud().start()
    oauth = await logged_in(cloud)
    broker = await FakeBroker(username=FAKE_CLIENT_ID, password=cloud.access_token).start()
    try:
        oauth.device_id = "ha.deadbeef1234"
        bus = EventBus()
        props = []
        bus.subscribe(topics.PROP, props.append)
        ep = cloud.endpoints().with_overrides(mqtt_port=broker.port)
        tr = CloudMqttTransport(bus, oauth, endpoints=ep, initial_dids=["1001"], backoff_min=0.02, backoff_max=0.05)
        await tr.start()
        await tr.client.wait_connected(2)
        assert broker.connects[0]["level"] == 5
        assert broker.connects[0]["client_id"] == "ha.deadbeef1234"

        for _ in range(50):
            if broker.clients and len(broker.clients[0]["subs"]) == 3:
                break
            await asyncio.sleep(0.02)

        # _prop iterates all items in list params
        await broker.publish(
            "device/1001/up/properties_changed/2/1",
            json.dumps({"params": [
                {"did": "1001", "siid": 2, "piid": 1, "value": True},
                {"did": "1001", "siid": 2, "piid": 2, "value": 88},
            ]}).encode(),
            qos=1,
        )
        for _ in range(50):
            if len(props) >= 2:
                break
            await asyncio.sleep(0.02)
        assert [(p.key, p.value) for p in props] == [
            (PropKey("1001", 2, 1), True),
            (PropKey("1001", 2, 2), 88),
        ]
        await tr.stop()

        # Dead refresh token in CloudMqttTransport._credentials invokes on_auth_error via create_transport
        auth_errors: list[BaseException] = []

        class _DeadOAuth:
            client_id = "cid"
            device_id = "ha.dead"
            endpoints = ep

            async def access_token(self, *, force_refresh: bool = False) -> str:
                raise AuthError("refresh token dead")

        t2 = create_transport(
            "cloud_mqtt",
            EventBus(),
            options={"session": {"oauth": _DeadOAuth(), "on_auth_error": auth_errors.append}},
        )
        with pytest.raises(ConnectionError):
            await t2._credentials()
        assert len(auth_errors) == 1 and isinstance(auth_errors[0], AuthError)
        await oauth.close()
    finally:
        await broker.close()
        await cloud.close()

    # MQTTv5 broker DISCONNECT with AUTH_RC_5 (0x87) sets auth=True and fires on_auth_failed
    b2 = await FakeBroker().start()
    auth_fails: list[int] = []
    cli = MqttClient("127.0.0.1", b2.port, client_id="c-v5", version=5,
                     on_auth_failed=lambda: auth_fails.append(1), backoff_min=0.02, backoff_max=0.05)
    await cli.start()
    try:
        await cli.wait_connected(2)
        w = b2.clients[0]["w"]
        w.write(packet(DISCONNECT, b"\x87\x00"))
        await w.drain()
        for _ in range(50):
            if auth_fails:
                break
            await asyncio.sleep(0.02)
        assert auth_fails == [1]
    finally:
        await cli.stop()
        await b2.close()
