"""Regression tests for v0.1.6 Audit Remediation Package B (Priorities #2, #3, #4)."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from unihome.core.bus import AVAILABILITY, DEVICES, PROP, EventBus
from unihome.core.hub import Hub
from unihome.core.spec import SpecProperty, Urn, ValueRange
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind as K
from unihome.router import BreakerState, RouterConfig, TransportRouter
from unihome.router.router import _is_ambiguous
from unihome.transports.base import AmbiguousTransportError, TransportError
from unihome.transports.central_mips.transport import CentralMipsTransport
from unihome.transports.gateway_root.mqtt_bridge import GatewayRootConfig, GatewayRootTransport
from unihome.transports.miio_lan.transport import MiioLanTransport
from unihome.transports.xiaomihub import XhubConfig, XiaomiHubTransport
from unihome.transports.xiaomihub import protocol as P

from tests.gwroot.conftest import FakeMqttClient
from tests.miio.fake_device import FAKE_TOKEN, FakeDevice
from tests.xhub.fakes import FakeBroker, FakeHub, nid_of

from .fakes import FakeTransport

DID = "d1"
ACT = ActionCall(DID, 3, 1)


class _DictActionTransport(FakeTransport):
    def __init__(self, kind: K, bus: EventBus, reply: dict, **kw) -> None:
        super().__init__(kind, bus, **kw)
        self._reply = dict(reply)

    async def call_action(self, call: ActionCall) -> dict:
        await self._maybe("action", call)
        return dict(self._reply)


class _FakeCentralMqtt:
    def __init__(self, *, connected: bool = True) -> None:
        self.connected = connected
        self.published = asyncio.Event()
        self.publishes: list[tuple[str, bytes, int]] = []

    async def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        self.publishes.append((topic, payload, qos))
        self.published.set()

    async def subscribe(self, filters: Any) -> list[int]:
        return [0] * len(list(filters))

    async def unsubscribe(self, filters: Any) -> None:
        return None

    async def disconnect(self) -> None:
        self.connected = False


def _armed_central(bus: EventBus, did: str = "1003", *, timeout: float = 0.05) -> tuple[CentralMipsTransport, _FakeCentralMqtt]:
    tr = CentralMipsTransport(bus, {"enabled": False, "request_timeout": timeout})
    mqtt = _FakeCentralMqtt()
    tr._mqtt = mqtt  # type: ignore[assignment]
    tr.state = "connected"
    tr.health.connected = True
    tr._devlist_known = True
    tr._devices = {
        did: DeviceInfo(
            did=did,
            model="lumi.switch.fake",
            name="Switch",
            urn="urn:fake:switch:1",
            online=True,
            extra={"specV2Access": True},
        )
    }
    return tr, mqtt


# ------------------------------------------------------------------ Priority #2: Action timeout ambiguity

@pytest.mark.parametrize("code", [-10006, -4020, -704220043, -704030013, -704040002, -705201013])
async def test_action_ambiguous_codes_stop_failover(bus: EventBus, code: int) -> None:
    prim = _DictActionTransport(K.CENTRAL_MIPS, bus, {"error": {"code": code, "message": "timeout"}})
    backup = FakeTransport(K.CLOUD_HTTP, bus)
    r = TransportRouter([prim, backup], bus)

    with pytest.raises(TransportError) as exc_info:
        await r.call_action(ACT)
    assert _is_ambiguous(exc_info.value)
    assert [c for c in backup.calls if c[0] == "action"] == []


async def test_action_three_way_distinction_unsupported_presend_vs_postsend(bus: EventBus) -> None:
    # 1. Explicit unsupported codes (-4003, -4004, -32601, -4001, -704042011, -704083036) fail over without tripping breaker
    for code in (-4003, -4004, -32601, -4001, -704042011, -704083036):
        prim = _DictActionTransport(K.CENTRAL_MIPS, bus, {"did": DID, "code": code})
        backup = FakeTransport(K.CLOUD_HTTP, bus)
        r = TransportRouter([prim, backup], bus, config=RouterConfig(breaker_failures=1))
        res = await r.call_action(ACT)
        assert res["via"] == "cloud_http"
        assert sum(1 for op, _ in backup.calls if op == "action") == 1
        assert r._breaker(prim, DID).state is BreakerState.CLOSED

    # 2. Pre-send unreachable fails over to backup
    presend = FakeTransport(K.CENTRAL_MIPS, bus)
    presend.fail = TransportError("central_mips not connected")
    backup2 = FakeTransport(K.CLOUD_HTTP, bus)
    r2 = TransportRouter([presend, backup2], bus)
    res2 = await r2.call_action(ACT)
    assert res2["via"] == "cloud_http"
    assert sum(1 for op, _ in backup2.calls if op == "action") == 1

    # 3. Post-send AmbiguousTransportError stops failover
    postsend = FakeTransport(K.CENTRAL_MIPS, bus)
    postsend.fail = AmbiguousTransportError("ack timeout after publish")
    backup3 = FakeTransport(K.CLOUD_HTTP, bus)
    r3 = TransportRouter([postsend, backup3], bus)
    with pytest.raises(TransportError) as exc_info:
        await r3.call_action(ACT)
    assert _is_ambiguous(exc_info.value)
    assert sum(1 for op, _ in backup3.calls if op == "action") == 0


async def test_central_mips_action_timeout_raises_ambiguous_and_stops_failover(bus: EventBus) -> None:
    central, mqtt = _armed_central(bus, DID, timeout=0.05)
    backup = FakeTransport(K.CLOUD_HTTP, bus, reach=(DID,))
    r = TransportRouter([central, backup], bus)
    r.set_priority(central, 1)
    r.set_priority(backup, 2)

    with pytest.raises(AmbiguousTransportError):
        await central.call_action(ACT)
    assert len(mqtt.publishes) == 1

    with pytest.raises(TransportError) as exc_info:
        await r.call_action(ACT)
    assert _is_ambiguous(exc_info.value)
    assert sum(1 for op, _ in backup.calls if op == "action") == 0


async def test_miio_lan_action_timeout_raises_ambiguous_and_stops_failover(bus: EventBus) -> None:
    dev = await FakeDevice.create(did=123456)
    info = DeviceInfo(
        did="123456",
        model="fake.miot.v1",
        token=FAKE_TOKEN,
        ip="127.0.0.1",
        extra={"miio_port": dev.port},
    )
    miio = MiioLanTransport(bus, [info], bind_host="127.0.0.1", timeout=0.05, retries=1)
    backup = FakeTransport(K.CLOUD_HTTP, bus, reach=("123456",))
    await miio.start()
    try:
        # Complete handshake first so action sends immediately
        await miio.get_props([PropKey("123456", 2, 1)])
        before = len(dev.requests)
        dev.drop_next = 1
        with pytest.raises(AmbiguousTransportError):
            await miio.call_action(ActionCall("123456", 3, 1))
        assert len([req for req in dev.requests[before:] if req["method"] == "action"]) == 1

        r = TransportRouter([miio, backup], bus)
        r.set_priority(miio, 1)
        r.set_priority(backup, 2)
        dev.drop_next = 1
        with pytest.raises(TransportError) as exc_info:
            await r.call_action(ActionCall("123456", 3, 1))
        assert _is_ambiguous(exc_info.value)
        assert sum(1 for op, _ in backup.calls if op == "action") == 0
    finally:
        await miio.stop()
        dev.close()


async def test_get_props_and_set_props_still_failover_on_hub_timeout(bus: EventBus) -> None:
    prim = FakeTransport(K.CENTRAL_MIPS, bus)
    prim.fail = AmbiguousTransportError("proxy/get timed out")
    backup = FakeTransport(K.CLOUD_HTTP, bus)
    r = TransportRouter([prim, backup], bus)

    (gpv,) = await r.get_props([PropKey(DID, 2, 1)])
    assert gpv.source is K.CLOUD_HTTP
    (spv,) = await r.set_props([PropValue(PropKey(DID, 2, 1), True)])
    assert spv.code == 0 and spv.source is K.CLOUD_HTTP


async def test_gateway_root_action_presend_vs_postsend_timeout(bus: EventBus) -> None:
    # Pre-send: bridge not connected -> TransportError (not AmbiguousTransportError), fails over
    gw = GatewayRootTransport(
        bus,
        GatewayRootConfig(devices=[DeviceInfo(did="lumi.1", model="lumi.switch", protocol="zigbee")]),
        mqtt_client=FakeMqttClient(),
    )
    backup = FakeTransport(K.CLOUD_HTTP, bus, reach=("lumi.1",))
    r = TransportRouter([gw, backup], bus)
    r.set_priority(gw, 1)
    r.set_priority(backup, 2)
    res = await r.call_action(ActionCall("lumi.1", 3, 1))
    assert res["via"] == "cloud_http"

    # Post-send: publish times out -> AmbiguousTransportError, backup called 0 times
    await gw.start()
    try:
        async def _timeout_publish(topic: str, payload: bytes) -> None:
            raise TimeoutError("ack wait timed out")

        gw.bridge.publish = _timeout_publish  # type: ignore[method-assign]
        backup.calls.clear()
        with pytest.raises(AmbiguousTransportError):
            await gw.call_action(ActionCall("lumi.1", 3, 1))
        with pytest.raises(AmbiguousTransportError):
            await r.call_action(ActionCall("lumi.1", 3, 1))
        assert [c for c in backup.calls if c[0] == "action"] == []
    finally:
        await gw.stop()


# ------------------------------------------------------------------ Priority #3: XiaomiHub write confirmation

async def _start_xhub(
    *,
    confirm_timeout_s: float = 0.2,
    echo: bool = False,
    spec_lookup: Any = None,
) -> tuple[FakeBroker, FakeHub, EventBus, XiaomiHubTransport]:
    broker = await FakeBroker().start()
    hub = FakeHub(broker, echo=echo)
    hub.availability(True)
    hub.add_mesh_switch("5001", "Switch")
    bus = EventBus()
    cfg = XhubConfig(
        mqtt_ports=(broker.port,),
        http_ports=(1,),
        probe_window_s=0.1,
        rediscover_min_s=0.2,
        rediscover_max_s=0.5,
        confirm_timeout_s=confirm_timeout_s,
    )
    kw: dict[str, Any] = {}
    if spec_lookup is not None:
        kw["spec_lookup"] = spec_lookup
    t = XiaomiHubTransport(bus, cfg, **kw)
    await t.start()
    for _ in range(50):
        if t.can_reach("5001"):
            break
        await asyncio.sleep(0.01)
    t.register_dids(["5001"])
    return broker, hub, bus, t


async def test_xiaomihub_opposite_state_does_not_confirm_write() -> None:
    broker, hub, _bus, t = await _start_xhub(confirm_timeout_s=0.15, echo=False)
    try:
        task = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 1), True)]))
        await asyncio.sleep(0.03)
        # Device pushes opposite state (False instead of True)
        hub.state("5001", {"s2_p1": False})
        out = await task
        assert out[0].code == P.ERR_TIMEOUT
    finally:
        await t.stop()
        await broker.stop()


async def test_xiaomihub_bool_vs_int_strict_separation_and_stale_ignored() -> None:
    broker, hub, _bus, t = await _start_xhub(confirm_timeout_s=0.12, echo=False)
    try:
        # 1. Request bool True, device reports int 1 -> must NOT match
        task1 = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 1), True)]))
        await asyncio.sleep(0.03)
        hub.state("5001", {"s2_p1": 1})
        out1 = await task1
        assert out1[0].code == P.ERR_TIMEOUT

        # 2. Request int 1, device reports bool True -> must NOT match
        task2 = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 2), 1)]))
        await asyncio.sleep(0.03)
        hub.state("5001", {"s2_p2": True})
        out2 = await task2
        assert out2[0].code == P.ERR_TIMEOUT

        # 3. Stale report timestamp prior to sent_at is ignored, matching >= sent_at resolves
        nid = nid_of("5001")
        task3 = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 1), True)]))
        await asyncio.sleep(0.03)
        t._resolve_inflight(nid, 2, 1, True, 0.0)  # stale timestamp
        assert not task3.done()
        hub.state("5001", {"s2_p1": True})
        out3 = await task3
        assert out3[0].code == 0
    finally:
        await t.stop()
        await broker.stop()


async def test_xiaomihub_concurrent_opposite_waiters_resolved_independently() -> None:
    broker, hub, _bus, t = await _start_xhub(confirm_timeout_s=0.3, echo=False)
    try:
        w_true = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 1), True)]))
        await asyncio.sleep(0.02)
        w_false = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 1), False)]))
        await asyncio.sleep(0.03)

        # Report False: ONLY w_false should resolve; w_true must stay waiting
        hub.state("5001", {"s2_p1": False})
        res_false = await asyncio.wait_for(w_false, 0.2)
        assert res_false[0].code == 0
        assert not w_true.done()

        # Report True: w_true resolves now
        hub.state("5001", {"s2_p1": True})
        res_true = await asyncio.wait_for(w_true, 0.2)
        assert res_true[0].code == 0
    finally:
        await t.stop()
        await broker.stop()


async def test_xiaomihub_numeric_step_tolerance_match() -> None:
    prop_spec = SpecProperty(
        siid=2,
        piid=3,
        urn=Urn.parse("urn:miot-spec-v2:property:brightness:0000000D:fake:1"),
        format="float",
        access=("read", "write"),
        value_range=ValueRange(0.0, 100.0, 0.5),
    )

    def lookup(did: str, siid: int, piid: int) -> SpecProperty | None:
        return prop_spec if (did == "5001" and siid == 2 and piid == 3) else None

    broker, hub, _bus, t = await _start_xhub(confirm_timeout_s=0.15, echo=False, spec_lookup=lookup)
    try:
        # 22.3 rounded to nearest 0.5 step -> 22.5 matches
        t1 = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 3), 22.3)]))
        await asyncio.sleep(0.03)
        hub.state("5001", {"s2_p3": 22.5})
        r1 = await t1
        assert r1[0].code == 0

        # 23.5 is outside 0.5 step tolerance -> times out
        t2 = asyncio.create_task(t.set_props([PropValue(PropKey("5001", 2, 3), 22.3)]))
        await asyncio.sleep(0.03)
        hub.state("5001", {"s2_p3": 23.5})
        r2 = await t2
        assert r2[0].code == P.ERR_TIMEOUT
    finally:
        await t.stop()
        await broker.stop()


async def test_xiaomihub_unconfirmed_zero_timeout_and_hub_fresher_push() -> None:
    broker, _hub, _bus, t = await _start_xhub(confirm_timeout_s=0.0, echo=False)
    try:
        out = await t.set_props([PropValue(PropKey("5001", 2, 1), True)])
        assert out[0].code == 1
    finally:
        await t.stop()
        await broker.stop()

    # Hub.set_props with code == 1 must not clobber a fresher push (ts >= t0) received in flight
    bus = EventBus()
    key = PropKey("5001", 2, 1)

    class _AcceptedRouter:
        async def get_props(self, keys):
            return []

        async def set_props(self, values):
            vals = list(values)
            # Simulate device pushing actual opposite value while write was in flight
            bus.publish(PROP, PropValue(key=key, value=False, code=0, source=K.XIAOMIHUB))
            return [PropValue(key=v.key, value=v.value, code=1, source=K.XIAOMIHUB) for v in vals]

        async def call_action(self, call):
            return {"code": 0}

    hub = Hub(bus, _AcceptedRouter(), validate=False)
    hub.start()
    try:
        await hub.set_props("5001", {(2, 1): True})
        assert hub.cached(key).value is False
    finally:
        hub.stop()


# ------------------------------------------------------------------ Priority #4: Multi-instance isolation

def test_bus_avail_and_devices_event_preserve_tuple_contract_and_origin() -> None:
    from unihome.core.bus import AvailEvent, DevicesEvent

    origin = object()
    ev = AvailEvent("1003", True, K.CENTRAL_MIPS, origin=origin)
    did, online, src = ev
    assert (did, online, src) == ("1003", True, K.CENTRAL_MIPS)
    assert ev == ("1003", True, K.CENTRAL_MIPS)
    assert ("1003", True, K.CENTRAL_MIPS) in [ev]
    assert ev.origin is origin

    dev = DeviceInfo(did="1003", model="m")
    dev_ev = DevicesEvent(K.CENTRAL_MIPS, [dev], origin=origin)
    s2, infos = dev_ev
    assert s2 is K.CENTRAL_MIPS and infos == [dev]
    assert dev_ev == (K.CENTRAL_MIPS, [dev])
    assert dev_ev.origin is origin


async def test_two_central_mips_instances_isolate_offline_and_recovery(bus: EventBus) -> None:
    cm1, _ = _armed_central(bus, "1003")
    cm2, _ = _armed_central(bus, "1003")

    # Override get_props to avoid waiting on mqtt replies and track call counts
    cm1_reads = 0
    cm2_reads = 0

    async def read1(keys):
        nonlocal cm1_reads
        cm1_reads += 1
        return [PropValue(key=k, value=True, code=0, source=K.CENTRAL_MIPS) for k in keys]

    async def read2(keys):
        nonlocal cm2_reads
        cm2_reads += 1
        return [PropValue(key=k, value=False, code=0, source=K.CENTRAL_MIPS) for k in keys]

    cm1.get_props = read1  # type: ignore[method-assign]
    cm2.get_props = read2  # type: ignore[method-assign]

    r = TransportRouter([cm1, cm2], bus)
    hub = Hub(bus, r, validate=False)
    hub.start()
    try:
        cm1._apply_devices({"1003": DeviceInfo(did="1003", model="m", online=True, extra={"specV2Access": True})})
        cm2._apply_devices({"1003": DeviceInfo(did="1003", model="m", online=True, extra={"specV2Access": True})})
        cm2._mark_confirmed_online("1003", emit=False)
        assert hub.device("1003").online is True

        # Hub 1 drops offline -> ONLY cm1's breaker opens, cm2 stays CLOSED, Hub keeps device online
        await cm1._drop("link lost", publish=True)
        assert r._breaker(cm1, "1003").state is BreakerState.OPEN
        assert r._breaker(cm2, "1003").state is BreakerState.CLOSED
        assert hub.device("1003").online is True

        # Very first read succeeds via cm2 without hitting cm1 or returning NoRoute
        (pv,) = await r.get_props([PropKey("1003", 2, 1)])
        assert pv.value is False and cm1_reads == 0 and cm2_reads == 1

        # Now cm2 also drops -> then cm1 recovers; ONLY cm1's breaker recovers
        await cm2._drop("link lost", publish=True)
        assert r._breaker(cm2, "1003").state is BreakerState.OPEN
        assert hub.device("1003").online is False

        cm1.state = "connected"
        cm1._mqtt = _FakeCentralMqtt()  # type: ignore[assignment]
        cm1._apply_devices({"1003": DeviceInfo(did="1003", model="m", online=True, extra={"specV2Access": True})})
        assert r._breaker(cm1, "1003").state is BreakerState.CLOSED
        assert r._breaker(cm2, "1003").state is BreakerState.OPEN
        assert hub.device("1003").online is True
    finally:
        hub.stop()


async def test_two_gateway_root_instances_isolate_offline_and_recovery(bus: EventBus) -> None:
    c1 = FakeMqttClient()
    c2 = FakeMqttClient()
    # Both use default host/port to ensure isolation works even with identical host/port
    gw1 = GatewayRootTransport(
        bus, GatewayRootConfig(devices=[DeviceInfo(did="lumi.1", model="lumi.switch", protocol="zigbee", online=True)]),
        mqtt_client=c1,
    )
    gw2 = GatewayRootTransport(
        bus, GatewayRootConfig(devices=[DeviceInfo(did="lumi.1", model="lumi.switch", protocol="zigbee", online=True)]),
        mqtt_client=c2,
    )
    r = TransportRouter([gw1, gw2], bus)
    hub = Hub(bus, r, validate=False)
    hub.start()
    await gw1.start()
    await gw2.start()
    try:
        gw2_reads = 0

        async def read2(keys):
            nonlocal gw2_reads
            gw2_reads += 1
            return [PropValue(key=k, value=True, code=0, source=K.GATEWAY_ROOT) for k in keys]

        gw2.get_props = read2  # type: ignore[method-assign]

        assert hub.device("lumi.1").online is True

        gw1.bridge._on_lost()
        assert r._breaker(gw1, "lumi.1").state is BreakerState.OPEN
        assert r._breaker(gw2, "lumi.1").state is BreakerState.CLOSED
        assert hub.device("lumi.1").online is True

        (pv,) = await r.get_props([PropKey("lumi.1", 2, 1)])
        assert pv.value is True and gw2_reads == 1

        # Drop gw2, then recover gw1 only
        gw2.bridge._on_lost()
        assert r._breaker(gw2, "lumi.1").state is BreakerState.OPEN
        assert hub.device("lumi.1").online is False

        gw1.bridge.connected = True
        gw1.bridge._touch("lumi.1")
        assert r._breaker(gw1, "lumi.1").state is BreakerState.CLOSED
        assert r._breaker(gw2, "lumi.1").state is BreakerState.OPEN
        assert hub.device("lumi.1").online is True
    finally:
        hub.stop()
        await gw1.stop()
        await gw2.stop()


def test_legacy_plain_tuple_availability_without_origin_preserved(bus: EventBus) -> None:
    cm1, _ = _armed_central(bus, "1003")
    cm2, _ = _armed_central(bus, "1003")
    r = TransportRouter([cm1, cm2], bus)
    hub = Hub(bus, r, validate=False)
    hub.start()
    try:
        bus.publish(DEVICES, (K.CENTRAL_MIPS, [DeviceInfo(did="1003", model="m", online=True)]))
        bus.publish(AVAILABILITY, ("1003", False, K.CENTRAL_MIPS))
        assert r._breaker(cm1, "1003").state is BreakerState.OPEN
        assert r._breaker(cm2, "1003").state is BreakerState.OPEN
        assert hub.device("1003").online is False
    finally:
        hub.stop()
