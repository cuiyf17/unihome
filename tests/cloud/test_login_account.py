import asyncio

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from unihome.transports.cloud import (
    AuthError, CloudAccount, LegacyApi, LegacyAuth, LoginManager, MemoryTokenStore, OAuthApi,
    OAuthClient, sync_account,
)
from tests.cloud.fakes import FAKE_CLIENT_ID, FAKE_PASSWORD, FAKE_REDIRECT, FAKE_USER
from tests.cloud.test_oauth_http import logged_in


def manager(cloud, legacy_store=None, oauth_store=None, ttl=5.0):
    return LoginManager(
        make_legacy=lambda: LegacyAuth(cloud.endpoints(), legacy_store or MemoryTokenStore()),
        make_oauth=lambda: OAuthClient(cloud.endpoints(), oauth_store or MemoryTokenStore(),
                                       client_id=FAKE_CLIENT_ID, redirect_uri=FAKE_REDIRECT),
        ttl=ttl, qr_poll_timeout=1.0)


async def test_qr_flow_start_poll_done(cloud):
    store = MemoryTokenStore()
    m = manager(cloud, legacy_store=store)
    assert m.methods == ["qr", "oauth"]
    s = await m.start("qr")
    assert s.qr_image_url == cloud.base + "/qr.png" and s.url == "https://example.invalid/qr"
    await asyncio.sleep(0.4)  # at least one "not yet" poll
    assert (await m.poll(s.flow_id)).state == "pending"
    cloud.qr_scanned.set()
    for _ in range(100):
        st = await m.poll(s.flow_id)
        if st.state != "pending":
            break
        await asyncio.sleep(0.05)
    assert st.state == "done" and st.error == ""
    assert (await store.load())["ssecurity"]
    api = m.take_api(s.flow_id)
    assert isinstance(api, LegacyApi)
    with pytest.raises(AuthError):
        m.take_api(s.flow_id)
    snap = await sync_account(api, region="cn")
    assert len(snap.devices) == 3 and snap.user_id == "424242"
    await api.close()
    await m.close()


async def test_qr_flow_expires(cloud):
    m = manager(cloud, ttl=0.5)
    s = await m.start("qr")
    for _ in range(60):
        st = await m.poll(s.flow_id)
        if st.state != "pending":
            break
        await asyncio.sleep(0.05)
    assert st.state == "expired"
    await m.close()


async def test_oauth_flow(cloud):
    store = MemoryTokenStore()
    m = manager(cloud, oauth_store=store)
    s = await m.start("oauth")
    assert s.url.startswith(cloud.base + "/oauth2/authorize?") and s.qr_image_url == ""
    state = s.url.split("state=")[1].split("&")[0]
    assert m.find_oauth_flow(state) == s.flow_id and m.find_oauth_flow("zzz") is None
    assert (await m.poll(s.flow_id)).state == "pending"
    st = await m.submit_oauth_code(s.flow_id, "fake-code", state)
    assert st.state == "done" and (await store.load())["access_token"] == cloud.access_token
    api = m.take_api(s.flow_id)
    assert isinstance(api, OAuthApi)
    await api.close()
    await m.close()


async def test_oauth_flow_bad_state_and_bad_code(cloud):
    m = manager(cloud)
    s = await m.start("oauth")
    st = await m.submit_oauth_code(s.flow_id, "fake-code", "wrong")
    assert st.state == "error" and "state" in st.error
    s2 = await m.start("oauth")
    state = s2.url.split("state=")[1].split("&")[0]
    st = await m.submit_oauth_code(s2.flow_id, "bad-code", state)
    assert st.state == "error"
    assert (await m.poll("nope")).state == "expired"
    with pytest.raises(AuthError):
        await m.submit_oauth_code("nope", "c", "s")
    await m.close()


async def test_unconfigured_methods():
    m = LoginManager()
    assert m.methods == []
    with pytest.raises(AuthError):
        await m.start("qr")
    with pytest.raises(AuthError):
        await m.start("oauth")
    with pytest.raises(ValueError):
        await m.start("sms")


async def test_sync_account_oauth_everything(cloud):
    api = OAuthApi(await logged_in(cloud))
    snap = await CloudAccount(api, region="cn", device_id="unihome.test").sync_account()
    assert [d.did for d in snap.devices] == ["1001", "blt.3.abc", "1002"]
    assert snap.auth_style == "oauth" and snap.user_id == "424242"
    assert set(snap.miio_tokens) == {"1001", "1002"}
    assert snap.ble_bindkeys == {"blt.3.abc": cloud.bindkeys["blt.3.abc"]}
    assert [r.name for r in snap.rooms] == ["Living"] and snap.homes[0].dids == ["1002"]
    assert snap.room_of("blt.3.abc").id == "r1" and snap.room_of("1002") is None
    cc = snap.central_cert
    assert cc is not None and cc.cn.startswith("mips.424242.") and cloud.signed_cns == [cc.cn]
    cert = x509.load_pem_x509_certificate(cc.cert_pem.encode())
    key = load_pem_private_key(cc.key_pem, None)
    from cryptography.hazmat.primitives import serialization as _s

    def _spki(k):
        return k.public_bytes(_s.Encoding.DER, _s.PublicFormat.SubjectPublicKeyInfo)

    assert _spki(cert.public_key()) == _spki(key.public_key())
    r = repr(snap)
    for secret in [*snap.miio_tokens.values(), *snap.ble_bindkeys.values(), "PRIVATE KEY"]:
        assert secret not in r
    assert "PRIVATE" not in repr(cc)
    assert snap.warnings == []
    await api.close()


async def test_sync_account_legacy_best_effort(cloud):
    api = LegacyApi(LegacyAuth(cloud.endpoints(), MemoryTokenStore(),
                               username=FAKE_USER, password=FAKE_PASSWORD))
    cloud.homes = None  # rooms endpoint returns junk -> still fine
    snap = await sync_account(api, region="cn")
    assert len(snap.devices) == 3 and snap.ble_bindkeys and snap.central_cert is None
    assert any("OAuth" in w for w in snap.warnings)
    await api.close()


async def test_sync_account_partial_failures(cloud):
    api = OAuthApi(await logged_in(cloud))

    async def boom(*a, **k):
        from unihome.transports.cloud import CloudError
        raise CloudError("fake outage")
    api.get_homes = boom
    api.ble_bindkey = boom
    snap = await sync_account(api, region="cn")
    assert snap.homes == [] and snap.ble_bindkeys == {} and snap.central_cert is None
    assert any(w.startswith("rooms") for w in snap.warnings)
    assert any(w.startswith("bindkey") for w in snap.warnings)
    assert any("uid unknown" in w for w in snap.warnings)
    await api.close()


async def test_c2c_narwal_vacuum_qr_and_oauth_full_chain(cloud):
    """Third-party C2C Narwal vacuums (pid=14, x.*#*, missing spec_type) import and persist on QR & OAuth."""
    from unihome.core.bus import EventBus
    from unihome.core.customizes.catalog import bundled_model_urn
    from unihome.core.entities import build_entities
    from unihome.core.spec import parse_spec
    from unihome.transports.cloud import CloudHttpTransport
    from custom_components.unihome.runtime import _is_xiaomi_cloud_did, manufacturer
    from custom_components.unihome.vacuum import activity_word

    narwal_did = "x.11111.abcdef123.UxXXXxMze4#73x1e5xxxxx54x5xx17bx54xxbx1xx9d"
    narwal_row = {
        "did": narwal_did,
        "uid": 888000111,
        "token": "",
        "name": "云鲸J4",
        "pid": 14,
        "mac": "",
        "model": "narwa.vacuum.j4new",
        "isOnline": True,
        "spec_type": "",
    }
    assert _is_xiaomi_cloud_did(narwal_did) is True
    assert manufacturer("narwa.vacuum.j4new") == "Narwal"
    assert bundled_model_urn("narwa.vacuum.j4new") == "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j4new:1"
    assert bundled_model_urn("narwa.vacuum.j5x") == "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j5x:1"

    cloud.homes = {
        "homelist": [
            {
                "id": "55001",
                "name": "Home",
                "uid": "888000111",
                "dids": [],
                "roomlist": [{"id": "66001", "name": "客厅", "dids": [narwal_did]}],
            }
        ]
    }

    # 1) QR / LegacyApi: /home/device_list omits C2C devices; /v2/home/home_device_list supplies device_info
    orig_miot = cloud._miot

    def _miot_with_c2c(path: str, payload: dict) -> dict:
        if path == "/v2/home/home_device_list":
            if payload.get("get_third_device") and not payload.get("start_did"):
                return {"code": 0, "result": {"device_info": [narwal_row], "has_more": False, "max_did": ""}}
            return {"code": 0, "result": {"device_info": [], "has_more": False, "max_did": ""}}
        return orig_miot(path, payload)

    cloud._miot = _miot_with_c2c
    try:
        leg_api = LegacyApi(
            LegacyAuth(
                cloud.endpoints(),
                MemoryTokenStore(),
                username=FAKE_USER,
                password=FAKE_PASSWORD,
                rand=lambda n: b"\x03" * n,
            )
        )
        try:
            snap_qr = await CloudAccount(leg_api, region="cn").sync_account()
            by_did_qr = {d.did: d for d in snap_qr.devices}
            assert narwal_did in by_did_qr
            assert by_did_qr[narwal_did].protocol == "cloud"
            refreshed_qr = await leg_api.device_list()
            assert narwal_did in {d.did: d for d in refreshed_qr}
        finally:
            await leg_api.close()
    finally:
        cloud._miot = orig_miot

    # 2) OAuthApi: bare device_list_page omits home-scoped C2C unless dids are passed; CloudHttpTransport retains it
    oauth_api = OAuthApi(await logged_in(cloud))
    orig_oa_call = oauth_api._call

    async def _oa_call_c2c_only_by_dids(path: str, payload: dict | None = None):
        if path == "/v2/home/device_list_page" and payload and payload.get("dids"):
            saved = list(cloud.devices)
            cloud.devices = [*saved, narwal_row]
            try:
                return await orig_oa_call(path, payload)
            finally:
                cloud.devices = saved
        return await orig_oa_call(path, payload)

    oauth_api._call = _oa_call_c2c_only_by_dids  # type: ignore[method-assign]
    try:
        snap_oa = await CloudAccount(oauth_api, region="cn", device_id="unihome.c2c").sync_account()
        assert narwal_did in {d.did for d in snap_oa.devices}
        http_tr = CloudHttpTransport(EventBus(), oauth_api, initial_devices=snap_oa.devices, refresh_interval_s=0)
        await http_tr.start()
        try:
            assert http_tr.can_reach(narwal_did) is True
        finally:
            await http_tr.stop()
    finally:
        await oauth_api.close()

    # 3) Narwal spec entity builder prefers 4-speed suction-level over dummy 2-item fan-level & maps all states
    narwal_spec = parse_spec({
        "type": "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j4mi:1",
        "description": "Robot Cleaner",
        "services": [
            {"iid": 1, "type": "urn:miot-spec-v2:service:device-information:00007801:narwa-j4mi:1", "properties": []},
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:vacuum:00007810:narwa-j4mi:1",
                "properties": [
                    {
                        "iid": 2,
                        "type": "urn:miot-spec-v2:property:status:00000007:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "notify"],
                        "value-list": [
                            {"value": 1, "description": "Idle"},
                            {"value": 4, "description": "Sweeping"},
                            {"value": 7, "description": "GoWash"},
                            {"value": 10, "description": "BuildingMap"},
                            {"value": 19, "description": "GoChargeBreak"},
                        ],
                    },
                    {
                        "iid": 60,
                        "type": "urn:miot-spec-v2:property:suction-level:00000134:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "write", "notify"],
                        "value-list": [
                            {"value": 0, "description": "Silent"},
                            {"value": 1, "description": "Basic"},
                            {"value": 2, "description": "Strong"},
                            {"value": 3, "description": "Full Speed"},
                        ],
                    },
                    {
                        "iid": 70,
                        "type": "urn:miot-spec-v2:property:fan-level:00000016:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "write", "notify"],
                        "value-list": [
                            {"value": 0, "description": "Auto"},
                            {"value": 1, "description": "Level1"},
                        ],
                    },
                ],
                "actions": [
                    {"iid": 1, "type": "urn:miot-spec-v2:action:start-sweep:00002804:narwa-j4mi:1", "in": []},
                    {"iid": 2, "type": "urn:miot-spec-v2:action:stop-sweeping:00002805:narwa-j4mi:1", "in": []},
                    {"iid": 3, "type": "urn:miot-spec-v2:action:stop-and-gocharge:000028B4:narwa-j4mi:1", "in": []},
                ],
            },
        ],
    })
    ents = build_entities(narwal_spec)
    vac_ent = next(e for e in ents if str(e.platform.value) == "vacuum")
    assert vac_ent.props["fan_level"].piid == 60
    assert vac_ent.options["fan_speeds"] == ["Silent", "Basic", "Strong", "Full Speed"]
    assert activity_word("Idle") == "idle"
    assert activity_word("Sweeping") == "cleaning"
    assert activity_word("GoWash") == "returning"
    assert activity_word("GoChargeBreak") == "returning"
    assert activity_word("BuildingMap") == "cleaning"
    assert activity_word("Relocation") == "cleaning"


async def test_c2c_narwal_vacuum_qr_oauth_and_spec_offline():
    """Socketless verification of C2C Narwal discovery on LegacyApi, OAuthApi, CloudHttpTransport, and Vacuum builder."""
    from unihome.core.bus import EventBus
    from unihome.core.customizes.catalog import bundled_model_urn
    from unihome.core.entities import build_entities
    from unihome.core.spec import parse_spec
    from unihome.transports.cloud import CloudHttpTransport
    from unihome.transports.cloud.regions import CloudEndpoints

    _region_ep = CloudEndpoints.for_region
    from custom_components.unihome.runtime import _is_xiaomi_cloud_did, manufacturer
    from custom_components.unihome.vacuum import activity_word

    narwal_did = "x.11111.abcdef123.UxXXXxMze4#73x1e5xxxxx54x5xx17bx54xxbx1xx9d"
    narwal_row = {
        "did": narwal_did,
        "uid": 888000111,
        "token": "",
        "name": "云鲸J4",
        "pid": 14,
        "mac": "",
        "model": "narwa.vacuum.j4new",
        "isOnline": True,
        "spec_type": "",
    }
    assert _is_xiaomi_cloud_did(narwal_did) is True
    assert manufacturer("narwa.vacuum.j4new") == "Narwal"
    assert bundled_model_urn("narwa.vacuum.j4new") == "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j4new:1"
    assert bundled_model_urn("narwa.vacuum.j5x") == "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j5x:1"

    # 1) LegacyApi (QR login) mock _call
    leg_auth = LegacyAuth(_region_ep("cn"), MemoryTokenStore())
    leg_auth._token = {"user_id": "888000111", "ssecurity": "AA==", "service_token": "tok"}
    leg_auth._loaded = True
    leg_api = LegacyApi(leg_auth)

    async def _fake_leg_call(path: str, payload: dict):
        if path == "/home/device_list":
            return {"code": 0, "result": {"list": [{"did": "1001", "model": "yeelink.light.lamp4", "name": "Lamp", "isOnline": True}]}}
        if path == "/v2/homeroom/gethome":
            return {"code": 0, "result": {"homelist": [{"id": "55001", "name": "Home", "uid": "888000111", "dids": [], "roomlist": [{"id": "66001", "name": "客厅", "dids": [narwal_did]}]}]}}
        if path == "/v2/home/home_device_list":
            assert payload.get("get_third_device") is True
            return {"code": 0, "result": {"device_info": [narwal_row], "has_more": False, "max_did": ""}}
        return {"code": 0, "result": {}}

    leg_api._call = _fake_leg_call  # type: ignore[method-assign]
    snap_qr = await CloudAccount(leg_api, region="cn", want_central_cert=False).sync_account()
    assert narwal_did in {d.did for d in snap_qr.devices}
    assert {d.did: d for d in snap_qr.devices}[narwal_did].protocol == "cloud"
    refreshed_qr = await leg_api.device_list()
    assert narwal_did in {d.did for d in refreshed_qr}

    # 2) OAuthApi + CloudHttpTransport mock _call
    oa_client = OAuthClient(_region_ep("cn"), MemoryTokenStore(), client_id="cid", redirect_uri="http://localhost/cb")
    oa_api = OAuthApi(oa_client)

    async def _fake_oa_call(path: str, payload: dict):
        if path == "/v2/home/device_list_page":
            if payload.get("dids") and narwal_did in payload["dids"]:
                return {"code": 0, "result": {"list": [narwal_row], "has_more": False, "next_start_did": ""}}
            return {"code": 0, "result": {"list": [{"did": "1001", "model": "yeelink.light.lamp4", "name": "Lamp", "isOnline": True}], "has_more": False, "next_start_did": ""}}
        if path == "/v2/homeroom/gethome":
            return {"code": 0, "result": {"homelist": [{"id": "55001", "name": "Home", "uid": "888000111", "dids": [], "roomlist": [{"id": "66001", "name": "客厅", "dids": [narwal_did]}]}]}}
        return {"code": 0, "result": {}}

    oa_api._call = _fake_oa_call  # type: ignore[method-assign]
    snap_oa = await CloudAccount(oa_api, region="cn", want_central_cert=False).sync_account()
    assert narwal_did in {d.did for d in snap_oa.devices}
    http_tr = CloudHttpTransport(EventBus(), oa_api, initial_devices=snap_oa.devices, refresh_interval_s=0)
    await http_tr.start()
    try:
        assert http_tr.can_reach(narwal_did) is True
    finally:
        await http_tr.stop()

    # 3) Vacuum builder & Narwal states
    narwal_spec = parse_spec({
        "type": "urn:miot-spec-v2:device:vacuum:0000A006:narwa-j4mi:1",
        "description": "Robot Cleaner",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:vacuum:00007810:narwa-j4mi:1",
                "properties": [
                    {
                        "iid": 2,
                        "type": "urn:miot-spec-v2:property:status:00000007:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "notify"],
                        "value-list": [{"value": 1, "description": "Idle"}, {"value": 4, "description": "Sweeping"}],
                    },
                    {
                        "iid": 60,
                        "type": "urn:miot-spec-v2:property:suction-level:00000134:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "write", "notify"],
                        "value-list": [
                            {"value": 0, "description": "Silent"},
                            {"value": 1, "description": "Basic"},
                            {"value": 2, "description": "Strong"},
                            {"value": 3, "description": "Full Speed"},
                        ],
                    },
                    {
                        "iid": 70,
                        "type": "urn:miot-spec-v2:property:fan-level:00000016:narwa-j4mi:1",
                        "format": "uint8",
                        "access": ["read", "write", "notify"],
                        "value-list": [{"value": 0, "description": "Auto"}, {"value": 1, "description": "Level1"}],
                    },
                ],
                "actions": [{"iid": 1, "type": "urn:miot-spec-v2:action:start-sweep:00002804:narwa-j4mi:1", "in": []}],
            }
        ],
    })
    ents = build_entities(narwal_spec)
    vac_ent = next(e for e in ents if str(e.platform.value) == "vacuum")
    assert vac_ent.props["fan_level"].piid == 60
    assert vac_ent.options["fan_speeds"] == ["Silent", "Basic", "Strong", "Full Speed"]
    assert activity_word("GoWash") == "returning"
    assert activity_word("BuildingMap") == "cleaning"
