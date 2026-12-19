"""R9 links 2: cloud_mqtt keeps retrying after any error and shows it is trying, not "idle"."""
from __future__ import annotations

import asyncio

from unihome.core.bus import EventBus
from unihome.transports.cloud import CloudMqttTransport
from tests.helpers import free_port

from ..cloud.fakes import FAKE_CLIENT_ID, FakeBroker
from ..cloud.test_oauth_http import logged_in
from .helpers import until


def make(cloud, oauth, port):
    ep = cloud.endpoints().with_overrides(mqtt_port=port)
    return CloudMqttTransport(EventBus(), oauth, endpoints=ep, client_uuid="abc",
                              backoff_min=0.02, backoff_max=0.05)


async def test_refused_connection_shows_connecting_and_recovers_when_the_broker_returns(cloud):
    oauth = await logged_in(cloud)
    port = free_port()
    t = make(cloud, oauth, port)
    states: set[str] = set()
    await t.start()
    try:
        assert await until(lambda: t.client.reconnects >= 3, 5.0)
        for _ in range(20):
            states.add(t.health.state)
            await asyncio.sleep(0.01)
        assert not t.health.connected
        assert states <= {"connecting", "backoff"}, states        # never "idle" while retrying
        assert t.health.errors >= 1 and t.health.last_error
        broker = FakeBroker(username=FAKE_CLIENT_ID, password=cloud.access_token)
        broker.server = await asyncio.start_server(broker._handle, "127.0.0.1", port)
        broker.port = port
        try:
            assert await until(lambda: t.health.connected, 5.0)
            assert t.health.state == "connected"
        finally:
            await broker.close()
    finally:
        await t.stop()
    assert t.health.state == "idle" and not t.health.connected      # idle only after stop()


async def test_an_unexpected_error_does_not_end_the_reconnect_loop(cloud):
    oauth = await logged_in(cloud)
    broker = await FakeBroker(username=FAKE_CLIENT_ID, password=cloud.access_token).start()
    t = make(cloud, oauth, broker.port)
    real = oauth.access_token
    boom = {"n": 2}

    async def flaky(**kw):
        if boom["n"] > 0:
            boom["n"] -= 1
            raise RuntimeError("not a link error")
        return await real(**kw)

    oauth.access_token = flaky                       # type: ignore[method-assign]
    await t.start()
    try:
        assert await until(lambda: t.health.connected, 5.0)
        assert boom["n"] == 0
        assert t.client._run_task is not None and not t.client._run_task.done()
    finally:
        await t.stop()
        await broker.close()


async def test_backoff_stays_bounded(cloud):
    oauth = await logged_in(cloud)
    t = make(cloud, oauth, free_port())
    for attempt in (0, 1, 5, 40, 500):
        assert t.client.backoff.delay(attempt) <= t.client.backoff_max
    from unihome.transports.cloud.mqtt_client import MqttClient

    assert MqttClient("h", 1, client_id="x").backoff_max <= 60.0


async def test_r5_12_concurrent_watch_during_after_connect_is_not_dropped(cloud):
    from unihome.transports.cloud.mqtt_transport import device_topics

    oauth = await logged_in(cloud)
    t = CloudMqttTransport(
        EventBus(),
        oauth,
        endpoints=cloud.endpoints(),
        initial_dids=["1001"],
        client_uuid="abc",
        backoff_min=0.02,
        backoff_max=0.05,
    )
    t.client._connected.clear()
    await t.watch(["1001"])
    assert set(t.client._subs) == set(device_topics("1001"))

    sub_started = asyncio.Event()
    sub_release = asyncio.Event()
    broker_subs: list[str] = []

    async def fake_sub_many(topics_map):
        names = list(topics_map.keys())
        broker_subs.extend(names)
        if not sub_started.is_set():
            sub_started.set()
            await sub_release.wait()
        return [1] * len(names)

    t.client.subscribe_many = fake_sub_many  # type: ignore[method-assign]
    restore_task = asyncio.create_task(t.client._after_connect())
    await sub_started.wait()
    await t.watch(["1002"])
    sub_release.set()
    await restore_task
    t._on_connect()

    expected_topics = set(device_topics("1001")) | set(device_topics("1002"))
    assert t._watched == {"1001", "1002"}
    assert set(broker_subs) >= expected_topics
    assert set(t.client._subs) == expected_topics
