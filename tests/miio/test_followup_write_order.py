"""Real Hub, router, LAN and simulated device replies. No sockets."""

import asyncio
import pytest
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.core.types import DeviceInfo, PropKey
from unihome.router.router import TransportRouter
from unihome.transports.miio_lan import MiioLanTransport
from tests.miio.fake_device import FAKE_TOKEN


@pytest.mark.parametrize("mode", ["together", "inflight", "serial"])
@pytest.mark.parametrize("child", [False, True])
async def test_overlapping_write_cache(monkeypatch, child, mode):
    parent = DeviceInfo(
        did="8246801",
        model="fake.gateway.demo" if child else "fake.light.v1",
        ip="127.0.0.1",
        token=FAKE_TOKEN,
        online=True,
    )
    info = (
        DeviceInfo(
            did="proxy.8246801.00001",
            parent_did=parent.did,
            model="fake.light.demo",
            protocol="subdevice",
            online=True,
        )
        if child
        else parent
    )
    bus = EventBus()
    lan = MiioLanTransport(bus)
    lan._udp = object()
    assert lan.add_device(parent)
    if child:
        assert lan.add_subdevice(info)
    key = PropKey(info.did, 2, 2)
    hub = Hub(bus, TransportRouter([lan], bus), validate=False)
    hub._on_devices((lan.kind, [info]))
    sent = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def request(dev, method, params, **kw):
        assert method == "set_properties"
        sent.extend(v["value"] for v in params)
        if mode == "inflight" and len(sent) == 1:
            started.set()
            await release.wait()
        return [dict(did=v["did"], siid=v["siid"], piid=v["piid"], code=0) for v in params]

    monkeypatch.setattr(lan, "_request", request)

    def write(v):
        return hub.set_props(info.did, {(2, 2): v})

    if mode == "serial":
        out = [await write(20), await write(80)]
    elif mode == "together":
        out = await asyncio.gather(write(20), write(80))
    else:
        first = asyncio.create_task(write(20))
        await asyncio.wait_for(started.wait(), 1)
        second = asyncio.create_task(write(80))
        await asyncio.sleep(0)
        release.set()
        out = await asyncio.gather(first, second)
    current = hub.cached(key).value
    print(
        "write",
        mode,
        "child",
        child,
        "sent",
        sent,
        "results",
        [r[0].code for r in out],
        "cached",
        current,
        "pending",
        hub._unconfirmed_writes.get(key, (None, None))[1],
    )
    assert sent[-1] == 80 and current == 80
