# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_io_hub_transports' == '__init__' else _il.import_module('.test_io_hub_transports', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# 3. ZhongHong UDP & TCP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_zhonghong_udp_native_poll_dedup_expect_reply_and_timeout() -> None:
    same_status = zh_proto.build(
        0,
        zh_proto.FN_STATUS,
        zh_proto.ST_ALL,
        1,
        bytes([0, 1, 0, 26, 2, 4, 24, 0, 0, 0]),  # unit (0,1) OFF, 10 bytes
    )
    bus_reply = zh_proto.build(0, zh_proto.FN_STATUS, zh_proto.ST_BUS, 1, bytes([0, 1, 1]))
    uid_frame = b"ZH_TEST_GW_UID01"  # 16 bytes -> gateway_uid
    cmd_echo = zh_proto.command(0, zh_proto.FN_POWER, 1, 0, 1)
    loop = asyncio.get_running_loop()

    class _FakeZhUdpServer(asyncio.DatagramProtocol):
        def __init__(self) -> None:
            self.transport: asyncio.DatagramTransport | None = None
            self.stop_polls = False
            self.rx_count = 0

        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            self.transport = transport  # type: ignore[assignment]

        def datagram_received(self, data: bytes, addr: Any) -> None:
            self.rx_count += 1
            assert self.transport is not None
            if data.startswith(b"\xb0"):
                self.transport.sendto(uid_frame, addr)
            elif len(data) == 7 and data[1] == zh_proto.FN_POWER:
                self.transport.sendto(cmd_echo, addr)
            elif len(data) >= 3 and data[1] == zh_proto.FN_STATUS and data[2] == zh_proto.ST_BUS:
                if not self.stop_polls:
                    self.transport.sendto(bus_reply, addr)
            elif not self.stop_polls:
                self.transport.sendto(same_status, addr)

    srv_tr, proto = await loop.create_datagram_endpoint(_FakeZhUdpServer, local_addr=("127.0.0.1", 0))
    port = srv_tr.get_extra_info("sockname")[1]
    frames: list[zh_proto.Frame] = []
    states: list[tuple[bool, str]] = []
    cfg = ZhongHongConfig(
        host="127.0.0.1",
        port=port,
        gateway_addr=0,
        transport="udp",
        poll_interval=0.01,
        probe_timeout=0.08,
        max_probe_failures=2,
        backoff_min=0.05,
        backoff_max=0.1,
    )
    cli = ZhongHongUdpClient(cfg, on_frame=frames.append, on_state=lambda c, e: states.append((c, e)))
    try:
        await cli.start()
        for _ in range(80):
            if cli.connected and cli._idle_unchanged >= 6:
                break
            await asyncio.sleep(0.025)
        assert cli.connected and cli._native_sock_id is not None
        assert cli._idle_unchanged >= 6
        assert cli._last_native_poll_cfg is not None and cli._last_native_poll_cfg[0] is True

        # Wait until Rust drops at least one duplicate poll (first poll fills cache, second drops)
        hub = io_hub_mod.get_io_hub()
        assert hub is not None
        for _ in range(40):
            if hub.metrics()["state_dropped_dedup"] >= 1:
                break
            await asyncio.sleep(0.025)
        assert hub.metrics()["state_dropped_dedup"] >= 1
        frames_at_dedup = len(frames)
        await asyncio.sleep(0.25)
        assert len(frames) == frames_at_dedup

        # Explicit send_command sets expect_reply=True -> clears cache & receives echo twice even if identical
        await cli.send_command(zh_proto.FN_POWER, 1, 0, 1)
        await cli.send_command(zh_proto.FN_POWER, 1, 0, 1)
        assert sum(1 for f in frames if f.function == zh_proto.FN_POWER) >= 2

        # Stop answering polls -> Rust probe timeout triggers UdpClosed -> client transitions disconnected
        proto.stop_polls = True
        for _ in range(40):
            if not cli.connected:
                break
            await asyncio.sleep(0.025)
        assert any(not c for c, _ in states)
    finally:
        await cli.stop()
        srv_tr.close()
@pytest.mark.asyncio
async def test_zhonghong_tcp_native_reader_writer_roundtrip() -> None:
    status_all = zh_proto.build(
        0,
        zh_proto.FN_STATUS,
        zh_proto.ST_ALL,
        1,
        bytes([0, 1, 1, 26, 2, 4, 24, 0, 0, 0]),
    )
    bus_reply = zh_proto.build(0, zh_proto.FN_STATUS, zh_proto.ST_BUS, 1, bytes([0, 1, 1]))
    cmd_echo = zh_proto.command(0, zh_proto.FN_POWER, 0, 0, 1)

    async def zh_tcp_srv(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                pkt = await reader.read(64)
                if not pkt:
                    break
                if len(pkt) >= 3 and pkt[1] == zh_proto.FN_STATUS and pkt[2] == zh_proto.ST_BUS:
                    writer.write(bus_reply)
                elif len(pkt) >= 3 and pkt[1] == zh_proto.FN_STATUS and pkt[2] == zh_proto.ST_ALL:
                    writer.write(status_all)
                elif len(pkt) >= 3 and pkt[1] == zh_proto.FN_POWER:
                    writer.write(cmd_echo)
                await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    srv = await asyncio.start_server(zh_tcp_srv, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    frames: list[zh_proto.Frame] = []
    cfg = ZhongHongConfig(host="127.0.0.1", port=port, gateway_addr=0, transport="tcp", probe_interval=10.0)
    cli = ZhongHongClient(cfg, on_frame=frames.append)
    try:
        await cli.start()
        for _ in range(40):
            if cli.connected and frames:
                break
            await asyncio.sleep(0.025)
        assert cli.connected
        assert cli._writer is not None and cli._writer._cid is not None
        await cli.send_command(zh_proto.FN_POWER, 0, 0, 1)
        assert any(f.function == zh_proto.FN_POWER for f in frames)
    finally:
        await cli.stop()
        srv.close()
        await srv.wait_closed()
# ---------------------------------------------------------------------------
# 4. Home Connect WebSocket (plain + real OpenSSL TLS-PSK 0xCCAC/0xC037 + fallback)
# ---------------------------------------------------------------------------


def _run_hc_ws_protocol(ws_holder: dict[str, Any], *, wrong_on_check: bool = False):
    from aiohttp import web

    async def handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(autoping=True)
        await ws.prepare(request)
        ws_holder["ws"] = ws
        await ws.send_str(json.dumps({"sID": 42, "msgID": 100, "resource": "/ei/initialValues", "version": 2, "action": "NOTIFY", "data": [{"edMsgID": 1}]}))
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                obj = json.loads(msg.data)
                res = obj.get("resource")
                act = obj.get("action")
                mid = obj.get("msgID")
                if act == "RESPONSE":
                    continue
                if res == "/ci/services":
                    await ws.send_str(json.dumps({"sID": 42, "msgID": mid, "resource": res, "version": 1, "action": "RESPONSE", "code": 0, "data": [{"service": "ro", "version": 1}, {"service": "ci", "version": 3}]}))
                elif res == "/ro/allMandatoryValues":
                    await ws.send_str(json.dumps({"sID": 42, "msgID": mid, "resource": res, "version": 1, "action": "RESPONSE", "code": 0, "data": [{"uid": 512, "value": 1}]}))
        return ws

    return handler
@pytest.mark.asyncio
async def test_homeconnect_plain_ws_native_and_ping() -> None:
    from aiohttp import web

    holder: dict[str, Any] = {}
    app = web.Application()
    app.router.add_get("/homeconnect", _run_hc_ws_protocol(holder))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    psk_b64 = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    cfg = HomeConnectConfig(host="127.0.0.1", port=port, psk=psk_b64, tls=False, timeout=3.0)
    cli = HomeConnectLanClient(cfg)
    try:
        vals = await cli.connect()
        assert vals == [{"uid": 512, "value": 1}]
        assert cli._ws._cid is not None
        rtt = await cli.ping(timeout=2.0, warm_probe=False)
        assert rtt >= 0.0
    finally:
        await cli.close()
        await runner.cleanup()
@pytest.mark.asyncio
@pytest.mark.skipif(
    not hasattr(ssl.SSLContext, "set_psk_server_callback"),
    reason="SSLContext.set_psk_server_callback requires Python 3.13+",
)
async def test_homeconnect_tls_psk_loopback_ciphers_fallback_and_wrong_psk() -> None:
    from aiohttp import web

    psk_raw = b"0123456789abcdef0123456789abcdef"
    psk_b64 = base64.b64encode(psk_raw).decode()

    async def run_tls_psk_case(cipher: str, curve: str | None, *, expect_native: bool, server_psk: bytes) -> int:
        srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        srv_ctx.set_ciphers(cipher)
        if curve is not None and hasattr(srv_ctx, "set_ecdh_curve"):
            srv_ctx.set_ecdh_curve(curve)
        srv_ctx.set_psk_server_callback(lambda _id: server_psk)

        holder: dict[str, Any] = {}
        app = web.Application()
        app.router.add_get("/homeconnect", _run_hc_ws_protocol(holder))
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=srv_ctx)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        cfg = HomeConnectConfig(host="127.0.0.1", port=port, psk=psk_b64, tls=True, timeout=3.0)
        cli = HomeConnectLanClient(cfg)
        try:
            vals = await cli.connect()
            assert vals == [{"uid": 512, "value": 1}]
            if expect_native:
                assert cli._ws._cid is not None
                assert ("127.0.0.1", port) not in hc_client_mod._NATIVE_WS_FALLBACK
            else:
                assert not hasattr(cli._ws, "_cid") or cli._ws._cid is None
                assert ("127.0.0.1", port) in hc_client_mod._NATIVE_WS_FALLBACK
            return port
        finally:
            await cli.close()
            await runner.cleanup()

    ran_native = 0
    for cipher, curve in (
        ("ECDHE-PSK-CHACHA20-POLY1305", None),
        ("ECDHE-PSK-CHACHA20-POLY1305", "prime256v1"),
        ("ECDHE-PSK-AES128-CBC-SHA256", None),
    ):
        probe_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        probe_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        try:
            probe_ctx.set_ciphers(cipher)
        except ssl.SSLError:
            continue
        await run_tls_psk_case(cipher, curve, expect_native=True, server_psk=psk_raw)
        ran_native += 1
    assert ran_native >= 1

    # Unsupported cipher (PSK-AES256-CBC-SHA) -> falls back to aiohttp and caches (host, port)
    await run_tls_psk_case("PSK-AES256-CBC-SHA", None, expect_native=False, server_psk=psk_raw)

    # Wrong PSK -> raises HomeConnectAuthError and does NOT cache (host, port)
    import threading

    wrong_srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    wrong_srv_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    wrong_srv_ctx.set_ciphers("ECDHE-PSK-CHACHA20-POLY1305")
    wrong_srv_ctx.set_psk_server_callback(lambda _id: b"zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz")
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.bind(("127.0.0.1", 0))
    ls.listen(8)
    bad_port = ls.getsockname()[1]

    def _serve_wrong_psk() -> None:
        while True:
            try:
                conn, _ = ls.accept()
            except OSError:
                break
            try:
                with wrong_srv_ctx.wrap_socket(conn, server_side=True):
                    pass
            except Exception:
                pass
            finally:
                with contextlib.suppress(OSError):
                    conn.close()

    t_srv = threading.Thread(target=_serve_wrong_psk, daemon=True)
    t_srv.start()
    bad_cli = HomeConnectLanClient(HomeConnectConfig(host="127.0.0.1", port=bad_port, psk=psk_b64, tls=True, timeout=3.0))
    try:
        with pytest.raises(HomeConnectAuthError):
            await bad_cli.connect()
        assert ("127.0.0.1", bad_port) not in hc_client_mod._NATIVE_WS_FALLBACK
    finally:
        await bad_cli.close()
        with contextlib.suppress(OSError):
            ls.close()
        t_srv.join(timeout=1.0)
@pytest.mark.asyncio
async def test_central_mips_native_prop_diff_and_invalidate() -> None:
    bus = EventBus()
    cid = "mips-test-cid"
    received_props: list[tuple[str, int, int, Any]] = []
    unsub = bus.subscribe("prop", lambda pv: received_props.append((pv.key.did, pv.key.siid, pv.key.piid, pv.value)))
    srv_writer: list[asyncio.StreamWriter] = []
    sub_ready = asyncio.Event()

    dev_light = DeviceInfo(
        did="m.light",
        name="Light",
        model="yeelink.light.color1",
        mac="00:11:22:33:44:55",
        online=True,
        extra={"pushAvailable": True, "specV2Access": True},
    )
    dev_pres = DeviceInfo(
        did="m.pres",
        name="Pres",
        model="linp.sensor_occupy.hb01",
        mac="00:11:22:33:44:56",
        online=True,
        extra={"pushAvailable": True, "specV2Access": True},
    )
    dev_list_resp = {
        "devList": [
            {"did": "m.light", "name": "Light", "model": "yeelink.light.color1", "mac": "00:11:22:33:44:55", "online": True, "pushAvailable": True, "specV2Access": True},
            {"did": "m.pres", "name": "Pres", "model": "linp.sensor_occupy.hb01", "mac": "00:11:22:33:44:56", "online": True, "pushAvailable": True, "specV2Access": True},
        ]
    }

    acks_seen: list[tuple[int, int]] = []

    async def mips_broker(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        srv_writer.append(writer)
        try:
            await _read_mqtt_pkt(reader)
            writer.write(packet(CONNACK, b"\x00\x00\x00"))
            await writer.drain()
            while True:
                hdr, body = await _read_mqtt_pkt(reader)
                kind = hdr & 0xF0
                if kind == DISCONNECT:
                    break
                if kind == SUBSCRIBE:
                    pid = struct.unpack(">H", body[:2])[0]
                    writer.write(packet(SUBACK, struct.pack(">HB", pid, 0) + b"\x02" * 6))
                    await writer.drain()
                    sub_ready.set()
                elif kind == PINGREQ:
                    writer.write(packet(PINGRESP, b""))
                    await writer.drain()
                elif kind == (3 << 4):
                    msg = mqtt_mod.parse_publish(hdr, body, version=5)
                    if msg.qos == 2 and msg.packet_id is not None:
                        writer.write(build_ack(PUBREC, msg.packet_id))
                        await writer.drain()
                    elif msg.qos == 1 and msg.packet_id is not None:
                        writer.write(build_ack(PUBACK, msg.packet_id))
                        await writer.drain()
                    if msg.topic == mips_proto.request_topic(mips_proto.M_DEVLIST):
                        req_obj = json.loads(msg.payload)
                        rep = json.dumps({"id": req_obj["id"], "result": dev_list_resp}).encode()
                        writer.write(build_publish(mips_proto.reply_topic(cid), rep, qos=0, version=5))
                        await writer.drain()
                elif kind in (PUBACK, PUBREC, PUBCOMP):
                    if len(body) >= 2:
                        acks_seen.append((kind, struct.unpack(">H", body[:2])[0]))
                elif kind == PUBREL:
                    pid = struct.unpack(">H", body[:2])[0]
                    acks_seen.append((kind, pid))
                    writer.write(build_ack(PUBCOMP, pid))
                    await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    srv = await asyncio.start_server(mips_broker, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    class _NoCert:
        generation = 1

    tr = CentralMipsTransport(
        bus,
        CentralMipsConfig(host="127.0.0.1", port=port, client_id=cid, connect_timeout=3.0, ssh=None),
        cert_provider=_NoCert(),  # type: ignore[arg-type]
    )
    # Connect plaintext on loopback (simulate local_bus/lan_direct without SSH)
    tr._devices = {"m.light": dev_light, "m.pres": dev_pres}
    client = mips_mqtt_mod.MqttClient(cid, keepalive=30, on_message=tr._on_message, version=5)
    try:
        await client.connect("127.0.0.1", port, ssl_ctx=None, timeout=3.0)
        tr._mqtt = client
        tr.state = "connected"
        assert client._s._native_cid is not None
        tr._sync_native_prop_diff()

        w = srv_writer[0]
        hub = io_hub_mod.get_io_hub()
        assert hub is not None
        notify_topic = f"{cid}/appMsg/notify/iot/m.light/property/2.1"
        pres_topic = f"{cid}/appMsg/notify/iot/m.pres/property/2.1"
        pl = mips_proto.pack_frame(
            0, json.dumps({"did": "m.light", "siid": 2, "piid": 1, "value": False, "code": 0}), sender=None
        )
        pp = mips_proto.pack_frame(
            0, json.dumps({"did": "m.pres", "siid": 2, "piid": 1, "value": 1, "code": 0}), sender=None
        )
        w.write(build_publish(notify_topic, pl, qos=2, packet_id=11, version=5))
        w.write(build_publish(notify_topic, pl, qos=2, packet_id=12, version=5))
        w.write(build_publish(pres_topic, pp, qos=0, version=5))
        w.write(build_publish(pres_topic, pp, qos=0, version=5))
        await w.drain()
        for _ in range(40):
            if (
                received_props.count(("m.pres", 2, 1, 1)) >= 2
                and (PUBREC, 12) in acks_seen
                and hub.metrics()["state_dropped_dedup"] >= 1
            ):
                break
            await asyncio.sleep(0.02)
        assert received_props.count(("m.light", 2, 1, False)) == 1
        assert received_props.count(("m.pres", 2, 1, 1)) == 2
        assert (PUBREC, 11) in acks_seen and (PUBREC, 12) in acks_seen
        assert hub.metrics()["state_dropped_dedup"] >= 1

        # Invalidate synchronously via bus PROP -> next identical publish re-emits
        bus.publish("prop", PropValue(PropKey("m.light", 2, 1), False, source=None))
        w.write(build_publish(notify_topic, pl, qos=2, packet_id=13, version=5))
        await w.drain()
        for _ in range(40):
            if received_props.count(("m.light", 2, 1, False)) >= 2:
                break
            await asyncio.sleep(0.02)
        assert received_props.count(("m.light", 2, 1, False)) == 2
    finally:
        unsub()
        await tr.stop()
        srv.close()
        await srv.wait_closed()
def _open_fd_set(limit: int = 4096) -> set[int]:
    fds: set[int] = set()
    for fd in range(limit):
        try:
            os.fstat(fd)
        except OSError:
            continue
        fds.add(fd)
    return fds
@pytest.mark.skipif(sys.platform == "win32", reason="Unix fstat FD sweep")
@pytest.mark.asyncio
async def test_native_mqtt_repeated_open_close_leaks_zero_fds() -> None:
    import unihome.net.io_hub as io_hub_mod
    from unihome.net.mqtt import MqttSession

    await io_hub_mod.async_close_io_hub()
    before_hub = _open_fd_set()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await _read_mqtt_pkt(reader)
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()
            while True:
                pkt = await _read_mqtt_pkt(reader)
                if (pkt[0] & 0xF0) == DISCONNECT:
                    break
        except Exception:
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    try:
        # Warm up singleton AsyncIoHub + Tokio reactor once
        warm = MqttSession("warm", version=4, keepalive=0)
        await warm.open("127.0.0.1", port, timeout=2.0)
        assert warm._native_cid is not None
        await warm.close()
        await asyncio.sleep(0.05)
        after_warmup = _open_fd_set()

        for i in range(20):
            s = MqttSession(f"cycle-{i}", version=4, keepalive=0)
            await s.open("127.0.0.1", port, timeout=2.0)
            assert s._native_cid is not None
            await s.close()

        # Poll up to 1.0s for any asynchronous socket close / server detach
        leaked: set[int] = set()
        for _ in range(50):
            cur = _open_fd_set()
            leaked = cur - after_warmup
            if not leaked:
                break
            await asyncio.sleep(0.02)
        assert not leaked, f"FD leak after 20 native MQTT open/close cycles: {sorted(leaked)}"
    finally:
        srv.close()
        await srv.wait_closed()
        await io_hub_mod.async_close_io_hub()

    closed_leak: set[int] = set()
    for _ in range(50):
        cur = _open_fd_set()
        closed_leak = cur - before_hub
        if not closed_leak:
            break
        await asyncio.sleep(0.02)
    assert not closed_leak, f"FD leak after async_close_io_hub(): {sorted(closed_leak)}"
