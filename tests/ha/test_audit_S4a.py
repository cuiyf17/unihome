# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for UniHome audit slice S4a_cc_core."""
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
import gc
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.unihome import diagnostics as diag_mod
from custom_components.unihome.core import filters as flt
from custom_components.unihome.core import latency_store
from custom_components.unihome.core import stack_adapter as sa
from custom_components.unihome.core.cloud import CloudAccountManager, LoginError
from custom_components.unihome.core.device_notices import DeviceNotices
from custom_components.unihome.core.ha_entity_cards import build_ha_entity_card_row
from custom_components.unihome.core.light_groups import LightGroupManager, UniHomeLightGroupEntity
from custom_components.unihome.core.login_flow import CloudLoginSteps
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.core.reauth import ReauthSteps
from custom_components.unihome.core.redact import REDACTED, mask_middle, scrub
from custom_components.unihome.core.supervisor import ISSUE_CENTRAL, Supervisor
from custom_components.unihome.core.wizard import RootWizard
from unihome.core.types import DeviceInfo, TransportKind
from unihome.transports.cloud.account import AccountSnapshot

from .conftest import DOMAIN
_load_split_part('_test_audit_S4a_part_1', globals())
_load_split_part('_test_audit_S4a_part_2', globals())


async def test_cloud_mesh_key_error_preservation_mutation_locking_and_singleflight_cancel() -> None:
    stores: dict[str, _MemStore] = {}
    mgr = CloudAccountManager(None, store_factory=lambda k: stores.setdefault(k, _MemStore(k)))
    mgr._allow_session = True
    mgr.data = {
        "region": "cn",
        "auth_style": "oauth",
        "user_id": "u1",
        "devices": [{"did": "101", "model": "m1", "name": "D1", "protocol": "mesh"}],
        "bindkeys": {},
        "ble_mesh_keys": {},
    }

    # [77] Legacy fallback returning empty must NOT wipe primary AuthError
    class AuthError(Exception):
        pass

    class _PrimaryApi:
        style = "legacy"

        async def ble_mesh_keys(self, *_a):
            raise AuthError("401 unauthorized")

    class _EmptyLeg:
        async def blemesh_ctl_info(self, *_a):
            return {}

        async def blemesh_query_dev(self, *_a):
            return []

    mgr.api = _PrimaryApi()
    mgr._open_sibling_legacy_api = AsyncMock(return_value=_EmptyLeg())  # type: ignore[method-assign]
    auth_calls: list[BaseException] = []
    mgr.on_auth_error = auth_calls.append
    res_bk = await mgr.async_sync_ble_mesh_keys(["101"])
    assert res_bk["ok"] is False
    assert mgr.auth_failed is True and len(auth_calls) == 1

    # [149] Direct mutation during _run_sync bumps snapshot_version so stale incremental refresh aborts
    sync_started = asyncio.Event()
    sync_release = asyncio.Event()

    async def _inc_sync(_api, _region, **_kw):
        sync_started.set()
        await sync_release.wait()
        return _make_snap(["101"], uid="u1")

    mgr._sync = _inc_sync
    t_inc = asyncio.create_task(mgr.async_refresh_devices_incremental())
    await sync_started.wait()
    await mgr.async_record_device_room("101", "Bedroom", "HomeA")
    sync_release.set()
    inc_res = await t_inc
    assert inc_res["ok"] is False and inc_res["reason"] == "stale_version"
    assert mgr.data["room_overrides"]["101"]["room"] == "Bedroom"

    # [150] Cancelling first caller keeps singleflight task alive for second caller
    sync_started.clear()
    sync_release.clear()
    call_count = 0

    async def _counting_sync(_api, _region, **_kw):
        nonlocal call_count
        call_count += 1
        sync_started.set()
        await sync_release.wait()
        return _make_snap(["101", "102"], uid="u1")

    mgr._sync = _counting_sync
    c1 = asyncio.create_task(mgr.async_refresh_devices_incremental())
    await sync_started.wait()
    c2 = asyncio.create_task(mgr.async_refresh_devices_incremental())
    await asyncio.sleep(0)
    c1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await c1
    assert mgr._coord.inflight_inc  # still registered while running
    sync_release.set()
    res2 = await c2
    assert res2["ok"] is True
    assert call_count == 1
    assert not mgr._coord.inflight_inc


# ------------------------------------------------------------------ [57], [79], [153], [227] mesh_self_heal


async def test_mesh_self_heal_backoff_metadata_contract_and_persistence() -> None:
    mac = "AA:BB:CC:11:22:77"
    did = "990077"
    dev = DeviceInfo(
        did=did,
        model="lemesh.switch.sw0a02",
        name="Hall Light",
        mac=mac,
        protocol="mesh",
        extra={"room": "Hall", "home": "H1", "subclass_id": 7},
    )
    hub_devs = {did: dev}
    acct = SimpleNamespace(
        api=object(),
        devices=lambda: [dev],
        ble_bindkeys=lambda: {},
        async_restore_cloud_device_metadata=AsyncMock(
            side_effect=[
                {"ok": True, "renamed": True, "subclass_restored": False},  # partial failure!
                {"ok": True, "renamed": False, "subclass_restored": True},  # retry succeeds!
            ]
        ),
        async_restore_cloud_device_room=AsyncMock(return_value={"ok": True, "room_name": "Hall"}),
        async_record_device_room=AsyncMock(),
    )
    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=acct,
        option=lambda _k, d=None: d,
        hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={})),
        _spawn=lambda c: asyncio.create_task(c),
        panel_push=lambda *_a: None,
    )
    st = _MemStore("mh_s4a")
    healer = MeshResetSelfHealer(rt, store=st, poll_delays=(0.0,), rescan_delay_s=0.0, require_live_read=False)

    # [57] Repeated note_reset_detected must NOT reset backoff / attempt counters
    assert healer.note_reset_detected(mac) is not None
    norm = mac.lower()
    healer._mac_gatt_attempts[norm] = 5
    healer._mac_cooldown_step[norm] = 3
    healer._mac_cooldown[norm] = 12345.0
    healer.note_reset_detected(mac)
    assert healer._mac_gatt_attempts[norm] == 5
    assert healer._mac_cooldown_step[norm] == 3
    assert healer._mac_cooldown[norm] == 12345.0

    # [79] & [227] Partial failure (renamed=True, subclass_restored=False) stages only "subclass",
    # then retry clears pending AND cleans cooldown/attempt/beacon caches
    rebound = DeviceInfo(
        did=did,
        model="lemesh.switch.sw0a02",
        name="Default",
        mac=mac,
        protocol="mesh",
        extra={"room": "Hall", "home": "H1", "subclass_id": 1},
    )
    acct.devices = lambda: [rebound]
    healer._last_beacon_ts[norm] = 999.0
    healer._logged_warn_keys[("fresh_reg_block", norm)] = "x"
    snap = healer._snapshots[norm]
    entry = await healer._complete_restore(snap, did, rebound, "mi_home_app")
    assert entry is not None and entry["metadata_pending"] == ["subclass"]

    retried = await healer._retry_pending_metadata()
    assert len(retried) == 1 and retried[0]["ok"] is True
    assert norm not in healer._pending_reset_macs
    assert norm not in healer._mac_cooldown
    assert norm not in healer._mac_cooldown_step
    assert norm not in healer._mac_gatt_attempts
    assert norm not in healer._last_beacon_ts
    assert ("fresh_reg_block", norm) not in healer._logged_warn_keys

    # [153] async_load keeps _store_loaded=False on error; async_scan_gateways isolates errors & bad ints
    broken_store = SimpleNamespace(async_load=AsyncMock(side_effect=RuntimeError("io err")), async_save=AsyncMock())
    healer2 = MeshResetSelfHealer(rt, store=broken_store)
    await healer2.async_load()
    assert healer2._store_loaded is False

    gw1 = DeviceInfo(did="gw1", model="xiaomi.router.rd08", ip="10.0.0.1", token="a" * 32, protocol="lan", online=True)
    gw2 = DeviceInfo(did="gw2", model="xiaomi.router.rd08", ip="10.0.0.2", token="b" * 32, protocol="lan", online=True)
    rt.hub.devices.update({"gw1": gw1, "gw2": gw2})

    async def _rpc(ip, _tok, _m, _p, _t):
        if ip == "10.0.0.1":
            raise TimeoutError("gw1 timeout")
        return {"result": [{"mac": "11:22:33:44:55:66", "did": "blt.1", "pdid": "bad", "rssi": "bad"}]}

    healer3 = MeshResetSelfHealer(rt, rpc_fn=_rpc, store=st)
    hits = await healer3.async_scan_gateways()
    assert "11:22:33:44:55:66" in hits
    assert hits["11:22:33:44:55:66"][0].pdid == 0
    assert hits["11:22:33:44:55:66"][0].rssi == -75

    # [153] _spawn_save keeps _save_dirty until save completes and async_flush_save awaits in-flight save
    save_started = asyncio.Event()
    save_release = asyncio.Event()
    saved_payloads: list[dict[str, Any]] = []

    class _SlowSaveStore:
        async def async_load(self):
            return None

        async def async_save(self, payload):
            save_started.set()
            await save_release.wait()
            saved_payloads.append(payload)

    healer4 = MeshResetSelfHealer(rt, store=_SlowSaveStore())
    healer4.note_reset_detected(mac)
    await save_started.wait()
    assert healer4._save_dirty is True
    flush_t = asyncio.create_task(healer4.async_flush_save())
    await asyncio.sleep(0)
    assert not flush_t.done()
    save_release.set()
    await flush_t
    assert healer4._save_dirty is False
    assert len(saved_payloads) == 1
