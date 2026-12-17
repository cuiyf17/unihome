"""Comprehensive loopback TCP tests for EspHomeNativeClient (Plaintext & Noise NNpsk0)."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import math
import struct
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.bridges.esphome import (  # noqa: E402
    EspHomeHaBridge,
    esphome_kind_for_info,
)
from unihome.ble.ad import build_service_data_ad  # noqa: E402
from unihome.platforms.esphome.manager import EspHomeManager, EspHomeNodeSpec  # noqa: E402
from unihome.platforms.esphome.native_client import (  # noqa: E402
    BinarySensorInfo,
    BinarySensorState,
    ButtonInfo,
    ClimateInfo,
    ClimateState,
    CoverInfo,
    CoverState,
    EspHomeNativeClient,
    FanInfo,
    FanState,
    LightInfo,
    LightState,
    LockInfo,
    LockState,
    NumberInfo,
    NumberState,
    SelectInfo,
    SelectState,
    SensorInfo,
    SensorState,
    SwitchInfo,
    SwitchState,
    TextInfo,
    TextSensorInfo,
    TextSensorState,
    TextState,
    UserService,
    UserServiceArg,
    WaterHeaterInfo,
    WaterHeaterState,
)
from unihome.transports.esphome_mesh.api import (  # noqa: E402
    MSG_BLE_CONN_FREE_RESP,
    MSG_BLE_CONN_FREE_SUB_REQ,
    MSG_BLE_DEVICE_CONN_RESP,
    MSG_BLE_DEVICE_REQ,
    MSG_BLE_GATT_NOTIFY_DATA_RESP,
    MSG_BLE_GATT_NOTIFY_REQ,
    MSG_BLE_GATT_NOTIFY_RESP,
    MSG_BLE_GATT_SERVICES_DONE,
    MSG_BLE_GATT_SERVICES_REQ,
    MSG_BLE_GATT_SERVICES_RESP,
    MSG_BLE_GATT_WRITE_REQ,
    MSG_BLE_GATT_WRITE_RESP,
    MSG_BLE_RAW_ADV_RESP,
    MSG_BLE_SCANNER_STATE_RESP,
    MSG_BLE_SUB_ADV_REQ,
    MSG_CONNECT_REQ,
    MSG_CONNECT_RESP,
    MSG_DEVICE_INFO_REQ,
    MSG_DEVICE_INFO_RESP,
    MSG_DISCONNECT_REQ,
    MSG_DISCONNECT_RESP,
    MSG_HELLO_REQ,
    MSG_HELLO_RESP,
    MSG_LIST_ENTITIES_DONE,
    MSG_LIST_ENTITIES_REQ,
    MSG_LIST_ENTITIES_SERVICE_RESP,
    MSG_PING_REQ,
    MSG_PING_RESP,
    EspHomeApiError,
    NoiseCipherState,
    NoiseNNpsk0Handshake,
    pb_encode_varint,
    pb_field_bytes,
    pb_field_fixed32,
    pb_field_float32,
    pb_field_sint32,
    pb_field_str,
    pb_field_varint,
    pb_iter_views,
)


def _encode_plain_frame(msg_type: int, payload: bytes) -> bytes:
    return b"\x00" + pb_encode_varint(len(payload)) + pb_encode_varint(msg_type) + payload


async def _read_plain_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    pre = await reader.readexactly(1)
    assert pre == b"\x00"
    length = 0
    shift = 0
    while True:
        b = (await reader.readexactly(1))[0]
        length |= (b & 0x7F) << shift
        if b < 0x80:
            break
        shift += 7
    mtype = 0
    shift = 0
    while True:
        b = (await reader.readexactly(1))[0]
        mtype |= (b & 0x7F) << shift
        if b < 0x80:
            break
        shift += 7
    payload = await reader.readexactly(length) if length else b""
    return mtype, payload


class _MockEspHomeServer:
    """In-process ESPHome Native API TCP server supporting Plaintext & Noise NNpsk0."""

    def __init__(self, *, psk: bytes | None = None, password: str = "") -> None:
        self.psk = psk
        self.password = password
        self.received: list[tuple[int, bytes]] = []
        self.time_responses: list[tuple[int, str]] = []
        self.commands: list[tuple[int, bytes]] = []
        self.server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self._writer: asyncio.StreamWriter | None = None
        self._enc: NoiseCipherState | None = None
        self._dec: NoiseCipherState | None = None
        self._send_lock = asyncio.Lock()

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        if self._writer is not None:
            self._writer.close()
            with contextlib.suppress(Exception):
                await self._writer.wait_closed()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def send_frame(self, msg_type: int, payload: bytes) -> None:
        assert self._writer is not None
        async with self._send_lock:
            if self._enc is not None:
                pt = struct.pack(">HH", msg_type, len(payload)) + payload
                ct = self._enc.encrypt_with_ad(b"", pt)
                self._writer.write(struct.pack(">BH", 0x01, len(ct)) + ct)
            else:
                self._writer.write(_encode_plain_frame(msg_type, payload))
            await self._writer.drain()

    async def _read_frame(self, reader: asyncio.StreamReader) -> tuple[int, bytes]:
        if self._dec is not None:
            hdr = await reader.readexactly(3)
            assert hdr[0] == 0x01
            clen = (hdr[1] << 8) | hdr[2]
            ct = await reader.readexactly(clen)
            pt = self._dec.decrypt_with_ad(b"", ct)
            mtype, plen = struct.unpack_from(">HH", pt, 0)
            return mtype, pt[4 : 4 + plen]
        return await _read_plain_frame(reader)

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writer = writer
        try:
            if self.psk is not None:
                hello_hdr = await reader.readexactly(3)
                assert hello_hdr == b"\x01\x00\x00"
                f1_hdr = await reader.readexactly(3)
                assert f1_hdr[0] == 0x01
                f1_len = (f1_hdr[1] << 8) | f1_hdr[2]
                f1 = await reader.readexactly(f1_len)
                assert f1[0] == 0x00
                hs = NoiseNNpsk0Handshake(self.psk, initiator=False)
                hs.read_message_1(f1[1:])
                msg2, enc_cs, dec_cs = hs.write_message_2(b"")
                self._enc = enc_cs
                self._dec = dec_cs
                srv_hello = struct.pack(">BHB", 0x01, 1, 0x01)
                srv_msg2 = struct.pack(">BHB", 0x01, 1 + len(msg2), 0x00) + msg2
                writer.write(srv_hello + srv_msg2)
                await writer.drain()

            while True:
                mtype, payload = await self._read_frame(reader)
                self.received.append((mtype, payload))
                await self._on_packet(mtype, payload)
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass

    async def _on_packet(self, mtype: int, payload: bytes) -> None:
        if mtype == MSG_HELLO_REQ:
            resp = (
                pb_field_varint(1, 1)
                + pb_field_varint(2, 10)
                + pb_field_str(3, "ESPHome 2026.10.1")
                + pb_field_str(4, "testnode")
            )
            await self.send_frame(MSG_HELLO_RESP, resp)
        elif mtype == MSG_CONNECT_REQ:
            pw = ""
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 2:
                    pw = bytes(val).decode("utf-8", "replace")
            invalid = bool(self.password) and pw != self.password
            await self.send_frame(MSG_CONNECT_RESP, pb_field_varint(1, 1 if invalid else 0))
        elif mtype == MSG_DEVICE_INFO_REQ:
            resp = (
                pb_field_varint(1, 1 if self.password else 0)
                + pb_field_str(2, "testnode")
                + pb_field_str(3, "AA:BB:CC:DD:EE:10")
                + pb_field_str(4, "2026.10.1")
                + pb_field_str(6, "ESP32-S3")
                + pb_field_str(12, "Espressif")
                + pb_field_str(13, "Test Node")
                + pb_field_varint(15, 0x0F)
                + pb_field_str(16, "Lab")
                + pb_field_str(18, "AA:BB:CC:DD:EE:11")
            )
            await self.send_frame(MSG_DEVICE_INFO_RESP, resp)
        elif mtype == MSG_PING_REQ:
            await self.send_frame(MSG_PING_RESP, b"")
        elif mtype == MSG_DISCONNECT_REQ:
            await self.send_frame(MSG_DISCONNECT_RESP, b"")
        elif mtype == 37:  # GetTimeResponse
            epoch = 0
            tz = ""
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 5:
                    epoch = struct.unpack_from("<I", val, 0)[0]
                elif fnum == 2 and wtype == 2:
                    tz = bytes(val).decode("utf-8", "replace")
            self.time_responses.append((epoch, tz))
        elif mtype == MSG_LIST_ENTITIES_REQ:
            await self._send_all_entities()
        elif mtype == 20:  # SubscribeStatesRequest
            await self._send_all_states()
        elif mtype == MSG_BLE_CONN_FREE_SUB_REQ:
            await self.send_frame(MSG_BLE_CONN_FREE_RESP, pb_field_varint(1, 2) + pb_field_varint(2, 3))
        elif mtype == MSG_BLE_SUB_ADV_REQ:
            await self.send_frame(MSG_BLE_SCANNER_STATE_RESP, pb_field_varint(1, 2) + pb_field_varint(2, 0) + pb_field_varint(3, 0))
            ad_bytes = build_service_data_ad(0xFE95, b"\x50\x58\x5b\x05\x01\x11\x22\x33\x44\x55\x66")
            raw_adv = pb_field_varint(1, 0x112233445566) + pb_field_sint32(2, -55) + pb_field_varint(3, 0) + pb_field_bytes(4, ad_bytes)
            await self.send_frame(MSG_BLE_RAW_ADV_RESP, pb_field_bytes(1, raw_adv))
        elif mtype == MSG_BLE_DEVICE_REQ:
            addr = req_type = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)
                elif fnum == 2 and wtype == 0:
                    req_type = int(val)
            conn = 0 if req_type == 1 else 1
            await self.send_frame(
                MSG_BLE_DEVICE_CONN_RESP,
                pb_field_varint(1, addr) + pb_field_varint(2, conn) + pb_field_varint(3, 247) + pb_field_varint(4, 0),
            )
        elif mtype == MSG_BLE_GATT_SERVICES_REQ:
            addr = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)
            ch_pb = pb_field_varint(3, 0x14) + pb_field_varint(2, 11) + pb_field_varint(5, 0x2ADE)
            svc_pb = pb_field_varint(4, 0x1828) + pb_field_varint(2, 10) + pb_field_bytes(3, ch_pb)
            await self.send_frame(MSG_BLE_GATT_SERVICES_RESP, pb_field_varint(1, addr) + pb_field_bytes(2, svc_pb))
            await self.send_frame(MSG_BLE_GATT_SERVICES_DONE, pb_field_varint(1, addr))
        elif mtype == MSG_BLE_GATT_NOTIFY_REQ:
            addr = handle = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)
                elif fnum == 2 and wtype == 0:
                    handle = int(val)
            await self.send_frame(MSG_BLE_GATT_NOTIFY_RESP, pb_field_varint(1, addr) + pb_field_varint(2, handle))
            await self.send_frame(
                MSG_BLE_GATT_NOTIFY_DATA_RESP,
                pb_field_varint(1, addr) + pb_field_varint(2, handle) + pb_field_bytes(3, b"\xAA\xBB"),
            )
        elif mtype == MSG_BLE_GATT_WRITE_REQ:
            addr = handle = resp_flag = 0
            for fnum, wtype, val in pb_iter_views(payload):
                if fnum == 1 and wtype == 0:
                    addr = int(val)
                elif fnum == 2 and wtype == 0:
                    handle = int(val)
                elif fnum == 3 and wtype == 0:
                    resp_flag = int(val)
            if resp_flag:
                await self.send_frame(MSG_BLE_GATT_WRITE_RESP, pb_field_varint(1, addr) + pb_field_varint(2, handle))
        elif mtype in (30, 31, 32, 33, 42, 48, 51, 54, 60, 62, 99, 134):
            self.commands.append((mtype, payload))

    async def _send_all_entities(self) -> None:
        def base(k: int, oid: str, name: str) -> bytes:
            return pb_field_str(1, oid) + pb_field_fixed32(2, k, force=True) + pb_field_str(3, name)
        frames = [
            (16, base(1, "power", "B1.功率") + pb_field_str(6, "W") + pb_field_varint(7, 1) + pb_field_str(9, "power") + pb_field_varint(10, 1)),
            (18, base(2, "status_text", "StatusText")),
            (12, base(3, "conn", "Connectivity") + pb_field_str(5, "connectivity")),
            (17, base(4, "relay", "A1.开关")),
            (49, base(5, "target_num", "TargetNum") + pb_field_float32(6, 0.0) + pb_field_float32(7, 100.0) + pb_field_float32(8, 0.5)),
            (61, base(6, "btn", "RestartBtn")),
            (15, base(7, "led", "LED") + pb_field_varint(12, 35) + pb_field_str(9, "Pulse")),
            (52, base(8, "mode", "ModeSel") + pb_field_str(6, "auto") + pb_field_str(6, "eco")),
            (46, base(9, "hvac", "HVAC") + pb_field_varint(6, 0) + pb_field_varint(6, 3) + pb_field_float32(7, 16.0) + pb_field_float32(8, 30.0)),
            (13, base(10, "blind", "Blind") + pb_field_varint(6, 1) + pb_field_varint(12, 1)),
            (14, base(11, "fan", "Fan") + pb_field_varint(6, 1) + pb_field_varint(8, 4)),
            (58, base(12, "lock", "DoorLock") + pb_field_varint(9, 1)),
            (97, base(13, "note", "NoteText") + pb_field_varint(8, 0) + pb_field_varint(9, 64)),
            (132, base(14, "wh", "WaterHeater") + pb_field_float32(8, 35.0) + pb_field_float32(9, 65.0) + pb_field_varint(11, 0) + pb_field_varint(11, 1)),
            (MSG_LIST_ENTITIES_SERVICE_RESP, pb_field_str(1, "send_mesh_pdu") + pb_field_fixed32(2, 99, force=True) + pb_field_bytes(3, pb_field_str(1, "pdu_hex") + pb_field_varint(2, 3, force=True))),
            (MSG_LIST_ENTITIES_DONE, b""),
        ]
        for mt, pl in frames:
            await self.send_frame(mt, pl)

    async def _send_all_states(self) -> None:
        frames = [
            (25, pb_field_fixed32(1, 1, force=True) + pb_field_float32(2, float("nan"), force=True)),
            (27, pb_field_fixed32(1, 2, force=True) + pb_field_str(2, "ready")),
            (21, pb_field_fixed32(1, 3, force=True) + pb_field_varint(2, 1)),
            (26, pb_field_fixed32(1, 4, force=True) + pb_field_varint(2, 1)),
            (50, pb_field_fixed32(1, 5, force=True) + pb_field_float32(2, 42.5, force=True)),
            (24, pb_field_fixed32(1, 7, force=True) + pb_field_varint(2, 1) + pb_field_float32(3, 0.75)),
            (53, pb_field_fixed32(1, 8, force=True) + pb_field_str(2, "eco")),
            (47, pb_field_fixed32(1, 9, force=True) + pb_field_varint(2, 3) + pb_field_float32(3, 23.5) + pb_field_float32(4, 25.0)),
            (22, pb_field_fixed32(1, 10, force=True) + pb_field_float32(3, 0.6)),
            (23, pb_field_fixed32(1, 11, force=True) + pb_field_varint(2, 1) + pb_field_varint(6, 2)),
            (59, pb_field_fixed32(1, 12, force=True) + pb_field_varint(2, 1)),
            (98, pb_field_fixed32(1, 13, force=True) + pb_field_str(2, "hello")),
            (133, pb_field_fixed32(1, 14, force=True) + pb_field_float32(2, 40.0) + pb_field_float32(3, 52.0) + pb_field_varint(4, 1)),
        ]
        for mt, pl in frames:
            await self.send_frame(mt, pl)


async def _run_full_protocol_check(psk: bytes | None, password: str) -> None:
    srv = _MockEspHomeServer(psk=psk, password=password)
    port = await srv.start()
    notify_events: list[tuple[str, int, int, bytes]] = []
    adv_events: list[Any] = []
    slot_events: list[tuple[int, int]] = []
    states: dict[int, Any] = {}
    state_ready = asyncio.Event()

    psk_b64 = base64.b64encode(psk).decode("ascii") if psk is not None else None
    client = EspHomeNativeClient(
        host="127.0.0.1",
        port=port,
        password=password or None,
        noise_psk=psk_b64,
        on_gatt_notify=lambda n, a, h, d: notify_events.append((n, a, h, d)),
    )
    try:
        dinfo = await client.connect(login=True)
        assert client.connected is True
        assert client._connection is not None
        assert dinfo.name == "testnode"
        assert dinfo.mac_address == "AA:BB:CC:DD:EE:10"
        assert dinfo.bluetooth_proxy_feature_flags == 0x0F
        assert dinfo.model == "ESP32-S3"

        infos, services = await client.list_entities_services()
        assert len(infos) == 14
        info_types = {type(i) for i in infos}
        assert info_types == {
            SensorInfo, TextSensorInfo, BinarySensorInfo, SwitchInfo, NumberInfo,
            ButtonInfo, LightInfo, SelectInfo, ClimateInfo, CoverInfo, FanInfo,
            LockInfo, TextInfo, WaterHeaterInfo,
        }
        assert all(esphome_kind_for_info(i) is not None for i in infos)
        assert len(services) == 1 and isinstance(services[0], UserService)
        assert services[0].args == (UserServiceArg(name="pdu_hex", type=3),)

        def _on_st(st: Any) -> None:
            states[st.key] = st
            if len(states) >= 13:
                state_ready.set()

        unsub_st = client.subscribe_states(_on_st)
        await asyncio.wait_for(state_ready.wait(), timeout=3.0)
        assert isinstance(states[1], SensorState) and math.isnan(states[1].state)
        assert isinstance(states[2], TextSensorState) and states[2].state == "ready"
        assert isinstance(states[3], BinarySensorState) and states[3].state is True
        assert isinstance(states[4], SwitchState) and states[4].state is True
        assert isinstance(states[5], NumberState) and states[5].state == pytest.approx(42.5)
        assert isinstance(states[7], LightState) and states[7].brightness == pytest.approx(0.75)
        assert isinstance(states[8], SelectState) and states[8].state == "eco"
        assert isinstance(states[9], ClimateState) and states[9].mode == 3
        assert isinstance(states[10], CoverState) and states[10].position == pytest.approx(0.6)
        assert isinstance(states[11], FanState) and states[11].speed_level == 2
        assert isinstance(states[12], LockState) and states[12].state == 1
        assert isinstance(states[13], TextState) and states[13].state == "hello"
        assert isinstance(states[14], WaterHeaterState) and states[14].mode == 1
        unsub_st()

        # Server GetTimeRequest (36) -> client sends GetTimeResponse (37)
        await srv.send_frame(36, b"")
        for _ in range(50):
            if srv.time_responses:
                break
            await asyncio.sleep(0.01)
        assert len(srv.time_responses) == 1 and srv.time_responses[0][0] > 1_700_000_000

        # Server PingRequest (7) -> client sends PingResponse (8)
        await srv.send_frame(MSG_PING_REQ, b"")

        # All 11 synchronous entity commands + execute_service + send_adv_mesh_pdu
        client.switch_command(4, False)
        client.number_command(5, 19.5)
        client.button_command(6)
        client.select_command(8, "auto")
        client.text_command(13, "world")
        client.light_command(7, state=True, brightness=0.5, rgb=(1.0, 0.0, 0.5), effect="Pulse")
        client.climate_command(9, mode=3, target_temperature=24.0)
        client.cover_command(10, position=0.8)
        client.fan_command(11, state=True, speed_level=3)
        client.lock_command(12, 1, code="1234")
        client.water_heater_command(14, mode=1, target_temperature=50.0, on=True)
        await client.execute_service(services[0], {"pdu_hex": "aa" * 14})
        await client.send_adv_mesh_pdu(b"\xbb" * 14)

        for _ in range(50):
            if len(srv.commands) >= 13:
                break
            await asyncio.sleep(0.01)
        assert {mt for mt, _ in srv.commands} == {30, 31, 32, 33, 42, 48, 51, 54, 60, 62, 99, 134}

        # BLE proxy: adv RX, conn free, GATT connect/services/notify/write/disconnect
        unsub_free = client.subscribe_bluetooth_connections_free(lambda f, lim: slot_events.append((f, lim)))
        unsub_adv = client.subscribe_bluetooth_le_raw_advertisements(adv_events.extend)
        for _ in range(50):
            if adv_events and slot_events:
                break
            await asyncio.sleep(0.01)
        assert slot_events == [(2, 3)]
        assert len(adv_events) == 1 and adv_events[0].mac == "11:22:33:44:55:66"
        assert adv_events[0].rssi == -55
        assert 0xFE95 in adv_events[0].service_data

        mtu = await client.ble_connect(0x112233445566, address_type=0, timeout=3.0)
        assert mtu == 247
        svcs = await client.ble_get_services(0x112233445566, timeout=3.0)
        assert len(svcs) == 1 and svcs[0].characteristics[0].handle == 11
        await client.ble_start_notify(0x112233445566, 11, timeout=3.0)
        for _ in range(50):
            if any(ev[2] == 11 and ev[3] == b"\xAA\xBB" for ev in notify_events):
                break
            await asyncio.sleep(0.01)
        assert any(ev[2] == 11 and ev[3] == b"\xAA\xBB" for ev in notify_events)
        await client.ble_write_gatt(0x112233445566, 11, b"\x01\x02", response=True, timeout=3.0)
        await client.ble_disconnect(0x112233445566)
        unsub_adv()
        unsub_free()

        # Server DisconnectRequest (5) -> client replies (6) and disconnects
        await srv.send_frame(MSG_DISCONNECT_REQ, b"")
        for _ in range(50):
            if not client.connected:
                break
            await asyncio.sleep(0.01)
        assert client.connected is False
        assert client._connection is None
    finally:
        await client.close()
        await srv.stop()
        from unihome.net.io_hub import async_close_io_hub

        await async_close_io_hub()


async def test_native_client_plaintext_and_noise_full_loopback() -> None:
    await _run_full_protocol_check(psk=None, password="")
    await _run_full_protocol_check(psk=b"\x42" * 32, password="secret")


async def test_native_client_invalid_password_rejected() -> None:
    srv = _MockEspHomeServer(psk=None, password="correct")
    port = await srv.start()
    client = EspHomeNativeClient(host="127.0.0.1", port=port, password="wrong")
    try:
        with pytest.raises(EspHomeApiError, match="invalid password"):
            await client.connect(login=True)
        assert client.connected is False
    finally:
        await client.close()
        await srv.stop()
        from unihome.net.io_hub import async_close_io_hub

        await async_close_io_hub()


async def test_esphome_manager_and_bridge_end_to_end_native_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "aioesphomeapi", None)
    srv = _MockEspHomeServer(psk=b"\x17" * 32)
    port = await srv.start()
    psk_b64 = base64.b64encode(b"\x17" * 32).decode("ascii")
    ble_advs: list[Any] = []
    mgr = EspHomeManager(persistent=False, ble_adv_callback=ble_advs.append)
    mgr.set_specs([
        EspHomeNodeSpec(
            node_id="testnode",
            name="testnode",
            friendly_name="Test Node",
            host="127.0.0.1",
            port=port,
            noise_psk=psk_b64,
        )
    ])
    try:
        snap = await mgr.connect("testnode")
        assert snap["connected"] is True
        assert snap["entity_count"] == 14
        assert snap["supports_mesh_service"] is True
        assert snap["ble_slots_free"] == 2
        assert mgr.is_connected("testnode") is True

        # Raw BLE advertisement delivered end-to-end through EspHomeNativeClient -> EspHomeManager
        for _ in range(50):
            if ble_advs:
                break
            await asyncio.sleep(0.01)
        assert len(ble_advs) == 1 and ble_advs[0].source_node == "testnode"

        # Bridge entity creation + NaN Sensor handling without aioesphomeapi
        added: dict[str, list[Any]] = {}
        bridge = EspHomeHaBridge(SimpleNamespace(esphome=mgr))
        for dom in (
            "sensor", "binary_sensor", "switch", "number", "button",
            "light", "select", "climate", "cover", "fan", "lock", "text", "water_heater", "update",
        ):
            bridge.register_platform(dom, lambda ents, d=dom: added.setdefault(d, []).extend(ents))
        assert len(added["sensor"]) == 2
        power_ent = next(e for e in added["sensor"] if "B1.功率" in e.unique_id)
        assert power_ent.native_value is None  # NaN -> None
        bridge.close()
    finally:
        await mgr.async_close()
        await srv.stop()
