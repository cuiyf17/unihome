"""Regression tests for Hassbian #315 (hb01 gateway_root active read + 5s fast occupancy polling)."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome import runtime as rt_mod  # noqa: E402
from custom_components.unihome.runtime import FAST_OCCUPANCY_POLL_S, UniHomeRuntime  # noqa: E402
from tests.ha.conftest import hass  # noqa: E402,F401
from unihome.ble import mesh as meshmod  # noqa: E402
from unihome.ble.adapter import BleAdapter  # noqa: E402
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.spec import DeviceSpec, SpecProperty, SpecService, Urn  # noqa: E402
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.router.router import TransportRouter  # noqa: E402
from unihome.transports.base import TransportError  # noqa: E402
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport  # noqa: E402
from unihome.transports.cloud.regions import CloudEndpoints  # noqa: E402
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore  # noqa: E402
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport  # noqa: E402
from unihome.transports.gateway_root.converters import mgl03 as mgl03_conv  # noqa: E402
from unihome.transports.gateway_root.mqtt_bridge import (  # noqa: E402
    CODE_NO_VALUE,
    GatewayRootConfig,
    GatewayRootTransport,
    MqttBridge,
)


class _Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class _FakeMqtt:
    def __init__(self, responder=None) -> None:
        self.cb = None
        self.close_cb = None
        self.published: list[tuple[str, bytes]] = []
        self.subscribed: list[str] = []
        self._responder = responder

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
        if self._responder is not None and self.cb is not None:
            self._responder(topic, payload, self.cb)

    async def disconnect(self) -> None:
        pass


class _DummyCloudHttp:
    kind = TransportKind.CLOUD_HTTP
    supports_push = False

    def __init__(self, *, val: int = 0, fail: bool = False) -> None:
        self.val = val
        self.fail = fail
        self.calls: list[list[PropKey]] = []

    def can_reach(self, did: str) -> bool:
        return True

    async def get_props(self, keys: list[PropKey]) -> list[PropValue]:
        self.calls.append(list(keys))
        if self.fail:
            raise TransportError("WAN down")
        return [PropValue(key=k, value=self.val, code=0, source=self.kind) for k in keys]


def _make_occ_spec(*, with_battery: bool = False) -> DeviceSpec:
    svcs: dict[int, SpecService] = {
        2: SpecService(
            siid=2,
            urn=Urn.parse("urn:miot-spec-v2:service:occupancy-sensor:000078C0:linp-hb01:1"),
            properties={
                1: SpecProperty(
                    siid=2,
                    piid=1,
                    urn=Urn.parse("urn:miot-spec-v2:property:occupancy-status:00000166:linp-hb01:1"),
                    format="bool",
                    access=("read", "notify"),
                ),
                5: SpecProperty(
                    siid=2,
                    piid=5,
                    urn=Urn.parse("urn:miot-spec-v2:property:illumination:0000004E:linp-hb01:1"),
                    format="float",
                    access=("read", "notify"),
                ),
            },
        )
    }
    if with_battery:
        svcs[4] = SpecService(
            siid=4,
            urn=Urn.parse("urn:miot-spec-v2:service:battery:00007805:linp-es2:1"),
            properties={
                1: SpecProperty(
                    siid=4,
                    piid=1,
                    urn=Urn.parse("urn:miot-spec-v2:property:battery-level:00000014:linp-es2:1"),
                    format="uint8",
                    access=("read", "notify"),
                )
            },
        )
    return DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-hb01:3:0000C824"),
        services=svcs,
    )


def test_mgl03_decoders_use_top_level_did_fallback() -> None:
    """decode_miio_props / write_acks / events use top-level data['did'] before default_did."""
    props = mgl03_conv.decode_miio_props(
        {
            "did": "1161972700",
            "method": "properties_changed",
            "params": [{"siid": 2, "piid": 1, "value": 1}],
        },
        default_did="gw1",
    )
    assert len(props) == 1
    assert props[0].key == PropKey("1161972700", 2, 1)
    assert props[0].value == 1

    # Row-level did still takes precedence over top-level did
    props_row = mgl03_conv.decode_miio_props(
        {
            "did": "gw1",
            "method": "properties_changed",
            "params": [{"did": "1161972700", "siid": 2, "piid": 5, "value": 42}],
        },
        default_did="gw_fallback",
    )
    assert props_row[0].key == PropKey("1161972700", 2, 5)

    acks = mgl03_conv.decode_miio_write_acks(
        {"did": "1161972700", "result": [{"siid": 2, "piid": 1, "code": 0}]},
        default_did="gw1",
    )
    assert acks == [("1161972700", 2, 1, 0)]

    events = mgl03_conv.decode_miio_events(
        {
            "did": "1161972700",
            "method": "event_occured",
            "params": [{"siid": 3, "eiid": 1, "arguments": [{"piid": 1, "value": 1}]}],
        },
        default_did="gw1",
    )
    assert len(events) == 1
    assert events[0].did == "1161972700"
    assert (events[0].siid, events[0].eiid) == (3, 1)


@pytest.mark.asyncio
async def test_gateway_root_active_mesh_read_pinned_short_ttl_and_auto_upgrade() -> None:
    """Pinned gateway_root actively reads hb01 via miio/command, uses 1s TTL, and confirms future AUTO reads."""
    clock = _Clock(1000.0)
    bus = EventBus()
    did = "1161972700"
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1", online=True)
    es2 = DeviceInfo(did="1161972701", model="linp.sensor_occupy.es2", protocol="ble_mesh", parent_did="gw1", online=True)

    current_val = [1]

    def _reply(topic: str, payload: bytes, cb) -> None:
        if topic != "miio/command":
            return
        req = json.loads(payload.decode())
        if req.get("method") == "get_properties":
            req_id = req["id"]
            params = req["params"]
            res = [
                {"did": p["did"], "siid": p["siid"], "piid": p["piid"], "code": 0, "value": current_val[0]}
                for p in params
            ]
            cb("miio/command_ack", json.dumps({"id": req_id, "result": res}).encode())

    mqtt = _FakeMqtt(responder=_reply)
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01, es2], cache_ttl=30.0)
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    cloud = _DummyCloudHttp(val=9)
    router = TransportRouter([gw_tr, cloud], bus, clock=clock)

    await gw_tr.start()
    try:
        # 1) Battery BLE Mesh sensor is NEVER actively queried even when allow_active_mesh=True
        es2_res = await gw_tr.get_props([PropKey(es2.did, 2, 1)], allow_active_mesh=True)
        assert es2_res[0].code == CODE_NO_VALUE
        assert mqtt.published == []

        # 2) Pin hb01 to gateway_root -> Router triggers allow_active_mesh=True -> returns 1 cleanly
        router.pin(did, "gateway_root")
        r1 = await router.get_props([PropKey(did, 2, 1)])
        assert len(r1) == 1
        assert (r1[0].code, r1[0].value, r1[0].source) == (0, 1, TransportKind.GATEWAY_ROOT)
        assert len(mqtt.published) == 1
        assert did in gw_tr._active_mesh_read_ok
        assert gw_tr.is_push_only_read(did) is False

        # 3) Within 1.0s polled cache TTL: served from cache without publishing again
        current_val[0] = 0
        clock.t += 0.4
        r_cached = await router.get_props([PropKey(did, 2, 1)])
        assert r_cached[0].value == 1
        assert len(mqtt.published) == 1

        # 4) After >1.0s: polled Mesh cache expires (does not hold 30s!) -> re-queries and sees 0
        clock.t += 1.0
        r2 = await router.get_props([PropKey(did, 2, 1)])
        assert (r2[0].code, r2[0].value) == (0, 0)
        assert len(mqtt.published) == 2

        # 5) In AUTO mode (unpinned) after confirmation, gateway_root still answers without cloud fallback
        router.pin(did, None)
        current_val[0] = 1
        clock.t += 1.5
        r3 = await router.get_props([PropKey(did, 2, 1)])
        assert (r3[0].code, r3[0].value, r3[0].source) == (0, 1, TransportKind.GATEWAY_ROOT)
        assert cloud.calls == []
    finally:
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_gateway_root_silent_mesh_read_bounded_cooldown_no_rtt_poison_and_fallback() -> None:
    """Silent gateway returns CODE_NO_VALUE quickly without RTT poisoning, then suppresses retries for 120s."""
    clock = _Clock(2000.0)
    bus = EventBus()
    did = "1161972700"
    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    hb01 = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", parent_did="gw1", online=True)
    mqtt = _FakeMqtt(responder=None)  # gateway ignores miio/command (stock mosquitto without openmiio_agent)
    cfg = GatewayRootConfig(
        host="10.0.0.10",
        gateway_did="gw1",
        devices=[gw, hb01],
        get_timeout=3.0,
        mesh_get_timeout=0.05,
    )
    bridge = MqttBridge(bus, mqtt, cfg)
    bridge.clock = clock
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)
    cloud = _DummyCloudHttp(val=1, fail=False)
    router = TransportRouter([gw_tr, cloud], bus, clock=clock)

    await gw_tr.start()
    try:
        # 1) Unpinned [gateway_root, cloud_http]: gateway_root stays 0ms -4001 and falls through to cloud_http
        routed = await router.get_props([PropKey(did, 2, 1)])
        assert (routed[0].code, routed[0].value, routed[0].source) == (0, 1, TransportKind.CLOUD_HTTP)
        assert mqtt.published == []
        assert len(cloud.calls) == 1

        # 2) If cloud fails (WAN outage), router falls back to active gateway_root read -> bounded 0.05s, no RTT poison
        cloud.fail = True
        t0 = time.monotonic()
        res_fail = await router.get_props([PropKey(did, 2, 1)])
        elapsed = time.monotonic() - t0
        assert elapsed < 0.4
        assert res_fail[0].code == CODE_NO_VALUE
        assert len(mqtt.published) == 1
        assert gw_tr.pop_op_rtt_ms(did) is None
        assert gw_tr.health.rtt_ms_ewma is None
        assert gw_tr._miio_rpc_dead_until > clock.t

        # 3) Second explicit active read inside 120s cooldown returns -4001 immediately with 0 extra publishes
        res_cool = await gw_tr.get_props([PropKey(did, 2, 1)], allow_active_mesh=True)
        assert res_cool[0].code == CODE_NO_VALUE
        assert len(mqtt.published) == 1
    finally:
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_fast_occupancy_polling_scope_auto_yield_and_backoff(hass) -> None:
    """Fast 5s lane polls unpushed mains occupancy primary key only, auto-yields on push, and skips battery."""
    hb01_did = "1161972700"
    es2_did = "1161972701"
    bat_occ_did = "1161972702"
    pir_did = "lumi.158d0001"
    blt_did = "blt.3.linp"

    bus = EventBus()
    hb01 = DeviceInfo(did=hb01_did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", online=True)
    es2 = DeviceInfo(did=es2_did, model="linp.sensor_occupy.es2", protocol="ble_mesh", online=True)
    bat_occ = DeviceInfo(did=bat_occ_did, model="custom.sensor_occupy.b1", protocol="ble_mesh", online=True)
    pir = DeviceInfo(did=pir_did, model="lumi.sensor_motion.v2", protocol="zigbee", online=True)
    blt = DeviceInfo(did=blt_did, model="miaomiaoce.sensor_ht.t2", protocol="ble", online=True)

    spec_mains = _make_occ_spec(with_battery=False)
    spec_batt = _make_occ_spec(with_battery=True)

    gw = DeviceInfo(did="gw1", model="lumi.gateway.mgl03", protocol="wifi", online=True)
    mqtt = _FakeMqtt()
    cfg = GatewayRootConfig(host="10.0.0.10", gateway_did="gw1", devices=[gw, hb01])
    bridge = MqttBridge(bus, mqtt, cfg)
    gw_tr = GatewayRootTransport(bus, cfg, bridge=bridge)

    ep = CloudEndpoints.for_region("cn").with_overrides(mqtt_tls=False)
    oauth = SimpleNamespace(endpoints=ep, device_id="ha.1", client_id="c1", access_token=lambda **_kw: "tok")
    cm = CloudMqttTransport(bus, oauth, endpoints=ep, initial_dids=[hb01_did], client_factory=MagicMock(return_value=SimpleNamespace(connected=True)))
    cm.health.connected = True
    cm._watched.add(hb01_did)

    mesh_store = MeshStateStore(
        net_key=bytes(range(16)),
        app_key=bytes(range(16, 32)),
        devices={hb01_did: MeshDeviceSpec(did=hb01_did, pri_address=0x0022, model="linp.sensor_occupy.hb01", category="sensor")},
    )
    mesh_tr = EspHomeMeshTransport(bus, mesh_store, adapter=BleAdapter(bus))
    mesh_tr.health.connected = True
    cloud_tr = _DummyCloudHttp(val=1)

    await gw_tr.start()
    try:
        router = TransportRouter([gw_tr, mesh_tr, cloud_tr, cm], bus)
        notified: list[tuple[str, list[tuple[int, int]]]] = []
        ret_code = [0]
        get_props_mock = AsyncMock(
            side_effect=lambda keys: [
                PropValue(key=k, value=1 if ret_code[0] == 0 else None, code=ret_code[0], source=TransportKind.CLOUD_HTTP)
                for k in keys
            ]
        )

        rt = UniHomeRuntime.__new__(UniHomeRuntime)
        rt.excluded = set()
        rt._poll_interval = 60
        rt._fast_occ_backoff = {}
        rt._poll_backoff = {}
        rt.pins = {}
        rt.pending_pins = {}
        rt.last_seen = {hb01_did: time.time()}
        rt.option = lambda _k, default=False: default
        rt.stack = SimpleNamespace(transports=[gw_tr, mesh_tr, cloud_tr, cm], router=router)
        rt.hub = SimpleNamespace(
            devices={
                hb01_did: hb01,
                es2_did: es2,
                bat_occ_did: bat_occ,
                pir_did: pir,
                blt_did: blt,
            },
            sources=lambda d: (
                [TransportKind.GATEWAY_ROOT, TransportKind.ESPHOME_MESH, TransportKind.CLOUD_HTTP]
                if d == hb01_did
                else [TransportKind.CLOUD_HTTP]
            ),
            spec_for=lambda d: (
                spec_mains if d == hb01_did else (spec_batt if d == bat_occ_did else None)
            ),
            get_props=get_props_mock,
        )
        rt._notify_props_batch = lambda d, pairs: notified.append((d, list(pairs)))

        # 1) Unpushed hb01: fast lane polls ONLY (2, 1) — never (2, 5) illuminance, never es2/bat_occ/pir/blt
        assert await rt.async_poll_fast_occupancy_once() == 1
        assert get_props_mock.await_count == 1
        polled = get_props_mock.await_args.args[0]
        assert [(k.did, k.siid, k.piid) for k in polled] == [(hb01_did, 2, 1)]
        assert notified == [(hb01_did, [(2, 1)])]

        # 2) Gateway push for illuminance (2, 5) does NOT satisfy (2, 1) -> still fast-polls (2, 1)
        mqtt.cb("miio/report", json.dumps({
            "method": "properties_changed",
            "params": [{"did": hb01_did, "siid": 2, "piid": 5, "value": 80}],
        }).encode())
        assert await rt.async_poll_fast_occupancy_once() == 1

        # 3) Cloud MQTT push for (2, 1) EVEN while pinned to cloud_http -> auto-yields!
        router.pin(hb01_did, "cloud_http")
        cm._prop(hb01_did, 2, 1, 1)
        assert rt._has_fast_occupancy_targets() is False
        assert await rt.async_poll_fast_occupancy_once() == 0

        # 4) Cloud MQTT disconnects -> fast-poll resumes; then gateway_root pushes (2, 1) while unpinned -> auto-yields!
        cm._on_disconnect(None)
        router.pin(hb01_did, None)
        assert rt._has_fast_occupancy_targets() is True
        mqtt.cb("miio/report", json.dumps({
            "method": "properties_changed",
            "params": [{"did": hb01_did, "siid": 2, "piid": 1, "value": 0}],
        }).encode())
        assert rt._has_fast_occupancy_targets() is False

        # 5) Gateway loses (2, 1) push -> ESPHome Mesh receives (2, 1) -> auto-yields!
        bridge._mark_offline(hb01_did)
        assert rt._has_fast_occupancy_targets() is True
        mesh_tr._learn_from_message(
            meshmod.MeshMessage(0x0022, 0x0001, "miot_status", {"siid": 2, "piid": 1, "raw": b"\x01"}),
            "px1",
        )
        assert rt._has_fast_occupancy_targets() is False

        # 6) Failure backs off fast lane
        mesh_tr.mark_device_unreachable(hb01_did, emit=True)
        assert rt._has_fast_occupancy_targets() is True
        ret_code[0] = -4001
        calls_before = get_props_mock.await_count
        assert await rt.async_poll_fast_occupancy_once() == 0
        assert get_props_mock.await_count == calls_before + 1
        assert rt._has_fast_occupancy_targets() is False
        assert hb01_did in rt._fast_occ_backoff
    finally:
        await mesh_tr.stop()
        await gw_tr.stop()


@pytest.mark.asyncio
async def test_poll_loop_uses_5s_fast_slices_and_reverts_when_pushed(monkeypatch) -> None:
    """_poll_loop sleeps ~5s slices when unpushed hb01 exists and reverts to full wait once pushed."""
    slept: list[float] = []
    fast_calls = 0
    full_calls = 0
    has_targets = [True]

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._stopped = False
    rt._has_fast_occupancy_targets = lambda: has_targets[0]

    async def fake_sleep(dur: float) -> None:
        slept.append(dur)

    async def fake_fast() -> int:
        nonlocal fast_calls
        fast_calls += 1
        if fast_calls >= 3:
            has_targets[0] = False
        return 1

    async def fake_full() -> int:
        nonlocal full_calls
        full_calls += 1
        rt._stopped = True
        return 0

    monkeypatch.setattr(rt_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(rt, "async_poll_fast_occupancy_once", fake_fast)
    monkeypatch.setattr(rt, "async_poll_once", fake_full)

    await rt._poll_loop(60)
    assert full_calls == 1
    assert fast_calls == 3
    assert len(slept) == 4
    assert all(s <= FAST_OCCUPANCY_POLL_S * 1.15 for s in slept[:3])
    assert slept[3] > 30.0


@pytest.mark.asyncio
async def test_esphome_mesh_is_push_only_read_and_hb01_stale_key_reconciliation(
    hass,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Passive/conflicted esphome_mesh yields to cloud for unpushed (2,1) and stale (>300s) keys."""
    hb01_did = "1161972700"
    sleepy_did = "1161972799"
    bus = EventBus()
    hb01 = DeviceInfo(did=hb01_did, model="linp.sensor_occupy.hb01", protocol="ble_mesh", online=True)
    spec_mains = _make_occ_spec(with_battery=False)
    mesh_store = MeshStateStore(
        net_key=bytes(range(16)),
        app_key=bytes(range(16, 32)),
        devices={
            hb01_did: MeshDeviceSpec(did=hb01_did, pri_address=0x0022, model="linp.sensor_occupy.hb01", category="sensor"),
            sleepy_did: MeshDeviceSpec(did=sleepy_did, pri_address=0x0023, model="miaomiaoce.sensor_ht.t2", category="sensor"),
        },
    )
    mesh_tr = EspHomeMeshTransport(bus, mesh_store, adapter=BleAdapter(bus))
    mesh_tr.health.connected = True
    cloud_tr = _DummyCloudHttp(val=1)
    router = TransportRouter([mesh_tr, cloud_tr], bus)

    try:
        # 1. is_push_only_read matrix
        assert mesh_tr.is_push_only_read(sleepy_did) is True
        assert mesh_tr.is_push_only_read(hb01_did) is True  # passive pool (no adv_tx or gatt_proxy)

        mesh_tr.pool._clients["px1"] = SimpleNamespace(
            connected=True,
            subscription_conflict=False,
            supports_adv_tx=True,
            supports_active_connections=False,
            connections_free=0,
            close=lambda: asyncio.sleep(0),
        )
        assert mesh_tr.is_push_only_read(hb01_did) is False

        mesh_tr.pool._clients["px1"].subscription_conflict = True
        assert mesh_tr.is_push_only_read(hb01_did) is True

        mesh_tr.pool._clients["px1"].supports_active_connections = True
        mesh_tr.pool._clients["px1"].connections_free = 1
        assert mesh_tr.is_push_only_read(hb01_did) is False

        # Back to passive pool (connected proxy without adv_tx or active GATT)
        mesh_tr.pool._clients["px1"].subscription_conflict = False
        mesh_tr.pool._clients["px1"].supports_adv_tx = False
        mesh_tr.pool._clients["px1"].supports_active_connections = False
        mesh_tr.pool._clients["px1"].connections_free = 0
        assert mesh_tr.is_push_only_read(hb01_did) is True

        # 2. poll_only_if_no_local=True + passive esphome_mesh that heard (3,24) and (2,4), NOT (2,1)
        mesh_tr._learn_from_message(
            meshmod.MeshMessage(0x0022, 0x0001, "miot_status", {"siid": 3, "piid": 24, "raw": b"\x58\x00\x00\x00"}),
            "px1",
        )
        mesh_tr._learn_from_message(
            meshmod.MeshMessage(0x0022, 0x0001, "miot_status", {"siid": 2, "piid": 4, "raw": b"\x01\x00\x00\x00"}),
            "px1",
        )

        get_props_mock = AsyncMock(
            side_effect=lambda keys: [
                PropValue(key=k, value=1, code=0, source=TransportKind.CLOUD_HTTP)
                for k in keys
            ]
        )
        rt = UniHomeRuntime.__new__(UniHomeRuntime)
        rt.excluded = set()
        rt._stopped = False
        rt._poll_interval = 60
        rt._fast_occ_backoff = {}
        rt._poll_backoff = {}
        rt._unpushed_poll_at = {}
        rt._meter_poll_at = {}
        rt._catchup_poll_at = {}
        rt.pins = {}
        rt.pending_pins = {}
        rt.last_seen = {}
        rt.option = lambda k, default=False: True if k == "poll_only_if_no_local" else default
        rt.stack = SimpleNamespace(transports=[mesh_tr, cloud_tr], router=router)
        rt.hub = SimpleNamespace(
            devices={hb01_did: hb01},
            device=lambda d: hb01 if d == hb01_did else None,
            sources=lambda _d: [TransportKind.ESPHOME_MESH, TransportKind.CLOUD_HTTP],
            spec_for=lambda d: spec_mains if d == hb01_did else None,
            get_props=get_props_mock,
            select_catchup_keys=lambda *_a, **_kw: ([], None),
        )
        rt._notify_props_batch = lambda *_a: None

        plan = rt._fast_occupancy_plan()
        assert [(d, [(k.siid, k.piid) for k in ks]) for d, ks in plan] == [(hb01_did, [(2, 1)])]

        # 3. Heard (2,1) & (2,5): fresh within 300s -> 0 polls; after 300s only occupancy (2,1) expires -> unpushed_jobs reconciles (2,1)
        t_mono = [5000.0]
        monkeypatch.setattr("unihome.transports.esphome_mesh.transport.time.monotonic", lambda: t_mono[0])
        monkeypatch.setattr("custom_components.unihome.runtime.time.monotonic", lambda: t_mono[0])
        mesh_tr._learn_from_message(
            meshmod.MeshMessage(0x0022, 0x0001, "miot_status", {"siid": 2, "piid": 5, "raw": b"\x20\x00\x00\x00"}),
            "px1",
        )
        mesh_tr._learn_from_message(
            meshmod.MeshMessage(0x0022, 0x0001, "miot_status", {"siid": 2, "piid": 1, "raw": b"\x01"}),
            "px1",
        )
        assert mesh_tr.has_pushed_key(hb01_did, 2, 1, max_age_s=300.0) is True
        assert await rt.async_poll_once() == 0
        assert get_props_mock.await_count == 0

        t_mono[0] = 5305.0
        assert mesh_tr.has_pushed_key(hb01_did, 2, 1, max_age_s=300.0) is False
        assert await rt.async_poll_once() == 0
        assert get_props_mock.await_count == 1
        polled = get_props_mock.await_args.args[0]
        assert [(k.did, k.siid, k.piid) for k in polled] == [(hb01_did, 2, 1)]
    finally:
        await mesh_tr.stop()
