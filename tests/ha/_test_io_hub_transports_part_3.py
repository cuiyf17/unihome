# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_io_hub_transports' == '__init__' else _il.import_module('.test_io_hub_transports', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# Round 5 regression tests: R5-01, R5-02, R5-09, R5-10/11
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r5_01_release_switchboard_keeps_active_sessions_and_close_notifies_all() -> None:
    sb = get_native_core().OmniSwitchboard(1500)
    io_hub_mod.bind_switchboard(sb)
    closed_events: list[tuple[str, str]] = []

    async def tcp_srv_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while await reader.read(1024):
                pass
        finally:
            writer.close()

    async def mqtt_srv_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hdr, _ = await _read_mqtt_pkt(reader)
            assert hdr & 0xF0 == CONNECT
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()
            while True:
                pkt = await _read_mqtt_pkt(reader)
                if pkt[0] & 0xF0 == DISCONNECT:
                    break
        except Exception:
            pass
        finally:
            writer.close()

    class _UdpEcho(asyncio.DatagramProtocol):
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            self.tr = transport

        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            self.tr.sendto(data, addr)

    loop = asyncio.get_running_loop()
    tcp_srv = await asyncio.start_server(tcp_srv_handler, "127.0.0.1", 0)
    mqtt_srv = await asyncio.start_server(mqtt_srv_handler, "127.0.0.1", 0)
    udp_tr, _ = await loop.create_datagram_endpoint(_UdpEcho, local_addr=("127.0.0.1", 0))
    tcp_port = tcp_srv.sockets[0].getsockname()[1]
    mqtt_port = mqtt_srv.sockets[0].getsockname()[1]
    udp_port = udp_tr.get_extra_info("sockname")[1]

    zh_udp = ZhongHongUdpClient(
        ZhongHongConfig(host="127.0.0.1", port=udp_port, poll_interval=5.0),
        on_frame=lambda _f: None,
    )
    zh_udp._native_done_fut = loop.create_future()
    mqtt_sess = MqttSession("r5-01-mqtt", version=4, keepalive=0)
    try:
        hub = io_hub_mod.get_io_hub()
        assert hub is not None
        assert hub._switchboard is sb

        await hub.open_tcp(
            "127.0.0.1",
            tcp_port,
            on_data=lambda _b: None,
            on_closed=lambda r: closed_events.append(("tcp", r)),
        )
        udp_sid = hub.open_udp(
            "127.0.0.1",
            udp_port,
            on_datagram=lambda _b: None,
            on_closed=zh_udp._on_native_closed,
        )
        zh_udp._native_hub = hub
        zh_udp._native_sock_id = udp_sid
        await mqtt_sess.open("127.0.0.1", mqtt_port, timeout=2.0)
        assert mqtt_sess._native_cid is not None

        # Releasing the switchboard while sessions are active transfers ownership and keeps hub alive.
        should_shutdown = await io_hub_mod.async_release_switchboard(sb)
        assert should_shutdown is False
        assert io_hub_mod._singleton is hub
        assert hub._owned_switchboard is sb
        assert not hub._closed
        assert closed_events == []
        assert not zh_udp._native_done_fut.done()
        assert mqtt_sess.connected

        # Closing the hub explicitly notifies all active sessions and resolves _native_done_fut.
        await io_hub_mod.async_close_io_hub()
        assert ("tcp", "io_hub closed") in closed_events
        assert zh_udp._native_done_fut.done()
        assert isinstance(zh_udp._native_done_fut.exception(), ConnectionResetError)
        assert not mqtt_sess.connected
    finally:
        await mqtt_sess.close(send_disconnect=False)
        await io_hub_mod.async_close_io_hub(switchboard=sb)
        tcp_srv.close()
        mqtt_srv.close()
        udp_tr.close()
        if hasattr(tcp_srv, "close_clients"):
            tcp_srv.close_clients()
        if hasattr(mqtt_srv, "close_clients"):
            mqtt_srv.close_clients()
        await asyncio.wait_for(tcp_srv.wait_closed(), timeout=5.0)
        await asyncio.wait_for(mqtt_srv.wait_closed(), timeout=5.0)
