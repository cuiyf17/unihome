"""Regression tests for syncing Mi Home app room changes into Home Assistant / UniHome."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from custom_components.unihome.core.cloud import CloudAccountManager
from custom_components.unihome.runtime import UniHomeRuntime


class _MemStore:
    def __init__(self, _key: str) -> None:
        self.data: dict = {}

    async def async_load(self):
        return self.data or None

    async def async_save(self, data) -> None:
        self.data = dict(data)


async def test_incremental_refresh_reports_updated_rooms(monkeypatch: pytest.MonkeyPatch) -> None:
    mgr = CloudAccountManager(None, store_factory=lambda k: _MemStore(k), client_id="c1")
    mgr._allow_session = True
    mgr.api = SimpleNamespace()
    mgr.data = {
        "user_id": "u1",
        "region": "cn",
        "devices": [
            {"did": "1001", "model": "lemesh.light.wy0c15", "name": "Lamp 1", "room": "客厅", "home": "家"},
            {"did": "1002", "model": "lemesh.light.wy0c15", "name": "Lamp 2", "room": "书房", "home": "家"},
            {"did": "1003", "model": "lemesh.light.wy0c15", "name": "Lamp 3", "room": "", "home": "家"},
        ],
        "ble_mesh_keys": {"1001": {"dev_key": "aa" * 16}},
        "bindkeys": {},
    }

    async def _fake_run_sync(_api, _region, *, want_central_cert: bool = False):
        _ = want_central_cert
        return SimpleNamespace(
            user_id="u1",
            region="cn",
            devices=[
                SimpleNamespace(did="1001", model="lemesh.light.wy0c15", name="Lamp 1"),
                SimpleNamespace(did="1002", model="lemesh.light.wy0c15", name="Lamp 2"),
                SimpleNamespace(did="1003", model="lemesh.light.wy0c15", name="Lamp 3"),
            ],
            homes=[
                SimpleNamespace(
                    id="h1",
                    name="家",
                    dids=[],
                    rooms=[
                        SimpleNamespace(id="r1", name="主卧", dids=["1001"]),
                        SimpleNamespace(id="r2", name="书房", dids=["1002"]),
                        SimpleNamespace(id="r3", name="厨房", dids=["1003"]),
                    ],
                )
            ],
            rooms={},
            bindkeys={},
            central_cert=None,
        )

    monkeypatch.setattr(mgr, "_run_sync", _fake_run_sync)
    res = await mgr.async_refresh_devices_incremental()
    assert res["ok"] is True
    assert res["updated_rooms"] == {
        "1001": {"old_room": "客厅", "room": "主卧", "home": "家"},
        "1003": {"old_room": "", "room": "厨房", "home": "家"},
    }


async def test_async_sync_cloud_rooms_updates_matching_or_empty_and_preserves_manual_override(
    hass,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_reg = ar.async_get(hass)
    dev_reg = dr.async_get(hass)

    area_living = area_reg.async_get_or_create("客厅")
    area_balcony = area_reg.async_get_or_create("阳台")

    dev1 = SimpleNamespace(id="dev_1", area_id=area_living.id)
    dev2 = SimpleNamespace(id="dev_2", area_id=None)
    dev3 = SimpleNamespace(id="dev_3", area_id=area_balcony.id)
    devs = {"1001": dev1, "1002": dev2, "1003": dev3}

    updated_calls: list[tuple[str, str]] = []

    def _upd_device(dev_id: str, **kw):
        aid = kw.get("area_id")
        updated_calls.append((dev_id, aid))
        for d in devs.values():
            if d.id == dev_id:
                d.area_id = aid
                return d
        return None

    monkeypatch.setattr(dev_reg, "async_update_device", _upd_device)

    hub_infos = {
        "1001": SimpleNamespace(did="1001", extra={"room": "客厅", "home": "家"}),
        "1002": SimpleNamespace(did="1002", extra={}),
        "1003": SimpleNamespace(did="1003", extra={"room": "客厅", "home": "家"}),
    }

    rt = object.__new__(UniHomeRuntime)
    rt.hass = hass
    rt._stopped = False
    rt.excluded = set()
    rt._dev_reg_sig = {"1001": ("sig",), "1002": ("sig",)}
    rt._panel_subs = None
    rt.hub = SimpleNamespace(device=lambda did: hub_infos.get(did))
    rt._lookup_ha_device = lambda _reg, did: devs.get(did)
    rt.panel_push = MagicMock()

    moved = await rt.async_sync_cloud_rooms({
        "1001": {"old_room": "客厅", "room": "主卧", "home": "家"},
        "1002": {"old_room": "", "room": "厨房", "home": "家"},
        "1003": {"old_room": "客厅", "room": "书房", "home": "家"},
    })
    assert moved == 2
    assert hub_infos["1001"].extra["room"] == "主卧"
    assert hub_infos["1002"].extra["room"] == "厨房"
    assert area_reg.async_get_area(dev1.area_id).name == "主卧"
    assert area_reg.async_get_area(dev2.area_id).name == "厨房"
    # Manual HA area override ("阳台" != old_room "客厅") is preserved unless force=True.
    assert area_reg.async_get_area(dev3.area_id).name == "阳台"
    assert "1001" not in rt._dev_reg_sig
    assert "1002" not in rt._dev_reg_sig

    moved_force = await rt.async_sync_cloud_rooms(
        {"1003": {"old_room": "客厅", "room": "书房", "home": "家"}},
        force=True,
    )
    assert moved_force == 1
    assert area_reg.async_get_area(dev3.area_id).name == "书房"
