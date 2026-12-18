"""Actual MQTT client restore and transport logic, simulated broker responses."""

import json
import pytest
from tests.cloud.test_mqtt_transport_lean import _DummyOAuth
from unihome.core.bus import EventBus, PROP
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport

D = "1012345"
TOPIC = f"device/{D}/up/properties_changed/2/1"


class Session:
    def __init__(self):
        self.fail = ""
        self.active = set()

    async def subscribe(self, items, timeout):
        codes = []
        for topic, _q in items:
            rejected = bool(self.fail and self.fail in topic)
            codes.append(128 if rejected else 1)
            if not rejected:
                self.active.add(topic)
        return codes

    async def unsubscribe(self, topics):
        self.active.difference_update(topics)


def send(t, val):
    t._on_message(
        TOPIC,
        json.dumps({"params": {"did": D, "siid": 2, "piid": 1, "value": val}}).encode(),
        1,
        False,
    )


async def test_restore_refuses_property():
    t = CloudMqttTransport(EventBus(), _DummyOAuth())
    await t.watch([D])
    s = Session()
    s.fail = "properties_changed"
    t.client.session = s
    await t.client._after_connect()
    t.client._connected.set()
    t._on_connect()
    print(
        "restore after refused properties",
        "watched",
        D in t.watched,
        "refused",
        t.diagnostic_stats()["refused_dids"],
        "active",
        len(s.active),
    )
    assert D not in t.watched and t.diagnostic_stats()["refused_dids"] == 1


@pytest.mark.parametrize("action", ["excluded", "removed"])
async def test_partial_watch_cleanup(action):
    bus = EventBus()
    hits = []
    bus.subscribe(PROP, hits.append)
    t = CloudMqttTransport(bus, _DummyOAuth())
    s = Session()
    s.fail = "event_occured"
    t.client.session = s
    t.client._connected.set()
    t._on_connect()
    await t.watch([D])
    assert D not in t.watched and len(s.active) == 2
    if action == "removed":
        await t.unwatch(D)
    else:
        await t.set_excluded([D])
    if any("properties_changed" in x for x in s.active):
        send(t, True)
    print(
        action, "broker", len(s.active), "restore", len(t.client._subs), "prop emissions", len(hits)
    )
    assert not s.active and not t.client._subs and not hits


async def test_reinclude_requires_new_evidence():
    bus = EventBus()
    hits = []
    bus.subscribe(PROP, hits.append)
    t = CloudMqttTransport(bus, _DummyOAuth())
    s = Session()
    t.client.session = s
    t.client._connected.set()
    t._on_connect()
    await t.watch([D])
    send(t, True)
    assert t.has_verified_push(D)
    await t.set_excluded([D])
    assert not t.has_verified_push(D)
    await t.set_excluded([])
    verified = t.has_verified_push(D)
    send(t, True)
    print("before any new message verified", verified, "notifications in two lifetimes", len(hits))
    assert not verified and len(hits) == 2
