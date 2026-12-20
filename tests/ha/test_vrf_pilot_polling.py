"""Offline virtual-clock tests for pilot VRF per-property polling & 3s/8s write confirm."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.unihome import runtime as rt_mod
from custom_components.unihome.core import vrf_poll
from tests.ha.test_smart_poll_guard import _StubTransport, _WallClock, _stub_runtime
from unihome.core.bus import EventBus
from unihome.core.customizes.hints import device_hints
from unihome.core.hub import Hub
from unihome.core.spec import parse_spec
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind as K
from unihome.router.router import TransportRouter
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.miio_lan.transport import MiioLanTransport, _ChildDev, _Dev

PARENT_DID = "900000000"
KTP_DID = f"proxy.{PARENT_DID}.00005"
KTP_MODEL = "090615.aircondition.ktp"


class _MonoClock(_WallClock):
    """Virtual clock overriding both time.time() and time.monotonic() on runtime.time."""

    def monotonic(self) -> float:
        return self.time()


def _ktp_spec():
    return parse_spec(
        {
            "type": "urn:miot-spec-v2:device:air-conditioner:0000A004:090615-ktp:1",
            "description": "Hitachi VRF AC",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:air-conditioner:0000780F:090615-ktp:1",
                    "description": "Air Conditioner",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:090615-ktp:1",
                            "description": "Switch Status",
                            "format": "bool",
                            "access": ["read", "write", "notify"],
                        },
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:mode:00000008:090615-ktp:1",
                            "description": "Mode",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                            "value-list": [
                                {"value": 0, "description": "Auto"},
                                {"value": 1, "description": "Heat"},
                                {"value": 2, "description": "Cool"},
                            ],
                        },
                        {
                            "iid": 3,
                            "type": "urn:miot-spec-v2:property:fault:00000009:090615-ktp:1",
                            "description": "Device Fault",
                            "format": "uint8",
                            "access": ["read", "notify"],
                        },
                        {
                            "iid": 4,
                            "type": "urn:miot-spec-v2:property:target-temperature:00000021:090615-ktp:1",
                            "description": "Target Temperature",
                            "format": "float",
                            "access": ["read", "write", "notify"],
                            "value-range": [16.0, 30.0, 1.0],
                        },
                    ],
                },
                {
                    "iid": 3,
                    "type": "urn:miot-spec-v2:service:fan-control:00007809:090615-ktp:1",
                    "description": "Fan Control",
                    "properties": [
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:fan-level:00000016:090615-ktp:1",
                            "description": "Fan Level",
                            "format": "uint8",
                            "access": ["read", "write", "notify"],
                        }
                    ],
                },
                {
                    "iid": 4,
                    "type": "urn:miot-spec-v2:service:room-temp:000078FF:090615-ktp:1",
                    "description": "Room Temp",
                    "properties": [
                        {
                            "iid": 2,
                            "type": "urn:miot-spec-v2:property:roomtemp:000000FF:090615-ktp:1",
                            "description": "RoomTemp",
                            "format": "float",
                            "access": ["read"],
                        }
                    ],
                },
                {
                    "iid": 5,
                    "type": "urn:miot-spec-v2:service:environment:0000780A:090615-ktp:1",
                    "description": "Environment",
                    "properties": [
                        {
                            "iid": 7,
                            "type": "urn:miot-spec-v2:property:temperature:00000020:090615-ktp:1",
                            "description": "Temperature",
                            "format": "float",
                            "access": ["read", "notify"],
                        }
                    ],
                },
            ],
        }
    )


def _make_lan_transport(did: str = KTP_DID, *, parent_did: str = PARENT_DID, protocol: str = "") -> tuple[MiioLanTransport, _Dev, DeviceInfo]:
    bus = EventBus()
    spec = _ktp_spec()
    t = MiioLanTransport(bus, subscribe=True, client_id=101)
    t.health.connected = True
    t._udp = Mock()
    t._mark = Mock()
    t._send = Mock()
    parent = t._devs[parent_did] = _Dev(
        DeviceInfo(did=parent_did, model="090615.gateway.ac10"),
        Mock(),
        ("127.0.0.1", 12345),
        Mock(),
    )
    parent.online = True
    parent.last_seen = 1.0
    parent.subscribed = True
    info = DeviceInfo(did=did, model=KTP_MODEL, urn=str(spec.urn), protocol=protocol)
    t._children[did] = _ChildDev(info, parent_did)
    assert t.can_reach(did)
    return t, parent, info


def test_ktp_resolve_groups_retains_fault_and_roomtemp_and_pairs_power_with_mode() -> None:
    spec = _ktp_spec()
    plan = device_hints(spec, KTP_MODEL).poll_plan(spec)
    assert [(c.interval, c.props) for c in plan] == [
        (11.0, ((2, 1), (2, 2), (2, 4), (3, 2))),
        (51.0, ((5, 7),)),
    ]
    core_pairs, core_iv, slow_pairs, slow_iv = vrf_poll.resolve_groups(
        KTP_DID, KTP_MODEL, spec, 60
    )
    assert core_pairs == ((2, 1), (2, 2), (2, 4), (3, 2))
    assert core_iv == 11.0
    assert slow_pairs == ((2, 3), (4, 2), (5, 7))
    assert slow_iv == 60.0
    assert vrf_poll.is_pilot_vrf(KTP_DID, DeviceInfo(did=KTP_DID, model=KTP_MODEL, protocol=""))


@pytest.mark.parametrize("poll_interval", [60, 10])
async def test_ktp_no_push_core_11s_slow_cadence_merge_and_no_starvation(
    monkeypatch: pytest.MonkeyPatch, poll_interval: int
) -> None:
    now = [10_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    spec = _ktp_spec()
    lan, _parent, info = _make_lan_transport(protocol="")
    rt, _ = _stub_runtime([lan], {KTP_DID: [K.MIIO_LAN]}, poll_interval=poll_interval, last_seen={KTP_DID: now[0]})
    rt.hub.spec_for = lambda _d: spec
    rt.hub.devices[KTP_DID] = info

    reads: list[tuple[float, list[tuple[int, int]]]] = []

    async def collect(keys):
        reads.append((now[0] - 10_000.0, [(k.siid, k.piid) for k in keys]))
        return [PropValue(key=k, value=1, code=0, ts=now[0]) for k in keys]

    rt.hub.get_props = collect

    for dt in (0, 11, 22, 33, 44, 55, 60):
        now[0] = 10_000.0 + dt
        await rt.async_poll_fast_vrf_once() if dt % 60 else await rt.async_poll_once()

    # t=0: first run both core & slow are due -> merged single read including (2,3) & (4,2) & (5,7).
    assert reads[0] == (0.0, [(2, 1), (2, 2), (2, 4), (3, 2), (2, 3), (4, 2), (5, 7)])
    # Intermediate 11s ticks read core group only (25.5s floor does NOT block poll_interval=10).
    for dt_at, pairs in reads[1:5]:
        assert pairs == [(2, 1), (2, 2), (2, 4), (3, 2)], dt_at
    # At t=60 (or t=55 + t=60), slow props become due again and are NOT starved by fast reads!
    assert any((2, 3) in p and (4, 2) in p and (5, 7) in p for _t, p in reads[1:])


@pytest.mark.parametrize("origin", ["lan_temp", "lan_event", "mqtt_temp", "switch_only"])
async def test_ktp_unrelated_push_does_not_silence_core_group(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    now = [10_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    spec = _ktp_spec()
    lan, parent, info = _make_lan_transport()
    ts: list[object] = [lan]
    srcs = [K.MIIO_LAN]

    if origin == "lan_temp":
        lan._on_uplink(parent, 7, {"method": "properties_changed", "params": [{"did": KTP_DID, "siid": 5, "piid": 7, "value": 23.0}]})
        assert lan.has_verified_push(KTP_DID)
        assert lan.has_pushed_key(KTP_DID, 5, 7)
        assert not lan.has_pushed_key(KTP_DID, 2, 2)
    elif origin == "lan_event":
        lan._on_uplink(parent, 8, {"method": "event_occured", "params": {"did": KTP_DID, "siid": 4, "eiid": 1, "arguments": []}})
        assert lan.has_verified_push(KTP_DID)
    elif origin == "mqtt_temp":
        c = CloudMqttTransport.__new__(CloudMqttTransport)
        c.health = NS(connected=True)
        c._watched = {KTP_DID}
        c._pushed_dids = set()
        c._pushed_keys = {}
        c._record_pushed(KTP_DID, 5, 7)
        assert c.has_verified_push(KTP_DID) and not c.has_pushed_key(KTP_DID, 2, 2)
        ts.append(c)
        srcs.append(K.CLOUD_HTTP)

    rt, _ = _stub_runtime(ts, {KTP_DID: srcs}, poll_interval=60, last_seen={KTP_DID: now[0]})
    rt.hub.spec_for = lambda _d: spec
    rt.hub.devices[KTP_DID] = info
    rt.hub.device = lambda d: info if d == KTP_DID else None
    rt._stopped = False
    rt.supervisor = NS(reads=NS(note_push=lambda _d: None))
    rt.last_seen = {KTP_DID: now[0]}
    rt._poll_backoff = {}
    rt._pending_props = None
    rt._prop_notify_scheduled = False
    rt._listeners = {}
    rt._ent_listeners = {}
    rt.hass = NS(loop=NS(call_soon=lambda *_a: None))

    reads: list[list[tuple[int, int]]] = []

    async def collect(keys):
        reads.append([(k.siid, k.piid) for k in keys])
        return [PropValue(key=k, value=1, code=0, ts=now[0]) for k in keys]

    rt.hub.get_props = collect

    if origin == "switch_only":
        # Push only (2,1); (2,2) mode is still unpushed -> full core group must still read together.
        rt._on_prop(PropValue(key=PropKey(KTP_DID, 2, 1), value=True, code=0))

    now[0] = 10_005.0
    await rt.async_poll_once()
    assert len(reads) == 1
    assert (2, 1) in reads[0] and (2, 2) in reads[0]


async def test_ktp_push_drop_backoff_and_no_cloud_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [20_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    spec = _ktp_spec()

    # 1. Push drop: when all core props are freshly pushed, core reads pause; after >11s silence they resume.
    lan, _parent, info = _make_lan_transport()
    rt, _ = _stub_runtime([lan], {KTP_DID: [K.MIIO_LAN]}, poll_interval=60)
    rt.hub.spec_for = lambda _d: spec
    rt.hub.devices[KTP_DID] = info
    rt.hub.device = lambda d: info if d == KTP_DID else None
    rt._stopped = False
    rt.supervisor = NS(reads=NS(note_push=lambda _d: None))
    rt.last_seen = {}
    rt._poll_backoff = {}
    rt._pending_props = None
    rt._prop_notify_scheduled = False
    rt._listeners = {}
    rt._ent_listeners = {}
    rt.hass = NS(loop=NS(call_soon=lambda *_a: None))

    reads: list[tuple[float, list[tuple[int, int]]]] = []
    fail_reads = [False]

    async def collect(keys):
        if fail_reads[0]:
            raise TimeoutError("lan timeout")
        reads.append((now[0] - 20_000.0, [(k.siid, k.piid) for k in keys]))
        return [PropValue(key=k, value=1, code=0, ts=now[0]) for k in keys]

    rt.hub.get_props = collect
    await rt.async_poll_fast_vrf_once()  # initial read at t=0
    assert len(reads) == 1

    # Push all 4 core props at t=9 -> at t=12 (<11s from push) no core read fires.
    now[0] = 20_009.0
    for sp, val in (((2, 1), True), ((2, 2), 1), ((2, 4), 24.0), ((3, 2), 2)):
        rt._on_prop(PropValue(key=PropKey(KTP_DID, sp[0], sp[1]), value=val, code=0))
    now[0] = 20_012.0
    assert await rt.async_poll_fast_vrf_once() == 0

    # Stop pushing -> at t=21 (12s since last push >= 11s) core read resumes!
    now[0] = 20_021.0
    assert await rt.async_poll_fast_vrf_once() == 1
    assert reads[-1][1] == [(2, 1), (2, 2), (2, 4), (3, 2)]

    # 2. Failure backoff (11s -> 22s -> resets on success).
    fail_reads[0] = True
    now[0] = 20_033.0
    assert await rt.async_poll_fast_vrf_once() == 0
    now[0] = 20_040.0  # within 11s backoff window
    assert await rt.async_poll_fast_vrf_once() == 0
    now[0] = 20_045.0  # past first 11s backoff -> fails again, backs off 22s
    assert await rt.async_poll_fast_vrf_once() == 0
    fail_reads[0] = False
    now[0] = 20_058.0  # within 22s backoff
    assert await rt.async_poll_fast_vrf_once() == 0
    now[0] = 20_068.0  # past 22s backoff -> recovers!
    assert await rt.async_poll_fast_vrf_once() == 1
    assert KTP_DID not in rt._vrf_tracker()._backoff

    # 3. Guards: poll_interval=0, excluded, pinned cloud_http, offline LAN -> 0 fast VRF reads & 0 cloud fallback!
    bus = EventBus()
    lan_real = _StubTransport(K.MIIO_LAN, {KTP_DID}, push=False)
    lan_real.get_props = AsyncMock(side_effect=TimeoutError("lan down"))
    cloud_real = _StubTransport(K.CLOUD_HTTP, {KTP_DID}, push=False)
    cloud_real.get_props = AsyncMock(return_value=[])
    router = TransportRouter([lan_real, cloud_real], bus)
    real_hub = Hub(bus, router, validate=False)
    real_hub._on_devices((K.MIIO_LAN, [info]))
    real_hub.set_spec(KTP_DID, spec)
    rt2 = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt2.stack = NS(transports=[lan_real, cloud_real], router=router)
    rt2.hub = real_hub
    rt2.excluded = set()
    rt2._poll_interval = 60
    rt2._stopped = False
    rt2._notify_props_batch = Mock()

    # Even when LAN raises TimeoutError inside fast VRF poll, Router is bypassed so cloud_http gets 0 calls!
    assert await rt2.async_poll_fast_vrf_once() == 0
    assert lan_real.get_props.await_count == 1
    assert cloud_real.get_props.await_count == 0

    lan_real.get_props.reset_mock()
    router.pin(KTP_DID, "cloud_http")
    assert await rt2.async_poll_fast_vrf_once() == 0
    assert lan_real.get_props.await_count == 0
    assert cloud_real.get_props.await_count == 0

    router.pin(KTP_DID, None)
    rt2.excluded.add(KTP_DID)
    assert await rt2.async_poll_fast_vrf_once() == 0
    rt2.excluded.clear()
    rt2._poll_interval = 0
    assert await rt2.async_poll_fast_vrf_once() == 0


async def test_ktp_five_units_stagger_and_max_inflight_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [30_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    spec = _ktp_spec()
    dids = [f"proxy.{PARENT_DID}.0000{i}" for i in range(1, 6)]
    bus = EventBus()
    lan = MiioLanTransport(bus, subscribe=True, client_id=101)
    lan.health.connected = True
    lan._udp = Mock()
    lan._mark = Mock()
    lan._send = Mock()
    parent = lan._devs[PARENT_DID] = _Dev(
        DeviceInfo(did=PARENT_DID, model="090615.gateway.ac10"),
        Mock(),
        ("127.0.0.1", 12345),
        Mock(),
    )
    parent.online = True
    parent.last_seen = 1.0
    parent.subscribed = True
    infos = {}
    for did in dids:
        info = DeviceInfo(did=did, model=KTP_MODEL, urn=str(spec.urn), protocol="")
        lan._children[did] = _ChildDev(info, PARENT_DID)
        infos[did] = info

    rt, _ = _stub_runtime([lan], {d: [K.MIIO_LAN] for d in dids}, poll_interval=60)
    rt.hub.spec_for = lambda _d: spec
    rt.hub.devices = infos

    inflight = 0
    max_inflight = 0
    fired: list[tuple[float, str]] = []

    async def collect(keys):
        nonlocal inflight, max_inflight
        inflight += 1
        max_inflight = max(max_inflight, inflight)
        await asyncio.sleep(0)
        fired.append((round(now[0] - 30_000.0, 2), keys[0].did))
        inflight -= 1
        return [PropValue(key=k, value=1, code=0, ts=now[0]) for k in keys]

    rt.hub.get_props = collect

    # Across t = 0, 2.2, 4.4, 6.6, 8.8s, only 1 child becomes due at each offset.
    for step in (0.0, 2.2, 4.4, 6.6, 8.8):
        now[0] = 30_000.0 + step
        count = await rt.async_poll_fast_vrf_once()
        assert count == 1

    assert [d for _t, d in fired] == dids
    assert max_inflight == 1


async def test_ktp_post_write_confirm_3s_8s_cancel_and_duplicate_notify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vrf_poll, "FAST_VRF_CONFIRM_DELAYS_S", (0.02, 0.05))
    spec = _ktp_spec()
    bus = EventBus()
    lan_writes: list[PropValue] = []
    lan_read_values: dict[tuple[int, int], object] = {
        (2, 1): False,
        (2, 2): 0,
        (2, 4): 24.0,
        (3, 2): 1,
    }
    lan_read_log: list[list[tuple[int, int]]] = []

    class _FakeLan:
        kind = K.MIIO_LAN
        name = "miio_lan"
        supports_push = True
        multi_device_batch = False
        health = NS(connected=True)

        def can_reach(self, did: str) -> bool:
            return did == KTP_DID

        def has_push(self, _did: str) -> bool:
            return False

        async def set_props(self, values):
            res = []
            for pv in values:
                lan_writes.append(pv)
                res.append(PropValue(pv.key, pv.value, code=1, source=self.kind))
            return res

        async def get_props(self, keys):
            lan_read_log.append([(k.siid, k.piid) for k in keys])
            return [
                PropValue(key=k, value=lan_read_values[(k.siid, k.piid)], code=0, source=self.kind)
                for k in keys
            ]

    lan = _FakeLan()
    router = TransportRouter([lan], bus)
    hub = Hub(bus, router, validate=False)
    info = DeviceInfo(did=KTP_DID, model=KTP_MODEL, urn=str(spec.urn), protocol="")
    hub._on_devices((K.MIIO_LAN, [info]))
    hub.set_spec(KTP_DID, spec)

    rt = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt.hass = NS(loop=asyncio.get_running_loop())
    rt.hub = hub
    rt.stack = NS(transports=[lan], router=router)
    rt.supervisor = NS(reads=NS(note_push=lambda _d: None))
    rt.excluded = set()
    rt._poll_interval = 60
    rt._stopped = False
    rt._poll_backoff = {}
    rt.last_seen = {}
    rt._pending_props = None
    rt._prop_notify_scheduled = False
    rt._listeners = {}
    rt._ent_listeners = {}
    notifies: list[tuple[str, tuple[tuple[int, int], ...]]] = []
    rt._notify_props_batch = lambda d, pairs: notifies.append((d, tuple(pairs)))

    # 1. Write (2,2)=1 while device still returns old value 0 at 3s & 8s: never re-sends set_props,
    #    records unconfirmed in diagnostics, and preserves hub._unconfirmed_writes.
    await rt.async_set(KTP_DID, {(2, 2): 1})
    assert len(lan_writes) == 1
    await asyncio.sleep(0.12)
    assert len(lan_writes) == 1
    assert len(lan_read_log) == 2
    snap = rt.vrf_pilot_diagnostics()
    assert snap is not None
    assert snap["stats"]["confirm_unconfirmed"] == 1
    assert snap["unconfirmed"] == {KTP_DID: ["2.2"]}
    assert PropKey(KTP_DID, 2, 2) in hub._unconfirmed_writes

    # 2. Matching push before 3s cancels confirm timer -> 0 confirm reads.
    lan_read_log.clear()
    await rt.async_set(KTP_DID, {(2, 1): True})
    rt._on_prop(PropValue(key=PropKey(KTP_DID, 2, 1), value=True, code=0))
    await asyncio.sleep(0.05)
    assert lan_read_log == []
    assert rt.vrf_pilot_diagnostics()["stats"]["confirm_matched_push"] == 1

    # 3. Consecutive write cancels previous timer and verifies new value cleanly.
    await rt.async_set(KTP_DID, {(2, 4): 25.0})
    await rt.async_set(KTP_DID, {(2, 4): 26.0})
    lan_read_values[(2, 4)] = 26.0
    await asyncio.sleep(0.06)
    snap2 = rt.vrf_pilot_diagnostics()
    assert snap2["stats"]["confirm_cancelled"] == 1
    assert snap2["stats"]["confirm_matched_read"] == 1

    # 4. Duplicate notification avoidance (after 2.5s write guard): unchanged read produces 0 notifications; changed produces 1.
    hub._write_ts.clear()
    await rt._vrf_read_local(KTP_DID, lan, ((2, 1), (2, 2)))
    notifies.clear()
    await rt._vrf_read_local(KTP_DID, lan, ((2, 1), (2, 2)))
    assert notifies == []
    lan_read_values[(2, 2)] = 1
    await rt._vrf_read_local(KTP_DID, lan, ((2, 1), (2, 2)))
    assert notifies == [(KTP_DID, ((2, 2),))]

    # 5. Schedule then stop/unload cancels timer & clears _vrf_pilot.
    await rt.async_set(KTP_DID, {(2, 1): False})
    rt._cancel_vrf_confirm_timers()
    rt._vrf_tracker().clear()
    assert rt._vrf_confirm_handles == {}
    assert rt.vrf_pilot_diagnostics()["tracked_dids"] == []


async def test_poll_loop_uses_vrf_slices_without_breaking_ordinary_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [40_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    slept: list[float] = []
    vrf_calls = 0
    full_calls = 0

    rt = rt_mod.UniHomeRuntime.__new__(rt_mod.UniHomeRuntime)
    rt._stopped = False
    rt._has_fast_occupancy_targets = lambda: False
    rt._has_fast_vrf_targets = lambda: True
    rt._next_fast_vrf_delay = lambda: 11.0

    async def fake_sleep(dur: float) -> None:
        slept.append(dur)

    async def fake_vrf() -> int:
        nonlocal vrf_calls
        vrf_calls += 1
        return 1

    async def fake_full() -> int:
        nonlocal full_calls
        full_calls += 1
        rt._stopped = True
        return 0

    monkeypatch.setattr(rt_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(rt, "async_poll_fast_vrf_once", fake_vrf)
    monkeypatch.setattr(rt, "async_poll_once", fake_full)

    await rt._poll_loop(60)
    assert full_calls == 1
    assert vrf_calls >= 4
    assert all(s <= 11.0 for s in slept)

    # Ordinary non-ktp device behavior stays untouched.
    plug = _StubTransport(K.XIAOMIHUB, {"1001"}, push=False)
    rt_norm, refreshed = _stub_runtime(
        [plug],
        {"1001": [K.XIAOMIHUB]},
        poll_interval=10,
        last_seen={"1001": now[0] - 20.0},
    )
    assert await rt_norm.async_poll_once() == 0
    assert refreshed == []


async def test_ktp_five_units_partial_error_offline_reinclude_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Extended VRF regression coverage: 5-unit partial error, offline recovery, re-include race, bounds, and Hub echo."""
    now = [50_000.0]
    monkeypatch.setattr(rt_mod, "time", _MonoClock(now))
    spec = _ktp_spec()
    dids = [f"proxy.{PARENT_DID}.0000{i}" for i in range(1, 6)]
    bus = EventBus()
    reachable = True
    lan = MiioLanTransport(bus, subscribe=True, client_id=102)
    lan.health.connected = True
    lan._udp = Mock()
    lan._mark = Mock()
    lan._send = Mock()
    lan.can_reach = lambda d: reachable and d in dids  # type: ignore[method-assign]
    infos = {d: DeviceInfo(did=d, model=KTP_MODEL, urn=str(spec.urn), protocol="subdevice") for d in dids}
    router = TransportRouter([lan], bus)
    hub = Hub(bus, router, validate=False)
    hub._on_devices((K.MIIO_LAN, list(infos.values())))
    for d in dids:
        hub.set_spec(d, spec)

    rt, _ = _stub_runtime([lan], {d: [K.MIIO_LAN] for d in dids}, poll_interval=60)
    rt.hub = hub
    rt.stack.router = router
    rt._poll_backoff = {}
    rt._stopped = False

    bad_did = dids[0]
    inflight = 0
    max_inflight = 0
    per_did_calls: dict[str, int] = dict.fromkeys(dids, 0)

    async def read_props(keys):
        nonlocal inflight, max_inflight
        inflight += 1
        max_inflight = max(max_inflight, inflight)
        await asyncio.sleep(0)
        d0 = keys[0].did
        per_did_calls[d0] += 1
        inflight -= 1
        return [
            PropValue(k, 1, code=(-4004 if d0 == bad_did and (k.siid, k.piid) == (4, 2) else 0), source=K.MIIO_LAN, ts=now[0])
            for k in keys
        ]

    lan.get_props = read_props  # type: ignore[method-assign]

    for step in (0.0, 2.2, 4.4, 6.6, 8.8):
        now[0] = 50_000.0 + step
        await rt.async_poll_fast_vrf_once()
        assert rt._next_fast_vrf_delay() >= 2.1

    assert max_inflight == 1
    assert all(per_did_calls[d] == 1 for d in dids)

    # Gateway goes offline then recovers cleanly.
    reachable = False
    now[0] += 11.0
    assert await rt.async_poll_fast_vrf_once() == 0
    reachable = True
    assert await rt.async_poll_fast_vrf_once() >= 1

    # Exclude + immediate re-include while a VRF read is in flight cancels and/or discards stale responses.
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed_read(keys):
        started.set()
        await release.wait()
        return [PropValue(k, 23.0, code=0, source=K.MIIO_LAN, ts=now[0]) for k in keys]

    lan.get_props = delayed_read  # type: ignore[method-assign]
    hub.forget_device(bad_did, keep_device=True)
    task = asyncio.create_task(rt._vrf_read_local(bad_did, lan, ((2, 4),)))
    await asyncio.wait_for(started.wait(), timeout=1.0)
    rt.excluded.add(bad_did)
    rt._drop_vrf_device(bad_did)
    rt.excluded.discard(bad_did)
    release.set()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert hub.cached(PropKey(bad_did, 2, 4)) is None

    async def generation_raced_read(keys):
        rt._vrf_tracker().forget(bad_did)
        return [PropValue(k, 23.5, code=0, source=K.MIIO_LAN, ts=now[0]) for k in keys]

    lan.get_props = generation_raced_read  # type: ignore[method-assign]
    assert await rt._vrf_read_local(bad_did, lan, ((2, 4),)) == []
    assert hub.cached(PropKey(bad_did, 2, 4)) is None

    # Tracker bounds remain capped under repeated partial failures and clean stop leaves no timers.
    tracker = rt._vrf_tracker()
    for i in range(vrf_poll.MAX_VRF_DIDS * 5):
        fd = f"proxy.900.{i:05d}"
        tracker.record_prop_failures(fd, {(4, 2): -4004, (3, 2): -4004}, 11.0, now[0] + i)
        tracker.forget(fd)
    assert len(tracker._prop_backoff) <= vrf_poll._MAX_PROP_ENTRIES
    assert len(tracker._props) <= vrf_poll._MAX_PROP_ENTRIES
    assert len(tracker._did_gen) <= vrf_poll._MAX_GEN_DIDS

    # reconcile_confirm rejects stale reads before write or mismatched version token.
    tok1 = tracker.begin_confirm(bad_did, {(2, 1): True, (2, 2): 1}, now[0])
    v1 = tracker.confirm_versions(bad_did, tok1)
    assert tracker.reconcile_confirm(bad_did, tok1, {(2, 1): True}, now[0] - 1.0, read_versions=v1) == (True, False)
    tok2 = tracker.begin_confirm(bad_did, {(2, 4): 24.0}, now[0] + 1.0)
    assert tracker.reconcile_confirm(bad_did, tok2, {(2, 4): 24.0}, now[0] + 1.5, read_versions=v1) == (True, False)
    tracker.clear()
    rt._cancel_vrf_confirm_timers()
    assert not getattr(rt, "_vrf_confirm_handles", None)

    # Distinct echoed transport write (code=0, value=24) overrides cache vs client-filled (value=None).
    key = PropKey(bad_did, 2, 4)

    async def echoed_write(vals):
        hub._on_prop(PropValue(key, 25, code=0, source=lan.kind))
        return [PropValue(key, 24, code=0, source=lan.kind)]

    lan.set_props = echoed_write  # type: ignore[method-assign]
    await hub.set_props(bad_did, {(2, 4): 24})
    assert hub.cached(key).value == 24
