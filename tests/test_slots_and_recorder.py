"""Tests for ``__slots__`` enforcement, ``_unrecorded_attributes``, diagnostics, and ``device_extended_detail``."""
# ruff: noqa: E402

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

STUBS = Path(__file__).resolve().parent.parent / "tests" / "ha" / "stubs"
if str(STUBS) not in sys.path:
    sys.path.insert(0, str(STUBS))

from custom_components.unihome.core.device_notices import DeviceNotices
from custom_components.unihome.core.spec_store import SpecStore
from custom_components.unihome.diagnostics import async_get_config_entry_diagnostics
from custom_components.unihome.driver_registry import DriverSpec
from custom_components.unihome.entity import UniHomeEntity
from custom_components.unihome.ws.panel import ws_device_extended_detail
from unihome.ble.adapter import BleAdapter, ProxyObs
from unihome.core.bus import EventBus
from unihome.transports.cloud.rc4 import RC4
from unihome.transports.miio_lan.protocol import Codec


def test_hot_internal_models_use_slots_without_dict() -> None:
    rt_stub = SimpleNamespace(
        hass=SimpleNamespace(entry=SimpleNamespace(entry_id="e1"), data={}),
        entry=SimpleNamespace(entry_id="e1"),
        stack=SimpleNamespace(devices={}, transports=lambda: []),
        hub=SimpleNamespace(devices={}),
        logs=SimpleNamespace(records=[]),
    )
    dn = DeviceNotices(rt_stub)
    ss = SpecStore()
    rc4 = RC4(b"secret-key-material")
    codec = Codec(b"0123456789abcdef")
    ble = BleAdapter(EventBus())
    obs = ProxyObs(rssi_ewma=-60.0, last_rssi=-60)
    drv = DriverSpec(key="tuya", module_path="unihome.platforms.tuya")

    for obj in (dn, ss, rc4, codec, ble, obs, drv):
        assert not hasattr(obj, "__dict__"), f"{type(obj).__name__} should not have __dict__"
    assert "__slots__" in UniHomeEntity.__dict__


def test_unrecorded_attributes_and_ws_extended_detail_and_diagnostics() -> None:
    unrec = UniHomeEntity._unrecorded_attributes
    assert {"rssi", "proxy_rssi", "heartbeat_count", "frame_counter", "raw_spec"}.issubset(unrec)

    sent: list[tuple[int, dict]] = []

    class _Conn:
        def __init__(self) -> None:
            self.tasks: list[asyncio.Task[object]] = []

        def send_result(self, mid: int, payload: dict) -> None:
            sent.append((mid, payload))

        def send_error(self, mid: int, code: str, msg: str) -> None:
            raise AssertionError((mid, code, msg))

    conn = _Conn()
    entry = SimpleNamespace(entry_id="e1", title="UniHome", data={"token": "secret123"}, options={}, unique_id="u1", runtime_data=None)
    rt = SimpleNamespace(
        hass=SimpleNamespace(data={}, config_entries=SimpleNamespace(async_entries=lambda _d: [entry])),
        entry=entry,
        hub=SimpleNamespace(devices={}),
        stack=SimpleNamespace(
            devices={"did1": SimpleNamespace(model="m.1", urn="urn:x", protocol="ble", mac="AA:BB:CC:DD:EE:FF")},
            transports=lambda: [],
            snapshot=lambda: {},
        ),
        transport_rows=lambda: [],
        status=lambda: {},
        pins={},
        pending_pins={},
        excluded=set(),
        filters={},
        logs=SimpleNamespace(records=[]),
    )
    entry.runtime_data = rt

    async def _run() -> dict:
        ws_device_extended_detail.__wrapped__(rt.hass, conn, {"id": 7, "did": "did1"})
        if conn.tasks:
            await asyncio.gather(*conn.tasks)
        return await async_get_config_entry_diagnostics(rt.hass, entry)

    diag = asyncio.run(_run())
    assert sent and sent[0][1]["ok"] is True
    assert sent[0][1]["spec_summary"]["model"] == "m.1"
    assert "performance" in diag
    assert diag["performance"]["native"]["backend"] == "rust-native-abi3"
    assert diag["performance"]["catalog_engine"]["rodata_embedded"] is True
    assert "drivers" in diag["performance"]
