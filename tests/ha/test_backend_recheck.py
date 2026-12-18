"""Expected behavior tests. Use the development environment for 6e5b5a9."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from custom_components.unihome import runtime as rtmod
from custom_components.unihome.core import vrf_poll
from custom_components.unihome.core.supervisor import ReadScheduler, READ_CONCURRENCY
from tests.ha.test_vrf_pilot_polling import _ktp_spec, _MonoClock, KTP_DID as D, KTP_MODEL
from tests.ha.test_smart_poll_guard import _stub_runtime
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind as K
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.router.router import TransportRouter


def setup_vrf():
    class Lan:
        kind = K.MIIO_LAN
        name = "miio_lan"
        supports_push = True
        multi_device_batch = False
        health = NS(connected=True)

        def can_reach(self, did):
            return did in (D, "9002")

        def has_push(self, did):
            return False

        async def set_props(self, values):
            return [PropValue(pv.key, pv.value, code=1, source=self.kind) for pv in values]

    lan = Lan()
    spec = _ktp_spec()
    bus = EventBus()
    router = TransportRouter([lan], bus)
    hub = Hub(bus, router, validate=False)
    info = DeviceInfo(did=D, model=KTP_MODEL, urn=str(spec.urn), protocol="subdevice")
    hub._on_devices((K.MIIO_LAN, [info]))
    hub.set_spec(D, spec)
    rt, _ = _stub_runtime([lan], {D: [K.MIIO_LAN]}, poll_interval=60, last_seen={})
    rt.hub = hub
    rt.stack.router = router
    rt._poll_backoff = {}
    rt._stopped = False
    rt.hass = NS(loop=asyncio.get_running_loop())
    rt.supervisor = NS(reads=NS(note_push=lambda _d: None))
    rt._notify_props_batch = Mock()
    return rt, lan


@pytest.mark.parametrize("cost", [0.0, 0.150])
@pytest.mark.parametrize("bad", [None, (4, 2), (3, 2)])
async def test_partial_read_budget(monkeypatch, bad, cost):
    rt, lan = setup_vrf()
    now = [10000.0]
    monkeypatch.setattr(rtmod, "time", _MonoClock(now))
    calls = []
    occ = []
    sensor = DeviceInfo(did="9002", model="linp.sensor_occupy.hb01", protocol="wifi", online=True)
    rt.hub._on_devices((K.MIIO_LAN, [sensor]))
    assert rt._has_fast_occupancy_targets()
    assert rt._has_fast_vrf_targets()

    async def read(keys):
        now[0] += cost
        if keys[0].did == "9002":
            occ.append(now[0])
        else:
            calls.append([(k.siid, k.piid) for k in keys])
        return [
            PropValue(k, 1, code=(-4004 if (k.siid, k.piid) == bad else 0), source=lan.kind)
            for k in keys
        ]

    lan.get_props = read

    async def full():
        rt._stopped = True

    rt.async_poll_once = full

    async def sleep(sec):
        now[0] += sec

    monkeypatch.setattr(
        rtmod,
        "asyncio",
        NS(
            sleep=sleep,
            Semaphore=asyncio.Semaphore,
            gather=asyncio.gather,
            CancelledError=asyncio.CancelledError,
        ),
    )
    monkeypatch.setattr(rtmod.random, "uniform", lambda a, b: 1.0)
    await rt._poll_loop(60)
    print(
        "60s full due at",
        round(now[0] - 10000, 3),
        "cost",
        cost,
        bad,
        "vrf",
        len(calls),
        "occupancy transport reads",
        len(occ),
        "fields",
        sum(map(len, calls)),
    )
    assert 4 <= len(calls) <= 12 and 9 <= len(occ) <= 14 and now[0] - 10000 <= 61


async def test_followup_temperature_keeps_unconfirmed_mode(monkeypatch):
    rt, lan = setup_vrf()
    monkeypatch.setattr(vrf_poll, "FAST_VRF_CONFIRM_DELAYS_S", (0.02, 0.05))
    reads = []

    async def read(keys):
        reads.append(len(keys))
        data = {(2, 1): False, (2, 2): 0, (2, 4): 24.0, (3, 2): 1}
        return [PropValue(k, data[k.siid, k.piid], code=0, source=lan.kind) for k in keys]

    lan.get_props = read
    for pair, value in [((2, 1), True), ((2, 2), 1), ((2, 4), 24.0)]:
        await rt.async_set(D, {pair: value})
    await asyncio.sleep(0.12)
    snap = rt.vrf_pilot_diagnostics()
    print("on heat temp, actual off cool temp", reads, snap["stats"], snap["unconfirmed"])
    assert set(snap["unconfirmed"].get(D, [])) == {"2.1", "2.2"}


async def test_removed_device_not_queried_from_ready_queue():
    blocked = asyncio.Event()
    release = asyncio.Event()
    hits = []
    ids = [str(i) for i in range(READ_CONCURRENCY + 1)]

    async def read(did):
        hits.append(did)
        if len(hits) == READ_CONCURRENCY:
            blocked.set()
        await release.wait()

    rt = NS(
        hub=NS(
            device=lambda d: DeviceInfo(
                did=d, model="fake.light.test", protocol="wifi", online=True
            ),
            refresh=read,
            spec_for=lambda d: _ktp_spec(),
        ),
        excluded=set(),
        _notify=Mock(),
        _spawn=asyncio.create_task,
        hass=NS(loop=asyncio.get_running_loop()),
    )
    s = ReadScheduler(rt)
    s.request(ids, delay=0)
    try:
        await asyncio.wait_for(blocked.wait(), timeout=1)
        victim = next(d for d in ids if d not in hits)
        rt.excluded.add(victim)
        s.forget(victim)
    finally:
        release.set()
        await asyncio.gather(*tuple(s._workers))
    print("excluded while ready", victim, "reads", hits)
    assert victim not in hits


@pytest.mark.parametrize("ack", [0, 1])
async def test_mid_write_push_is_preserved(ack):
    rt, lan = setup_vrf()
    key = PropKey(D, 2, 4)

    async def write(vals):
        rt.hub._on_prop(PropValue(key, 25, code=0, source=lan.kind))
        assert rt.hub.cached(key).value == 25
        return [PropValue(key, None, code=ack, source=lan.kind)]

    lan.set_props = write
    await rt.hub.set_props(D, {(2, 4): 24})
    print("ack", ack, "pushed 25, request 24, cache", rt.hub.cached(key).value)
    assert rt.hub.cached(key).value == 25


@pytest.mark.parametrize("kind", ["get", "set", "fast"])
async def test_old_response_not_restored_after_forget(kind, monkeypatch):
    rt, lan = setup_vrf()
    hub = rt.hub
    key = PropKey(D, 2, 4)
    started = asyncio.Event()
    release = asyncio.Event()

    async def late(batch):
        started.set()
        await release.wait()
        return [PropValue(key, 24, code=0, source=lan.kind)]

    lan.set_props = lan.get_props = late
    factories = {
        "get": lambda: hub.get_props([key]),
        "set": lambda: hub.set_props(D, {(2, 4): 24}),
        "fast": lambda: rt._vrf_read_local(D, lan, ((2, 4),)),
    }
    pending = asyncio.create_task(factories[kind]())
    await asyncio.wait_for(started.wait(), 1)
    rt.excluded.add(D)
    from homeassistant.helpers import device_registry as dr

    monkeypatch.setattr(dr, "async_get", lambda hass: NS())
    rt.manager = NS(forget=lambda d: [])
    rt._lookup_ha_device = lambda reg, d: None
    rt._refreshed = set()
    rt._refreshing = set()
    rt._refresh_failed_at = {}
    await rt.async_drop_device(D)
    assert hub.cached(key) is None
    release.set()
    await asyncio.gather(pending, return_exceptions=True)
    print(
        kind,
        "cancelled",
        pending.cancelled(),
        "registered",
        bool(hub.device(D)),
        "cache resurrected",
        bool(hub.cached(key)),
        "pending write",
        key in hub._unconfirmed_writes,
    )
    assert hub.cached(key) is None and key not in hub._unconfirmed_writes


@pytest.mark.parametrize("poll", ["fast", "full"])
async def test_local_poll_optout(poll):
    rt, lan = setup_vrf()
    rt.entry = NS(options={"poll_only_if_no_local": True})
    assert rt._poll_transport_context()[-1] is True
    reads = []

    async def read(keys):
        reads.append(len(keys))
        return [PropValue(k, 1, code=0, source=lan.kind) for k in keys]

    lan.get_props = read
    if poll == "fast":
        await rt.async_poll_fast_vrf_once()
    else:
        await rt.async_poll_once()
    print("poll_only_if_no_local=True", poll, "read sizes", reads)
    assert not reads
