"""Regression tests for v0.6.0 fixes (UniHomeClimate .info, siid=90 RSSI collision, PropDiffCache sync)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from homeassistant.components.climate import HVACMode  # noqa: E402

from custom_components.unihome.climate import UniHomeClimate  # noqa: E402
from unihome.core import bus as B  # noqa: E402
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.entities import EntityDesc, Platform, PropRef  # noqa: E402
from unihome.core.hub import Hub  # noqa: E402
from unihome.core.spec import DeviceSpec, parse_spec  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.router.router import TransportRouter  # noqa: E402
from unihome.transports.central_mips import protocol as mips_proto  # noqa: E402
from unihome.transports.central_mips.transport import CentralMipsConfig, CentralMipsTransport  # noqa: E402
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport  # noqa: E402
from unihome.transports.cloud.regions import CloudEndpoints  # noqa: E402
from unihome.transports.gateway_root import GatewayRootConfig, GatewayRootTransport  # noqa: E402


class _RecordingRt:
    def __init__(self, info: DeviceInfo, initial: dict[tuple[int, int], Any] | None = None) -> None:
        self._info = info
        self._vals = dict(initial or {})
        self.writes: list[tuple[str, int, int, Any]] = []
        self.hub = SimpleNamespace(
            device=lambda did: self._info if did == self._info.did else None,
            spec_for=lambda _did: None,
        )
        self.manager = SimpleNamespace(device_info_for=lambda _info: {"identifiers": {("unihome", info.did)}})

    def value(self, did: str, siid: int, piid: int) -> Any:
        if did != self._info.did:
            return None
        return self._vals.get((siid, piid))

    def value_list(self, _did: str, siid: int, piid: int) -> list[tuple[Any, str]]:
        if (siid, piid) == (2, 2):
            return [(1, "Heat"), (2, "Cool"), (3, "Dry")]
        return []

    async def async_set(self, did: str, values: dict[tuple[int, int], Any]) -> None:
        for (siid, piid), val in values.items():
            self.writes.append((did, siid, piid, val))
            self._vals[(siid, piid)] = val


def _climate_desc() -> EntityDesc:
    return EntityDesc(
        platform=Platform.CLIMATE,
        key="climate_2",
        name="Air Conditioner",
        siid=2,
        primary=True,
        props={
            "on": PropRef(2, 1),
            "mode": PropRef(2, 2),
            "target_temperature": PropRef(2, 4),
        },
        options={
            "mode_values": {1: "heat", 2: "cool", 3: "dry"},
            "temp_range": (16.0, 30.0, 1.0),
        },
    )


@pytest.mark.asyncio
async def test_climate_set_hvac_mode_reads_entity_info_property() -> None:
    """UniHomeClimate.info must resolve DeviceInfo for both 090615 VRF and normal AC models."""
    vrf_info = DeviceInfo(did="proxy.1.00003", model="090615.aircondition.ktp", name="VRF", online=True)
    vrf_rt = _RecordingRt(vrf_info, {(2, 1): False, (2, 2): 2, (2, 4): 24.0})
    vrf = UniHomeClimate(vrf_rt, vrf_info, _climate_desc())
    assert vrf.info is vrf_info
    await vrf.async_set_hvac_mode(HVACMode.HEAT)
    assert vrf_rt.writes == [
        ("proxy.1.00003", 2, 1, True),
        ("proxy.1.00003", 2, 2, 1),
        ("proxy.1.00003", 2, 4, 24.0),
    ]

    norm_info = DeviceInfo(did="12345", model="xiaomi.aircondition.mt1", name="AC", online=True)
    norm_rt = _RecordingRt(norm_info, {(2, 1): False, (2, 2): 2, (2, 4): 25.0})
    norm = UniHomeClimate(norm_rt, norm_info, _climate_desc())
    await norm.async_set_hvac_mode(HVACMode.HEAT)
    assert norm_rt.writes == [("12345", 2, 1, True), ("12345", 2, 2, 1)]


def _es2_spec() -> DeviceSpec:
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-es2:1",
            "description": "Linptech ES3",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:occupancy-sensor:000078C5:linp-es2:1",
                    "description": "Occupancy Sensor",
                    "properties": [
                        {
                            "iid": 1078,
                            "type": "urn:miot-spec-v2:property:occupancy-status:00000166:linp-es2:1",
                            "description": "Occupancy Status",
                            "format": "uint8",
                            "access": ["read", "notify"],
                        },
                        {
                            "iid": 1079,
                            "type": "urn:miot-spec-v2:property:no-one-duration:00000222:linp-es2:1",
                            "description": "No One Duration",
                            "format": "int32",
                            "access": ["read", "notify"],
                            "unit": "minutes",
                        },
                        {
                            "iid": 1080,
                            "type": "urn:miot-spec-v2:property:has-someone-duration:00000223:linp-es2:1",
                            "description": "Has Someone Duration",
                            "format": "int32",
                            "access": ["read", "notify"],
                            "unit": "minutes",
                        },
                    ],
                },
                {
                    "iid": 5,
                    "type": "urn:miot-spec-v2:service:custom:000078D1:linp-es2:1",
                    "description": "Custom",
                    "properties": [
                        {
                            "iid": 1018,
                            "type": "urn:miot-spec-v2:property:customized-property-1:00000224:linp-es2:1",
                            "description": "Custom Property",
                            "format": "uint8",
                            "access": ["read", "notify"],
                        },
                    ],
                },
            ],
        }
    )


def test_hub_virtual_siid90_rssi_and_action_do_not_overwrite_es2_duration() -> None:
    """XiaomiHub siid=90 action=10 / rssi=11 must not corrupt linp.sensor_occupy.es2 duration/custom."""
    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router, validate=False)
    hub.start()
    did = "blt.3.1lb6t12sg4o01"
    hub.merge_devices(
        TransportKind.BLE,
        [DeviceInfo(did=did, model="linp.sensor_occupy.es2", name="ES3", protocol="ble", online=True)],
    )
    hub.set_spec(did, _es2_spec())

    # Simulate XiaomiHub siid=90 rssi=11 (-93) & action=10 ("single") plus real BLE BleAdapter (5, 10)
    bus.publish(B.PROP, PropValue(PropKey(did, 2, 1079), 4, source=TransportKind.BLE))
    bus.publish(B.PROP, PropValue(PropKey(did, 90, 11), -93, source=TransportKind.XIAOMIHUB))
    bus.publish(B.PROP, PropValue(PropKey(did, 90, 10), "single", source=TransportKind.XIAOMIHUB))
    assert hub.cached_value(did, 2, 1079) == 4
    assert hub.cached_value(did, 5, 1018) is None

    # BleAdapter direct reading (5, 10) -> virtual index 21 ("no-one-duration") still bridges to (2, 1079).
    bus.publish(B.PROP, PropValue(PropKey(did, 5, 10), 7, source=TransportKind.BLE))
    assert hub.cached_value(did, 2, 1079) == 7


@pytest.mark.asyncio
async def test_prop_diff_cross_transport_invalidation_and_presence_bypass() -> None:
    """PropDiffCache invalidates on cross-source updates and bypasses dedup on presence models."""
    bus = EventBus()
    published: list[PropValue] = []
    bus.subscribe(B.PROP, published.append)

    cm = CentralMipsTransport(bus, CentralMipsConfig(client_id="cid1"))
    cm._devices["1001"] = DeviceInfo(did="1001", model="yeelink.light.fake", online=True)
    cm._devices["occ1"] = DeviceInfo(did="occ1", model="linp.sensor_occupy.hb01", online=True)

    # Normal device: push 1 -> cross-transport 0 -> push 1 again must NOT be suppressed.
    t_norm = "cid1/appMsg/notify/iot/1001/property/2.1"
    f_one = mips_proto.pack_frame(0, json.dumps({"did": "1001", "siid": 2, "piid": 1, "value": 1}), sender=None)
    cm._on_message(t_norm, f_one)
    cm._on_message(t_norm, f_one)
    assert len([p for p in published if p.key.did == "1001"]) == 1
    bus.publish(B.PROP, PropValue(PropKey("1001", 2, 1), 0, source=TransportKind.CLOUD_HTTP))
    cm._on_message(t_norm, f_one)
    assert len([p for p in published if p.key.did == "1001" and p.source is TransportKind.CENTRAL_MIPS]) == 2

    # Presence device: repeated push 1 bypasses PropDiffCache dedup completely.
    t_occ = "cid1/appMsg/notify/iot/occ1/property/2.1"
    f_occ = mips_proto.pack_frame(0, json.dumps({"did": "occ1", "siid": 2, "piid": 1, "value": 1}), sender=None)
    cm._on_message(t_occ, f_occ)
    cm._on_message(t_occ, f_occ)
    assert len([p for p in published if p.key.did == "occ1"]) == 2
    await cm.stop()

    # CloudMqttTransport: knows models via DEVICES bus event and invalidates on external PROP.
    class _StubOAuth:
        endpoints = CloudEndpoints.for_region("cn")
        device_id = "ha.test"

    class _StubMqtt:
        def __init__(self, *_a, **_kw) -> None:
            self.connected = False

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

    cloud_mqtt = CloudMqttTransport(bus, _StubOAuth(), client_factory=lambda *a, **k: _StubMqtt())
    cloud_mqtt._on_bus_devices(
        (
            TransportKind.CLOUD_HTTP,
            [
                DeviceInfo(did="c_light", model="yeelink.light.fake", online=True),
                DeviceInfo(did="c_occ", model="linp.sensor_occupy.es2", online=True),
            ],
        )
    )
    cloud_mqtt._prop("c_light", 2, 1, True)
    cloud_mqtt._prop("c_light", 2, 1, True)
    bus.publish(B.PROP, PropValue(PropKey("c_light", 2, 1), False, source=TransportKind.CLOUD_HTTP))
    cloud_mqtt._prop("c_light", 2, 1, True)
    assert [
        (p.value, p.source)
        for p in published
        if p.key.did == "c_light" and p.source is TransportKind.CLOUD_MQTT
    ] == [(True, TransportKind.CLOUD_MQTT), (True, TransportKind.CLOUD_MQTT)]

    cloud_mqtt._prop("c_occ", 2, 1078, 1)
    cloud_mqtt._prop("c_occ", 2, 1078, 1)
    assert len([p for p in published if p.key.did == "c_occ"]) == 2
    await cloud_mqtt.stop()

    # GatewayRoot MqttBridge: cross-origin invalidation + presence bypass.
    class _DummyMqtt:
        def on_message(self, _h) -> None:
            return None

        async def connect(self) -> None:
            return None

        async def subscribe(self, _t) -> None:
            return None

        async def publish(self, _t: str, _p: bytes, *, qos: int = 0) -> None:
            return None

        async def disconnect(self) -> None:
            return None

    gw_tr = GatewayRootTransport(
        bus,
        GatewayRootConfig(
            devices=[
                DeviceInfo(did="g_dev", model="m1", online=True),
                DeviceInfo(did="g_occ", model="linp.sensor_occupy.hb01", online=True),
            ]
        ),
        mqtt_client=_DummyMqtt(),
    )
    gw_tr.bridge.connected = True
    gw_tr.bridge._handle_miio(
        json.dumps({"method": "properties_changed", "params": [{"did": "g_dev", "siid": 2, "piid": 1, "value": 1}]}).encode(),
        topic="miio/report",
    )
    gw_tr.bridge._handle_miio(
        json.dumps({"method": "properties_changed", "params": [{"did": "g_dev", "siid": 2, "piid": 1, "value": 1}]}).encode(),
        topic="miio/report",
    )
    bus.publish(B.PROP, PropValue(PropKey("g_dev", 2, 1), 0, source=TransportKind.CLOUD_HTTP))
    gw_tr.bridge._handle_miio(
        json.dumps({"method": "properties_changed", "params": [{"did": "g_dev", "siid": 2, "piid": 1, "value": 1}]}).encode(),
        topic="miio/report",
    )
    assert len([p for p in published if p.key.did == "g_dev" and p.source is TransportKind.GATEWAY_ROOT]) == 2

    gw_tr.bridge._handle_miio(
        json.dumps({"method": "properties_changed", "params": [{"did": "g_occ", "siid": 2, "piid": 1, "value": 1}]}).encode(),
        topic="miio/report",
    )
    gw_tr.bridge._handle_miio(
        json.dumps({"method": "properties_changed", "params": [{"did": "g_occ", "siid": 2, "piid": 1, "value": 1}]}).encode(),
        topic="miio/report",
    )
    assert len([p for p in published if p.key.did == "g_occ" and p.source is TransportKind.GATEWAY_ROOT]) == 2
    await gw_tr.stop()
