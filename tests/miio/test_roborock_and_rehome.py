"""Tests for native Roborock miIO LAN RPC translation and dynamic DHCP IP re-homing."""
from __future__ import annotations

import asyncio

import pytest

from unihome.core.bus import EventBus
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue
from unihome.stack import _miio_lan_candidates
from unihome.transports.miio_lan.transport import MiioLanTransport

from .fake_device import FAKE_TOKEN, FakeDevice


def test_roborock_included_in_miio_lan_candidates() -> None:
    devs = [
        DeviceInfo(did="74498868", model="roborock.vacuum.s5", ip="10.0.0.57", token=FAKE_TOKEN),
        DeviceInfo(did="864676799", model="xiaomi.router.rd08", ip="10.0.0.1", token=FAKE_TOKEN),
    ]
    cands = _miio_lan_candidates(devs)
    assert [d.did for d in cands] == ["74498868"]


@pytest.mark.asyncio
async def test_roborock_native_rpc_get_set_action_over_udp() -> None:
    bus = EventBus()
    fake = await FakeDevice.create(did=74498868)
    status_state = {"state": 3, "fan_power": 102, "battery": 95}
    calls: list[tuple[str, object]] = []

    def handle_custom(method: str, params: object):
        calls.append((method, params))
        if method in ("get_properties", "action", "set_properties"):
            raise ValueError("Method not found.")
        if method == "get_status":
            return [dict(status_state)]
        if method == "set_custom_mode":
            status_state["fan_power"] = params[0]
            return ["ok"]
        if method in ("app_start", "app_charge"):
            status_state["state"] = 5 if method == "app_start" else 6
            return ["ok"]
        raise ValueError("Method not found.")

    orig_handle = fake.handle

    def patched_handle(method: str, params):
        calls.append((method, params))
        if method in ("get_properties", "action", "set_properties"):
            return {"error": {"code": -32601, "message": "Method not found."}}
        if method == "get_status":
            return {"result": [dict(status_state)]}
        if method == "set_custom_mode":
            status_state["fan_power"] = params[0]
            return {"result": ["ok"]}
        if method in ("app_start", "app_charge"):
            status_state["state"] = 5 if method == "app_start" else 6
            return {"result": ["ok"]}
        return orig_handle(method, params)

    fake.handle = patched_handle

    d = DeviceInfo(
        did="74498868",
        model="roborock.vacuum.s5",
        ip="127.0.0.1",
        token=FAKE_TOKEN,
        extra={"miio_port": fake.port},
    )
    t = MiioLanTransport(bus, [d], timeout=0.5, retries=0)
    await t.start()
    try:
        vals = await t.get_props([
            PropKey("74498868", 2, 1),
            PropKey("74498868", 2, 2),
            PropKey("74498868", 3, 1),
            PropKey("74498868", 3, 2),
        ])
        assert [(v.key.siid, v.key.piid, v.value) for v in vals] == [
            (2, 1, 1),    # Idle
            (2, 2, 102),  # Basic fan
            (3, 1, 95),   # Battery %
            (3, 2, 2),    # Not charging (state=3)
        ]

        set_res = await t.set_props([PropValue(PropKey("74498868", 2, 2), 104)])
        assert set_res[0].code == 0
        assert status_state["fan_power"] == 104

        act_res = await t.call_action(ActionCall(did="74498868", siid=2, aiid=1))
        assert act_res["code"] == 0
        assert status_state["state"] == 5
    finally:
        await t.stop()
        fake.close()


@pytest.mark.asyncio
async def test_miio_lan_rehomes_device_when_hello_arrives_from_new_ip() -> None:
    bus = EventBus()
    fake = await FakeDevice.create(did=698502632)
    fake.props[(2, 1)] = 25

    d = DeviceInfo(
        did="698502632",
        model="hfjh.fishbowl.m100",
        ip="10.0.0.250",  # Stale DHCP IP
        token=FAKE_TOKEN,
        extra={"miio_port": fake.port},
    )
    t = MiioLanTransport(bus, [d], timeout=0.4, retries=0)
    await t.start()
    try:
        # Simulate HELLO answer from the new IP ("127.0.0.1", fake.port)
        sock = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: asyncio.DatagramProtocol(), remote_addr=("127.0.0.1", fake.port)
        )
        sock[0].close()
        # Deliver a genuine packed HELLO reply from ("127.0.0.1", fake.port) to transport
        from unihome.transports.miio_lan.protocol import parse_hello_reply
        import struct
        import time

        hdr = struct.pack(">HHIII", 0x2131, 32, 0, 698502632, int(time.time())) + (b"\xff" * 16)
        assert len(hdr) == 32
        assert parse_hello_reply(hdr) is not None
        t._on_datagram(hdr, ("127.0.0.1", fake.port))

        assert t._devs["698502632"].addr == ("127.0.0.1", fake.port)
        assert d.ip == "127.0.0.1"
        res = await t.get_props([PropKey("698502632", 2, 1)])
        assert res[0].value == 25

        # Once healthy and online, an unauthenticated HELLO from a rogue IP must NOT rehome it.
        rogue_hdr = struct.pack(">HHIII", 0x2131, 32, 0, 698502632, int(time.time())) + (b"\xff" * 16)
        t._on_datagram(rogue_hdr, ("198.51.100.44", fake.port))
        assert t._devs["698502632"].addr == ("127.0.0.1", fake.port)
    finally:
        await t.stop()
        fake.close()


@pytest.mark.asyncio
async def test_call_action_does_not_retry_on_minus_9999_when_retry_false() -> None:
    from unihome.transports.base import NotSupported

    bus = EventBus()
    fake = await FakeDevice.create(did=698502633)
    action_calls = 0

    def handle(method: str, params):
        nonlocal action_calls
        if method == "action":
            action_calls += 1
            return {"error": {"code": -9999, "message": "transient"}}
        return {"result": []}

    fake.handle = handle
    d = DeviceInfo(
        did="698502633",
        model="fake.miot.v1",
        ip="127.0.0.1",
        token=FAKE_TOKEN,
        extra={"miio_port": fake.port},
    )
    t = MiioLanTransport(bus, [d], timeout=0.4, retries=2, retry_delay=0.01)
    await t.start()
    try:
        t._devs["698502633"].legacy = False
        with pytest.raises(NotSupported):
            await t.call_action(ActionCall(did="698502633", siid=2, aiid=1))
        assert action_calls == 1
    finally:
        await t.stop()
        fake.close()


@pytest.mark.asyncio
async def test_corrupt_reply_with_oversized_id_and_lower_stamp_are_safe() -> None:
    from unihome.transports.miio_lan.transport import _InvalidJsonReplyError

    bus = EventBus()
    fake = await FakeDevice.create(did=698502634)
    d = DeviceInfo(
        did="698502634",
        model="fake.miot.v1",
        ip="127.0.0.1",
        token=FAKE_TOKEN,
        extra={"miio_port": fake.port},
    )
    t = MiioLanTransport(bus, [d], timeout=0.4, retries=0)
    await t.start()
    try:
        dev = t._devs["698502634"]
        dev.hdr_did = 698502634
        dev.dev_stamp = 1000
        dev.last_hello = 100.0

        # Valid reply with lower dev_stamp (device reboot) updates stamp and keeps last_hello refreshed
        pkt_ok = dev.codec.pack(698502634, 5, b'{"id": 10, "result": []}')
        fut_ok = asyncio.get_running_loop().create_future()
        t._pending[(dev.addr, 10)] = fut_ok
        t._on_datagram(pkt_ok, dev.addr)
        assert fut_ok.done()
        assert dev.dev_stamp == 5
        assert dev.last_hello is not None and dev.last_hello > 100.0

        # Changed hdr_did keeps last_hello=None instead of overwriting it
        pkt_hdr = dev.codec.pack(698502999, 6, b'{"id": 11, "result": []}')
        fut_hdr = asyncio.get_running_loop().create_future()
        t._pending[(dev.addr, 11)] = fut_hdr
        t._on_datagram(pkt_hdr, dev.addr)
        assert fut_hdr.done()
        assert dev.last_hello is None

        # Corrupt JSON with >4300-digit ID does not raise ValueError and wakes active pending future
        fut_corrupt = asyncio.get_running_loop().create_future()
        t._pending[(dev.addr, 12)] = fut_corrupt
        corrupt_pkt = dev.codec.pack(698502999, 7, b'{"id":' + b"9" * 4305)
        t._on_datagram(corrupt_pkt, dev.addr)
        assert fut_corrupt.done()
        with pytest.raises(_InvalidJsonReplyError):
            fut_corrupt.result()
    finally:
        await t.stop()
        fake.close()
