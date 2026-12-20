"""Services: set/get property, call_action, send_command, request_api, get_token/get_bindkey, renew_devices."""
from __future__ import annotations

import pytest
import voluptuous as vol
from homeassistant.core import Context, User
from homeassistant.exceptions import HomeAssistantError, Unauthorized

from unihome.core.types import TransportKind

from .conftest import DOMAIN, FAKE_TOKEN, light_info, plug_info

FAKE_BINDKEY = "ffeeddccbbaa99887766554433221100"


@pytest.fixture
async def loaded(hass, harness):
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()],
                state={("1002", 2, 1): False, ("1002", 3, 2): 42.5})
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    return entry, harness.transports[TransportKind.XIAOMIHUB]


async def test_all_services_registered(hass, loaded):
    names = {s for (d, s) in hass.services.services if d == DOMAIN}
    assert names == {"send_command", "call_action", "set_property", "get_property", "request_api",
                     "get_token", "get_bindkey", "renew_devices", "refresh_spec", "intelligent_speaker",
                     "xiaoai_speak", "gateway_control", "migrate_takeover", "migrate_restore",
                     "ai_command", "optimize_memory"}


async def test_set_property(hass, loaded):
    entry, t = loaded
    res = await hass.services.async_call(DOMAIN, "set_property",
                                         {"did": "1002", "siid": 2, "piid": 1, "value": True},
                                         return_response=True)
    assert res["code"] == 0
    assert t.state[("1002", 2, 1)] is True


async def test_set_property_checks_spec(hass, loaded):
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "set_property",
                                       {"did": "1002", "siid": 3, "piid": 2, "value": 1})  # read-only


async def test_get_property(hass, loaded):
    res = await hass.services.async_call(
        DOMAIN, "get_property", {"did": "1002", "siid": 3, "piid": 2}, return_response=True
    )
    assert res["value"] == 42.5
    assert res["code"] == 0
    assert res["source"] == "xiaomihub"


async def test_unknown_device(hass, loaded):
    with pytest.raises(HomeAssistantError, match="unknown"):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "nope", "siid": 2, "piid": 1}, return_response=True
        )


async def test_bad_ids(hass, loaded):
    with pytest.raises((HomeAssistantError, vol.Invalid)):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "1002", "siid": "x", "piid": 1}, return_response=True
        )


async def test_call_action(hass, loaded):
    entry, t = loaded
    res = await hass.services.async_call(DOMAIN, "call_action",
                                         {"did": "1001", "siid": 3, "aiid": 1, "params": []},
                                         return_response=True)
    assert res["result"] == {"code": 0, "out": []}
    assert t.actions[-1].aiid == 1


async def test_send_command_uses_raw_transport(hass, loaded):
    entry, t = loaded
    res = await hass.services.async_call(DOMAIN, "send_command",
                                         {"did": "1002", "method": "miIO.info"}, return_response=True)
    assert res["via"] == "xiaomihub"
    assert t.requests == [("1002", "miIO.info", None)]


async def test_request_api_needs_login(hass, loaded):
    with pytest.raises(HomeAssistantError, match="not logged in"):
        await hass.services.async_call(DOMAIN, "request_api", {"path": "/home/device_list"})


class FakeApi:
    def __init__(self):
        self.calls = []

    async def _call(self, path, payload):
        self.calls.append((path, payload))
        return {"list": []}


async def test_request_api_admin_only(hass, loaded):
    entry, t = loaded
    api = FakeApi()
    entry.runtime_data.account.api = api
    hass.auth.users["admin"] = User("admin", is_admin=True)
    hass.auth.users["kid"] = User("kid", is_admin=False)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "request_api", {"path": "/home/device_list"},
                                       context=Context(user_id="kid"))
    res = await hass.services.async_call(DOMAIN, "request_api", {"path": "/home/device_list", "data": {"a": 1}},
                                         context=Context(user_id="admin"), return_response=True)
    assert res == {"path": "/home/device_list", "result": {"list": []}}
    assert api.calls == [("/home/device_list", {"a": 1})]
    with pytest.raises(HomeAssistantError, match="path"):
        await hass.services.async_call(DOMAIN, "request_api", {"path": "https://evil.example/x"})
    with pytest.raises(HomeAssistantError, match="allow list"):
        await hass.services.async_call(DOMAIN, "request_api", {"path": "/v2/device/blt_get_beaconkey"})
    await hass.services.async_call(DOMAIN, "request_api", {"path": "/home/rpc/1002"})
    with pytest.raises(HomeAssistantError, match="allow list"):
        await hass.services.async_call(DOMAIN, "request_api", {"path": "/home/rpc/1002/x"})
    assert [c[0] for c in api.calls] == ["/home/device_list", "/home/rpc/1002"]


async def test_send_command_admin_only(hass, loaded):
    hass.auth.users["kid"] = User("kid", is_admin=False)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "send_command", {"did": "1002", "method": "miIO.info"},
                                       context=Context(user_id="kid"))


@pytest.fixture
async def secrets(hass, harness):
    harness.add(TransportKind.XIAOMIHUB, [
        light_info(token=FAKE_TOKEN), plug_info(),
        plug_info(did="blt.1", mac="A4:C1:38:00:00:02", protocol="ble")])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"ble_bindkeys": {"a4:c1:38:00:00:02": FAKE_BINDKEY}})
    hass.auth.users["admin"] = User("admin", is_admin=True)
    hass.auth.users["kid"] = User("kid", is_admin=False)
    return entry


async def test_get_token_masked_unless_revealed_by_admin(hass, secrets):
    res = await hass.services.async_call(
        DOMAIN, "get_token", {"did": "1001"}, context=Context(user_id="kid"), return_response=True
    )
    assert res["masked"] is True and res["source"] == "device"
    assert res["token"] != FAKE_TOKEN and res["token"].startswith(FAKE_TOKEN[:4])
    assert res["token"].endswith(FAKE_TOKEN[-4:]) and FAKE_TOKEN[4:-4] not in res["token"]
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "get_token", {"did": "1001", "reveal": True},
                                       context=Context(user_id="kid"), return_response=True)
    res = await hass.services.async_call(DOMAIN, "get_token", {"did": "1001", "reveal": True},
                                         context=Context(user_id="admin"), return_response=True)
    assert res == {"did": "1001", "token": FAKE_TOKEN, "source": "device", "masked": False}
    res = await hass.services.async_call(DOMAIN, "get_token", {"did": "blt.1"}, return_response=True)
    assert res["token"] is None


async def test_get_bindkey_from_manual_key(hass, secrets):
    res = await hass.services.async_call(DOMAIN, "get_bindkey", {"did": "blt.1"}, return_response=True)
    assert res["source"] == "manual" and res["masked"] and FAKE_BINDKEY not in str(res)
    res = await hass.services.async_call(DOMAIN, "get_bindkey", {"did": "blt.1", "reveal": True},
                                         context=Context(user_id="admin"), return_response=True)
    assert res["bindkey"] == FAKE_BINDKEY


async def test_get_secrets_from_cloud_account(hass, secrets):
    acc = secrets.runtime_data.account
    acc.data = {"devices": [{"did": "1002", "token": "aa" * 16}], "bindkeys": {"1002": "bb" * 16}}
    res = await hass.services.async_call(
        DOMAIN, "get_token", {"did": "1002", "reveal": True}, return_response=True
    )
    assert res["token"] == "aa" * 16 and res["source"] == "cloud"
    res = await hass.services.async_call(DOMAIN, "get_bindkey", {"did": "1002"}, return_response=True)
    assert res["source"] == "cloud" and res["masked"]


async def test_renew_devices(hass, secrets):
    with pytest.raises(HomeAssistantError, match="not logged in"):
        await hass.services.async_call(DOMAIN, "renew_devices", {})
    from unihome.core.types import DeviceInfo
    from unihome.transports.cloud import AccountSnapshot

    acc = secrets.runtime_data.account
    acc.data = {"region": "cn", "devices": []}
    acc.api = object()

    async def sync(api, region):
        return AccountSnapshot(region=region, auth_style="legacy", user_id="1",
                               devices=[DeviceInfo(did="5", model="fake.plug.v1", token=FAKE_TOKEN)],
                               homes=[], miio_tokens={}, ble_bindkeys={})

    acc._sync = sync
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "renew_devices", {}, context=Context(user_id="kid"))
    res = await hass.services.async_call(DOMAIN, "renew_devices", {}, return_response=True)
    assert res["devices"] == 1 and res["with_token"] == 1 and FAKE_TOKEN not in str(res)
    await hass.async_block_till_done()
    assert hass.config_entries.reloads == 1


async def test_services_fail_cleanly_when_not_loaded(hass, harness):
    entry = await harness.setup()
    await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError, match="not loaded"):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "1", "siid": 1, "piid": 1}, return_response=True
        )


async def test_ble_object_piid_live_read_and_cached_fallback(hass, harness, spec_loader):
    from unihome.core import bus as topics
    from unihome.core.types import DeviceInfo, PropKey, PropValue

    ble_urn = "urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-es2:1"
    spec_loader.add({
        "type": ble_urn,
        "description": "Occupancy Sensor",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-es2:1",
                "properties": [
                    {
                        "iid": 1003,
                        "type": "urn:miot-spec-v2:property:battery-level:00000014:linp-es2:1",
                        "format": "uint8",
                        "access": ["read", "notify"],
                    },
                    {
                        "iid": 1078,
                        "type": "urn:miot-spec-v2:property:occupancy-status:00000166:linp-es2:1",
                        "format": "bool",
                        "access": ["notify"],  # notify-only passive BLE broadcast object
                    },
                    {
                        "iid": 1020,
                        "type": "urn:miot-spec-v2:property:mode:00000008:linp-es2:1",
                        "format": "uint8",
                        "access": ["read", "write", "notify"],
                    },
                ],
            }
        ],
    }, model="linp.sensor_occupy.es2")

    harness.add(
        TransportKind.XIAOMIHUB,
        [
            plug_info(),
            DeviceInfo(did="blt.3.es2", model="linp.sensor_occupy.es2", name="ES2 Sensor", urn=ble_urn, protocol="ble"),
            DeviceInfo(did="2099", model="linp.sensor_occupy.es2", name="Mesh Sensor", urn=ble_urn, protocol="mesh"),
        ],
        state={("2099", 2, 1003): 91},
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data
    t = harness.transports[TransportKind.XIAOMIHUB]

    # 1. Live read with piid >= 1000 succeeds when transport returns code == 0.
    live = await hass.services.async_call(
        DOMAIN, "get_property", {"did": "2099", "siid": 2, "piid": 1003}, return_response=True
    )
    assert live == {"did": "2099", "siid": 2, "piid": 1003, "value": 91, "code": 0, "source": "xiaomihub"}

    # 2. Writable high-piid (1020) works via set_property too.
    wres = await hass.services.async_call(
        DOMAIN, "set_property", {"did": "2099", "siid": 2, "piid": 1020, "value": 2}, return_response=True
    )
    assert wres == {"did": "2099", "siid": 2, "piid": 1020, "code": 0}
    assert t.state[("2099", 2, 1020)] == 2

    # 3. Passive BLE property with no live value and no cache raises a clear error.
    with pytest.raises(HomeAssistantError, match=r"passive BLE property 2\.1003 on blt\.3\.es2 has no cached broadcast value yet"):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "blt.3.es2", "siid": 2, "piid": 1003}, return_response=True
        )

    # 4. Cached broadcast fallback when live get_props returns non-zero (-4004) or raises (notify-only 2.1078).
    t.bus.publish(topics.PROP, PropValue(PropKey("blt.3.es2", 2, 1003), 84, source=TransportKind.BLE))
    t.bus.publish(topics.PROP, PropValue(PropKey("blt.3.es2", 2, 1078), False, source=None))
    await hass.async_block_till_done()

    cached_bat = await hass.services.async_call(
        DOMAIN, "get_property", {"did": "blt.3.es2", "siid": 2, "piid": 1003}, return_response=True
    )
    assert cached_bat == {
        "did": "blt.3.es2",
        "siid": 2,
        "piid": 1003,
        "value": 84,
        "code": 0,
        "source": "ble",
        "cached": True,
    }

    # Notify-only property raises SpecValueError inside hub.get_props, then falls back to cached False!
    cached_occ = await hass.services.async_call(
        DOMAIN, "get_property", {"did": "blt.3.es2", "siid": 2, "piid": 1078}, return_response=True
    )
    assert cached_occ == {
        "did": "blt.3.es2",
        "siid": 2,
        "piid": 1078,
        "value": False,
        "code": 0,
        "source": "cache",
        "cached": True,
    }
    assert rt.hub.cached(PropKey("blt.3.es2", 2, 1003)) is not None

    # 5. Range bounds: piid > 65535 (e.g. 70000) is rejected, and siid/aiid >= 1000 remain rejected.
    with pytest.raises(HomeAssistantError, match="piid out of range"):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "blt.3.es2", "siid": 2, "piid": 70000}, return_response=True
        )
    with pytest.raises(HomeAssistantError, match="piid out of range"):
        await hass.services.async_call(DOMAIN, "set_property", {"did": "2099", "siid": 2, "piid": 65536, "value": 1})
    with pytest.raises(HomeAssistantError, match="siid out of range"):
        await hass.services.async_call(
            DOMAIN, "get_property", {"did": "2099", "siid": 1000, "piid": 1003}, return_response=True
        )
    with pytest.raises(HomeAssistantError, match="aiid out of range"):
        await hass.services.async_call(DOMAIN, "call_action", {"did": "1002", "siid": 2, "aiid": 1000})
