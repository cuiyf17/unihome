"""Virtual clock. Dropping one device must not kill periodic updates."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import Mock
from custom_components.unihome import runtime as rtmod
from tests.ha.test_vrf_pilot_polling import _ktp_spec, _MonoClock, KTP_DID as D, KTP_MODEL
from tests.ha.test_smart_poll_guard import _stub_runtime
from unihome.core.types import DeviceInfo, PropValue, TransportKind as K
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


async def test_drop_one_does_not_stop_full_poll(monkeypatch):
    rt, lan = setup_vrf()
    now = [10000.0]
    monkeypatch.setattr(rtmod, "time", _MonoClock(now))
    started = asyncio.Event()
    release = asyncio.Event()
    full = []

    async def read(keys):
        started.set()
        await release.wait()
        return [PropValue(k, 1, source=lan.kind) for k in keys]

    lan.get_props = read

    async def regular():
        full.append(now[0])
        rt._stopped = True

    rt.async_poll_once = regular

    async def virtual_sleep(sec):
        now[0] += sec
        await asyncio.sleep(0)

    class Clock:
        sleep = staticmethod(virtual_sleep)

        def __getattr__(self, k):
            return getattr(asyncio, k)

    monkeypatch.setattr(rtmod, "asyncio", Clock())
    monkeypatch.setattr(rtmod.random, "uniform", lambda a, b: 1.0)
    runner = asyncio.create_task(rt._poll_loop(60))
    try:
        await asyncio.wait_for(started.wait(), 1)
        rt.excluded.add(D)
        rt._drop_vrf_device(D)
        release.set()
        await asyncio.wait_for(asyncio.gather(runner, return_exceptions=True), 2)
        print("drop single DID poll loop cancelled", runner.cancelled(), "full polls", len(full))
        assert len(full) == 1 and not runner.cancelled()
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
