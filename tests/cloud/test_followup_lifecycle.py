"""Real MQTT subscription handling, fake broker, no network."""

import asyncio
from types import SimpleNamespace
from unihome.transports.cloud import mqtt_transport as mqtt
import pytest
from tests.cloud.test_backend_mqtt_recheck import Session, D, send
from tests.cloud.test_mqtt_transport_lean import _DummyOAuth
from unihome.core.bus import EventBus, PROP
from unihome.core.types import TransportKind as K, DeviceInfo
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport, device_topics


async def drain(t):
    await asyncio.gather(*tuple(t._watch_tasks))


@pytest.mark.parametrize("wait_for_watch", [False, True])
async def test_remove_before_bus_watch_runs(wait_for_watch):
    bus = EventBus()
    got = []
    bus.subscribe(PROP, got.append)
    t = CloudMqttTransport(bus, _DummyOAuth())
    s = Session()
    t._stopped = False
    t.client.session = s
    t.client._connected.set()
    t._on_connect()
    t._on_bus_devices((K.MIIO_LAN, [DeviceInfo(did=D, model="fake.light.v1")]))
    assert D in t._known_dids
    if wait_for_watch:
        await drain(t)
    await t.unwatch(D)
    await drain(t)
    if s.active:
        send(t, True)
    print(
        "watch already complete",
        wait_for_watch,
        "broker",
        len(s.active),
        "watched",
        D in t.watched,
        "emissions",
        len(got),
    )
    assert D not in t.watched and not s.active and not got


@pytest.mark.parametrize("fail", ["properties_changed", "device/", "never"])
async def test_restore_after_temporary_refusal(fail, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(mqtt, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    t = CloudMqttTransport(EventBus(), _DummyOAuth())
    t._stopped = False
    await t.watch([D])
    s = Session()
    s.fail = fail
    t.client.session = s
    await t.client._after_connect()
    t.client._connected.set()
    t._on_connect()
    await drain(t)
    previous = len(s.active)
    t._on_disconnect(None)
    t.client._connected.clear()
    clock[0] += mqtt._REFUSED_RETRY_S + 10
    s2 = Session()
    t.client.session = s2
    await t.client._after_connect()
    t.client._connected.set()
    t._on_connect()
    await drain(t)
    print(
        "reconnect after",
        fail,
        previous,
        "->",
        len(s2.active),
        "expected",
        len(device_topics(D)),
        "watched",
        D in t.watched,
    )
    restored = D in t.watched and s2.active == set(device_topics(D))
    await t.watch([D])
    print("after explicit watch", len(s2.active))
    assert restored
