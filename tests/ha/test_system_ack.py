"""Exercise real router and hub with a synthetic Wi-Fi light transport."""

from types import SimpleNamespace as NS
import pytest
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind as K
from unihome.router.router import TransportRouter


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("code", [0, 1])
async def test_push_survives_valueless_write_ack(batch, code):
    did = "8123456"
    key = PropKey(did, 2, 2)
    sizes = []

    class Lan:
        kind = K.MIIO_LAN
        name = "miio_lan"
        supports_push = True
        multi_device_batch = False
        health = NS(connected=True)

        def can_reach(self, d):
            return d == did

        def has_push(self, d):
            return True

        async def set_props(self, vals):
            sizes.append(len(vals))
            hub._on_prop(PropValue(key, 75, code=0, source=self.kind))
            assert hub.cached(key).value == 75
            return [PropValue(v.key, None, code=code, source=self.kind) for v in vals]

    lan = Lan()
    bus = EventBus()
    hub = Hub(bus, TransportRouter([lan], bus), validate=False)
    hub._on_devices(
        (lan.kind, [DeviceInfo(did=did, model="fake.light.v1", protocol="wifi", online=True)])
    )
    values = {(2, 2): 50}
    if batch:
        values[(2, 1)] = True
    out = await hub.set_props(did, values)
    assert sizes == [len(values)]
    print(
        "brightness batch",
        batch,
        "code",
        code,
        "pushed 75, ack None, normalized",
        next(v.value for v in out if v.key == key),
        "cached",
        hub.cached(key).value,
    )
    assert hub.cached(key).value == 75
