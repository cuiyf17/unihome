"""Regression tests for Hassbian #299-#301 (linp.sensor_occupy.hb01 BLE Mesh occupancy sync)."""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.core.cloud import CloudAccountManager  # noqa: E402
from custom_components.unihome.runtime import UniHomeRuntime  # noqa: E402
from tests.ha.conftest import hass  # noqa: E402, F401
from tests.router.fakes import FakeTransport  # noqa: E402
from unihome.ble import mesh as meshmod  # noqa: E402
from unihome.ble.adapter import BleAdapter, MeshNode  # noqa: E402
from unihome.core.bus import PROP, EventBus  # noqa: E402
from unihome.core.hub import Hub  # noqa: E402
from unihome.core.spec import DeviceSpec, SpecProperty, SpecService, Urn  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.router.router import TransportRouter  # noqa: E402
from unihome.stack import Stack  # noqa: E402
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport  # noqa: E402
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore  # noqa: E402
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport, _is_sleepy_mesh_device  # noqa: E402
from unihome.transports.gateway_root import GatewayRootConfig, GatewayRootTransport, MqttBridge  # noqa: E402
from unihome.transports.gateway_root.converters import ble as ble_conv  # noqa: E402
from unihome.transports.gateway_root.converters import mgl03 as mgl03_conv  # noqa: E402
from unihome.transports.gateway_root.mqtt_bridge import CODE_NO_VALUE  # noqa: E402


class _FakeMqtt:
    def __init__(self) -> None:
        self.cb = None
        self.close_cb = None
        self.published: list[tuple[str, bytes]] = []
        self.subscribed: list[str] = []

    def on_message(self, cb) -> None:
        self.cb = cb

    def on_close(self, cb) -> None:
        self.close_cb = cb

    async def connect(self) -> None:
        pass

    async def subscribe(self, topics) -> None:
        self.subscribed.extend(topics)

    async def publish(self, topic: str, payload: bytes, *, qos: int = 0) -> None:
        self.published.append((topic, payload))

    async def disconnect(self) -> None:
        pass


class _Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.mark.asyncio
async def test_hb01_gateway_root_unpushed_does_not_block_cloud_poll_or_hold_cloud_miss() -> None:
    """Unheard/keepalive-only BLE Mesh sensor must NOT blackhole periodic cloud_http polling."""
    clock = _Clock(1000.0)
    bus = EventBus()
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(
        did="1161972700",
        model="linp.sensor_occupy.hb01",
        protocol="ble_mesh",
        parent_did=None,
        online=True,
    )
    mqtt = _FakeMqtt()
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01], cache_ttl=30.0)
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)

    cloud = FakeTransport(TransportKind.CLOUD_HTTP, bus, reach={"1161972700"})
    cloud_val = 1
    cloud.store[PropKey("1161972700", 2, 1)] = cloud_val

    router = TransportRouter([gw_tr, cloud], bus, clock=clock)
    hub = Hub(bus, router, validate=False)
    hub.start()
    await gw_tr.start()
    try:
        # 1) Never heard by gateway_root -> has_push is False
        assert gw_tr.has_push("1161972700") is False
        # Keepalive alone warms heard/RSSI, NOT prop_pushed
        mqtt.cb("miio/report", json.dumps({
            "method": "_sync.ble_mesh_keep_alive",
            "params": [{"did": "1161972700", "rssi": -62}],
        }).encode())
        assert "1161972700" in bridge.heard
        assert gw_tr.has_push("1161972700") is False

        # Runtime async_poll_once must NOT skip 1161972700
        refreshed: list[str] = []

        async def _fake_refresh(did: str) -> None:
            refreshed.append(did)
            await router.get_props([PropKey(did, 2, 1)])

        rt = UniHomeRuntime.__new__(UniHomeRuntime)
        rt.stack = SimpleNamespace(transports=[gw_tr, cloud], router=router)
        rt.hub = SimpleNamespace(
            devices={"1161972700": hb01},
            sources=lambda d: [TransportKind.GATEWAY_ROOT, TransportKind.CLOUD_HTTP],
            device=lambda d: hb01,
            refresh=_fake_refresh,
        )
        rt.excluded = set()
        rt._poll_interval = 60
        rt.last_seen = {}

        assert await rt.async_poll_once() == 1
        assert refreshed == ["1161972700"]
        # First poll read from cloud_http; second poll 60s later must NOT be held by 300s _cloud_miss
        clock.t += 60.0
        cloud.calls.clear()
        refreshed.clear()
        assert await rt.async_poll_once() == 1
        assert refreshed == ["1161972700"]
        assert len(cloud.calls) == 1

        # 2) Live single-dict properties_changed pushes -> has_push flips True & router sees push
        mqtt.cb("miio/report", json.dumps({
            "method": "properties_changed",
            "params": {"did": "1161972700", "siid": 2, "piid": 1, "value": 0},
        }).encode())
        assert gw_tr.has_push("1161972700") is True
        refreshed.clear()
        assert await rt.async_poll_once() == 0

        # 3) If user pins device to cloud_http (gateway_root demoted), async_poll_once polls again
        router.pin("1161972700", TransportKind.CLOUD_HTTP)
        clock.t += 60.0
        refreshed.clear()
        assert await rt.async_poll_once() == 1
        assert refreshed == ["1161972700"]

        # 4) Unpin, open gateway_root breaker -> async_poll_once polls again
        router.pin("1161972700", None)
        router._breaker(gw_tr, "1161972700").force_open()
        assert router.is_push_active_for(gw_tr, "1161972700") is False
        refreshed.clear()
        assert await rt.async_poll_once() == 1
        assert refreshed == ["1161972700"]
    finally:
        hub.stop()
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_hb01_stale_mesh_cache_falls_through_to_cloud() -> None:
    """Expired BLE Mesh cache in gateway_root must return CODE_NO_VALUE so router falls through to cloud."""
    clock = _Clock(2000.0)
    bus = EventBus()
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did="1161972700", model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1")
    mqtt = _FakeMqtt()
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01], cache_ttl=30.0)
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    cloud = FakeTransport(TransportKind.CLOUD_HTTP, bus, reach={"1161972700"})
    cloud.store[PropKey("1161972700", 2, 1)] = 0

    router = TransportRouter([gw_tr, cloud], bus, clock=clock)
    await gw_tr.start()
    try:
        mqtt.cb("miio/report", json.dumps({
            "method": "properties_changed",
            "params": [{"did": "1161972700", "siid": 2, "piid": 1, "value": 1}],
        }).encode())
        # Within TTL: instant cache hit (0.2ms)
        fresh = await gw_tr.get_props([PropKey("1161972700", 2, 1)])
        assert fresh[0].code == 0 and fresh[0].value == 1
        assert gw_tr.pop_op_rtt_ms("1161972700") == pytest.approx(0.2)

        # Past TTL: must NOT serve stale value=1; falls through to cloud_http returning 0
        clock.t += 45.0
        stale = await gw_tr.get_props([PropKey("1161972700", 2, 1)])
        assert stale[0].code == CODE_NO_VALUE
        routed = await router.get_props([PropKey("1161972700", 2, 1)])
        assert routed[0].code == 0 and routed[0].value == 0 and routed[0].source is TransportKind.CLOUD_HTTP
    finally:
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_gateway_root_decoders_and_reconnect_for_mesh_and_ble() -> None:
    """Check single-dict props, non-lumi command_ack, int did + ble_virtual origin, and Mesh _on_lost/_reconnect."""
    # Single-dict properties_changed
    single = mgl03_conv.decode_miio_props({
        "method": "properties_changed",
        "params": {"did": "1161972700", "siid": 2, "piid": 1, "value": 1},
    })
    assert len(single) == 1 and single[0].key == PropKey("1161972700", 2, 1) and single[0].value == 1

    # Integer did + ble_virtual origin works with Hub virtual BLE bridge & router._seen_push
    props_v, _ = ble_conv.decode_ble_event(
        {
            "method": "_async.ble_event",
            "params": {
                "dev": {"did": 12345678, "mac": "AA:BB:CC:DD:EE:FF"},
                "evt": [{"eid": 4100, "edata": "f400"}],
            },
        },
        model="miaomiaoce.sensor_ht.t2",
    )
    assert len(props_v) == 1 and props_v[0].key.did == "12345678" and props_v[0].origin == "ble_virtual"

    bus = EventBus()
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    mesh_own = DeviceInfo(did="1161972700", model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1", online=True)
    mesh_unparented = DeviceInfo(did="1161972701", model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did=None, online=True)
    lumi_door = DeviceInfo(did="lumi.158d0001", model="lumi.magnet.acn001", protocol="zigbee", parent_did="gw1", online=True)
    mqtt = _FakeMqtt()
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, mesh_own, mesh_unparented, lumi_door])
    bridge = MqttBridge(bus, mqtt, cfg)
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    router = TransportRouter([gw_tr], bus)
    hub = Hub(bus, router, validate=False)
    hub.start()
    await gw_tr.start()
    try:
        # Router credits GATEWAY_ROOT push when origin="ble_virtual"
        seen = []
        bus.subscribe(PROP, seen.append)
        bridge._emit_prop(props_v[0])
        assert ("gateway_root", "12345678") in {
            (k[0].value if hasattr(k[0], "value") else str(k[0]), k[1]) for k in router._push
        }

        # Unsolicited command_ack accepts non-lumi Mesh result, ignores lumi.*
        mqtt.cb("miio/command_ack", json.dumps({
            "id": 99999,
            "result": [
                {"did": "1161972700", "siid": 2, "piid": 1, "code": 0, "value": 1},
                {"did": "lumi.158d0001", "siid": 2, "piid": 1, "code": 0, "value": 0},
            ],
        }).encode())
        assert ("1161972700", 2, 1) in bridge.cache
        assert ("lumi.158d0001", 2, 1) not in bridge.cache
        assert gw_tr.has_push("1161972700") is True

        # _on_lost marks owned mesh_own offline & clears prop_pushed, leaves unheard mesh_unparented online
        bridge._on_lost()
        assert bridge.prop_pushed == set()
        assert mesh_own.online is False
        assert mesh_unparented.online is True

        if bridge._reconnect_task is not None:
            bridge._reconnect_task.cancel()
        bridge.config = GatewayRootConfig(
            host="10.0.0.10",
            gateway_did="gw1",
            devices=[gw, mesh_own, mesh_unparented, lumi_door],
            reconnect_min=0.01,
            reconnect_max=0.05,
        )
        await bridge._reconnect(["1161972700", "1161972701"])
        assert mesh_own.online is True
    finally:
        hub.stop()
        await gw_tr.stop()


def test_esphome_mesh_and_ble_mesh_decode_and_backfill(tmp_path) -> None:
    """hb01 is mains-powered (not sleepy), decodes 7-byte & typed MIoT frames, and backfills formats."""
    hb01_spec_dev = MeshDeviceSpec(
        did="1161972700",
        model="linp.sensor_occupy.hb01",
        pri_address=0x0022,
        category="sensor",
    )
    es2_spec_dev = MeshDeviceSpec(
        did="1161972701",
        model="linp.sensor_occupy.es2",
        pri_address=0x0023,
        category="sensor",
    )
    assert _is_sleepy_mesh_device(hb01_spec_dev) is False
    assert _is_sleepy_mesh_device(es2_spec_dev) is True

    # 7-byte OP_MIOT_STATUS: siid=2, piid=1, 4B LE value=1, tid=9 (no miot_type byte)
    acc7 = meshmod.OP_MIOT_STATUS + bytes([2, 1]) + struct.pack("<I", 1) + bytes([9])
    m7 = meshmod.decode_access(0x0022, 0x0001, acc7)
    assert m7 is not None and m7.kind == "miot_status"
    assert m7.data["raw"] == b"\x01\x00\x00\x00" and m7.data["tid"] == 9
    assert meshmod.decode_miot_value("", m7.data["raw"]) == 1

    # 8-byte OP_MIOT_INDICATION float lux (12.5) with miot_type=FLOAT inferred when fmt == ""
    acc8 = meshmod.OP_MIOT_INDICATION + bytes([2, 5]) + struct.pack("<f", 12.5) + bytes([3, meshmod.MIOT_TYPE_FLOAT])
    m8 = meshmod.decode_access(0x0022, 0x0001, acc8)
    assert m8 is not None and m8.data["miot_type"] == meshmod.MIOT_TYPE_FLOAT
    assert meshmod.decode_miot_value("", m8.data["raw"], miot_type=m8.data["miot_type"]) == pytest.approx(12.5)

    # BleAdapter._publish_mesh uses miot_type fallback
    bus = EventBus()
    seen: list[PropValue] = []
    bus.subscribe(PROP, seen.append)
    adapter = BleAdapter(bus)
    node = MeshNode(did="1161972700", address=0x0022, formats={})
    adapter._publish_mesh(node, m8, TransportKind.ESPHOME_MESH)
    assert seen[-1].key == PropKey("1161972700", 2, 5) and seen[-1].value == pytest.approx(12.5)

    # EspHomeMeshTransport._record_verify_message caches passive miot_status even for non-sleepy hb01
    store = MeshStateStore(tmp_path / "mesh.json", auto_load=False)
    store.devices["1161972700"] = hb01_spec_dev
    mesh_tr = EspHomeMeshTransport(bus, store, adapter=adapter)
    mesh_tr._record_verify_message(hb01_spec_dev, 0, m7)
    cached = mesh_tr._cached_props.get(("1161972700", 2, 1))
    assert cached == 1

    # Stack._backfill_esphome_mesh_formats populates formats onto mdev & ble mesh node
    spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-hb01:3:0000C824"),
        services={
            2: SpecService(
                siid=2,
                urn=Urn.parse("urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-hb01:1"),
                properties={
                    5: SpecProperty(
                        siid=2,
                        piid=5,
                        urn=Urn.parse("urn:miot-spec-v2:property:illumination:0000004E:linp-hb01:1"),
                        format="float",
                    )
                },
            )
        },
    )
    adapter.set_mesh(MagicMock(), [node])
    fake_stack = Stack.__new__(Stack)
    fake_stack.ble = adapter
    fake_stack.hub = SimpleNamespace(spec_for=lambda did: spec if did == "1161972700" else None)
    fake_stack._backfill_esphome_mesh_formats(mesh_tr)
    assert hb01_spec_dev.formats[(2, 5)] == "float"
    assert adapter._mesh_nodes[0x0022].formats[(2, 5)] == "float"


def test_cloud_mqtt_scalar_param_and_mesh_bindkey_source(hass) -> None:
    """Scalar cloud MQTT params publish PropValue; synced ble_mesh_keys marks bindkey set."""
    bus = EventBus()
    seen: list[PropValue] = []
    bus.subscribe(PROP, seen.append)
    cm = CloudMqttTransport(
        bus,
        SimpleNamespace(endpoints=SimpleNamespace(mqtt_host="example.com", mqtt_port=8883, mqtt_tls=False)),
    )
    cm._prop("1161972700", 2, 1, 1)
    assert len(seen) == 1 and seen[0].key == PropKey("1161972700", 2, 1) and seen[0].value == 1

    acct = CloudAccountManager(hass)
    acct.data = {
        "bindkeys": {},
        "ble_mesh_keys": {
            "1161972700": {"net_key": "00" * 16, "app_key": "11" * 16, "pri_address": 0x0022},
        },
    }
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.account = acct
    rt.entry = SimpleNamespace(options={"ble_bindkeys": {}})
    hb01 = DeviceInfo(did="1161972700", model="linp.sensor_occupy.hb01", protocol="mesh", mac="D4:43:8A:C7:34:AA")
    assert acct.bindkey_source("1161972700") == "mesh_cloud"
    assert rt._bindkey(hb01) == ("set", "mesh_cloud")
