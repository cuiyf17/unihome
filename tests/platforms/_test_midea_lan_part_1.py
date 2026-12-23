# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_midea_lan' == '__init__' else _il.import_module('.test_midea_lan', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _build_discovery_response(
    *,
    ip: str = "192.0.2.50",
    port: int = 6444,
    device_id: int = 0x112233445566,
    sn: str = "000000P0000000Q11223344556677889",
    ssid: str = "midea_ac_1234",
    version: int = 2,
) -> bytes:
    ip_rev = bytes(reversed(ipaddress.IPv4Address(ip).packed))
    ssid_b = ssid.encode("utf-8")
    sn_b = sn.encode("utf-8")[:32].ljust(32, b"\x00")
    plain = ip_rev + port.to_bytes(2, "little") + b"\x00\x00" + sn_b + bytes([len(ssid_b)]) + ssid_b
    enc = encrypt_aes_ecb(plain)
    length = 40 + len(enc) + 16
    header = (
        b"\x5A\x5A\x01\x11"
        + length.to_bytes(2, "little")
        + b"\x20\x00"
        + bytes(4)
        + pack_v2_timestamp(datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC))
        + device_id.to_bytes(6, "little")
        + b"\x00\x00"
        + bytes(12)
    )
    v2 = header + enc + sign_v2(header + enc)
    if version == 3:
        return b"\x83\x70\x00\x00\x20\x00\x00\x00" + v2 + bytes(16)
    return v2
def _build_ac_c0_frame(
    *,
    power_on: bool = True,
    mode: int = ACMode.COOL,
    target_temp: float = 24.5,
    fan_speed: int = ACFanSpeed.MEDIUM,
    swing_mode: int = ACSwingMode.VERTICAL,
    eco: bool = False,
    turbo: bool = False,
    sleep: bool = False,
    aux_heat: bool = False,
    indoor_temp: float = 26.3,
    outdoor_temp: float = 31.7,
) -> bytes:
    body = bytearray(22)
    body[0] = 0xC0
    body[1] = 0x01 if power_on else 0x00

    integral = int(target_temp)
    half_bit = 0x10 if (target_temp - integral) >= 0.5 else 0x00
    if 17 <= integral <= 30:
        t_low = (integral - 16) & 0x0F
        t_alt = 0
    else:
        t_low = 0
        t_alt = (integral - 12) & 0x1F
    body[2] = ((mode & 0x07) << 5) | half_bit | t_low
    body[3] = fan_speed & 0x7F
    body[7] = swing_mode & 0x0F
    body[8] = 0x20 if turbo else 0x00
    body[9] = (0x10 if eco else 0x00) | (0x08 if aux_heat else 0x00)
    body[10] = (0x01 if sleep else 0x00) | (0x02 if turbo else 0x00)

    in_int = int(indoor_temp)
    in_dec = round((indoor_temp - in_int) * 10)
    out_int = int(outdoor_temp)
    out_dec = round((outdoor_temp - out_int) * 10)
    body[11] = in_int * 2 + 50
    body[12] = out_int * 2 + 50
    body[13] = t_alt
    body[14] = 0x00
    body[15] = ((out_dec & 0x0F) << 4) | (in_dec & 0x0F)
    body[19] = 50
    return build_uart_frame(DeviceType.AIR_CONDITIONER, 0x04, body)
def _build_cc_legacy_frame(
    *,
    power: bool = True,
    mode: int = CCMode.HEAT,
    fan_bitmask: int = 0x08,
    target_temp: float = 23.5,
    indoor_temp: float = 21.0,
    eco: bool = True,
    sleep: bool = False,
    swing: bool = True,
) -> bytes:
    body = bytearray(24)
    body[0] = 0x01
    body[1] = (0x80 if power else 0x00) | (1 << (mode - 1))
    body[2] = fan_bitmask
    body[3] = int(target_temp)
    body[4] = int(indoor_temp * 2 + 40)
    body[13] = (0x01 if eco else 0x00) | (0x04 if swing else 0x00)
    body[14] = 0x10 if sleep else 0x00
    body[19] = int(round((target_temp - int(target_temp)) * 10))
    body[20] = 0x00
    return build_uart_frame(DeviceType.COMMERCIAL_AC, 0x04, body)
def _build_cc_fe_frame(
    *,
    power: bool = True,
    mode_fe: int = 0x02,  # COOL -> CCMode.COOL (4)
    fan_speed: int = 5,
    target_temp: float = 22.5,
    indoor_temp: float = 24.8,
    eco: bool = True,
    sleep: bool = True,
    swing: bool = True,
) -> bytes:
    body = bytearray(64)
    body[0] = 0x01
    body[1] = 0xFE
    body[8] = 1 if power else 0
    body[11] = int(round((target_temp + 40.0) * 2.0))
    indoor_x10 = int(round(indoor_temp * 10))
    body[12] = (indoor_x10 >> 8) & 0xFF
    body[13] = indoor_x10 & 0xFF
    body[21] = 0
    body[31] = mode_fe
    body[34] = fan_speed
    body[41] = 0x06 if swing else 0x00
    body[56] = 1 if eco else 0
    body[60] = 1 if sleep else 0
    return build_uart_frame(DeviceType.COMMERCIAL_AC, 0x04, body)
# --------------------------------------------------------------------------- security & discovery


def test_v2_encryption_signature_and_timestamp() -> None:
    assert len(SIGN_KEY) == 36
    assert len(ENC_KEY) == 16
    ts = pack_v2_timestamp(datetime(2026, 7, 15, 9, 30, 45, 500000, tzinfo=UTC))
    assert ts == bytes([50, 45, 30, 9, 15, 7, 26, 20])

    frame = build_ac_query(msg_id=1)
    pkt = encode_v2_packet(0xAABBCCDDEEFF, frame, timestamp=ts)
    assert pkt[:2] == b"\x5A\x5A"
    assert int.from_bytes(pkt[4:6], "little") == len(pkt)
    assert decode_v2_packet(pkt) == frame

    bad = pkt[:-1] + bytes([pkt[-1] ^ 0xFF])
    with pytest.raises(MideaProtocolError, match="signature mismatch"):
        decode_v2_packet(bad)
def test_v3_handshake_and_encrypted_roundtrip_including_zero_pad() -> None:
    token = bytes.fromhex("aa" * 32)
    cloud_key = bytes.fromhex("11" * 32)
    random_32b = bytes(range(32))
    expected_local_key = bytes(a ^ b for a, b in zip(random_32b, cloud_key))

    hs_req = encode_v3_handshake(7, token)
    assert hs_req[:2] == b"\x83\x70"
    assert (hs_req[5] & 0x0F) == V3PacketType.HANDSHAKE_REQUEST

    # Simulate device handshake response (64B = AES-CBC(cloud_key, random_32B) + SHA256(random_32B))
    enc_r = encrypt_aes_cbc(cloud_key, random_32b)
    hs_payload = enc_r + sha256(random_32b).digest()
    assert derive_local_key(cloud_key, hs_payload) == expected_local_key

    # Corrupt hash -> MideaAuthError
    bad_hs = enc_r + sha256(b"\x00" * 32).digest()
    with pytest.raises(MideaAuthError, match="SHA-256"):
        derive_local_key(cloud_key, bad_hs)

    # Test both non-zero padding and pad == 0 (14-byte payload + 2-byte packet_id = 16B aligned)
    for payload in (b"\x5A\x5A" + b"\x01\x02\x03", b"0123456789abcd"):
        v3_pkt = encode_v3_encrypted(
            12,
            payload,
            expected_local_key,
            packet_type=V3PacketType.ENCRYPTED_RESPONSE,
        )
        ptype, decoded = decode_v3_packet(v3_pkt, local_key=expected_local_key)
        assert ptype == V3PacketType.ENCRYPTED_RESPONSE
        assert decoded == payload

    tampered = v3_pkt[:-1] + bytes([v3_pkt[-1] ^ 0x01])
    with pytest.raises(MideaProtocolError, match="SHA-256"):
        decode_v3_packet(tampered, local_key=expected_local_key)
def test_discovery_packet_decode_v2_v3_and_udpid() -> None:
    assert len(DISCOVERY_MSG) == 72
    assert DISCOVERY_MSG[:2] == b"\x5A\x5A"

    v2_resp = _build_discovery_response(
        ip="192.0.2.50",
        port=6444,
        device_id=0x010203040506,
        ssid="midea_ac_55aa",
        version=2,
    )
    info2 = decode_discovery_response(v2_resp, ip="192.0.2.50")
    assert info2["ip"] == "192.0.2.50"
    assert info2["port"] == 6444
    assert info2["device_id"] == 0x010203040506
    assert info2["device_type"] == 0xAC
    assert info2["ssid"] == "midea_ac_55aa"
    assert info2["version"] == 2

    v3_resp = _build_discovery_response(
        ip="192.0.2.51",
        port=6444,
        device_id=0x0A0B0C0D0E0F,
        ssid="midea_cc_9988",
        version=3,
    )
    info3 = decode_discovery_response(v3_resp, ip="192.0.2.51")
    assert info3["device_type"] == 0xCC
    assert info3["version"] == 3
    assert info3["device_id"] == 0x0A0B0C0D0E0F
    assert len(udpid(0x0A0B0C0D0E0F)) == 32
@pytest.mark.asyncio
async def test_async_discover_midea_via_fake_datagram_endpoint() -> None:
    v2_resp = _build_discovery_response(
        ip="192.0.2.77",
        port=6444,
        device_id=987654,
        ssid="midea_ac_abcd",
        version=2,
    )
    sent: list[tuple[bytes, tuple[str, int]]] = []

    class FakeDatagramTransport:
        def get_extra_info(self, name: str):
            return None

        def sendto(self, data: bytes, addr: tuple[str, int]) -> None:
            sent.append((data, addr))

        def close(self) -> None:
            pass

    async def fake_endpoint(protocol_factory, local_addr=None):
        proto = protocol_factory()
        tr = FakeDatagramTransport()
        proto.connection_made(tr)
        proto.datagram_received(v2_resp, ("192.0.2.77", 6445))
        return tr, proto

    found = await async_discover_midea(
        hosts=("192.0.2.77",),
        timeout=0.02,
        create_datagram_endpoint=fake_endpoint,
    )
    assert any(pkt == DISCOVERY_MSG and addr == ("192.0.2.77", 6445) for pkt, addr in sent)
    assert any(pkt == DISCOVERY_MSG and addr == ("192.0.2.77", 20086) for pkt, addr in sent)
    assert len(found) == 1
    assert found[0]["device_id"] == 987654
    assert found[0]["port"] == 6444
# --------------------------------------------------------------------------- 0xAC & 0xCC protocol


def test_crc8_table_and_ac_query_set_decode_roundtrip() -> None:
    assert len(CRC8_854_TABLE) == 256
    assert CRC8_854_TABLE[:4] == (0x00, 0x5E, 0xBC, 0xE2)
    assert crc8_calculate(b"\x41\x81\x00\xFF") in range(256)

    q = build_ac_query(msg_id=5)
    assert q[0] == 0xAA
    assert q[2] == DeviceType.AIR_CONDITIONER
    assert q[-1] == frame_checksum(q[1:-1])

    # 0xAC set command with 0.5 C precision in primary (23.5) and alt (13.5, 38.5) ranges
    for target in (13.5, 23.5, 38.5):
        set_frame = build_ac_set(
            power_on=True,
            mode=ACMode.HEAT,
            target_temperature=target,
            fan_speed=ACFanSpeed.HIGH,
            swing_vertical=True,
            swing_horizontal=True,
            eco=True,
            turbo=True,
            sleep=True,
            aux_heat=True,
            msg_id=9,
        )
        assert set_frame[0] == 0xAA
        assert set_frame[2] == DeviceType.AIR_CONDITIONER
        assert set_frame[-1] == frame_checksum(set_frame[1:-1])

        # Build corresponding 0xC0 state frame and decode
        c0 = _build_ac_c0_frame(
            power_on=True,
            mode=ACMode.HEAT,
            target_temp=target,
            fan_speed=ACFanSpeed.HIGH,
            swing_mode=ACSwingMode.BOTH,
            eco=True,
            turbo=True,
            sleep=True,
            aux_heat=True,
            indoor_temp=21.4,
            outdoor_temp=7.8,
        )
        st = decode_ac_state(c0)
        assert st.power_on is True
        assert st.mode == ACMode.HEAT
        assert st.target_temperature == target
        assert st.fan_speed == ACFanSpeed.HIGH
        assert st.swing_vertical is True
        assert st.swing_horizontal is True
        assert st.eco is True
        assert st.turbo is True
        assert st.sleep is True
        assert st.aux_heat is True
        assert st.indoor_temperature == pytest.approx(21.4)
        assert st.outdoor_temperature == pytest.approx(7.8)
def test_cc_legacy_c3_and_fe_tlv_decode_encode() -> None:
    q = build_cc_query()
    assert q[0] == 0xAA and q[2] == DeviceType.COMMERCIAL_AC

    # Legacy 0xC3 decode + encode
    legacy_rx = _build_cc_legacy_frame(
        power=True,
        mode=CCMode.HEAT,
        fan_bitmask=0x08,
        target_temp=23.5,
        indoor_temp=21.0,
        eco=True,
        sleep=True,
        swing=True,
    )
    st_leg = decode_cc_state(legacy_rx)
    assert st_leg.is_fe_format is False
    assert st_leg.power is True
    assert st_leg.mode == CCMode.HEAT
    assert st_leg.fan_level == 4
    assert st_leg.target_temperature == pytest.approx(23.5)
    assert st_leg.indoor_temperature == pytest.approx(21.0)
    assert st_leg.eco is True
    assert st_leg.sleep is True
    assert st_leg.swing is True

    leg_tx = build_cc_legacy_set(
        power=True,
        mode=CCMode.COOL,
        fan_speed=0x40,
        target_temperature=24.5,
        eco=True,
        sleep=False,
        swing=True,
    )
    assert leg_tx[10] == 0xC3
    assert leg_tx[-1] == frame_checksum(leg_tx[1:-1])

    # 0xFE 171PNL01 auto-detection + TLV control encoding
    fe_rx = _build_cc_fe_frame(
        power=True,
        mode_fe=0x02,  # COOL -> 4
        fan_speed=5,
        target_temp=22.5,
        indoor_temp=24.8,
        eco=True,
        sleep=True,
        swing=True,
    )
    st_fe = decode_cc_state(fe_rx)
    assert st_fe.is_fe_format is True
    assert st_fe.power is True
    assert st_fe.mode == CCMode.COOL
    assert st_fe.fan_level == 5
    assert st_fe.target_temperature == pytest.approx(22.5)
    assert st_fe.indoor_temperature == pytest.approx(24.8)
    assert st_fe.eco is True
    assert st_fe.sleep is True
    assert st_fe.swing is True

    fe_tx = build_cc_fe_set(
        [
            (CCControlId.POWER, 1),
            (CCControlId.TARGET_TEMPERATURE, int((22.5 + 40.0) * 2)),
            (CCControlId.MODE, 0x02),
            (CCControlId.FAN_SPEED, 5),
            (CCControlId.SWING, 0x06),
            (CCControlId.ECO, 1),
            (CCControlId.SLEEP, 0),
        ],
        msg_id=3,
    )
    assert fe_tx[0] == 0xAA and fe_tx[2] == DeviceType.COMMERCIAL_AC
    assert fe_tx[10:15] == b"\x00\x00\x01\x01\xFF"
    assert fe_tx[15:20] == b"\x00\x03\x01\x7D\xFF"
    assert fe_tx[-1] == frame_checksum(fe_tx[1:-1])
# --------------------------------------------------------------------------- fake TCP server & transport


async def _start_fake_midea_server(
    *,
    device_type: int = DeviceType.AIR_CONDITIONER,
    version: int = 2,
    device_id: int = 123456,
    token: bytes = b"",
    key: bytes = b"",
    cc_fe: bool = False,
):
    ac_state = {
        "power_on": True,
        "mode": ACMode.COOL,
        "target_temp": 24.5,
        "fan_speed": ACFanSpeed.MEDIUM,
        "swing_mode": ACSwingMode.VERTICAL,
        "eco": False,
        "turbo": False,
        "sleep": False,
        "aux_heat": False,
        "indoor_temp": 26.2,
        "outdoor_temp": 30.4,
    }
    cc_state = {
        "power": True,
        "mode": CCMode.COOL,
        "fan_level": 4,
        "target_temp": 25.0,
        "indoor_temp": 24.0,
        "eco": False,
        "sleep": False,
        "swing": False,
    }
    server_rand = bytes(range(32))
    local_key = bytes(a ^ b for a, b in zip(server_rand, key)) if key else b""
    fe_mode_map = {0x01: CCMode.FAN, 0x06: CCMode.DRY, 0x03: CCMode.HEAT, 0x02: CCMode.COOL, 0x05: CCMode.AUTO}
    rev_fe_mode = {v: k for k, v in fe_mode_map.items()}
    received_frames: list[bytes] = []

    def current_uart_response() -> bytes:
        if device_type == DeviceType.COMMERCIAL_AC:
            if cc_fe:
                return _build_cc_fe_frame(
                    power=cc_state["power"],
                    mode_fe=rev_fe_mode[cc_state["mode"]],
                    fan_speed=cc_state["fan_level"],
                    target_temp=cc_state["target_temp"],
                    indoor_temp=cc_state["indoor_temp"],
                    eco=cc_state["eco"],
                    sleep=cc_state["sleep"],
                    swing=cc_state["swing"],
                )
            return _build_cc_legacy_frame(
                power=cc_state["power"],
                mode=cc_state["mode"],
                fan_bitmask=1 << (cc_state["fan_level"] - 1) if cc_state["fan_level"] < 8 else 0x80,
                target_temp=cc_state["target_temp"],
                indoor_temp=cc_state["indoor_temp"],
                eco=cc_state["eco"],
                sleep=cc_state["sleep"],
                swing=cc_state["swing"],
            )
        return _build_ac_c0_frame(**ac_state)

    def apply_uart_control(uart_frame: bytes) -> None:
        received_frames.append(uart_frame)
        body = uart_frame[10:-1]
        if device_type == DeviceType.AIR_CONDITIONER:
            if body[0] == 0x40:
                ac_state["power_on"] = bool(body[1] & 0x01)
                ac_state["mode"] = (body[2] >> 5) & 0x07
                t = (body[2] & 0x0F) + 16.0 + (0.5 if (body[2] & 0x10) else 0.0)
                if body[18] & 0x1F:
                    t = (body[18] & 0x1F) + 12.0 + (0.5 if (body[2] & 0x10) else 0.0)
                ac_state["target_temp"] = t
                ac_state["fan_speed"] = body[3] & 0x7F
                ac_state["swing_mode"] = body[7] & 0x0F
                ac_state["eco"] = bool(body[9] & 0x80)
                ac_state["aux_heat"] = bool(body[9] & 0x08)
                ac_state["sleep"] = bool(body[10] & 0x01)
                ac_state["turbo"] = bool(body[10] & 0x02)
        elif cc_fe and uart_frame[9] == 0x02:
            # Parse TLV tuples (cid:2B, len=1:1B, val:1B, 0xFF:1B)
            pos = 0
            while pos + 5 <= len(body) - 2:
                cid = int.from_bytes(body[pos : pos + 2], "big")
                val = body[pos + 3]
                if cid == CCControlId.POWER:
                    cc_state["power"] = bool(val)
                elif cid == CCControlId.TARGET_TEMPERATURE:
                    cc_state["target_temp"] = (val / 2.0) - 40.0
                elif cid == CCControlId.MODE:
                    cc_state["mode"] = fe_mode_map.get(val, CCMode.AUTO)
                elif cid == CCControlId.FAN_SPEED:
                    cc_state["fan_level"] = val
                elif cid == CCControlId.SWING:
                    cc_state["swing"] = val == 0x06
                elif cid == CCControlId.ECO:
                    cc_state["eco"] = bool(val)
                elif cid == CCControlId.SLEEP:
                    cc_state["sleep"] = bool(val)
                pos += 5
        elif uart_frame[9] == 0x02 and body[0] == 0xC3:
            cc_state["power"] = bool(body[1] & 0x80)
            cc_state["target_temp"] = body[3] + body[11] / 10.0

    server_writers: set[asyncio.StreamWriter] = set()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        server_writers.add(writer)
        buf = bytearray()
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                if version == 3:
                    while len(buf) >= 6:
                        total = int.from_bytes(buf[2:4], "big") + 8
                        if len(buf) < total:
                            break
                        pkt = bytes(buf[:total])
                        del buf[:total]
                        ptype = pkt[5] & 0x0F
                        if ptype == V3PacketType.HANDSHAKE_REQUEST:
                            assert pkt[8:] == token
                            hs_body = encrypt_aes_cbc(key, server_rand) + sha256(server_rand).digest()
                            hdr = b"\x83\x70" + len(hs_body).to_bytes(2, "big") + bytes([0x20, V3PacketType.HANDSHAKE_RESPONSE])
                            writer.write(hdr + b"\x00\x00" + hs_body)
                            await writer.drain()
                        elif ptype == V3PacketType.ENCRYPTED_REQUEST:
                            _, inner_v2 = decode_v3_packet(pkt, local_key=local_key)
                            uart_req = decode_v2_packet(inner_v2)
                            apply_uart_control(uart_req)
                            rsp_v2 = encode_v2_packet(device_id, current_uart_response())
                            rsp_v3 = encode_v3_encrypted(
                                1,
                                rsp_v2,
                                local_key,
                                packet_type=V3PacketType.ENCRYPTED_RESPONSE,
                            )
                            writer.write(rsp_v3)
                            await writer.drain()
                else:
                    while len(buf) >= 6:
                        total = int.from_bytes(buf[4:6], "little")
                        if len(buf) < total:
                            break
                        pkt = bytes(buf[:total])
                        del buf[:total]
                        uart_req = decode_v2_packet(pkt)
                        apply_uart_control(uart_req)
                        writer.write(encode_v2_packet(device_id, current_uart_response()))
                        await writer.drain()
        finally:
            server_writers.discard(writer)
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port, ac_state, cc_state, received_frames, server_writers
