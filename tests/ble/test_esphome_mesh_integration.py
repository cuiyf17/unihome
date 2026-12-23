# ruff: noqa: E402, F401, F811, F821, F822
"""Integration tests for BLE optimizations, Mesh 2.0 TX/RX, and ESPHome Mesh transport."""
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
import os
import struct
import time
from types import SimpleNamespace
from typing import Any

import pytest

from unihome.ble import ad, bthome, catalog, mesh, mibeacon
from unihome.ble.adapter import BleAdapter, BleKeyInfo, CachedKeyProvider, MeshNode
from unihome.ble.sources import HaBluetoothSource
from unihome.core import bus as busmod
from unihome.core.bus import AvailEvent, EventBus
from unihome.core.hub import Hub
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind
from unihome.router import TransportRouter
from unihome.transports.base import DeviceOffline, NotSupported
from unihome.platforms.esphome.manager import EspHomeManager, EspHomeNodeSpec
from unihome.transports.esphome_mesh import (
    CAND_BACKOFF_MAX_S,
    CAND_BACKOFF_MIN_S,
    CONTROLLER_RPL_DEFAULT,
    GATT_PROXY_DATA_IN_UUID,
    GATT_PROXY_DATA_OUT_UUID,
    GATT_PROXY_SERVICE_UUID,
    STARTUP_SEQ_STRIDE,
    EspHomeApiError,
    EspHomeMeshTransport,
    EspHomeProxyClient,
    EspHomeProxyPool,
    MeshDeviceSpec,
    MeshRule,
    MeshStateStore,
    NoiseNNpsk0Handshake,
    ProxyCandidate,
)
from unihome.transports.esphome_mesh.api import (
    MSG_BLE_CONN_FREE_RESP,
    MSG_BLE_DEVICE_CONN_RESP,
    MSG_BLE_DEVICE_REQ,
    MSG_BLE_GATT_NOTIFY_DATA_RESP,
    MSG_BLE_GATT_NOTIFY_REQ,
    MSG_BLE_GATT_NOTIFY_RESP,
    MSG_BLE_GATT_SERVICES_DONE,
    MSG_BLE_GATT_SERVICES_REQ,
    MSG_BLE_GATT_SERVICES_RESP,
    MSG_BLE_GATT_WRITE_REQ,
    MSG_BLE_RAW_ADV_RESP,
    MSG_BLE_SUB_ADV_REQ,
    MSG_DEVICE_INFO_REQ,
    MSG_DEVICE_INFO_RESP,
    MSG_EXECUTE_SERVICE_REQ,
    MSG_HELLO_REQ,
    MSG_HELLO_RESP,
    MSG_LIST_ENTITIES_DONE,
    MSG_LIST_ENTITIES_REQ,
    MSG_LIST_ENTITIES_SERVICE_RESP,
    NOISE_CLIENT_HELLO,
    pb_encode_varint,
    pb_field_bytes,
    pb_field_fixed32,
    pb_field_str,
    pb_field_varint,
    pb_iter_views,
)
_load_split_part('_test_esphome_mesh_integration_part_1', globals())
_load_split_part('_test_esphome_mesh_integration_part_2', globals())
_load_split_part('_test_esphome_mesh_integration_part_3', globals())


async def test_esphome_mesh_unacked_verify_marks_unreachable_and_fails_next_write() -> None:
    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={"m_lost": MeshDeviceSpec(did="m_lost", mac=MAC1, pri_address=0x0021, category="switch")},
    )
    avails: list[AvailEvent] = []
    bus.subscribe(busmod.AVAILABILITY, avails.append)
    tr = EspHomeMeshTransport(
        bus,
        state,
        ack_timeout_s=0.04,
        command_verify=True,
        command_retries=1,
        verify_wait_s=0.04,
        verify_get_wait_s=0.04,
        health_monitor=False,
    )

    async def _silent_send(_pdus, **_kw):
        return True, "gatt_proxy", "ok"

    tr.pool.send_mesh_pdus_detailed = _silent_send  # type: ignore[method-assign]
    try:
        res = await tr.set_props([PropValue(PropKey("m_lost", 2, 1), True)])
        assert res[0].code == 1
        await asyncio.sleep(0.22)
        assert tr.verify_stats()["command_verify_stats"]["unacked"] == 1
        assert any(a[0] == "m_lost" and a[1] is False and getattr(a, "origin", None) is tr for a in avails)
        with pytest.raises(DeviceOffline):
            await tr.set_props([PropValue(PropKey("m_lost", 2, 1), False)])
    finally:
        await tr.stop()


async def test_esphome_mesh_has_push_verified_and_cross_source_correlator() -> None:
    from unihome.transports._common import mark_connected

    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        devices={
            "hb01_1": MeshDeviceSpec(
                did="hb01_1",
                mac=MAC1,
                pri_address=0x0040,
                model="linp.sensor_occupy.hb01",
                category="sensor",
            )
        },
    )
    adapter = BleAdapter(bus)
    tr = EspHomeMeshTransport(bus, state, adapter=adapter)
    mark_connected(tr)
    try:
        # Before receiving live property push, has_verified_push MUST stay False so polling is not blackholed.
        assert tr.can_reach("hb01_1") is True
        assert tr.has_push("hb01_1") is False
        assert tr.has_verified_push("hb01_1") is False

        # Correlator waiter resolves when a Mesh status arrives through cross-source adapter ingestion.
        waiter = tr.correlator.register(0x0040, 2, 1)
        pdu = mesh.build_unsegmented_access_pdu(
            net_key=NET,
            app_key=APP,
            iv_index=0,
            seq=11,
            src=0x0040,
            dst=state.unicast_address,
            access=mesh.OP_MIOT_STATUS + bytes([2, 1]) + b"\x01\x00\x00\x00" + bytes([1, mesh.MIOT_TYPE_BOOL]),
        )
        adapter.ingest_mesh_pdu(pdu, source=TransportKind.BLE, source_node="ha_bt")
        assert waiter.done() and waiter.result().data["siid"] == 2
        assert tr.has_push("hb01_1") is True
        assert tr.has_verified_push("hb01_1") is True
        assert tr.verify_stats()["heard_devices"] == 1

        tr.mark_device_reset("hb01_1")
        assert tr.has_verified_push("hb01_1") is False
    finally:
        await tr.stop()


def test_ha_bluetooth_source_subscribes_mesh_mac_and_ingests_raw_0x2a(monkeypatch) -> None:
    import sys
    import types

    registered_matchers: list[Any] = []
    addr_cbs: dict[str, list[Any]] = {}
    addr_unsub_calls: list[str] = []

    def fake_register_cb(_hass, cb, matcher, _mode):
        registered_matchers.append((cb, matcher))
        return lambda: None

    def fake_register_adv(_hass, cb, address: str):
        addr_cbs.setdefault(address, []).append(cb)

        def _unsub():
            addr_unsub_calls.append(address)
            addr_cbs.pop(address, None)

        return _unsub

    fake_bt = types.ModuleType("homeassistant.components.bluetooth")
    fake_bt.BluetoothScanningMode = SimpleNamespace(PASSIVE="passive")
    fake_bt.async_register_callback = fake_register_cb
    fake_bt.async_register_advertisement_callback = fake_register_adv
    if "homeassistant" not in sys.modules:
        monkeypatch.setitem(sys.modules, "homeassistant", types.ModuleType("homeassistant"))
    if "homeassistant.components" not in sys.modules:
        monkeypatch.setitem(
            sys.modules, "homeassistant.components", types.ModuleType("homeassistant.components")
        )
    monkeypatch.setattr(sys.modules["homeassistant.components"], "bluetooth", fake_bt, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", fake_bt)

    bus = EventBus()
    props: list[PropValue] = []
    bus.subscribe(busmod.PROP, props.append)
    adapter = BleAdapter(bus)
    dec = mesh.MeshDecoder(NET, APP, iv_index=0, own_address=0x0001)
    adapter.set_mesh(dec, [MeshNode(did="hb01_did", address=0x0050, mac=MAC1, category="sensor")])

    src = HaBluetoothSource(adapter, SimpleNamespace())
    assert src.start() is True
    assert MAC1 in addr_cbs

    # Send raw 0x2A-only Mesh PDU (no FE95 / 1828 service_data) via the per-MAC callback.
    pdu = mesh.build_unsegmented_access_pdu(
        net_key=NET,
        app_key=APP,
        iv_index=0,
        seq=5,
        src=0x0050,
        dst=0x0001,
        access=mesh.OP_MIOT_STATUS + bytes([2, 1]) + b"\x01\x00\x00\x00" + bytes([1, mesh.MIOT_TYPE_BOOL]),
    )
    raw_ad = ad.build_ad_structure(ad.AD_MESH_MESSAGE, pdu)
    svc_info = SimpleNamespace(
        address=MAC1,
        name="",
        rssi=-58,
        source="esphome-px1",
        service_data={},
        manufacturer_data={},
        service_uuids=[],
        raw=raw_ad,
    )
    for cb in addr_cbs[MAC1]:
        cb(svc_info)

    assert any(p.key == PropKey("hb01_did", 2, 1) and p.value is True for p in props)

    # Removing the node unsubscribes the per-MAC callback cleanly.
    adapter.set_mesh(dec, [])
    assert MAC1 in addr_unsub_calls
    src.stop()


def test_pool_build_proxy_row_preserves_host_for_shared_node() -> None:
    pool = EspHomeProxyPool(BleAdapter(EventBus()), MeshStateStore())
    pool._shared_nodes.add("esp32-bluetooth-proxy")
    pool._clients["esp32-bluetooth-proxy"] = SimpleNamespace(
        host="10.10.10.200",
        port=6053,
        connected=True,
        connections_free=0,
        supports_adv_tx=True,
        subscription_conflict=True,
        subscription_confirmed=False,
        scanner_state=None,
        scanner_mode=None,
        rtt_ms=12.4,
    )
    row = pool.proxies["esp32-bluetooth-proxy"]
    assert row["host"] == "10.10.10.200"
    assert row["port"] == 6053
    assert row["subscription_conflict"] is True


@pytest.mark.asyncio
async def test_esphome_mesh_pushed_key_and_conflict_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    from unihome.transports._common import mark_connected
    from unihome.transports.base import NotSupported, TransportError

    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        unicast_address=0x0001,
        seq=50,
        devices={
            "hb01_1": MeshDeviceSpec(
                did="hb01_1",
                mac=MAC1,
                pri_address=0x0040,
                model="linp.sensor_occupy.hb01",
                category="sensor",
            ),
            "sleepy_1": MeshDeviceSpec(
                did="sleepy_1",
                mac="AA:BB:CC:DD:EE:02",
                pri_address=0x0041,
                model="lumi.sensor_motion.agl02",
                category="motion_sensor",
            ),
        },
    )
    adapter = BleAdapter(bus)
    tr = EspHomeMeshTransport(bus, state, adapter=adapter)
    mark_connected(tr)
    try:
        # Receiving illuminance (2, 5) must NOT mark occupancy (2, 1) as pushed.
        pdu_lux = mesh.build_unsegmented_access_pdu(
            net_key=NET,
            app_key=APP,
            iv_index=0,
            seq=12,
            src=0x0040,
            dst=state.unicast_address,
            access=mesh.OP_MIOT_STATUS + bytes([2, 5]) + b"\x20\x00\x00\x00" + bytes([5, mesh.MIOT_TYPE_NUMBER]),
        )
        adapter.ingest_mesh_pdu(pdu_lux, source=TransportKind.BLE, source_node="ha_bt")
        assert tr.has_verified_push("hb01_1") is True
        assert tr.has_pushed_key("hb01_1", 2, 5) is True
        assert tr.has_pushed_key("hb01_1", 2, 1) is False

        # All connected proxies reporting subscription_conflict disables has_push and fails over get_props
        # when no active GATT proxy connection slots are available.
        tr.pool._clients["p1"] = SimpleNamespace(
            connected=True, subscription_conflict=True, close=lambda: asyncio.sleep(0)
        )
        assert tr.pool.has_unconflicted_proxy is False
        assert tr.pool.has_gatt_proxy is False
        tr.pool._clients["p1"].supports_active_connections = True
        tr.pool._clients["p1"].connections_free = 1
        assert tr.pool.has_gatt_proxy is True
        tr.pool._clients["p1"].supports_active_connections = False
        tr.pool._clients["p1"].connections_free = 0
        assert tr.pool.has_gatt_proxy is False
        assert tr.has_push("hb01_1") is False
        assert tr.has_verified_push("hb01_1") is False
        assert tr.has_pushed_key("hb01_1", 2, 5) is False
        with pytest.raises(TransportError, match="subscription conflict"):
            await tr.get_props([PropKey("hb01_1", 2, 1)])

        # Clear conflict: sleepy cache valid within 60s, bypassed once older than 60s.
        tr.pool._clients["p1"].subscription_conflict = False
        assert tr.pool.has_unconflicted_proxy is True
        assert tr.has_pushed_key("hb01_1", 2, 5) is True

        tr._cache_prop_value("sleepy_1", 2, 1, True)
        res = await tr.get_props([PropKey("sleepy_1", 2, 1)])
        assert res and res[0].value is True

        tr._cached_prop_ts[("sleepy_1", 2, 1)] -= 120.0
        with pytest.raises(NotSupported, match="passive/battery mesh device"):
            await tr.get_props([PropKey("sleepy_1", 2, 1)])
    finally:
        await tr.stop()
