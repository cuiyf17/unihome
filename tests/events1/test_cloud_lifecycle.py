"""R11 events1 item 3: cloud_mqtt and cloud_http lifecycle on a loopback fake cloud.

* cancellation after every loop turn of ``start()`` and ``stop()`` leaves no task, timer or
  socket behind (stab1's sweep, now with the real cloud transports);
* startup with the cloud down (HTTP API and MQTT broker not listening): ``start()`` returns,
  the path says why, retries are bounded with backoff, no busy loop, and it comes up on its own
  when the cloud is back.

Virtual time (tests/stab1/vclock.py), so minutes of backoff take milliseconds.
"""
from __future__ import annotations

import asyncio

import pytest
from aiohttp.test_utils import TestServer

from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.transports.cloud import CloudHttpTransport, CloudMqttTransport, MemoryTokenStore, OAuthApi

from tests.cloud.fakes import FAKE_CLIENT_ID, FakeBroker, FakeCloud
from tests.cloud.test_oauth_http import make_client
from tests.stab1.rig import Dials, cancel_sweep, free_port, settle
from tests.stab1.vclock import run

PHASES = ("start", "stop", "strict-start", "strict-stop")


async def _cloud_up(port: int | None = None, like: FakeCloud | None = None) -> FakeCloud:
    """A fake cloud on ``port``; ``like``: the same account state (tokens) as an earlier one."""
    cloud = FakeCloud()
    if like is not None:
        cloud.access_token, cloud.refresh_token = like.access_token, like.refresh_token
        cloud.token_calls = list(like.token_calls)
    cloud.server = TestServer(cloud.app(), host="127.0.0.1", port=port)
    await cloud.server.start_server()
    return cloud


async def _store(cloud: FakeCloud) -> MemoryTokenStore:
    store = MemoryTokenStore()
    c = make_client(cloud, store, clock=lambda: __import__("time").time())
    c.authorize_url(state="st0")
    await c.exchange_code("fake-code", state="st0")
    await c.close()
    return store


class _Down(FakeCloud):
    """Endpoints of a fake cloud that is not listening (its port was freed)."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self._port = port

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._port}"


async def _broker_on(port: int, **kw) -> FakeBroker:
    b = FakeBroker(**kw)
    b.server = await asyncio.start_server(b._handle, "127.0.0.1", port)
    b.port = port
    return b


class _Source:
    """Device list of the cloud_http path, without sockets."""

    async def list_devices(self):
        from unihome.core.types import DeviceInfo

        await asyncio.sleep(0.01)
        return [DeviceInfo(did="1002", model="lumi.gateway.fake")]


def _oauth(cloud, store):
    return make_client(cloud, store, clock=lambda: __import__("time").time())


def _sweep_result(out):
    for p in out:
        print("PROBLEM", p)
    assert out == []


@pytest.mark.parametrize("phase", PHASES)
def test_cloud_http_cancel_at_every_await(phase, monkeypatch):
    async def main(loop):
        cloud = await _cloud_up()
        store = await _store(cloud)
        out = await cancel_sweep(
            loop, lambda: CloudHttpTransport(EventBus(), OAuthApi(_oauth(cloud, store))),
            phase=phase.removeprefix("strict-"), strict=phase.startswith("strict"))
        await cloud.close()
        return out

    _sweep_result(run(main, monkeypatch=monkeypatch))


@pytest.mark.parametrize("phase", PHASES)
def test_cloud_http_cancel_with_the_cloud_down(phase, monkeypatch):
    """start() fails its device list and arms the retry task; cancelling anywhere leaves none."""
    async def main(loop):
        cloud = await _cloud_up()
        store = await _store(cloud)
        port = cloud.server.port
        await cloud.close()
        dead = _Down(port)
        out = await cancel_sweep(
            loop, lambda: CloudHttpTransport(EventBus(), OAuthApi(_oauth(dead, store)), retry_delay_s=1.0),
            phase=phase.removeprefix("strict-"), strict=phase.startswith("strict"))
        return out

    _sweep_result(run(main, monkeypatch=monkeypatch))


@pytest.mark.parametrize("phase", PHASES)
def test_cloud_mqtt_cancel_at_every_await(phase, monkeypatch):
    async def main(loop):
        cloud = await _cloud_up()
        store = await _store(cloud)
        broker = await FakeBroker(username=FAKE_CLIENT_ID, password=cloud.access_token).start()
        ep = cloud.endpoints().with_overrides(mqtt_port=broker.port)

        def make():
            # the device source is the stack's cloud_http path, stopped by the router, not by
            # cloud_mqtt; a socket-free stand-in keeps its await without owning a session here
            return CloudMqttTransport(EventBus(), _oauth(cloud, store), endpoints=ep,
                                      device_source=_Source(), initial_dids=["1001"],
                                      client_uuid="abc", backoff_min=0.05, backoff_max=1.0)

        # Warm up the process-wide lazy Rust SmartCoreIoHub Tokio runtime once so
        # its one-time permanent FDs are excluded from the per-cancel FD baseline.
        warm = make()
        await warm.start()
        await settle(0.1)
        await warm.stop()

        out = await cancel_sweep(loop, make, phase=phase.removeprefix("strict-"),
                                 strict=phase.startswith("strict"))
        await broker.close()
        await cloud.close()
        return out

    _sweep_result(run(main, monkeypatch=monkeypatch))


def test_cloud_http_starts_with_the_cloud_down_and_recovers(monkeypatch):
    async def main(loop):
        cloud = await _cloud_up()
        store = await _store(cloud)
        port = cloud.server.port
        await cloud.close()
        devices = []
        bus = EventBus()
        bus.subscribe(topics.DEVICES, devices.append)
        down = _Down(port)
        t = CloudHttpTransport(bus, OAuthApi(_oauth(down, store)), retry_delay_s=5.0)
        calls = []
        real_list = t.api.device_list

        async def counted():
            calls.append(loop.time())
            return await real_list()

        t.api.device_list = counted
        await asyncio.wait_for(t.start(), 30)          # returns although the cloud is down
        assert t.health.connected is False and t.health.state == "error"
        assert t.health.last_error and t.health.last_error_type
        it0 = loop.iterations
        await settle(600)                               # ten minutes with nothing listening
        tries = calls
        gaps = Dials.gaps(tries)
        assert 3 <= len(tries) <= 20, tries
        assert all(g <= 60.0 + 1 for g in gaps) and max(gaps) >= 30, gaps   # backoff up to 60 s
        assert loop.iterations - it0 < 20000                                 # no busy loop
        back = await _cloud_up(port, like=cloud)        # the cloud returns on the same port
        await settle(90)
        assert [d.did for d in t.devices.values()] == ["1001", "blt.3.abc", "1002"]
        assert t.health.connected is True and devices
        assert t._retry_task is None or t._retry_task.done()
        await t.stop()
        await back.close()

    run(main, monkeypatch=monkeypatch)


def test_cloud_mqtt_starts_with_the_cloud_down_and_recovers(monkeypatch):
    async def main(loop):
        cloud = await _cloud_up()
        store = await _store(cloud)
        http_port = cloud.server.port
        await cloud.close()
        mqtt_port = free_port()
        down = _Down(http_port)
        ep = down.endpoints().with_overrides(mqtt_port=mqtt_port)
        dials = Dials(loop, monkeypatch)
        states = []
        oauth = _oauth(down, store)
        http = CloudHttpTransport(EventBus(), OAuthApi(oauth), list_on_start=False)
        t = CloudMqttTransport(EventBus(), oauth, endpoints=ep, device_source=http,
                               initial_dids=["1001"], client_uuid="abc",
                               backoff_min=0.5, backoff_max=60.0)
        t.on_health_change(lambda tr, f: states.append((f, tr.health.connected, tr.health.state)))
        await asyncio.wait_for(t.start(), 30)
        assert t.health.connected is False and t.health.state == "connecting"
        assert "1001" in t.watched
        it0 = loop.iterations
        await settle(600)
        tries = dials.times(f"127.0.0.1:{mqtt_port}")
        gaps = Dials.gaps(tries)
        assert 3 <= len(tries) <= 40, tries
        assert all(g <= 60.0 * 1.01 + 1 for g in gaps) and max(gaps) >= 20, gaps
        assert loop.iterations - it0 < 20000
        assert t.health.state == "connecting"          # still trying, never idle
        back = await _cloud_up(http_port, like=cloud)   # token refresh works again
        broker = await _broker_on(mqtt_port, username=FAKE_CLIENT_ID, password=back.access_token)
        await settle(90)
        assert t.health.connected is True and t.health.state == "connected"
        assert any(f == "connected" and up for f, up, _ in states)
        for _ in range(50):
            if broker.clients and len(broker.clients[0]["subs"]) >= 3:
                break
            await settle(0.1)
        assert set(broker.clients[0]["subs"]) >= {"device/1001/state/#"}
        await t.stop()
        assert t.health.state == "idle"
        await http.stop()
        await broker.close()
        await back.close()

    run(main, monkeypatch=monkeypatch)
