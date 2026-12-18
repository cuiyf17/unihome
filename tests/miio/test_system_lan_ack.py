"""Exercise actual LAN matching and normalization without opening sockets."""

import pytest
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.core.types import DeviceInfo, PropKey, PropValue
from unihome.router.router import TransportRouter
from unihome.transports.miio_lan import MiioLanTransport
from tests.miio.fake_device import FAKE_TOKEN


@pytest.mark.parametrize("child", [False, True])
@pytest.mark.parametrize("code", [0, 1])
async def test_lan_write_ack_without_value(monkeypatch, child, code):
    parent = DeviceInfo(
        did="8123456",
        model="fake.gateway.demo" if child else "fake.light.v1",
        ip="127.0.0.1",
        token=FAKE_TOKEN,
        online=True,
    )
    info = (
        DeviceInfo(
            did="proxy.8123456.00001",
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
    calls = []

    async def request(dev, method, params, **kw):
        assert method == "set_properties"
        calls.append(len(params))
        hub._on_prop(PropValue(key, 75, code=0, source=lan.kind))
        assert hub.cached(key).value == 75
        return [dict(did=v["did"], siid=v["siid"], piid=v["piid"], code=code) for v in params]

    monkeypatch.setattr(lan, "_request", request)
    out = await hub.set_props(info.did, {(2, 2): 50})
    assert calls == [1]
    print(
        "real LAN child",
        child,
        "code",
        code,
        "normalized",
        out[0].code,
        out[0].value,
        out[0].origin,
        "cache",
        hub.cached(key).value,
    )
    assert hub.cached(key).value == 75
