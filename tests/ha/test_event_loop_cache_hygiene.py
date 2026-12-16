"""Regression tests ensuring event-loop callbacks never block on XG3/customizes file I/O."""
from __future__ import annotations

import builtins
import gzip
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome import runtime as rt_mod
from custom_components.unihome.core.supervisor import is_sleepy_or_passive_device
from unihome.ble import catalog as ble_catalog
from unihome.core.customizes import store as customizes_store
from unihome.transports.gateway_root.converters import catalog as xg3_catalog


def test_trim_all_caches_retains_xg3_and_customizes_and_prevents_event_loop_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After setup preload + _trim_all_caches, BLE decoding and supervisor hints do zero file I/O."""
    xg3_catalog.load()
    ble_catalog._ble_eid_table()
    customizes_store.load_customizes()

    assert xg3_catalog.is_loaded() is True
    expected_shipped = 0 if customizes_store._use_rodata() else 1
    assert customizes_store._shipped.cache_info().currsize == expected_shipped

    rt_mod._trim_all_caches(None)

    assert xg3_catalog.is_loaded() is True
    assert customizes_store._shipped.cache_info().currsize == expected_shipped

    opened: list[str] = []
    real_open = builtins.open

    def _guarded_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    def _boom_gzip(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("blocking gzip.open called after _trim_all_caches")

    monkeypatch.setattr(builtins, "open", _guarded_open)
    monkeypatch.setattr(gzip, "open", _boom_gzip)

    convs = ble_catalog.resolve_ble_convs("miaomiaoc.sensor_ht.t2", 0x055B, 0x1004)
    sleepy = is_sleepy_or_passive_device(
        SimpleNamespace(did="123", model="miaomiaoc.sensor_ht.t2", protocol="ble", extra=None, urn="")
    )
    mains = is_sleepy_or_passive_device(
        SimpleNamespace(did="456", model="lumi.plug.mmeu01", protocol="zigbee", extra=None, urn="")
    )

    assert len(convs) >= 1
    assert sleepy is True
    assert mains is False
    assert opened == []


@pytest.mark.asyncio
async def test_setup_preloads_xg3_ble_and_customizes_off_event_loop(
    hass: Any,
    harness: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under .rodata, setup avoids hydrating full xg3/BLE/customizes dicts while preventing file I/O; fallback files still preload off-loop."""
    xg3_catalog.clear_cache()
    ble_catalog._BLE_EID_TABLE = None
    customizes_store.clear_shipped_cache()

    if xg3_catalog._use_rodata() and customizes_store._use_rodata():
        assert xg3_catalog.is_loaded() is True
        entry = await harness.setup()
        assert xg3_catalog.load.cache_info().currsize == 0
        assert ble_catalog._BLE_EID_TABLE is None
        assert customizes_store._shipped.cache_info().currsize == 0
        # Zero file I/O when resolving lookups after setup under .rodata.
        with monkeypatch.context() as mp:
            mp.setattr(
                gzip,
                "open",
                lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unexpected gzip.open")),
            )
            assert len(ble_catalog.resolve_ble_convs("miaomiaoc.sensor_ht.t2", 0x055B, 0x1004)) >= 1
            assert is_sleepy_or_passive_device(
                SimpleNamespace(did="123", model="miaomiaoc.sensor_ht.t2", protocol="ble", extra=None, urn="")
            ) is True
        await hass.config_entries.async_unload(entry.entry_id)

    # Fallback path (e.g. non-default DATA paths) still preloads in executor off-loop.
    monkeypatch.setattr(xg3_catalog, "_use_rodata", lambda: False)
    monkeypatch.setattr(customizes_store, "_use_rodata", lambda: False)
    xg3_catalog.clear_cache()
    ble_catalog._BLE_EID_TABLE = None
    customizes_store.clear_shipped_cache()

    assert xg3_catalog.is_loaded() is False
    assert ble_catalog._BLE_EID_TABLE is None
    assert customizes_store._shipped.cache_info().currsize == 0

    await harness.setup()

    assert xg3_catalog.is_loaded() is True
    assert ble_catalog._BLE_EID_TABLE is not None
    assert customizes_store._shipped.cache_info().currsize == 1
    customizes_store.clear_shipped_cache()
    xg3_catalog.clear_cache()
    ble_catalog._BLE_EID_TABLE = None
