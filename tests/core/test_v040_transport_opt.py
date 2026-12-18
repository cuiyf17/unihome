"""Focused tests for v0.4.0 transport, net engine, hub, and router optimizations."""
from __future__ import annotations

import asyncio
import gc
import json
import socket
import struct
import time
from typing import Any

import pytest

from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.core.hub import Hub, _decode_pv_with_spec
from unihome.core.spec import DeviceSpec, SpecProperty, SpecService, Urn
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind
from unihome.net import jsonwire, mqtt as mq
from unihome.net.engine import configure_tcp_socket
from unihome.router import RouterConfig, TransportRouter
from unihome.transports.base import Transport, TransportError
from unihome.transports.central_mips import CentralMipsTransport, StaticCertProvider
from unihome.transports.central_mips import protocol as cm_proto
from unihome.transports.central_mips.browser import OneShotBrowser
from unihome.transports.central_mips.ssh_bridge import CentralSshConfig, _base_ssh_argv
from unihome.transports.gateway_root.converters import catalog as gw_catalog
from unihome.transports.gateway_root.mqtt_bridge import GatewayRootConfig, GatewayRootTransport
from unihome.transports.miio_lan import transport as miio_tr
from unihome.transports.miio_lan.protocol import HELLO, PORT
from unihome.transports.miio_lan.transport import MiioLanTransport, _PrioritySemaphore
from unihome.transports.xiaomihub import protocol as xh_proto
from unihome.transports.xiaomihub.config import XhubConfig
from unihome.transports.xiaomihub.discovery import Candidate
from unihome.transports.xiaomihub.link import codec as link_codec
from unihome.transports.xiaomihub.link.client import Endpoint, LinkClient
from unihome.transports.xiaomihub.transport import XiaomiHubTransport

FAKE_TOKEN = "00112233445566778899aabbccddeeff"


# --------------------------------------------------------------------- miio_lan
async def test_miio_9999_retry_resends_fresh_packet(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.miio.fake_device import FakeDevice

    calls: list[int] = []

    class _Flaky9999(FakeDevice):
        def handle(self, method: str, params: Any) -> Any:
            if method == "get_properties":
                calls.append(1)
                if len(calls) == 1:
                    raise RuntimeError("-9999")
            return super().handle(method, params)

        def datagram_received(self, data: bytes, addr: Any) -> None:
            if len(data) > 32:
                did, stamp, plain = self.codec.unpack(data)
                req = json.loads(plain)
                if req.get("method") == "get_properties":
                    calls.append(req["id"])
                    if len(calls) == 1:
                        reply = json.dumps({"id": req["id"], "error": {"code": -9999, "message": "busy"}}).encode()
                        self.udp.sendto(self.codec.pack(did, stamp + 1, reply), addr)
                        return
                    res = [{"did": str(did), "siid": 2, "piid": 1, "value": 42, "code": 0}]
                    reply = json.dumps({"id": req["id"], "result": res}).encode()
                    self.udp.sendto(self.codec.pack(did, stamp + 1, reply), addr)
                    return
            super().datagram_received(data, addr)

    fake = await _Flaky9999.create(did=111222333)
    info = DeviceInfo(did="111222333", model="fake.miot.v1", ip="127.0.0.1", token=FAKE_TOKEN,
                      extra={"miio_port": fake.port})
    t = MiioLanTransport(EventBus(), [info], bind_host="127.0.0.1", timeout=0.5, retries=2, retry_delay=0.01)
    await t.start()
    try:
        t._devs["111222333"].legacy = False
        res = await t.get_props([PropKey("111222333", 2, 1)])
        assert len(calls) == 2
        assert calls[0] != calls[1]
        assert res[0].code == 0 and res[0].value == 42
    finally:
        await t.stop()
        fake.close()


async def test_miio_hello_skips_followup_wake_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.miio.fake_device import FakeDevice

    fake = await FakeDevice.create(did=222333444)
    fake.props[(2, 1)] = True
    info = DeviceInfo(did="222333444", model="fake.miot.v1", ip="127.0.0.1", token=FAKE_TOKEN,
                      extra={"miio_port": fake.port})
    t = MiioLanTransport(EventBus(), [info], bind_host="127.0.0.1", timeout=0.5, retries=0)
    await t.start()
    try:
        dev = t._devs["222333444"]
        probes: list[float] = []
        orig_probe = t._probe_dev

        async def slow_probe(d: Any, to: float, *, record_rtt: bool = True) -> float:
            await orig_probe(d, to, record_rtt=record_rtt)
            probes.append(0.1)
            return 0.1  # > _WAKE_PROBE_THRESHOLD_S (0.04)

        monkeypatch.setattr(t, "_probe_dev", slow_probe)
        await t._hello(dev, 0.5)
        assert len(probes) == 1
    finally:
        await t.stop()
        fake.close()


async def test_miio_offline_single_probe_sub_unsupported_and_rediscover_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bus = EventBus()
    now_box = [1000.0]
    monkeypatch.setattr(miio_tr.time, "monotonic", lambda: now_box[0])

    d_lan = DeviceInfo(did="101", model="fake.v1", ip="192.168.50.10", token=FAKE_TOKEN)
    d_miss = DeviceInfo(did="102", model="fake.v1", ip=None, token=FAKE_TOKEN)
    t = MiioLanTransport(bus, [d_lan, d_miss], bind_host="127.0.0.1", subscribe=True)
    await t.start()
    try:
        sent: list[tuple[bytes, tuple[str, int]]] = []
        assert t._udp is not None
        monkeypatch.setattr(t._udp, "sendto", lambda pkt, addr: sent.append((pkt, addr)))

        # Directed subnet broadcast preferred when _devs exist; no back-to-back 255.255.255.255
        targets = t._broadcast_targets(include_global=False)
        assert targets == ["192.168.50.255"]

        # Exponential backoff: 60 -> 120 -> 300 -> 900 -> 3600 capped
        assert await t.rediscover_stale(min_interval=30.0) == 2
        assert len(sent) == 1 and sent[0] == (HELLO, ("192.168.50.255", PORT))
        now_box[0] += 59.0
        assert await t.rediscover_stale(min_interval=30.0) == 0
        now_box[0] += 1.5  # +60.5s
        assert await t.rediscover_stale(min_interval=30.0) == 2
        now_box[0] += 119.0
        assert await t.rediscover_stale(min_interval=30.0) == 0
        now_box[0] += 2.0  # +121s -> next is 300s
        assert await t.rediscover_stale(min_interval=30.0) == 2
        now_box[0] += 299.0
        assert await t.rediscover_stale(min_interval=30.0) == 0
        now_box[0] += 2.0  # +301s -> next is 900s
        assert await t.rediscover_stale(min_interval=30.0) == 2
        now_box[0] += 899.0
        assert await t.rediscover_stale(min_interval=30.0) == 0
        now_box[0] += 2.0  # +901s -> next is 3600s
        assert await t.rediscover_stale(min_interval=30.0) == 2
        now_box[0] += 3599.0
        assert await t.rediscover_stale(min_interval=30.0) == 0
        now_box[0] += 2.0  # +3601s -> capped at 3600s
        assert await t.rediscover_stale(min_interval=30.0) == 2

        # Explicit rediscovery (min_interval=0) resets backoff
        assert await t.rediscover_stale() == 2
        assert t._rediscover_step == 0
        # add_device also resets backoff
        t._rediscover_step = 4
        assert t.add_device(DeviceInfo(did="103", model="fake.v1", ip="192.168.50.11", token=FAKE_TOKEN))
        assert t._rediscover_step == 0

        # Keepalive: offline single probe + sub_unsupported relaxes to >=300s + starts at 10s
        dev = t._devs["101"]
        if dev.ka_task is not None:
            dev.ka_task.cancel()
            await asyncio.gather(dev.ka_task, return_exceptions=True)
            dev.ka_task = None
        dev.online = False
        dev.sub_unsupported = True
        probe_calls = 0
        sleeps: list[float] = []

        async def fake_wait_probe(d: Any, limit_s: float) -> float | None:
            nonlocal probe_calls
            probe_calls += 1
            if probe_calls == 1:
                return None  # offline miss -> must be 1 attempt, not 4!
            d.last_seen = now_box[0]
            return 0.005

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)
            if len(sleeps) >= 2:
                raise asyncio.CancelledError

        monkeypatch.setattr(t, "_wait_probe_wake", fake_wait_probe)
        monkeypatch.setattr(miio_tr.asyncio, "sleep", fake_sleep)
        with pytest.raises(asyncio.CancelledError):
            await t._keepalive(dev)
        assert probe_calls == 2
        assert sleeps[0] >= 10.0  # starts at KA_MIN (10s) / relaxed to 300s for sub_unsupported
        assert sleeps[1] >= 300.0
    finally:
        await t.stop()


async def test_miio_priority_semaphore_orders_high_before_low() -> None:
    sem = _PrioritySemaphore(1)
    order: list[str] = []
    await sem.acquire(high=False)

    async def low_waiter(tag: str) -> None:
        async with sem:
            order.append(tag)

    async def high_waiter(tag: str) -> None:
        async with sem.high():
            order.append(tag)

    t_low1 = asyncio.create_task(low_waiter("low1"))
    t_low2 = asyncio.create_task(low_waiter("low2"))
    await asyncio.sleep(0)
    t_high = asyncio.create_task(high_waiter("high"))
    await asyncio.sleep(0)
    sem.release()
    await asyncio.gather(t_low1, t_low2, t_high)
    assert order == ["high", "low1", "low2"]


# ------------------------------------------------------------ net/mqtt + link
async def test_mqtt_deliver_before_ack_and_fast_write_and_ack_nonblocking() -> None:
    order: list[str] = []
    sent_raw: list[bytes] = []

    class _MockTransport:
        def is_closing(self) -> bool:
            return False

        def get_write_buffer_size(self) -> int:
            return 0

        def get_write_buffer_limits(self) -> tuple[int, int]:
            return (16384, 65536)

    class _MockProto:
        _paused = False
        _connection_lost = False

    class _MockWriter:
        def __init__(self) -> None:
            self.transport = _MockTransport()
            self._protocol = _MockProto()
            self._reader = None
            self.drain_calls = 0

        def write(self, data: bytes) -> None:
            sent_raw.append(data)
            if data and (data[0] & 0xF0) in (mq.PUBACK, mq.PUBREC):
                order.append("ack")

        async def drain(self) -> None:
            self.drain_calls += 1

        def close(self) -> None:
            pass

        async def wait_closed(self) -> None:
            pass

    def on_msg(msg: mq.Publish) -> None:
        order.append(f"msg:{msg.packet_id}")

    s = mq.MqttSession("cid", keepalive=0, on_message=on_msg)
    w = _MockWriter()
    s.writer = w  # type: ignore[assignment]
    s._closed = False

    # Fast-path send skips drain() when unpressured
    await s.send(b"hello")
    assert w.drain_calls == 0

    # Deliver-before-ACK & QoS 2 dedup
    pub1 = mq.build_publish("t", b"1", qos=1, packet_id=10)
    pub2 = mq.build_publish("t", b"2", qos=2, packet_id=20)
    # Simulate _rx_loop inbound handling via reader feed
    reader = asyncio.StreamReader()
    reader.feed_data(pub1 + pub2 + pub2)  # duplicate QoS 2 pid=20
    reader.feed_eof()
    s.reader = reader
    s.on_close = None
    await s._rx_loop()
    assert order == ["msg:10", "ack", "msg:20", "ack", "ack"]

    # Non-blocking ACK when _wlock is held by a slow TX
    s2 = mq.MqttSession("cid2", keepalive=0)
    w2 = _MockWriter()
    s2.writer = w2  # type: ignore[assignment]
    s2._closed = False
    async with s2._wlock:
        await asyncio.wait_for(s2._send_ack(mq.build_ack(mq.PUBACK, 5)), timeout=0.05)
        assert len(s2._ack_queue) == 1
    await asyncio.sleep(0.02)
    assert len(s2._ack_queue) == 0
    assert any(b[0] == mq.PUBACK for b in sent_raw[-1:])
    await s2.close(send_disconnect=False)


async def test_mqtt_ping_timeout_blackhole_and_v5_puback_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Blackhole ping timeout with zero extra packets (exercises Python _ping_loop)
    monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB", "1")
    srv_writers: list[asyncio.StreamWriter] = []

    async def silent_server(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        srv_writers.append(w)
        try:
            await mq.read_packet(r)
            w.write(mq.packet(mq.CONNACK, b"\x00\x00"))
            await w.drain()
            while await r.read(1024):
                pass
        except Exception:
            pass
        finally:
            if not w.is_closing():
                w.close()

    srv = await asyncio.start_server(silent_server, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    closed: list[Any] = []
    s = mq.MqttSession("bh", keepalive=60, ping_tick=0.05, ack_timeout=0.05, on_close=closed.append)
    # Override max(ack_timeout, 5.0) test: drive _ping_loop with _ping_sent backdated
    await s.open("127.0.0.1", port)
    try:
        loop = asyncio.get_running_loop()
        s._ping_sent = loop.time() - 10.0
        s.last_rx = s._ping_sent - 1.0
        await asyncio.wait_for(s._ping_task, timeout=0.5)
        assert closed and isinstance(closed[0], mq.MqttError) and "ping timeout" in str(closed[0])
    finally:
        await s.close(send_disconnect=False)
        for sw in srv_writers:
            sw.close()
        srv.close()
        await asyncio.wait_for(srv.wait_closed(), timeout=1.0)

    # MqttClient._on_ack checks MQTT 5 PUBACK reason codes >= 0x80
    c = mq.MqttClient("127.0.0.1", 1, client_id="v5", version=5)
    fut = asyncio.get_running_loop().create_future()
    c._inflight[7] = ("topic", b"x", False)
    c._acks[7] = fut
    handled = c._on_ack(mq.PUBACK, 7, struct.pack(">HB", 7, 0x87))
    assert handled is True
    with pytest.raises(mq.MqttError, match="0x87"):
        await fut


async def test_link_client_fast_write_and_tcp_keepalive() -> None:
    seen_frames: list[bytes] = []

    class _MockWriter:
        def __init__(self) -> None:
            self.transport = type(
                "_T",
                (),
                {
                    "is_closing": lambda self: False,
                    "get_write_buffer_size": lambda self: 0,
                    "get_write_buffer_limits": lambda self: (16384, 65536),
                },
            )()
            self._protocol = type("_P", (), {"_paused": False, "_connection_lost": False})()
            self._reader = None
            self.drain_calls = 0

        def write(self, data: bytes) -> None:
            seen_frames.append(data)

        async def drain(self) -> None:
            self.drain_calls += 1

    lc = LinkClient(Endpoint("tcp", "127.0.0.1", 1))
    w = _MockWriter()
    lc._writer = w  # type: ignore[assignment]
    await lc._send(link_codec.encode_frame(link_codec.PING, 1))
    assert len(seen_frames) == 1 and w.drain_calls == 0

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        mock_w = type("_SW", (), {"get_extra_info": lambda self, k: sock if k == "socket" else None})()
        configure_tcp_socket(mock_w)  # type: ignore[arg-type]
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
    finally:
        sock.close()


# --------------------------------------------------------------- central_mips
async def test_oneshot_browser_early_wake_and_no_hub_backoff_and_protocol() -> None:
    from tests.central.dnsbuild import profile, response
    from tests.central.fakes import FakeHub, Pki

    # Early wake ~150ms on first valid DNS response even with large timeout=1.5s
    class _Responder(asyncio.DatagramProtocol):
        def __init__(self, pkt: bytes) -> None:
            self.pkt = pkt
            self.transport: asyncio.DatagramTransport | None = None

        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            self.transport = transport  # type: ignore[assignment]

        def datagram_received(self, data: bytes, addr: Any) -> None:
            if self.transport is not None:
                self.transport.sendto(self.pkt, addr)

    loop = asyncio.get_running_loop()
    pkt = response("hub", "xq.local", "127.0.0.1", 18883, {"profile": profile(0x14, 777)})
    tr_srv, _ = await loop.create_datagram_endpoint(lambda: _Responder(pkt), local_addr=("127.0.0.1", 0))
    srv_port = tr_srv.get_extra_info("sockname")[1]
    try:
        t0 = time.monotonic()
        pkts = await OneShotBrowser(targets=[("127.0.0.1", srv_port)], repeats=3).browse(
            "_miot-central._tcp.local", 1.5
        )
        elapsed = time.monotonic() - t0
        assert pkts and elapsed < 0.6
    finally:
        tr_srv.close()

    # no_hub backoff grows up to 600s and resets on notify_cert_changed()
    pki = Pki()
    t = CentralMipsTransport(
        EventBus(),
        {"rediscover_interval": 30.0},
        cert_provider=StaticCertProvider(pki.client_bundle()),
    )
    delays = [t._no_hub_backoff.next() for _ in range(8)]
    assert delays[0] <= 36.0
    assert any(d >= 480.0 for d in delays)
    assert max(delays) <= 720.0  # 600s +/- 20% spread
    t.notify_cert_changed()
    assert t._no_hub_backoff.attempt == 0

    # ssh IPQoS=lowdelay
    argv = _base_ssh_argv(CentralSshConfig(enabled=True, host="10.0.0.2").validated())
    assert "IPQoS=lowdelay" in argv

    # protocol _unpack_payload_bytes returns raw bytes
    raw_frame = cm_proto.pack_frame(42, '{"ok":true}', ret_topic="cid/reply")
    mid, payload_b = cm_proto._unpack_payload_bytes(raw_frame) or (0, None)
    assert mid == 42 and payload_b == b'{"ok":true}'
    assert cm_proto.decode_reply(raw_frame) == (42, {"ok": True})
    del FakeHub


# ---------------------------------------------- gateway_root + xiaomihub + jsonwire
async def test_gateway_root_o1_can_reach_and_catalog_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    grp = DeviceInfo(did="group.77", model="mijia.light.group3", protocol="mesh_group")
    dev = DeviceInfo(did="10001", model="yeelink.light.mesh1", protocol="mesh", extra={"group_did": "group.77"})
    gw = GatewayRootTransport(
        EventBus(),
        GatewayRootConfig(devices=[grp, dev]),
    )
    gw.bridge.connected = True
    # Ensure mesh_group_members_for is NOT scanned on can_reach()
    monkeypatch.setattr(
        gw.bridge,
        "mesh_group_members_for",
        lambda _did: (_ for _ in ()).throw(AssertionError("should be O(1)")),
    )
    assert gw.can_reach("group.77") is True

    # catalog caches + bool vs int typed cache safety
    assert gw_catalog.lumi_key("4.1.85") == (gw_catalog.LUMI_SIID_BASE + 4 * 256 + 1, 85)
    assert gw_catalog.lumi_key.cache_info().maxsize == 512
    assert gw_catalog.parse_mi(1) is not None
    assert gw_catalog.parse_mi(True) is None
    assert gw_catalog.parse_mi.cache_info().maxsize == 512

    # xiaomihub _parse_prop_key cache + _last_good tried first in _find_and_connect
    assert xh_proto._parse_prop_key("s2_p1") == (2, 1)
    assert xh_proto._parse_prop_key.cache_info().maxsize == 512

    xh = XiaomiHubTransport(EventBus(), XhubConfig(http_ports=(18088,), mqtt_ports=(1883,)))
    good = Candidate("127.0.0.1", 1883)
    xh._last_good = good
    http_called = False

    async def no_http() -> Any:
        nonlocal http_called
        http_called = True
        return None

    async def ok_probe(cand: Candidate, *, defer_auth_state: bool = False) -> Any:
        assert cand == good
        return object(), xh._topics, [], lambda: None

    monkeypatch.setattr(xh, "_probe_hub_http", no_http)
    monkeypatch.setattr(xh, "_probe_candidate", ok_probe)
    monkeypatch.setattr(xh, "_activate_candidate", lambda *a: None)
    assert await xh._find_and_connect() is not None
    assert http_called is False


def test_jsonwire_orjson_allow_nan_and_no_double_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    loads_calls = 0
    stdlib_loads_calls = 0

    class _FakeOrjson:
        OPT_SORT_KEYS = 1

        @staticmethod
        def dumps(obj: Any, option: int = 0) -> bytes:
            return json.dumps(obj, separators=(",", ":"), sort_keys=bool(option)).encode("utf-8")

        @staticmethod
        def loads(data: Any) -> Any:
            nonlocal loads_calls
            loads_calls += 1
            if isinstance(data, (bytes, bytearray)):
                text = data.decode("utf-8")
            else:
                text = data
            if "NaN" in text or "Infinity" in text:
                raise ValueError("unexpected char")
            return json.loads(text)

    orig_stdlib = jsonwire._stdlib_loads

    def tracked_stdlib(text: str) -> Any:
        nonlocal stdlib_loads_calls
        stdlib_loads_calls += 1
        return orig_stdlib(text)

    monkeypatch.setattr(jsonwire, "_orjson", _FakeOrjson)
    monkeypatch.setattr(jsonwire, "_stdlib_loads", tracked_stdlib)

    assert jsonwire.dumps_bytes({"a": 1.5}, allow_nan=False) == b'{"a":1.5}'
    with pytest.raises(ValueError):
        jsonwire.dumps_bytes({"a": float("nan")}, allow_nan=False)
    with pytest.raises(ValueError):
        jsonwire.dumps_compact({"a": float("inf")}, allow_nan=False)

    # Malformed JSON with lossy=False must NOT double-parse with stdlib json
    assert jsonwire.loads_object(b"{bad", None, lossy=False) is None
    assert loads_calls == 1 and stdlib_loads_calls == 0


# ---------------------------------------------------------------- Hub + Router
async def test_hub_weak_origins_preserve_origin_empty_filter_and_sources_view() -> None:
    bus = EventBus()

    class _DummyOrigin:
        def is_device_confirmed_online(self, did: str) -> bool:
            return False

    class _NoopRouter:
        async def get_props(self, keys: Any) -> list[PropValue]:
            raise AssertionError("refresh_filter=[] must not call router")

        async def set_props(self, values: Any) -> list[PropValue]:
            return []

        async def call_action(self, call: Any) -> dict:
            return {}

    hub = Hub(bus, _NoopRouter())  # type: ignore[arg-type]
    orig = _DummyOrigin()
    hub.merge_devices(
        TransportKind.ESPHOME_MESH,
        [DeviceInfo(did="d1", model="m", online=True)],
        origin=orig,
    )
    assert len(hub._avail_origins) == 1
    del orig
    gc.collect()
    assert len(hub._avail_origins) == 0

    # sources_view returns read-only frozenset without copying on repeat calls
    sv1 = hub.sources_view("d1")
    sv2 = hub.sources_view("d1")
    assert sv1 == frozenset({TransportKind.ESPHOME_MESH})
    assert sv1 is sv2
    assert not hasattr(sv1, "add")

    # _decode_pv_with_spec preserves origin
    prop = SpecProperty(siid=2, piid=1, urn=Urn.parse("urn:test:property:on:1"), format="bool", access=("read",))
    spec = DeviceSpec(
        urn=Urn.parse("urn:test:device:light:1"),
        description="t",
        services={2: SpecService(siid=2, urn=Urn.parse("urn:test:service:light:1"), properties={1: prop})},
    )
    pv_in = PropValue(PropKey("d1", 2, 1), 1, code=0, ts=10.0, source=TransportKind.MIIO_LAN, origin="orig-1")
    pv_out, val_out = _decode_pv_with_spec(spec, PropKey("d1", 2, 1), pv_in, 1)
    assert val_out is True and pv_out.value is True and pv_out.origin == "orig-1"

    # refresh_filter returning [] skips router.get_props
    hub.set_spec("d1", spec)
    hub.refresh_filter = lambda _did, _keys: []
    assert await hub.refresh("d1") == []


async def test_router_multi_did_batching_esphome_blt_no_hedge_and_has_recent_push() -> None:
    class _FakeT(Transport):
        def __init__(self, bus: EventBus, kind: TransportKind, *, batch: bool = False, delay: float = 0.0) -> None:
            self.kind = kind
            super().__init__(bus)
            self.multi_device_batch = batch
            self.delay = delay
            self.get_calls: list[list[PropKey]] = []
            self.fail_batch = False

        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

        async def list_devices(self) -> list[DeviceInfo]:
            return []

        def can_reach(self, did: str) -> bool:
            return True

        async def get_props(self, keys: Any) -> list[PropValue]:
            ks = list(keys)
            self.get_calls.append(ks)
            if self.delay > 0:
                await asyncio.sleep(self.delay)
            if self.fail_batch and len({k.did for k in ks}) > 1:
                raise TransportError("batch failed")
            return [PropValue(key=k, value=7, code=0, source=self.kind) for k in ks]

        async def set_props(self, values: Any) -> list[PropValue]:
            return []

        async def call_action(self, call: Any) -> dict:
            return {"code": 0}

    bus = EventBus()
    primary = _FakeT(bus, TransportKind.CLOUD_HTTP, batch=True)
    router = TransportRouter([primary], bus, config=RouterConfig(explore_every=0))

    res = await router.get_props([PropKey("d1", 2, 1), PropKey("d2", 2, 1)])
    assert len(primary.get_calls) == 1
    assert [r.value for r in res] == [7, 7]

    # Per-DID fallback on batch failure
    primary.get_calls.clear()
    primary.fail_batch = True
    res2 = await router.get_props([PropKey("d1", 2, 1), PropKey("d2", 2, 1)])
    assert len(primary.get_calls) == 3  # 1 failed batch + 2 per-DID fallbacks
    assert [r.value for r in res2] == [7, 7]

    # Disable 50ms read hedging for ESPHOME_MESH primary and blt.* DIDs
    mesh = _FakeT(bus, TransportKind.ESPHOME_MESH, delay=0.08)
    backup = _FakeT(bus, TransportKind.CLOUD_HTTP)
    r2 = TransportRouter(
        [mesh, backup],
        bus,
        config=RouterConfig(hedge_reads=True, hedge_to_cloud=True, hedge_default_delay=0.01, explore_every=0),
    )
    await r2.get_props([PropKey("m1", 2, 1)])
    assert len(mesh.get_calls) == 1 and len(backup.get_calls) == 0
    assert r2.explain("m1")["ops"]["read"]["paths"][0]["hedge_s"] is None

    fast_local = _FakeT(bus, TransportKind.MIIO_LAN, delay=0.08)
    r3 = TransportRouter(
        [fast_local, backup],
        bus,
        config=RouterConfig(hedge_reads=True, hedge_to_cloud=True, hedge_default_delay=0.01, explore_every=0),
    )
    await r3.get_props([PropKey("blt.abc", 2, 1)])
    assert len(fast_local.get_calls) == 1 and len(backup.get_calls) == 0

    # has_recent_push O(1) helper + dead helpers removed
    assert not hasattr(TransportRouter, "_eff_state")
    assert not hasattr(TransportRouter, "_is_push_source")
    assert r2.has_recent_push("d_push") is False
    bus.publish(busmod.PROP, PropValue(PropKey("d_push", 2, 1), 1, code=0, source=TransportKind.BLE))
    assert r2.has_recent_push("d_push") is True


def test_absorbed_mips_oversized_ret_topic_rejects_before_decode() -> None:
    import struct
    from unihome.transports.central_mips import protocol as mp

    bad_val = b"a" * (mp._MAX_RET_TOPIC_LEN + 2)
    raw = struct.pack("<IB", len(bad_val), mp.F_RET_TOPIC) + bad_val
    assert mp.unpack_frame(raw) is None

    ok_val = (b"topic/1" + b"\x00" * (mp._MAX_RET_TOPIC_LEN + 8))
    raw_ok = struct.pack("<IB", len(ok_val), mp.F_RET_TOPIC) + ok_val
    fr = mp.unpack_frame(raw_ok)
    assert fr is not None and fr.ret_topic == "topic/1"
