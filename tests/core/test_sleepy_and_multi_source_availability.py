# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for sleepy Wi-Fi devices and multi-source availability authority."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.device_classify import is_sleepy_device_info, is_sleepy_wifi_device_info
from unihome.core.hub import Hub
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind
from unihome.router.router import TransportRouter
from unihome.stack import _miio_lan_candidates
from unihome.transports.base import DEVICE_OFFLINE_CODES, DeviceOffline
from unihome.transports.central_mips.transport import CentralMipsConfig, CentralMipsTransport
from unihome.transports.cloud.api import CloudApi
from unihome.transports.cloud.http_transport import CloudHttpTransport
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.cloud.oauth import OAuthClient
from unihome.transports.cloud.regions import CloudEndpoints
from unihome.transports.cloud.tokens import MemoryTokenStore
from unihome.transports.miio_lan.transport import MiioLanTransport
_load_split_part('_test_sleepy_and_multi_source_availability_part_1', globals())
_load_split_part('_test_sleepy_and_multi_source_availability_part_2', globals())
_load_split_part('_test_sleepy_and_multi_source_availability_part_3', globals())


@pytest.mark.asyncio
async def test_passive_ble_blt_not_offline_authoritative_on_local_hubs() -> None:
    from unihome.transports.xiaomihub.link.transport import LinkedXiaomiHubTransport
    from unihome.transports.xiaomihub.transport import XiaomiHubTransport

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    try:
        async def _noop_disconnect() -> None:
            return None

        cm = CentralMipsTransport(bus, CentralMipsConfig())
        cm.state = "connected"
        cm._mqtt = SimpleNamespace(connected=True, disconnect=_noop_disconnect)  # type: ignore[assignment]

        xh = XiaomiHubTransport(bus)
        xh._client = SimpleNamespace(is_connected=lambda: True)  # type: ignore[assignment]
        xh._state = "connected"
        xh.health.connected = True
        xh._bridge_online = True

        xhl = LinkedXiaomiHubTransport(bus)
        xhl.health.connected = True
        xhl._active = "link"
        xhl._bridge_online = True

        blt_devs = [
            DeviceInfo(
                did="blt.3.rtcgq02lm",
                model="lumi.motion.bmgl01",
                protocol="ble",
                online=False,
                extra={"specV2Access": True, "pushAvailable": True},
            ),
            DeviceInfo(
                did="blt.3.mccgq02hl",
                model="isa.magnet.dw2hl",
                protocol="ble",
                online=False,
                extra={"specV2Access": True, "pushAvailable": True},
            ),
            DeviceInfo(
                did="blt.3.rhjl730a",
                model="rhj.sensor_occupy.l730a",
                protocol="ble",
                online=False,
                extra={"specV2Access": True, "pushAvailable": True},
            ),
        ]
        # Present in central_mips._devices
        cm._devices = {d.did: d for d in blt_devs}
        for d in blt_devs:
            assert cm.is_device_offline_authoritative(d.did) is False
            assert xh.is_device_offline_authoritative(d.did) is False
            assert xhl.is_device_offline_authoritative(d.did) is False
        assert cm.is_device_offline_authoritative("proxy.gw1.ac1") is False
        assert xh.is_device_offline_authoritative("proxy.gw1.ac1") is False
        assert xhl.is_device_offline_authoritative("proxy.gw1.ac1") is False

        # Absent from central_mips._devices (relayed via another BLE gateway or removed)
        cm._devices = {}
        assert cm.is_device_offline_authoritative("blt.3.rtcgq02lm") is False
        assert cm.is_device_offline_authoritative("99999999") is False

        # central_mips reporting blt.* offline must NOT veto cloud_http: True
        cloud_origin = _FakeOrigin(connected=True, confirmed=False)
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did="blt.3.rtcgq02lm", model="lumi.motion.bmgl01", protocol="ble", online=True)],
                origin=cloud_origin,
            ),
        )
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent("blt.3.rtcgq02lm", False, TransportKind.CENTRAL_MIPS, origin=cm),
        )
        assert hub.device("blt.3.rtcgq02lm").online is True

        # cloud_http reporting offline DOES mark it offline
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent("blt.3.rtcgq02lm", False, TransportKind.CLOUD_HTTP, origin=cloud_origin),
        )
        assert hub.device("blt.3.rtcgq02lm").online is False
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_blt_live_traffic_recovers_from_offline_across_mqtt_central_and_link() -> None:
    import time

    from unihome.transports.xiaomihub.link import codec as C
    from unihome.transports.xiaomihub.link.transport import LinkedXiaomiHubTransport

    # 1. CloudMqttTransport: blt.* seeded offline via cloud_http recovers on live _prop/_event push.
    bus = EventBus()
    hub = Hub(bus, TransportRouter([], bus))
    hub.start()
    try:
        cloud_origin = _FakeOrigin(connected=True, confirmed=False)
        oauth = OAuthClient(
            CloudEndpoints.for_region("cn"),
            MemoryTokenStore(),
            client_id="12345",
            redirect_uri="http://127.0.0.1/cb",
        )
        mqtt = CloudMqttTransport(bus, oauth, client_factory=_DummyMqttClient)  # type: ignore[arg-type]
        await mqtt.start()
        try:
            did_prop = "blt.3.ks1bp"
            did_ev = "blt.3.ks1bp_ev"
            bus.publish(
                topics.DEVICES,
                topics.DevicesEvent(
                    TransportKind.CLOUD_HTTP,
                    [
                        DeviceInfo(did=did_prop, model="linp.sensor_ht.ks1bp", protocol="ble", online=False),
                        DeviceInfo(did=did_ev, model="linp.sensor_ht.ks1bp", protocol="ble", online=False),
                    ],
                    origin=cloud_origin,
                ),
            )
            assert hub.device(did_prop).online is False
            assert hub.device(did_ev).online is False

            mqtt._prop(did_prop, 2, 1001, 22.5)
            assert mqtt.is_device_confirmed_online(did_prop) is True
            assert hub.device(did_prop).online is True

            mqtt._event(did_ev, 5, 1012, [{}])
            assert mqtt.is_device_confirmed_online(did_ev) is True
            assert hub.device(did_ev).online is True
        finally:
            await mqtt.stop()
    finally:
        hub.stop()

    # 2. CentralMipsTransport: blt.* initially online=False recovers on live _mark_confirmed_online().
    bus = EventBus()
    hub = Hub(bus, TransportRouter([], bus))
    hub.start()
    try:
        cloud_origin = _FakeOrigin(connected=True, confirmed=False)
        cm = CentralMipsTransport(bus, CentralMipsConfig())
        cm.state = "connected"
        cm._mqtt = SimpleNamespace(connected=True)  # type: ignore[assignment]
        did = "blt.3.rhjl730a"
        dev = DeviceInfo(
            did=did,
            model="rhj.sensor_occupy.l730a",
            protocol="ble",
            online=False,
            extra={"specV2Access": True, "pushAvailable": True},
        )
        cm._devices = {did: dev}
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="rhj.sensor_occupy.l730a", protocol="ble", online=False)],
                origin=cloud_origin,
            ),
        )
        assert hub.device(did).online is False
        avails: list[Any] = []
        bus.subscribe(topics.AVAILABILITY, avails.append)

        assert cm._mark_confirmed_online(did) is True
        assert dev.online is True
        assert cm.is_device_confirmed_online(did) is True
        assert any(ev[0] == did and ev[1] is True and ev[2] is TransportKind.CENTRAL_MIPS for ev in avails)
        assert hub.device(did).online is True
    finally:
        hub.stop()

    # 3. LinkedXiaomiHubTransport: blt.* snapshot online=False recovers on live C.PROPS push.
    bus = EventBus()
    hub = Hub(bus, TransportRouter([], bus))
    hub.start()
    try:
        cloud_origin = _FakeOrigin(connected=True, confirmed=False)
        link = LinkedXiaomiHubTransport(bus)
        link._active = "link"
        did = "blt.3.1pqtbufk44800"
        link._apply_snapshot({
            "bridge_online": True,
            "devices": [
                [1, did, "linp.sensor_ht.ks1bp", "床头开关", "ble", False],
            ],
            "props": [],
        })
        link._emit_devices()
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="linp.sensor_ht.ks1bp", protocol="ble", online=False)],
                origin=cloud_origin,
            ),
        )
        assert link._devs[did].online is False
        assert hub.device(did).online is False

        link._dispatch_push(C.PROPS, [[1, 2, 1001, 23.0]], time.monotonic())
        assert link._devs[did].online is True
        assert link.is_device_confirmed_online(did) is True
        assert hub.device(did).online is True
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_cloud_http_list_devices_normalizes_stateless_event_presence_blt() -> None:
    raw_devs = [
        DeviceInfo(did="blt.3.ks1bp", model="linp.sensor_ht.ks1bp", protocol="ble", online=False),
        DeviceInfo(did="blt.3.es2", model="linp.sensor_occupy.es2", protocol="ble", online=False),
        DeviceInfo(did="blt.3.rhj", model="rhj.sensor_occupy.l730a", protocol="ble", online=False),
        DeviceInfo(did="blt.3.pir", model="lumi.motion.bmgl01", protocol="ble", online=False),
        DeviceInfo(did="blt.3.th", model="miaomiaoce.sensor_ht.t2", protocol="ble", online=False),
        DeviceInfo(did="blt.3.dk1", model="cleargrass.sensor_ht.dk1", protocol="ble", online=False),
        DeviceInfo(did="blt.3.flood", model="lumi.flood.bmcn01", protocol="ble", online=False),
        DeviceInfo(did="blt.3.mag", model="isa.magnet.dw2hl", protocol="ble", online=False),
    ]

    class _ListApi:
        max_batch = 50

        async def open(self) -> None:
            pass

        async def close(self) -> None:
            pass

        async def device_list(self) -> list[DeviceInfo]:
            return list(raw_devs)

    bus = EventBus()
    tr = CloudHttpTransport(bus, _ListApi(), list_on_start=False)  # type: ignore[arg-type]
    devs = await tr.list_devices()
    by_did = {d.did: d.online for d in devs}
    assert by_did["blt.3.ks1bp"] is True
    assert by_did["blt.3.es2"] is True
    assert by_did["blt.3.rhj"] is True
    assert by_did["blt.3.pir"] is True
    assert by_did["blt.3.th"] is False
    assert by_did["blt.3.dk1"] is False
    assert by_did["blt.3.flood"] is False
    assert by_did["blt.3.mag"] is False


def test_hub_ble_button_event_and_es4b_customized_prop2_bridging() -> None:
    from unihome.ble.adapter import BLE_VIRTUAL_ORIGIN
    from unihome.core.spec import parse_spec
    from unihome.core.types import Event

    bus = EventBus()
    hub = Hub(bus, TransportRouter([], bus), validate=False)
    hub.start()
    try:
        # 1. Linptech KS1Pro button virtual event (6, 1) -> spec events (5, 1012/1013/1014)
        ks_did = "blt.3.ks1bp"
        ks_spec = parse_spec(
            {
                "type": "urn:miot-spec-v2:device:temperature-humidity-sensor:0000A00A:linp-ks1bp:1",
                "services": [
                    {
                        "iid": 5,
                        "type": "urn:miot-spec-v2:service:switch-sensor-for-ble:000078B0:linp-ks1bp:1",
                        "properties": [
                            {
                                "iid": 1,
                                "type": "urn:miot-spec-v2:property:button-type:00000126:linp-ks1bp:1",
                                "format": "uint8",
                                "access": [],
                            }
                        ],
                        "events": [
                            {
                                "iid": 1012,
                                "type": "urn:miot-spec-v2:event:click:00005007:linp-ks1bp:1",
                                "arguments": [1],
                            },
                            {
                                "iid": 1013,
                                "type": "urn:miot-spec-v2:event:double-click:00005008:linp-ks1bp:1",
                                "arguments": [1],
                            },
                            {
                                "iid": 1014,
                                "type": "urn:miot-spec-v2:event:long-press:00005009:linp-ks1bp:1",
                                "arguments": [1],
                            },
                        ],
                    }
                ],
            }
        )
        hub._dev_specs[ks_did] = ks_spec
        seen_events: list[Event] = []
        bus.subscribe(topics.EVENT, seen_events.append)

        for press, want_eiid in (("single", 1012), ("double", 1013), ("long", 1014)):
            seen_events.clear()
            bus.publish(
                topics.EVENT,
                Event(
                    did=ks_did,
                    siid=6,
                    eiid=1,
                    args=[{"button": 0}, {"press": press}],
                    source=TransportKind.BLE,
                ),
            )
            bridged = [e for e in seen_events if e.siid == 5]
            assert len(bridged) == 1
            assert bridged[0].eiid == want_eiid
            assert bridged[0].args == [{"piid": 1, "value": 0}]

        # 2. Linptech ES4B/ES5B 0x5413 (4, 12) BLE_VIRTUAL_ORIGIN -> (5, 1019) customized-property-2
        es_did = "blt.3.es4b"
        es_spec = parse_spec(
            {
                "type": "urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-es4b:1",
                "services": [
                    {
                        "iid": 2,
                        "type": "urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-es4b:1",
                        "properties": [
                            {
                                "iid": 1078,
                                "type": "urn:miot-spec-v2:property:occupancy-status:00000166:linp-es4b:1",
                                "format": "uint8",
                                "access": ["read", "notify"],
                            }
                        ],
                    },
                    {
                        "iid": 5,
                        "type": "urn:miot-spec-v2:service:customized-service-for-ble:000078B4:linp-es4b:1",
                        "properties": [
                            {
                                "iid": 1019,
                                "type": "urn:miot-spec-v2:property:customized-property-2:0000012C:linp-es4b:1",
                                "format": "uint8",
                                "access": ["read", "notify"],
                            }
                        ],
                    },
                ],
            }
        )
        hub._dev_specs[es_did] = es_spec
        bus.publish(
            topics.PROP,
            PropValue(
                PropKey(es_did, 4, 12),
                True,
                code=0,
                source=TransportKind.BLE,
                origin=BLE_VIRTUAL_ORIGIN,
            ),
        )
        got = hub.cached(PropKey(es_did, 5, 1019))
        assert got is not None and got.value == 1
    finally:
        hub.stop()


def test_mibeacon_ks2bb_es5b_decoders() -> None:
    import struct

    from unihome.ble.objects import decode_object

    r_temp = decode_object(0x5C01, struct.pack("<f", 24.5))
    assert len(r_temp) == 1 and r_temp[0].key == "temperature" and r_temp[0].value == 24.5

    r_humi = decode_object(0x5C02, bytes([58]))
    assert len(r_humi) == 1 and r_humi[0].key == "humidity" and r_humi[0].value == 58.0

    r_reset = decode_object(0x561C, b"")
    assert len(r_reset) == 1 and r_reset[0].kind == "event" and r_reset[0].value == {"action": "device_reset"}


def test_runtime_recognizes_central_mips_push_only_local_link() -> None:
    import sys
    from pathlib import Path

    stubs = str(Path(__file__).resolve().parents[1] / "ha" / "stubs")
    if stubs not in sys.path:
        sys.path.insert(0, stubs)
    from custom_components.unihome.runtime import UniHomeRuntime

    did = "blt.3.1lg4jov9gkc00"

    class _PushOnlyCentral:
        kind = TransportKind.CENTRAL_MIPS
        health = SimpleNamespace(connected=True, rtt_ms_ewma=5.2)

        def can_reach(self, _did: str) -> bool:
            return False  # specV2Access=False

        def has_push(self, target: str) -> bool:
            return target == did  # pushAvailable=True

        def has_verified_push(self, target: str) -> bool:
            return target == did

        def is_push_only_read(self, _did: str) -> bool:
            return True

        def is_standby_for(self, _did: str) -> bool:
            return False

    class _Cloud:
        kind = TransportKind.CLOUD_HTTP
        health = SimpleNamespace(connected=True, rtt_ms_ewma=120.0)

        def can_reach(self, target: str) -> bool:
            return target == did

    cm = _PushOnlyCentral()
    cloud = _Cloud()
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.stack = SimpleNamespace(transports=[cm, cloud], router=SimpleNamespace(push_sources=lambda _d: []), ble=None)
    rt.hub = SimpleNamespace(
        sources=lambda _d: {TransportKind.CENTRAL_MIPS, TransportKind.CLOUD_HTTP},
        device=lambda _d: DeviceInfo(did=did, model="linp.sensor_occupy.es2", protocol="ble", online=True),
    )
    rt.pins = {}
    rt.hass = SimpleNamespace(config=SimpleNamespace(language="zh-Hans"))
    rt.route = lambda _d: {"path": "cloud_http", "kind": "cloud_http", "p50_ms": 120.0, "fallbacks": []}
    rt.path_metrics = lambda _d: {}
    rt.available = lambda _d: True
    rt._router_transports = lambda: [("central_mips", cm), ("cloud_http", cloud)]
    rt._badge_explain = lambda _d, _r: None

    assert rt._has_local_reach([cm, cloud], did) is True
    assert "central_mips" in rt._sleepy_blt_effective_srcs(did, ("central_mips", "cloud_http"))
    row, _ = rt._device_route_state(did, rt.hub.device(did), _skip_ha_merge=True)
    assert row["path"] == "central_mips"
    assert row["kind"] == "central_mips"
    assert row["badge"]["locality"] == "local"


def test_clean_label_drops_paren_note_before_trailing_comma() -> None:
    from unihome.core.spec_i18n import _clean_label

    assert _clean_label("有人无人(极客版用无人状态取反判断有人，不用勾选全部有人)") == "有人无人"
    assert _clean_label("有人无人(单位:秒，例如10)") == "有人无人"
    assert _clean_label("温度(室内)，单位摄氏度") == "温度(室内)"


def test_linp_hb01_body_distance_defaults_to_meter_distance_sensor() -> None:
    from unihome.core.entities import Platform, build_entities
    from unihome.core.spec import DeviceSpec, SpecProperty, SpecService, Urn, ValueRange

    spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-hb01:1"),
        description="Human Presence Sensor",
        services={
            3: SpecService(
                siid=3,
                urn=Urn.parse("urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-hb01:1"),
                description="Occupancy Sensor",
                properties={
                    3: SpecProperty(
                        siid=3,
                        piid=3,
                        urn=Urn.parse("urn:miot-spec-v2:property:body-distance:00000003:linp-hb01:1"),
                        description="Body Distance",
                        format="float",
                        access=("read", "notify"),
                        unit=None,
                        value_range=ValueRange(0.0, 6.0, 0.01),
                        service_name="occupancy-sensor",
                    ),
                },
            )
        },
    )
    ents = build_entities(spec, model="linp.sensor_occupy.hb01", customizes=False)
    dist_ents = [e for e in ents if e.platform is Platform.SENSOR and e.siid == 3 and e.prop() and e.prop().piid == 3]
    assert len(dist_ents) == 1
    assert dist_ents[0].unit == "m"
    assert dist_ents[0].device_class == "distance"
