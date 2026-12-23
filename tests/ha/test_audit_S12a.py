# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for UniHome audit slice S12a_tr_mesh."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import base64
import contextlib
import json
import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.exceptions import InvalidTag

from unihome.ble import ad, mesh
from unihome.ble.adapter import BleAdapter
from unihome.core.bus import EventBus
from unihome.core.types import PropKey, PropValue, TransportKind
from unihome.router.router import _is_ambiguous, _is_timeout
from unihome.transports.base import AmbiguousTransportError, TransportError
from unihome.transports.central_mips import protocol as mips_proto
from unihome.transports.central_mips.certs import CertBundle, StaticCertProvider
from unihome.transports.central_mips.ssh_bridge import CentralSshBridge, CentralSshError, CentralSshProbe
from unihome.transports.central_mips.transport import (
    CentralMipsTransport,
    _build_ssl_context_and_pins,
)
from unihome.transports.cloud.api import fold_split_devices, parse_device
from unihome.transports.cloud.mqtt_client import MqttClient as CloudMqttClient
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport, device_topics
from unihome.transports.esphome_mesh import (
    EspHomeMeshTransport,
    EspHomeProxyClient,
    EspHomeProxyPool,
    MeshDeviceSpec,
    MeshRule,
    MeshStateStore,
    NoiseCipherState,
    NoiseNNpsk0Handshake,
    ProxyCandidate,
    create_transport as create_mesh_transport,
)
from unihome.transports.esphome_mesh import transport as esphome_transport_mod
from unihome.transports.esphome_mesh.api import (
    MSG_BLE_CONN_FREE_RESP,
    MSG_BLE_DEVICE_CONN_RESP,
    MSG_BLE_GATT_ERROR_RESP,
    MSG_BLE_GATT_NOTIFY_DATA_RESP,
    MSG_BLE_GATT_SERVICES_DONE,
    MSG_BLE_GATT_SERVICES_REQ,
    MSG_BLE_GATT_SERVICES_RESP,
    MSG_BLE_GATT_WRITE_RESP,
    MSG_BLE_RAW_ADV_RESP,
    MSG_BLE_SCANNER_STATE_RESP,
    MSG_BLE_SUB_ADV_REQ,
    MSG_DEVICE_INFO_REQ,
    MSG_DEVICE_INFO_RESP,
    MSG_HELLO_REQ,
    MSG_HELLO_RESP,
    MSG_LIST_ENTITIES_DONE,
    MSG_LIST_ENTITIES_REQ,
    MSG_LIST_ENTITIES_SERVICE_RESP,
    MSG_PING_REQ,
    MSG_PING_RESP,
    NOISE_CLIENT_HELLO,
    _parse_gatt_descriptor,
    pb_encode_varint,
    pb_field_bytes,
    pb_field_fixed32,
    pb_field_str,
    pb_field_varint,
)
_load_split_part('_test_audit_S12a_part_1', globals())
_load_split_part('_test_audit_S12a_part_2', globals())


# ---------------------------------------------------------------------------
# R2[2] — EspHomeProxyClient._read_packet InvalidTag not masked by BufferError
# ---------------------------------------------------------------------------


async def test_r2_2_read_packet_invalid_tag_not_masked_by_buffer_error() -> None:
    for bad_hex in ("010000", "010010" + "00" * 16):
        client = EspHomeProxyClient("127.0.0.1")
        reader = asyncio.StreamReader()
        reader.feed_data(bytes.fromhex(bad_hex))
        reader.feed_eof()
        client._reader = reader
        client._dec_cs = NoiseCipherState(b"\x11" * 32)
        with pytest.raises(InvalidTag):
            await client._read_packet()
        assert len(reader._buffer) == 0


# ---------------------------------------------------------------------------
# R2[14] — UNIHOME_IO_HUB=0 loopback tests (Rust EsphomeStreamCodec & Python Noise)
# ---------------------------------------------------------------------------


async def _run_noise_loopback(monkeypatch, *, force_python_noise: bool) -> None:
    monkeypatch.setenv("UNIHOME_IO_HUB", "0")
    monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB", "1")
    psk = b"\x22" * 32
    psk_b64 = base64.b64encode(psk).decode("ascii")
    received_advs: list[ad.Advertisement] = []

    def _frame(msg_type: int, payload: bytes, enc_cs: Any) -> bytes:
        hdr = struct.pack(">HH", msg_type, len(payload))
        ct = enc_cs.encrypt_with_ad(b"", hdr + payload)
        return bytes((0x01, (len(ct) >> 8) & 0xFF, len(ct) & 0xFF)) + ct

    async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hello = await reader.readexactly(3)
            assert hello == NOISE_CLIENT_HELLO
            fhdr = await reader.readexactly(3)
            fbody = await reader.readexactly((fhdr[1] << 8) | fhdr[2])
            assert fbody[0] == 0x00
            hs = NoiseNNpsk0Handshake(psk, initiator=False)
            hs.read_message_1(fbody[1:])
            msg2, srv_enc, srv_dec = hs.write_message_2(b"")
            srv_hello = b"\x01server\x00"
            writer.write(bytes((0x01, 0, len(srv_hello))) + srv_hello)
            hs_resp = b"\x00" + msg2
            writer.write(bytes((0x01, 0, len(hs_resp))) + hs_resp)
            await writer.drain()

            while True:
                rh = await reader.readexactly(3)
                ct = await reader.readexactly((rh[1] << 8) | rh[2])
                pt = srv_dec.decrypt_with_ad(b"", ct)
                mtype, _mlen = struct.unpack_from(">HH", pt, 0)
                if mtype == MSG_HELLO_REQ:
                    resp = pb_field_varint(1, 1) + pb_field_varint(2, 10) + pb_field_str(4, "loop_px")
                    pkt = _frame(MSG_HELLO_RESP, resp, srv_enc)
                    # Fragment the first packet to exercise partial-read buffering
                    writer.write(pkt[:5])
                    await writer.drain()
                    await asyncio.sleep(0.01)
                    writer.write(pkt[5:])
                elif mtype == MSG_DEVICE_INFO_REQ:
                    resp = (
                        pb_field_str(2, "loop_px")
                        + pb_field_str(3, "AA:BB:CC:00:00:02")
                        + pb_field_str(4, "2026.9.0")
                        + pb_field_varint(15, 0x07)
                    )
                    writer.write(_frame(MSG_DEVICE_INFO_RESP, resp, srv_enc))
                elif mtype == MSG_LIST_ENTITIES_REQ:
                    svc = pb_field_str(1, "send_mesh_pdu") + pb_field_fixed32(2, 0x11112222)
                    writer.write(_frame(MSG_LIST_ENTITIES_SERVICE_RESP, svc, srv_enc))
                    writer.write(_frame(MSG_LIST_ENTITIES_DONE, b"", srv_enc))
                elif mtype == MSG_BLE_SUB_ADV_REQ:
                    raw_adv = ad.build_service_data_ad(0x1828, b"\x00" + mesh.k3(NET))
                    item = pb_field_varint(1, 0xA4C138112233) + pb_field_varint(2, 100) + pb_field_bytes(4, raw_adv)
                    writer.write(_frame(MSG_BLE_RAW_ADV_RESP, pb_field_bytes(1, item), srv_enc))
                elif mtype == MSG_BLE_GATT_SERVICES_REQ:
                    desc_pb = pb_field_varint(3, 0x2902) + pb_field_varint(2, 0x0013)
                    chr_pb = (
                        pb_field_varint(5, 0x2A00)
                        + pb_field_varint(2, 0x0012)
                        + pb_field_varint(3, 0x10)
                        + pb_field_bytes(4, desc_pb)
                    )
                    svc_pb = pb_field_varint(4, 0x1828) + pb_field_varint(2, 0x0010) + pb_field_bytes(3, chr_pb)
                    writer.write(_frame(MSG_BLE_GATT_SERVICES_RESP, pb_field_varint(1, 0x1122) + pb_field_bytes(2, svc_pb), srv_enc))
                    writer.write(_frame(MSG_BLE_GATT_SERVICES_DONE, pb_field_varint(1, 0x1122), srv_enc))
                elif mtype == MSG_PING_REQ:
                    writer.write(_frame(MSG_PING_RESP, b"", srv_enc))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass
        finally:
            writer.close()

    srv = await asyncio.start_server(_serve, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    if force_python_noise:
        orig_open = asyncio.open_connection

        class _NoReadReader:
            def __init__(self, inner: asyncio.StreamReader) -> None:
                self._inner = inner

            async def readexactly(self, n: int) -> bytes:
                return await self._inner.readexactly(n)

            @property
            def _buffer(self) -> bytearray:
                return self._inner._buffer

            @property
            def _eof(self) -> bool:
                return self._inner._eof

            @property
            def _exception(self) -> BaseException | None:
                return self._inner._exception

            async def _wait_for_data(self, func_name: str) -> None:
                await self._inner._wait_for_data(func_name)

            def _maybe_resume_transport(self) -> None:
                self._inner._maybe_resume_transport()

        async def open_no_read(host: str, p: int):
            r, w = await orig_open(host, p)
            return _NoReadReader(r), w

        monkeypatch.setattr(asyncio, "open_connection", open_no_read)

    client = EspHomeProxyClient(
        "127.0.0.1",
        port,
        noise_psk=psk_b64,
        on_raw_adv=lambda _n, adv: received_advs.append(adv),
    )
    try:
        info = await client.connect(timeout=12.0)
        assert info.name == "loop_px"
        assert client._native_conn_id == 0
        if force_python_noise:
            assert client._codec is None and client._dec_cs is not None
        else:
            assert client._codec is not None and client._codec.is_ready()
        await client.subscribe_bluetooth()
        for _ in range(30):
            if received_advs:
                break
            await asyncio.sleep(0.02)
        assert len(received_advs) == 1
        svcs = await client.ble_get_services(0x1122, timeout=3.0)
        assert len(svcs) == 1 and len(svcs[0].characteristics) == 1
    finally:
        await client.close()
        srv.close()
        await srv.wait_closed()


async def test_r2_14_esphome_non_io_hub_loopback_rust_and_python_noise(monkeypatch) -> None:
    await _run_noise_loopback(monkeypatch, force_python_noise=False)
    await _run_noise_loopback(monkeypatch, force_python_noise=True)

    # Plaintext multi-byte varint _read_packet + _parse_gatt_descriptor + _ping_loop timeout
    c = EspHomeProxyClient("127.0.0.1")
    reader = asyncio.StreamReader()
    big_payload = b"\xab" * 200
    pkt = b"\x00" + pb_encode_varint(len(big_payload)) + pb_encode_varint(300) + big_payload
    reader.feed_data(pkt)
    reader.feed_eof()
    c._reader = reader
    mtype, pl = await c._read_packet()
    assert mtype == 300 and pl == big_payload

    desc = _parse_gatt_descriptor(pb_field_varint(3, 0x2902) + pb_field_varint(2, 42))
    assert desc.handle == 42 and desc.uuid.startswith("00002902-")

    # _ping_loop timeout disconnect
    disc_reasons: list[str] = []
    c2 = EspHomeProxyClient("127.0.0.1", on_disconnect=lambda _n, r: disc_reasons.append(r))
    c2._connected = True
    c2._effective_ping_timing = lambda: (0.01, 0.02)  # type: ignore[method-assign]

    async def timeout_req(*_a, **_kw):
        raise TimeoutError("no pong")

    c2._request_one = timeout_req  # type: ignore[method-assign]
    await c2._ping_loop(c2._session_gen)
    assert disc_reasons and "ping timeout" in disc_reasons[0]


# ---------------------------------------------------------------------------
# R2[28] — EspHomeProxyClient._dispatch_packet skips malformed frames
# ---------------------------------------------------------------------------


def test_r2_28_esphome_dispatch_packet_skips_malformed_frames(caplog) -> None:
    client = EspHomeProxyClient("127.0.0.1")
    client._connected = True
    bad_payload = bytes.fromhex("00")  # truncated protobuf varint
    for msg_type in (
        MSG_BLE_RAW_ADV_RESP,
        MSG_BLE_GATT_NOTIFY_DATA_RESP,
        MSG_LIST_ENTITIES_SERVICE_RESP,
        MSG_BLE_SCANNER_STATE_RESP,
        MSG_BLE_CONN_FREE_RESP,
        MSG_BLE_DEVICE_CONN_RESP,
        MSG_BLE_GATT_SERVICES_RESP,
        MSG_BLE_GATT_SERVICES_DONE,
        MSG_BLE_GATT_WRITE_RESP,
        MSG_BLE_GATT_ERROR_RESP,
    ):
        client._dispatch_packet(msg_type, bad_payload)
    assert client._connected is True
    # Valid service frame still dispatches cleanly afterwards
    client._dispatch_packet(
        MSG_LIST_ENTITIES_SERVICE_RESP,
        pb_field_str(1, "send_mesh_pdu") + pb_field_fixed32(2, 0x1234),
    )
    assert "send_mesh_pdu" in client.services


# ---------------------------------------------------------------------------
# R2[50] — CentralMipsTransport._probe_ssh_upgrade coverage
# ---------------------------------------------------------------------------


async def test_r2_50_central_mips_probe_ssh_upgrade(monkeypatch) -> None:
    # 1. Disabled / missing host / existing bridge
    tr_disabled = CentralMipsTransport(EventBus(), {"host": "127.0.0.1"})
    assert await tr_disabled._probe_ssh_upgrade() is False

    tr_no_host = CentralMipsTransport(EventBus(), {"ssh": {"enabled": True, "host": ""}})
    assert await tr_no_host._probe_ssh_upgrade() is False

    # 2. _ssh_bridge_factory success and failure
    stopped: list[int] = []

    class _OkBridge:
        def __init__(self, cfg):
            pass

        async def start(self):
            return ("127.0.0.1", 18883)

        async def stop(self):
            stopped.append(1)

    tr_fac = CentralMipsTransport(
        EventBus(),
        {"ssh": {"enabled": True, "host": "10.0.0.2"}},
        ssh_bridge_factory=_OkBridge,
    )
    assert await tr_fac._probe_ssh_upgrade() is True
    assert stopped == [1]
    tr_fac._ssh_bridge = object()
    assert await tr_fac._probe_ssh_upgrade() is False

    class _FailBridge:
        def __init__(self, cfg):
            pass

        async def start(self):
            raise CentralSshError("unreachable")

        async def stop(self):
            stopped.append(2)

    tr_fail = CentralMipsTransport(
        EventBus(),
        {"ssh": {"enabled": True, "host": "10.0.0.2"}},
        ssh_bridge_factory=_FailBridge,
    )
    assert await tr_fail._probe_ssh_upgrade() is False
    assert stopped == [1, 2]

    # 3. lan_direct tcp_probe fast path
    import unihome.transports.central_mips.transport as cm_mod

    async def fake_tcp_open(host: str, port: int, timeout: float = 1.0):
        return 1.0 if port == 18889 else None

    monkeypatch.setattr(cm_mod, "tcp_probe", fake_tcp_open)
    tr_lan = CentralMipsTransport(
        EventBus(),
        {"ssh": {"enabled": True, "host": "10.0.0.2", "mode": "lan_direct", "lan_port": 18889}},
    )
    assert await tr_lan._probe_ssh_upgrade() is True
    assert tr_lan._upgraded_ssh_probe is not None
    assert tr_lan._upgraded_ssh_probe.recommended_mode == "lan_direct"

    # 4. SSH port 22 closed -> False
    async def fake_tcp_closed(*_a, **_kw):
        return None

    monkeypatch.setattr(cm_mod, "tcp_probe", fake_tcp_closed)
    tr_ssh = CentralMipsTransport(EventBus(), {"ssh": {"enabled": True, "host": "10.0.0.2"}})
    assert await tr_ssh._probe_ssh_upgrade() is False

    # 5. SSH port 22 open -> probe_central_ssh reachable / unreachable
    async def fake_tcp_ssh(host: str, port: int, timeout: float = 1.0):
        return 1.0 if port == 22 else None

    monkeypatch.setattr(cm_mod, "tcp_probe", fake_tcp_ssh)

    async def fake_probe_ok(_cfg):
        return CentralSshProbe(reachable=True, host="10.0.0.2", local_mips_port=1883, recommended_mode="ssh_tunnel")

    monkeypatch.setattr(cm_mod, "probe_central_ssh", fake_probe_ok)
    assert await tr_ssh._probe_ssh_upgrade() is True
    assert tr_ssh._upgraded_ssh_probe is not None

    async def fake_probe_fail(_cfg):
        return CentralSshProbe(reachable=False, host="10.0.0.2", error="refused")

    monkeypatch.setattr(cm_mod, "probe_central_ssh", fake_probe_fail)
    assert await tr_ssh._probe_ssh_upgrade() is False


# ---------------------------------------------------------------------------
# R2[52] — fold_split_devices huge digit suffix guard
# ---------------------------------------------------------------------------


def test_r2_52_cloud_fold_split_devices_huge_digit_suffix() -> None:
    huge_did = "1.s" + "9" * 4301
    devs = [
        parse_device({"did": "1", "model": "m", "name": "Parent"}),
        parse_device({"did": "1.s2", "model": "m", "name": "Ch2"}),
        parse_device({"did": huge_did, "model": "m", "name": "Huge"}),
    ]
    folded = fold_split_devices(devs)
    by_did = {d.did: d for d in folded}
    assert "1" in by_did and by_did["1"].extra["split_names"] == {2: "Ch2"}
    assert "1.s2" not in by_did
    assert huge_did in by_did


# ---------------------------------------------------------------------------
# DUP[3] — central_mips protocol bytearray inputs
# ---------------------------------------------------------------------------


def test_dup_3_central_mips_protocol_bytearray() -> None:
    assert mips_proto.unpack_frame(bytearray.fromhex("00")) is None
    raw = mips_proto.pack_frame(99, json.dumps({"id": 99, "result": {"ok": True}}))
    fr = mips_proto.unpack_frame(bytearray(raw))
    assert fr is not None and fr.mid == 99
    rep = mips_proto.decode_reply(bytearray(raw))
    assert rep == (99, {"id": 99, "result": {"ok": True}})
