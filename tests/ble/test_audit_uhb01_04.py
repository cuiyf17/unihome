"""Regression tests for Round 2 UniHome BLE / ESPHome API audit items UHB-01..UHB-04."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from unihome.ble import (
    BTHOME_V2_UUID16,
    BleAdapter,
    BleSettings,
    BTHomeError,
    mesh,
    parse_bthome,
)
from unihome.ble import adapter as adapter_mod
from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.core.types import TransportKind
from unihome.transports.esphome_mesh import api as esphome_api
from unihome.transports.esphome_mesh import pool as esphome_pool

NET = bytes.fromhex("0102030405060708090a0b0c0d0e0f10")
APP = bytes.fromhex("1112131415161718191a1b1c1d1e1f20")


# ---- UHB-01 ---------------------------------------------------------------

def test_uhb01_rejects_reserved_bit1_and_uses_adv_mac() -> None:
    # Audit vector: 42 665544332211 0164 (bit 1 is reserved in official BTHome v2)
    bad = bytes.fromhex("426655443322110164")
    with pytest.raises(BTHomeError, match="reserved"):
        parse_bthome(BTHOME_V2_UUID16, bad, mac="AA:BB:CC:DD:EE:01")

    bus = EventBus()
    adp = BleAdapter(bus, settings=BleSettings(accept_bthome_plain=True))
    assert adp.ingest_bthome(BTHOME_V2_UUID16, bad, -60, mac="AA:BB:CC:DD:EE:01") == 0
    assert adp.stats["bad_frame"] == 1
    assert "11:22:33:44:55:66" not in adp._devs


# ---- UHB-02 ---------------------------------------------------------------

def test_uhb02_dedups_plaintext_trigger_bthome_without_packet_id(monkeypatch: pytest.MonkeyPatch) -> None:
    t_now = [100.0]
    monkeypatch.setattr(adapter_mod.time, "monotonic", lambda: t_now[0])

    bus = EventBus()
    events: list = []
    bus.subscribe(busmod.EVENT, events.append)
    adp = BleAdapter(bus, settings=BleSettings(accept_bthome_plain=True))

    # 44 3a 01: v2, plaintext, trigger-based, button press, no packet ID (0x00)
    raw = bytes.fromhex("443a01")
    mac = "AA:BB:CC:DD:EE:44"

    assert adp.ingest_bthome(BTHOME_V2_UUID16, raw, -60, mac=mac, source_node="proxy1") == 1
    assert len(events) == 1

    # Duplicate forwarded by a second proxy shortly after is dropped
    t_now[0] += 0.2
    assert adp.ingest_bthome(BTHOME_V2_UUID16, raw, -55, mac=mac, source_node="proxy2") == 0
    assert adp.stats["duplicate"] == 1
    assert len(events) == 1

    # After the short dedup window expires, a new press fires again
    t_now[0] += 2.0
    assert adp.ingest_bthome(BTHOME_V2_UUID16, raw, -58, mac=mac, source_node="proxy1") == 1
    assert len(events) == 2


# ---- UHB-03 ---------------------------------------------------------------

def test_uhb03_reemits_cached_completed_rx_block_ack() -> None:
    seq_box = [10]

    def next_seq() -> int:
        seq_box[0] += 1
        return seq_box[0]

    tx = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0022)
    rx = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0001, next_seq=next_seq)

    # Build a 3-segment access payload (long vendor payload > 24 bytes)
    access = bytes([0xC0, 0x8F, 0x03]) + bytes(range(26))
    pdus, _ = tx.build_access_pdus(0x0001, access, seq=100, ttl=4)
    assert len(pdus) >= 3

    got_msgs = []
    for p in pdus:
        got_msgs.extend(rx.ingest_network_pdu(p))
    assert len(got_msgs) == 1
    first_acks = rx.pop_pending_segment_acks()
    assert len(first_acks) == 1

    # Replay the exact raw segment PDUs (simulating lost ACK)
    replayed_msgs = []
    for p in pdus:
        replayed_msgs.extend(rx.ingest_network_pdu(p))
    assert replayed_msgs == []
    assert rx.stats["replayed"] == len(pdus)
    re_acks = rx.pop_pending_segment_acks()
    assert re_acks == first_acks

    # Also test a retransmission carrying a new network seq with the same (iv, src, dst, seq_zero)
    rebuilt_pdus, _ = tx.build_access_pdus(0x0001, access, seq=100, ttl=3)
    assert rebuilt_pdus[0] != pdus[0]
    assert rx.ingest_network_pdu(rebuilt_pdus[0]) == []
    assert rx.pop_pending_segment_acks() == first_acks


@pytest.mark.asyncio
async def test_uhb03_pool_requeues_segment_ack_on_tx_failure() -> None:
    dec = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0001)
    ack_pdu = b"\x01\x02\x03\x04\x05"
    pool = esphome_pool.EspHomeProxyPool(
        MagicMock(), MagicMock(), decoder=dec, source=TransportKind.ESPHOME_MESH
    )
    sess = SimpleNamespace(
        proxy_key="p1",
        ble_mac="AA:BB:CC:DD:EE:01",
        ble_addr_int=0xAABBCCDDEE01,
        handle_data_in=10,
        mtu=23,
    )
    client = SimpleNamespace(connected=True)
    pool._sessions = {"p1": sess}
    pool._clients = {"p1": client}
    pool._select_ordered_gatt_sessions = lambda: [(sess, client)]  # type: ignore[method-assign]

    with patch.object(
        esphome_pool, "_write_gatt_chunks_paced", new_callable=AsyncMock, side_effect=RuntimeError("link dropped")
    ):
        await pool._send_segment_acks([ack_pdu])

    assert dec.pop_pending_segment_acks() == [ack_pdu]


# ---- UHB-04 ---------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_pb",
    [
        b"\x08\x01\x00\x01",        # field number 0
        b"\x09\x01\x02\x03",        # truncated fixed64 (wtype=1)
        b"\x0d\x01\x02",            # truncated fixed32 (wtype=5)
        b"\x1a\x05\x01",            # truncated length-delimited (wtype=2)
        b"\x0b",                    # unsupported wire type 3
        b"\x0c",                    # unsupported wire type 4
        b"\x0e",                    # unsupported wire type 6
    ],
)
def test_uhb04_pb_iter_views_raises_on_malformed_or_truncated(bad_pb: bytes) -> None:
    with pytest.raises(ValueError):
        list(esphome_api.pb_iter_views(bad_pb))


@pytest.mark.asyncio
async def test_uhb04_truncated_gatt_responses_do_not_resolve_pending_futures() -> None:
    client = esphome_api.EspHomeProxyClient("127.0.0.1", name="test-proxy")
    loop = asyncio.get_running_loop()
    addr = 0x112233445566
    handle = 7
    addr_handle = esphome_api.pb_field_varint(1, addr) + esphome_api.pb_field_varint(2, handle)
    trailing_trunc = bytes.fromhex("1a0501")

    fut_write: asyncio.Future[None] = loop.create_future()
    client._pending_write[(addr, handle)] = fut_write
    client._dispatch_packet(esphome_api.MSG_BLE_GATT_WRITE_RESP, addr_handle + trailing_trunc)
    assert not fut_write.done()
    assert (addr, handle) in client._pending_write

    fut_notify: asyncio.Future[None] = loop.create_future()
    client._pending_notify[(addr, handle)] = fut_notify
    client._dispatch_packet(esphome_api.MSG_BLE_GATT_NOTIFY_RESP, addr_handle + trailing_trunc)
    assert not fut_notify.done()
    assert (addr, handle) in client._pending_notify

    fut_conn: asyncio.Future = loop.create_future()
    client._pending_conn[addr] = fut_conn
    conn_payload = (
        esphome_api.pb_field_varint(1, addr)
        + esphome_api.pb_field_varint(2, 1)
        + esphome_api.pb_field_varint(3, 247)
        + trailing_trunc
    )
    client._dispatch_packet(esphome_api.MSG_BLE_DEVICE_CONN_RESP, conn_payload)
    assert not fut_conn.done()
    assert addr not in client._ble_connected_addrs

    fut_svcs: asyncio.Future = loop.create_future()
    client._pending_services[addr] = ([], fut_svcs)
    client._dispatch_packet(
        esphome_api.MSG_BLE_GATT_SERVICES_DONE,
        esphome_api.pb_field_varint(1, addr) + trailing_trunc,
    )
    assert not fut_svcs.done()

    client.connections_free = 3
    client.connections_limit = 3
    client._dispatch_packet(
        esphome_api.MSG_BLE_CONN_FREE_RESP,
        esphome_api.pb_field_varint(1, 1) + trailing_trunc,
    )
    assert client.connections_free == 3
