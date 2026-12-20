"""Regression tests for live HA deployment fixes (PR #17)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.entities import Platform, build_entities
from unihome.core.hub import Hub
from unihome.core.spec import parse_spec
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind
from unihome.stack import _is_miio_lan_candidate
from unihome.transports.central_mips.transport import CentralMipsTransport, _set_code
from unihome.transports.cloud.api import CloudApi, parse_device
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.cloud.regions import CloudEndpoints
from unihome.transports.miio_lan.transport import MiioLanTransport


class _DummyCloudApi(CloudApi):
    path_prop_get = "/miotspec/prop/get"
    path_prop_set = "/miotspec/prop/set"
    path_action = "/miotspec/action"

    def __init__(self, reply: dict[str, Any]) -> None:
        self._reply = reply

    async def _call(self, path: str, payload: dict[str, Any]) -> Any:
        return self._reply

    async def device_list(self) -> list[DeviceInfo]:
        return []


@pytest.mark.asyncio
async def test_miot_code_1_async_write_accepted_across_layers() -> None:
    # 1. CloudApi.prop_set preserves MIoT code 1 (async accepted)
    api = _DummyCloudApi({"code": 0, "result": [{"did": "1003233046", "siid": 2, "piid": 1, "code": 1}]})
    res = await api.prop_set([PropValue(PropKey("1003233046", 2, 1), False)], TransportKind.CLOUD_HTTP)
    assert len(res) == 1 and res[0].code == 1

    # 2. central_mips _set_code normalizes code 1 -> 0
    assert _set_code({"result": [{"did": "1003233046", "code": 1}]}, "1003233046") == 0
    assert _set_code({"result": [{"did": "1003233046", "code": -4004}]}, "1003233046") == -4004

    # 3. Hub.set accepts code 1 directly too
    class _Code1Router:
        async def get_props(self, keys):
            return []

        async def set_props(self, vals):
            return [PropValue(v.key, v.value, code=1, source=TransportKind.CLOUD_HTTP) for v in vals]

        async def call_action(self, call):
            return {"code": 0}

    bus = EventBus()
    hub = Hub(bus, _Code1Router(), validate=False)
    await hub.set("1003233046", 2, 1, True)
    assert hub.cached(PropKey("1003233046", 2, 1)).value is True


def test_parse_device_protocol_and_miio_lan_candidate_filter() -> None:
    ble = parse_device({"did": "blt.3.abc", "model": "isa.magnet.dw2hl", "localip": "192.0.2.10", "token": "a" * 32})
    mesh = parse_device({
        "did": "1003233046", "model": "yeelink.light.mbulb3",
        "spec_type": "urn:miot-spec-v2:device:light:0000A001:yeelink-mbulb3:1:0000C802",
        "localip": "192.0.2.11", "token": "b" * 32,
    })
    wifi = parse_device({
        "did": "435524877", "model": "yeelink.ven_fan.vf1",
        "spec_type": "urn:miot-spec-v2:device:ceiling-fan:0000A059:yeelink-vf1:1",
        "localip": "192.0.2.36", "token": "c" * 32, "pid": "0",
    })
    assert ble and ble.protocol == "ble" and not _is_miio_lan_candidate(ble)
    assert mesh and mesh.protocol == "mesh" and not _is_miio_lan_candidate(mesh)
    assert wifi and wifi.protocol == "wifi" and _is_miio_lan_candidate(wifi)


def test_hub_placeholder_model_guard_and_virtual_siid90_bridge() -> None:
    bus = EventBus()
    hub = Hub(bus, SimpleNamespace(), validate=False)
    hub.start()
    try:
        hub.merge_devices(TransportKind.CLOUD_HTTP, [
            DeviceInfo(did="blt.3.th1", model="cleargrass.sensor_ht.dk1", name="客厅温湿度计", protocol="ble"),
            DeviceInfo(did="1091735761", model="lemesh.switch.sw0a02", name="客厅主灯", protocol="mesh"),
        ])
        # xiaomihub placeholder must NOT clobber real model or name
        hub.merge_devices(TransportKind.XIAOMIHUB, [
            DeviceInfo(did="blt.3.th1", model="miot.ble.1371", name="BLE 1371", protocol="ble"),
            DeviceInfo(did="1091735761", model="miot.mesh.3169", name="Mesh 3169", protocol="mesh"),
        ])
        assert hub.device("blt.3.th1").model == "cleargrass.sensor_ht.dk1"
        assert hub.device("blt.3.th1").name == "客厅温湿度计"
        assert hub.device("1091735761").model == "lemesh.switch.sw0a02"
        assert hub.device("1091735761").name == "客厅主灯"

        # Publish siid=90 temperature & humidity BEFORE spec arrives -> replayed when spec attaches
        seen: list[PropValue] = []
        bus.subscribe(topics.PROP, seen.append)
        bus.publish(topics.PROP, PropValue(PropKey("blt.3.th1", 90, 1), 24.5, 0, source=TransportKind.XIAOMIHUB))
        bus.publish(topics.PROP, PropValue(PropKey("blt.3.th1", 90, 2), 51.0, 0, source=TransportKind.XIAOMIHUB))

        spec = parse_spec({
            "type": "urn:miot-spec-v2:device:temperature-humidity-sensor:0000A00A:cleargrass-dk1:1",
            "description": "TH",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:temperature-humidity-sensor:0000780A:cleargrass-dk1:1",
                    "properties": [
                        {"iid": 1, "type": "urn:miot-spec-v2:property:temperature:00000020:cleargrass-dk1:1", "format": "float", "access": ["read", "notify"]},
                        {"iid": 2, "type": "urn:miot-spec-v2:property:relative-humidity:0000000C:cleargrass-dk1:1", "format": "float", "access": ["read", "notify"]},
                    ],
                },
            ],
        })
        hub.set_spec("blt.3.th1", spec)
        assert hub.cached(PropKey("blt.3.th1", 2, 1)).value == 24.5
        assert hub.cached(PropKey("blt.3.th1", 2, 1)).source is TransportKind.XIAOMIHUB
        assert hub.cached(PropKey("blt.3.th1", 2, 2)).value == 51.0
        assert any(p.key == PropKey("blt.3.th1", 2, 1) and p.value == 24.5 for p in seen)
    finally:
        hub.stop()


def test_ceiling_fan_and_two_label_occupancy_binary_sensor() -> None:
    fan_spec = parse_spec({
        "type": "urn:miot-spec-v2:device:ceiling-fan:0000A059:yeelink-vf1:1",
        "description": "Ceiling Fan",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:ceiling-fan:00007849:yeelink-vf1:1",
            "properties": [
                {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:yeelink-vf1:1", "format": "bool", "access": ["read", "write", "notify"]},
                {"iid": 2, "type": "urn:miot-spec-v2:property:fan-level:00000016:yeelink-vf1:1", "format": "uint8", "access": ["read", "write"],
                 "value-list": [{"value": 1, "description": "Low"}, {"value": 2, "description": "High"}]},
                {"iid": 3, "type": "urn:miot-spec-v2:property:horizontal-swing:00000017:yeelink-vf1:1", "format": "bool", "access": ["read", "write"]},
            ],
        }],
    })
    fan_descs = build_entities(fan_spec)
    assert len(fan_descs) == 1 and fan_descs[0].platform is Platform.FAN

    occ_spec = parse_spec({
        "type": "urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-es2:1",
        "description": "ES2",
        "services": [{
            "iid": 2,
            "type": "urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-es2:1",
            "properties": [
                {
                    "iid": 1078,
                    "type": "urn:miot-spec-v2:property:occupancy-status:00000166:linp-es2:1",
                    "format": "uint8",
                    "access": ["read", "notify"],
                    "value-list": [{"value": 0, "description": "No One"}, {"value": 1, "description": "Has One"}, {"value": 2, "description": "Has One"}],
                },
            ],
        }],
    })
    occ_descs = build_entities(occ_spec)
    assert any(d.platform is Platform.BINARY_SENSOR and d.device_class == "occupancy" for d in occ_descs)


@pytest.mark.asyncio
async def test_cloud_mqtt_autowatch_and_health_states() -> None:
    subscribed: list[str] = []

    class _FakeMqttClient:
        def __init__(self, *a, on_connect=None, on_disconnect=None, ssl=None, **kw):
            self.ssl = ssl
            self._on_connect = on_connect
            self._on_disconnect = on_disconnect

        async def start(self) -> None:
            self._on_connect()

        async def stop(self) -> None:
            self._on_disconnect(None)

        async def subscribe(self, topic: str, qos: int = 1) -> None:
            subscribed.append(topic)

        async def unsubscribe(self, topic: str) -> None:
            pass

    bus = EventBus()
    oauth = SimpleNamespace(endpoints=CloudEndpoints.for_region("cn"), client_id="cid")
    tr = CloudMqttTransport(bus, oauth, initial_dids=["100"], client_factory=_FakeMqttClient)
    # SSL must NOT be created synchronously in __init__
    assert tr.client.ssl is None
    await tr.start()
    try:
        assert tr.health.state == "connected"
        assert "100" in tr.watched
        bus.publish(topics.DEVICES, (TransportKind.CLOUD_HTTP, [DeviceInfo(did="200", model="m")]))
        await __import__("asyncio").sleep(0.02)
        assert "200" in tr.watched
        assert any("device/200/up/properties_changed/#" == t for t in subscribed)
    finally:
        await tr.stop()
    assert tr.health.state == "idle"

    # CentralMipsTransport syncs state -> health.state
    cm = CentralMipsTransport(bus)
    cm.state = "connected"
    assert cm.health.state == "connected"

    # MiioLanTransport skips blt.* and sets health.state
    ml = MiioLanTransport(bus, subscribe=False)
    await ml.start()
    try:
        assert ml.health.state == "connected"
        assert ml.add_device(DeviceInfo(did="blt.3.x", model="m", ip="192.0.2.5", token="a" * 32)) is False
    finally:
        await ml.stop()
    assert ml.health.state == "idle"


def test_doorbell_event_includes_ring_type() -> None:
    from custom_components.unihome.event import event_types

    desc = SimpleNamespace(key="event_4_1", device_class="doorbell", options={"event_type": "doorbell_ring"})
    assert "ring" in event_types(desc)
