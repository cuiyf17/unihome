# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_io_hub_transports' == '__init__' else _il.import_module('.test_io_hub_transports', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _reset_caches() -> None:
    mqtt_mod._SYSTEM_TLS_FALLBACK.clear()
    mqtt_mod._PINNED_MTLS_FALLBACK.clear()
    hc_client_mod._NATIVE_WS_FALLBACK.clear()
@pytest.fixture(autouse=True)
async def _cleanup_io_hub():
    _reset_caches()
    await io_hub_mod.async_close_io_hub()
    yield
    await io_hub_mod.async_close_io_hub()
    _reset_caches()
def _make_self_signed_pem(cn: str = "test.local") -> tuple[bytes, bytes, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(cn), x509.DNSName("localhost")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    der = cert.public_bytes(serialization.Encoding.DER)
    return cert_pem, key_pem, hashlib.sha256(der).hexdigest().lower()
def _ctx_from_pem(cert_pem: bytes, key_pem: bytes, *, is_server: bool, verify_client: bool = False) -> ssl.SSLContext:
    import tempfile

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if is_server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    with tempfile.NamedTemporaryFile("wb", suffix=".pem", delete=True) as cf, tempfile.NamedTemporaryFile(
        "wb", suffix=".pem", delete=True
    ) as kf:
        cf.write(cert_pem)
        cf.flush()
        kf.write(key_pem)
        kf.flush()
        ctx.load_cert_chain(cf.name, kf.name)
        if verify_client:
            ctx.verify_mode = ssl.CERT_NONE
    if not is_server:
        ctx.verify_mode = ssl.CERT_NONE
    return ctx
async def _read_mqtt_pkt(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    return await read_packet(reader, 1_048_576)
class _DummyOAuth(OAuthClient):
    def __init__(self, endpoints: CloudEndpoints) -> None:
        self.endpoints = endpoints
        self.device_id = "ha.testdev"
        self.client_id = "123456"

    async def access_token(self, *, force_refresh: bool = False, failed_token: str | None = None) -> str:
        return "tok-test"
# ---------------------------------------------------------------------------
# 1. Lazy runtime & escape hatches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_lazy_runtime_and_escape_hatches(monkeypatch: pytest.MonkeyPatch) -> None:
    core = get_native_core()
    sb = core.OmniSwitchboard()
    assert sb.is_runtime_running() is False
    io_hub_mod.bind_switchboard(sb)
    try:
        assert io_hub_mod.io_hub_enabled() is True
        assert io_hub_mod.io_hub_enabled("mqtt") is True

        monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB_TRANSPORTS", "mqtt, ws ")
        assert io_hub_mod.io_hub_enabled("mqtt") is False
        assert io_hub_mod.io_hub_enabled("ws") is False
        assert io_hub_mod.io_hub_enabled("udp") is True
        assert io_hub_mod.io_hub_enabled("tcp") is True
        assert mqtt_mod.can_use_native_mqtt() is False

        monkeypatch.delenv("UNIHOME_DISABLE_IO_HUB_TRANSPORTS")
        monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB", "1")
        assert io_hub_mod.io_hub_enabled() is False
        assert io_hub_mod.io_hub_enabled("udp") is False
        assert io_hub_mod.get_io_hub() is None
        assert sb.is_runtime_running() is False

        monkeypatch.delenv("UNIHOME_DISABLE_IO_HUB")
        hub = io_hub_mod.get_io_hub()
        assert hub is not None
        assert sb.is_runtime_running() is False

        # Opening a loopback TCP listener lazily starts Tokio runtime
        accepted = asyncio.Event()
        writers: list[asyncio.StreamWriter] = []

        async def _accept_and_close(_r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            writers.append(w)
            accepted.set()
            w.close()
            with contextlib.suppress(Exception):
                await w.wait_closed()

        srv = await asyncio.start_server(_accept_and_close, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        try:
            cid = await hub.open_tcp("127.0.0.1", port, on_data=lambda b: None, on_closed=lambda r: None)
            assert sb.is_runtime_running() is True
            hub.close_tcp(cid)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(accepted.wait(), timeout=1.0)
        finally:
            for w in writers:
                w.close()
            srv.close()
            if hasattr(srv, "close_clients"):
                srv.close_clients()
            await asyncio.wait_for(srv.wait_closed(), timeout=5.0)
    finally:
        await io_hub_mod.async_close_io_hub(switchboard=sb)
        sb.shutdown()
# ---------------------------------------------------------------------------
# 2. MQTT: plain, PinnedMtls, SystemTls, prop-diff QoS1/2, presence, FIFO, PING
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mqtt_plain_roundtrip_fifo_and_keepalive_ping() -> None:
    received: list[tuple[str, bytes, int]] = []
    ack_timestamps: list[float] = []
    end_t1_ts: list[float] = []
    msg1_done = asyncio.Event()
    ack_done = asyncio.Event()
    order_log: list[str] = []
    ping_rtts: list[float] = []
    closed_fut: asyncio.Future[BaseException | None] = asyncio.get_running_loop().create_future()

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hdr, _body = await _read_mqtt_pkt(reader)
            assert hdr & 0xF0 == CONNECT
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()

            # Read SUBSCRIBE
            hdr, body = await _read_mqtt_pkt(reader)
            assert hdr & 0xF0 == SUBSCRIBE
            pid = struct.unpack(">H", body[:2])[0]
            writer.write(packet(SUBACK, struct.pack(">HB", pid, 1)))
            await writer.drain()

            # Push QoS 1 msg1 then QoS 0 msg2 back-to-back to verify strict FIFO + delayed PUBACK
            writer.write(build_publish("t/1", b"one", qos=1, packet_id=10))
            writer.write(build_publish("t/2", b"two", qos=0))
            await writer.drain()

            hdr_ack, body_ack = await _read_mqtt_pkt(reader)
            assert hdr_ack & 0xF0 == PUBACK
            assert struct.unpack(">H", body_ack[:2])[0] == 10
            ack_timestamps.append(time.monotonic())
            ack_done.set()

            # Wait for client PINGREQ (either manual ping() or keepalive)
            hdr_p, _ = await _read_mqtt_pkt(reader)
            if hdr_p & 0xF0 == PINGREQ:
                writer.write(packet(PINGRESP, b""))
                await writer.drain()

            # Read client DISCONNECT or wait briefly before timeout test
            with contextlib.suppress(Exception):
                await asyncio.wait_for(_read_mqtt_pkt(reader), timeout=0.4)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    srv = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    async def on_msg(msg: mqtt_mod.Publish) -> None:
        order_log.append(f"start:{msg.topic}")
        if msg.topic == "t/1":
            await asyncio.sleep(0.06)
            msg1_done.set()
        received.append((msg.topic, msg.payload, msg.qos))
        order_log.append(f"end:{msg.topic}")
        if msg.topic == "t/1":
            end_t1_ts.append(time.monotonic())

    sess = MqttSession(
        "c1",
        keepalive=2,
        ping_tick=0.5,
        on_message=on_msg,
        on_ping=lambda rtt: ping_rtts.append(rtt),
        on_close=lambda exc: closed_fut.done() or closed_fut.set_result(exc),
    )
    try:
        await sess.open("127.0.0.1", port, timeout=3.0)
        assert sess._native_cid is not None
        assert sess._ping_task is None  # Keepalive runs in Rust
        codes = await sess.subscribe([("t/#", 1)])
        assert codes == [1]

        await asyncio.wait_for(msg1_done.wait(), timeout=2.0)
        await asyncio.wait_for(ack_done.wait(), timeout=2.0)
        for _ in range(20):
            if len(received) == 2:
                break
            await asyncio.sleep(0.01)
        assert received == [("t/1", b"one", 1), ("t/2", b"two", 0)]
        assert order_log == ["start:t/1", "end:t/1", "start:t/2", "end:t/2"]
        assert ack_timestamps and end_t1_ts and ack_timestamps[0] >= end_t1_ts[0]

        rtt = await sess.ping(timeout=2.0)
        assert rtt >= 0.0
        assert sess.ping_rtt_ms is not None
        assert ping_rtts

        await sess.close(send_disconnect=True)
    finally:
        await sess.close(send_disconnect=False)
        srv.close()
        await srv.wait_closed()
@pytest.mark.asyncio
async def test_mqtt_keepalive_timeout_propagates_close() -> None:
    async def silent_broker(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await _read_mqtt_pkt(reader)
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()
            await asyncio.sleep(2.5)
        finally:
            writer.close()

    srv = await asyncio.start_server(silent_broker, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    closed_fut: asyncio.Future[BaseException | None] = asyncio.get_running_loop().create_future()
    sess = MqttSession(
        "c-timeout",
        keepalive=1,
        ping_tick=0.1,
        dead_after=0.3,
        on_close=lambda exc: closed_fut.done() or closed_fut.set_result(exc),
    )
    try:
        await sess.open("127.0.0.1", port, timeout=2.0)
        exc = await asyncio.wait_for(closed_fut, timeout=2.5)
        assert isinstance(exc, MqttError)
        assert "timeout" in str(exc).lower()
    finally:
        await sess.close(send_disconnect=False)
        srv.close()
        await srv.wait_closed()
@pytest.mark.asyncio
async def test_mqtt_pinned_mtls_and_pin_mismatch_and_fallback() -> None:
    srv_cert, srv_key, srv_pin = _make_self_signed_pem("hub.local")
    cli_cert, cli_key, _ = _make_self_signed_pem("client.local")
    other_cert, other_key, wrong_pin = _make_self_signed_pem("other.local")
    assert srv_pin != wrong_pin
    srv_ctx = _ctx_from_pem(srv_cert, srv_key, is_server=True, verify_client=True)
    cli_ctx = _ctx_from_pem(cli_cert, cli_key, is_server=False)

    async def tls_mqtt_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hdr, _ = await _read_mqtt_pkt(reader)
            assert hdr & 0xF0 == CONNECT
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(_read_mqtt_pkt(reader), timeout=0.5)
        finally:
            writer.close()

    srv = await asyncio.start_server(tls_mqtt_server, "127.0.0.1", 0, ssl=srv_ctx)
    port = srv.sockets[0].getsockname()[1]
    try:
        # 1. Happy path in Rust PinnedMtls
        c_ok = mips_mqtt_mod.MqttClient("cid-ok")
        await c_ok.connect(
            "127.0.0.1",
            port,
            ssl_ctx=cli_ctx,
            expected_peer_sha256={srv_pin},
            native_tls="pinned_mtls",
            native_cert_pem=cli_cert,
            native_key_pem=cli_key,
        )
        assert c_ok._s._native_cid is not None
        assert not mqtt_mod._PINNED_MTLS_FALLBACK
        await c_ok.disconnect()

        # 2. Pin mismatch -> immediate MqttError(auth=False) + SSLCertVerificationError, NO fallback
        c_bad = mips_mqtt_mod.MqttClient("cid-bad")
        with pytest.raises(mips_mqtt_mod.MqttError) as exc_info:
            await c_bad.connect(
                "127.0.0.1",
                port,
                ssl_ctx=cli_ctx,
                expected_peer_sha256={wrong_pin},
                native_tls="pinned_mtls",
                native_cert_pem=cli_cert,
                native_key_pem=cli_key,
            )
        assert exc_info.value.auth is False
        assert isinstance(exc_info.value.__cause__, ssl.SSLCertVerificationError)
        assert not mqtt_mod._PINNED_MTLS_FALLBACK

        # 3. Non-pin TLS error or pre-CONNACK disconnect -> falls back once to OpenSSL (auth=False), caches
        async def eof_before_connack(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(_read_mqtt_pkt(reader), timeout=0.3)
            writer.close()

        eof_srv = await asyncio.start_server(eof_before_connack, "127.0.0.1", 0, ssl=srv_ctx)
        eof_port = eof_srv.sockets[0].getsockname()[1]
        try:
            # Test non-pin error with corrupt key_pem on native but valid ssl_ctx fallback
            c_fb = mips_mqtt_mod.MqttClient("cid-fb")
            await c_fb.connect(
                "127.0.0.1",
                port,
                ssl_ctx=cli_ctx,
                expected_peer_sha256={srv_pin},
                native_tls="pinned_mtls",
                native_cert_pem=cli_cert,
                native_key_pem=b"NOT-A-VALID-KEY",
            )
            assert c_fb._s._native_cid is None
            assert c_fb.connected
            cert_hash = hashlib.sha256(cli_cert).hexdigest()
            assert ("127.0.0.1", port, cert_hash) in mqtt_mod._PINNED_MTLS_FALLBACK
            await c_fb.disconnect()

            # Pre-CONNACK close -> OpenSSL also fails with IncompleteReadError, must NOT trigger auth on first Rust drop alone
            c_drop = mips_mqtt_mod.MqttClient("cid-drop")
            with pytest.raises(mips_mqtt_mod.MqttError):
                await c_drop.connect(
                    "127.0.0.1",
                    eof_port,
                    ssl_ctx=cli_ctx,
                    expected_peer_sha256={srv_pin},
                    native_tls="pinned_mtls",
                    native_cert_pem=other_cert,
                    native_key_pem=other_key,
                )
        finally:
            eof_srv.close()
            await eof_srv.wait_closed()
    finally:
        srv.close()
        await srv.wait_closed()
@pytest.mark.asyncio
async def test_mqtt_system_tls_fallback_and_tcp_no_cache() -> None:
    srv_cert, srv_key, _ = _make_self_signed_pem("localhost")
    srv_ctx = _ctx_from_pem(srv_cert, srv_key, is_server=True)
    cli_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cli_ctx.check_hostname = False
    cli_ctx.verify_mode = ssl.CERT_NONE

    async def tls_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await _read_mqtt_pkt(reader)
            writer.write(packet(CONNACK, b"\x00\x00"))
            await writer.drain()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(_read_mqtt_pkt(reader), timeout=0.5)
        finally:
            writer.close()

    srv = await asyncio.start_server(tls_server, "127.0.0.1", 0, ssl=srv_ctx)
    port = srv.sockets[0].getsockname()[1]
    try:
        # Self-signed server fails Rust SystemTls ("tls: ...") -> falls back using ssl_factory -> succeeds & caches
        sess = MqttSession("sys-fb")
        await sess.open(
            "127.0.0.1",
            port,
            native_tls="system",
            ssl_factory=lambda: asyncio.sleep(0, result=cli_ctx),
        )
        assert sess.connected and sess._native_cid is None
        assert ("127.0.0.1", port) in mqtt_mod._SYSTEM_TLS_FALLBACK
        await sess.close(send_disconnect=False)

        # TCP connection refused must NOT trigger fallback or populate cache
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
        sock.close()
        calls = 0

        async def _never_called() -> ssl.SSLContext:
            nonlocal calls
            calls += 1
            return cli_ctx

        sess_refused = MqttSession("sys-refused")
        with pytest.raises(OSError):
            await sess_refused.open(
                "127.0.0.1",
                closed_port,
                native_tls="system",
                ssl_factory=_never_called,
                timeout=1.5,
            )
        assert calls == 0
        assert ("127.0.0.1", closed_port) not in mqtt_mod._SYSTEM_TLS_FALLBACK
    finally:
        srv.close()
        await srv.wait_closed()
@pytest.mark.asyncio
async def test_mqtt_rust_prop_diff_qos1_qos2_presence_debug_and_invalidate(
    caplog: pytest.LogCaptureFixture,
) -> None:
    acks_seen: list[tuple[int, int]] = []
    srv_writer_box: list[asyncio.StreamWriter] = []
    ready_to_push = asyncio.Event()

    async def broker(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        srv_writer_box.append(writer)
        try:
            await _read_mqtt_pkt(reader)
            writer.write(packet(CONNACK, b"\x00\x00\x00"))
            await writer.drain()
            hdr, body = await _read_mqtt_pkt(reader)
            if hdr & 0xF0 == SUBSCRIBE:
                pid = struct.unpack(">H", body[:2])[0]
                writer.write(packet(SUBACK, struct.pack(">HBB", pid, 0, 1)))
                await writer.drain()
            ready_to_push.set()
            while True:
                pkt = await _read_mqtt_pkt(reader)
                h, b = pkt
                kind = h & 0xF0
                if kind == DISCONNECT:
                    break
                if kind in (PUBACK, PUBREC, PUBREL, PUBCOMP) and len(b) >= 2:
                    pid = struct.unpack(">H", b[:2])[0]
                    acks_seen.append((kind, pid))
                    if kind == PUBREC:
                        writer.write(build_ack(PUBREL, pid))
                        await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    srv = await asyncio.start_server(broker, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    bus = EventBus()
    ep = CloudEndpoints(
        region="cn",
        account_base="https://account.xiaomi.com",
        legacy_api_base="https://api.io.mi.com",
        oauth_api_base="https://openapp.io.mi.com",
        mqtt_host="127.0.0.1",
        mqtt_port=port,
        mqtt_tls=False,
    )
    tr = CloudMqttTransport(bus, _DummyOAuth(ep), endpoints=ep, initial_dids=["d.light", "d.pres", "d.unk"])
    received_props: list[tuple[str, int, int, Any]] = []
    unsub = bus.subscribe("prop", lambda pv: received_props.append((pv.key.did, pv.key.siid, pv.key.piid, pv.value)))
    try:
        tr._device_models["d.light"] = "yeelink.light.color1"
        tr._device_models["d.pres"] = "linp.sensor_occupy.hb01"
        await tr.start()
        await asyncio.wait_for(ready_to_push.wait(), timeout=2.0)
        assert tr.client.session is not None and tr.client.session._native_cid is not None
        tr._sync_native_prop_diff()

        w = srv_writer_box[0]
        # 1. d.light: first publish delivered (QoS 1 pid=1), duplicate QoS 1 pid=2 and QoS 2 pid=3 dropped & auto-ACKed in Rust!
        p = json.dumps({"params": [{"did": "d.light", "siid": 2, "piid": 1, "value": True}]}).encode()
        w.write(build_publish("device/d.light/up/properties_changed", p, qos=1, packet_id=1, version=5))
        w.write(build_publish("device/d.light/up/properties_changed", p, qos=1, packet_id=2, version=5))
        w.write(build_publish("device/d.light/up/properties_changed", p, qos=2, packet_id=3, version=5))
        await w.drain()
        for _ in range(40):
            if (PUBCOMP, 3) in acks_seen and len(received_props) >= 1:
                break
            await asyncio.sleep(0.02)
        assert received_props == [("d.light", 2, 1, True)]
        assert (PUBACK, 1) in acks_seen
        assert (PUBACK, 2) in acks_seen
        assert (PUBREC, 3) in acks_seen and (PUBCOMP, 3) in acks_seen
        hub = io_hub_mod.get_io_hub()
        assert hub is not None and hub.metrics()["state_dropped_dedup"] >= 2

        # 2. Presence model + unknown model NEVER deduped in Rust (state_dropped_dedup stays unchanged)
        pp = json.dumps({"params": [{"did": "d.pres", "siid": 2, "piid": 1, "value": 1}]}).encode()
        up = json.dumps({"params": [{"did": "d.unk", "siid": 2, "piid": 1, "value": 5}]}).encode()
        drops_before_pres = hub.metrics()["state_dropped_dedup"]
        w.write(build_publish("device/d.pres/up/properties_changed", pp, qos=0, version=5))
        w.write(build_publish("device/d.pres/up/properties_changed", pp, qos=0, version=5))
        w.write(build_publish("device/d.unk/up/properties_changed", up, qos=0, version=5))
        w.write(build_publish("device/d.unk/up/properties_changed", up, qos=0, version=5))
        await w.drain()
        for _ in range(30):
            if len(received_props) >= 4:
                break
            await asyncio.sleep(0.02)
        assert received_props.count(("d.pres", 2, 1, 1)) == 2
        assert ("d.unk", 2, 1, 5) in received_props
        assert hub.metrics()["state_dropped_dedup"] == drops_before_pres

        # 3. Synchronous invalidate_prop re-admits next identical scalar publish for d.light
        bus.publish("prop", PropValue(PropKey("d.light", 2, 1), True, source=None))
        w.write(build_publish("device/d.light/up/properties_changed", p, qos=1, packet_id=4, version=5))
        await w.drain()
        for _ in range(30):
            if received_props.count(("d.light", 2, 1, True)) >= 2:
                break
            await asyncio.sleep(0.02)
        assert received_props.count(("d.light", 2, 1, True)) == 2

        # 4. DEBUG logging sets mode="off" (no Rust dedup drops when debug is enabled)
        with caplog.at_level(logging.DEBUG, logger="unihome.transports.cloud.mqtt_transport"):
            tr._sync_native_prop_diff()
            drops_before = hub.metrics()["state_dropped_dedup"]
            w.write(build_publish("device/d.light/up/properties_changed", p, qos=0, version=5))
            await w.drain()
            await asyncio.sleep(0.05)
            assert hub.metrics()["state_dropped_dedup"] == drops_before
    finally:
        unsub()
        await tr.stop()
        srv.close()
        await srv.wait_closed()
@pytest.mark.asyncio
async def test_io_hub_priority_queue_ctrl_before_ble_storm() -> None:
    hub = io_hub_mod.get_io_hub()
    assert hub is not None
    # Verify ctrl queue is serviced even while BLE frames arrive concurrently
    async def simple_tcp(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            data = await reader.read(64)
            writer.write(data)
            await writer.drain()
            await asyncio.sleep(0.1)
        writer.close()

    srv = await asyncio.start_server(simple_tcp, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    rx_data: list[bytes] = []
    got = asyncio.Event()
    cid = await hub.open_tcp(
        "127.0.0.1",
        port,
        on_data=lambda b: (rx_data.append(b), got.set()),
        on_closed=lambda r: None,
    )
    try:
        # Inject untracked BLE packets into native ingest while sending TCP control ping
        hub.set_allow_discovery_ads(True)
        for i in range(100):
            hub.ingest_external_ble(999, 0x112233440000 + i, -60, b"\x02\x01\x06\x05\x16\x95\xfe\x00\x00")
        hub.send_tcp(cid, b"CTRL_PING")
        await asyncio.wait_for(got.wait(), timeout=1.5)
        assert rx_data == [b"CTRL_PING"]
    finally:
        hub.close_tcp(cid)
        srv.close()
        await srv.wait_closed()
