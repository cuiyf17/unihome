# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_ble_mesh_self_heal' == '__init__' else _il.import_module('.test_ble_mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_pending_snapshot_persists_across_ha_restart_and_isolates_entries() -> None:
    from homeassistant.helpers import storage as ha_storage

    shared_hass = SimpleNamespace(data={}, config=SimpleNamespace())
    mac = "B4:60:ED:E8:C6:62"
    old_did = "1091735886"
    new_did = "1091888888"

    def _make_runtime(entry_id: str, dev_list: list[DeviceInfo]):
        spawned: list[Any] = []
        hub_devs = {d.did: d for d in dev_list}
        acct = SimpleNamespace(
            api=SimpleNamespace(_call=lambda *_a: None),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: list(dev_list),
            cloud=lambda: {},
            async_record_device_room=lambda *_a: None,
        )

        async def _get_props(keys: list[PropKey], *, max_age: float | None = 0.0) -> list[PropValue]:
            assert max_age is None
            return [PropValue(key=keys[0], value=False, code=0)]

        return SimpleNamespace(
            _stopped=False,
            hass=shared_hass,
            entry=SimpleNamespace(entry_id=entry_id),
            excluded=set(),
            account=acct,
            option=lambda _k, d=None: d,
            value=lambda *_a: None,
            hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None, merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows], get_props=_get_props),
            stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None),
            _lookup_ha_device=lambda *_a: None,
            async_add_device=None,
            async_set=None,
            _flex_applied=set(),
            panel_push=lambda *_a: None,
            _spawn=lambda coro: spawned.append(coro),
        ), spawned

    async def _scenario() -> None:
        orig_dev = DeviceInfo(did=old_did, model="lemesh.switch.sw0a02", name="儿童房灯带", mac=mac, protocol="mesh", extra={"room": "儿童房", "home": "佳佳的家"})
        rt_a1, sp_a1 = _make_runtime("entry_A", [orig_dev])
        healer_a1 = MeshResetSelfHealer(rt_a1, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
        healer_a1.note_reset_detected(mac)
        for c in sp_a1:
            await c

        # Even if cloud later resets name/room before restart, frozen snapshot must win.
        rebound_dev = DeviceInfo(did=new_did, model="lemesh.switch.sw0a02", name="单火开关", mac=mac, protocol="mesh", extra={"room": ""})
        rt_a2, _ = _make_runtime("entry_A", [rebound_dev])
        healer_a2 = MeshResetSelfHealer(rt_a2, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
        await healer_a2.async_load()
        assert mac.lower() in healer_a2._pending_reset_macs
        assert healer_a2._snapshots[mac.lower()].name == "儿童房灯带"
        assert healer_a2._snapshots[mac.lower()].room == "儿童房"

        # Entry B has an isolated Store and sees zero pending tasks.
        rt_b, _ = _make_runtime("entry_B", [])
        healer_b = MeshResetSelfHealer(rt_b, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
        await healer_b.async_load()
        assert not healer_b._pending_reset_macs

        # Restore on restarted Entry A succeeds using persisted frozen name/room.
        restored = await healer_a2.async_restore_rebound_devices(added_dids=[new_did])
        assert len(restored) == 1
        assert restored[0]["name"] == "儿童房灯带"
        assert restored[0]["room"] == "儿童房"
        assert not healer_a2._pending_reset_macs
        store_a = ha_storage.Store(shared_hass, 1, "unihome.entry_A.mesh_self_heal")
        persisted = await store_a.async_load()
        assert persisted["pending"] == {}
        assert len(persisted["history"]) == 1

    asyncio.run(_scenario())
def test_did_change_preserves_automation_entity_id_and_defers_cleanup() -> None:
    from homeassistant.helpers import (
        area_registry as ar,
        device_registry as dr,
        entity_registry as er,
    )

    mac = "B4:60:ED:E8:C6:62"
    old_did = "1091735886"
    new_did = "1091999999"
    auto_eid = "switch.er_tong_fang_er_tong_fang_deng_dai"
    hass = SimpleNamespace(
        data={},
        config=SimpleNamespace(),
        states=SimpleNamespace(get=lambda eid: SimpleNamespace(state="off") if eid == auto_eid else None),
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    ar.async_get(hass)

    old_dev = dev_reg.async_get_or_create(identifiers={("unihome", old_did)}, config_entry_id="e1", name="儿童房灯带")
    ent_reg.async_get_or_create(
        "switch", "unihome", f"{old_did}_switch_2", config_entry=None, device_id=old_dev.id, suggested_object_id="er_tong_fang_er_tong_fang_deng_dai"
    )
    # Force exact pre-existing automation entity_id on old_dev.
    cur_eid = ent_reg.async_get_entity_id("switch", "unihome", f"{old_did}_switch_2")
    if cur_eid != auto_eid:
        ent_reg.async_update_entity(cur_eid, new_entity_id=auto_eid)

    orig_info = DeviceInfo(did=old_did, model="lemesh.switch.sw0a02", name="儿童房灯带", mac=mac, protocol="mesh", extra={"room": "儿童房", "home": "佳佳的家"})
    rebound_info = DeviceInfo(did=new_did, model="lemesh.switch.sw0a02", name="单火开关", mac=mac, protocol="mesh", extra={"room": ""})
    acct_devs = [orig_info]
    hub_devs = {old_did: orig_info}
    set_calls: list[tuple[str, dict[tuple[int, int], Any]]] = []
    create_new_entity = {"ready": False}

    async def _async_add_device(did: str, force_retry: bool = False) -> None:
        if did == new_did and create_new_entity["ready"]:
            nd = dev_reg.async_get_or_create(identifiers={("unihome", new_did)}, config_entry_id="e1", name="单火开关")
            ent_reg.async_get_or_create(
                "switch", "unihome", f"{new_did}_switch_2", config_entry=None, device_id=nd.id, suggested_object_id="dan_huo_kai_guan"
            )

    async def _get_props(keys: list[PropKey], *, max_age: float | None = 0.0) -> list[PropValue]:
        assert max_age is None
        return [PropValue(key=keys[0], value=False, code=0)]

    def _lookup_ha_dev(dreg: Any, did: str) -> Any:
        return dreg.async_get_device({("unihome", did)})

    rt = SimpleNamespace(
        _stopped=False,
        hass=hass,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=SimpleNamespace(
            api=SimpleNamespace(_call=lambda *_a: None),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: list(acct_devs),
            cloud=lambda: {},
            async_record_device_room=lambda *_a: None,
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None, merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows], get_props=_get_props),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None),
        _lookup_ha_device=_lookup_ha_dev,
        async_add_device=_async_add_device,
        async_set=lambda d, m: set_calls.append((d, dict(m))),
        _flex_applied=set(),
        panel_push=lambda *_a: None,
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
    healer.note_reset_detected(mac)

    # Simulate new_did appearing in cloud, first before HA entities finish registering.
    acct_devs[:] = [rebound_info]
    res1 = asyncio.run(healer.async_restore_rebound_devices(added_dids=[new_did]))
    assert res1 == []
    assert ent_reg.async_get(auto_eid) is not None
    assert dev_reg.async_get(old_dev.id) is not None
    assert mac.lower() in healer._pending_reset_macs

    # Now new_dev registers its switch entity -> auto_eid remaps onto new_dev and old_dev is cleaned up.
    create_new_entity["ready"] = True
    res2 = asyncio.run(healer.async_restore_rebound_devices(added_dids=[new_did]))
    assert len(res2) == 1
    assert dev_reg.async_get(old_dev.id) is None
    assert old_did not in hub_devs
    remapped = ent_reg.async_get(auto_eid)
    new_dev = _lookup_ha_dev(dev_reg, new_did)
    assert remapped is not None and new_dev is not None
    assert remapped.device_id == new_dev.id
    assert getattr(new_dev, "name_by_user", None) == "儿童房灯带"
    assert getattr(new_dev, "area_id", None) is not None
    assert all((2, 1) not in m for _d, m in set_calls)
    assert not healer._pending_reset_macs
def test_reset_detected_marks_mesh_transport_offline_and_blocks_fake_control() -> None:
    import pytest
    from unihome.core.bus import EventBus
    from unihome.core.types import DeviceInfo, PropKey, PropValue
    from unihome.transports.base import DeviceOffline
    from unihome.transports.esphome_mesh import EspHomeMeshTransport, MeshDeviceSpec, MeshStateStore

    did = "1091735886"
    mac = "b4:60:ed:e8:c6:62"
    state = MeshStateStore(
        net_key=b"\x11" * 16,
        app_key=b"\x22" * 16,
        devices={did: MeshDeviceSpec(did=did, mac=mac.upper(), pri_address=0x009F, category="switch")},
    )
    mesh_tr = EspHomeMeshTransport(EventBus(), state, ack_timeout_s=0.05)
    assert mesh_tr.can_reach(did) is True

    notified: list[tuple[str, str]] = []
    info = DeviceInfo(did=did, model="lemesh.switch.sw0a02", name="儿童房灯带", mac=mac.upper(), protocol="mesh", online=True)
    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=SimpleNamespace(api=object(), data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}}, devices=lambda: []),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(devices={did: info}, device=lambda d: info if d == did else None, spec_for=lambda _d: None),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), transports=(mesh_tr,)),
        _notify=lambda d, kind, _p=None: notified.append((d, kind)),
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )
    healer = MeshResetSelfHealer(rt, poll_delays=(0.0,), rescan_delay_s=0.0)
    assert healer.note_reset_detected(mac) is not None
    assert healer.is_pending_reset_did(did) is True
    assert mesh_tr.can_reach(did) is False
    assert (did, "avail") in notified

    async def _attempt_write() -> None:
        try:
            with pytest.raises(DeviceOffline):
                await mesh_tr.set_props([PropValue(PropKey(did, 2, 1), True)])
        finally:
            await mesh_tr.stop()

    asyncio.run(_attempt_write())
    mesh_tr.clear_device_reset(did)
    assert mesh_tr.can_reach(did) is True
def test_same_did_rebind_unblocks_reset_and_restores_entity() -> None:
    from homeassistant.helpers import (
        area_registry as ar,
        device_registry as dr,
        entity_registry as er,
    )
    from unihome.core.bus import EventBus
    from unihome.core.types import DeviceInfo, PropValue
    from unihome.transports.esphome_mesh import EspHomeMeshTransport, MeshDeviceSpec, MeshStateStore

    did = "1091735886"
    mac = "B4:60:ED:E8:C6:62"
    states: dict[str, str] = {}
    hass = SimpleNamespace(
        data={},
        config=SimpleNamespace(),
        states=SimpleNamespace(get=lambda entity_id: SimpleNamespace(state=states.get(entity_id, "unknown"))),
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    ar.async_get(hass)
    old_dev = dev_reg.async_get_or_create(
        identifiers={("unihome", did)}, config_entry_id="e1", name="情景Mesh通断器TM系列"
    )
    dev_reg.async_update_device(old_dev.id, name_by_user="儿童房灯带")
    old_ent = ent_reg.async_get_or_create(
        "switch", "unihome", f"{did}_switch_2", config_entry=None, device_id=old_dev.id,
        suggested_object_id="er_tong_fang_deng_dai",
    )
    eid = old_ent.entity_id
    states[eid] = "unavailable"

    mesh_tr = EspHomeMeshTransport(
        EventBus(),
        MeshStateStore(
            net_key=b"\x11" * 16,
            app_key=b"\x22" * 16,
            devices={did: MeshDeviceSpec(did=did, mac=mac, pri_address=0x009F, category="switch")},
        ),
        ack_timeout_s=0.05,
    )
    info = DeviceInfo(
        did=did, model="lemesh.switch.sw0a02", name="儿童房灯带", mac=mac,
        protocol="mesh", token="1" * 32, online=False,
        extra={"room": "儿童房", "home": "佳佳的家"},
    )
    hub_devs = {did: info}
    acct_devs = [info]

    async def _get_props(keys: list[Any], *, max_age: float | None = 0.0) -> list[PropValue]:
        assert max_age is None
        assert mesh_tr.can_reach(did) is True
        assert healer.is_pending_reset_did(did) is True
        return [PropValue(key=keys[0], value=False, code=0)]

    def _available(d: str) -> bool:
        if healer.is_pending_reset_did(d):
            return False
        cur = hub_devs.get(d)
        return cur is not None and cur.online is not False

    def _notify(d: str, kind: str, _payload: Any = None) -> None:
        if d == did and kind == "avail":
            states[eid] = "off" if _available(d) else "unavailable"

    rt = SimpleNamespace(
        _stopped=False,
        hass=hass,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=SimpleNamespace(
            api=SimpleNamespace(_call=lambda *_a: None),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: list(acct_devs),
            cloud=lambda: {},
            async_record_device_room=lambda *_a: None,
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(
            devices=hub_devs,
            device=lambda d: hub_devs.get(d),
            spec_for=lambda _d: None,
            merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows],
            get_props=_get_props,
        ),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None, transports=(mesh_tr,)),
        _lookup_ha_device=lambda dreg, d: dreg.async_get_device({("unihome", d)}),
        async_add_device=lambda *_a, **_kw: None,
        async_set=lambda *_a: None,
        _notify=_notify,
        _flex_applied=set(),
        panel_push=lambda *_a: None,
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )

    healer = MeshResetSelfHealer(rt, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
    assert healer.note_reset_detected(mac) is not None
    assert healer.is_pending_reset_did(did) is True
    assert mesh_tr.can_reach(did) is False
    assert states[eid] == "unavailable"

    # Re-paired in Mi Home App under the SAME DID -> name in cloud reverted, user_name cleared in HA simulation.
    dev_reg.async_update_device(old_dev.id, name_by_user=None)
    rebound_info = DeviceInfo(
        did=did, model="lemesh.switch.sw0a02", name="情景Mesh通断器TM系列", mac=mac,
        protocol="mesh", token="2" * 32, online=False, extra={"room": ""},
    )
    acct_devs[:] = [rebound_info]
    hub_devs[did] = rebound_info

    async def _run() -> list[dict[str, Any]]:
        try:
            return await healer.async_restore_rebound_devices(updated_key_dids=[did])
        finally:
            await mesh_tr.stop()

    restored = asyncio.run(_run())
    assert len(restored) == 1
    assert restored[0]["did"] == did and restored[0]["old_did"] == did
    assert states[eid] == "off"
    assert info.online is True or hub_devs[did].online is True
    assert mesh_tr.can_reach(did) is True
    assert healer.is_pending_reset_did(did) is False
    assert not healer._pending_reset_macs
    updated_dev = dev_reg.async_get(old_dev.id)
    assert updated_dev is not None and getattr(updated_dev, "name_by_user", None) == "儿童房灯带"
def test_check_and_heal_syncs_cloud_and_auto_restores_pending_mesh_v1() -> None:
    from unihome.core.types import DeviceInfo, PropValue

    mac = "64:9E:31:73:5F:D8"
    old_did = "1008271334"
    new_did = "1009998888"
    orig_info = DeviceInfo(
        did=old_did, model="linju.switch.sw0a01", name="次卧灯带", mac=mac,
        protocol="mesh", token="1" * 32, online=True, extra={"room": "次卧", "home": "佳佳的家"},
    )
    rebound_info = DeviceInfo(
        did=new_did, model="linju.switch.sw0a01", name="邻居住智能灯带", mac=mac,
        protocol="mesh", token="2" * 32, online=True, extra={"room": ""},
    )
    acct_devs = [orig_info]
    hub_devs = {old_did: orig_info}
    sync_calls = {"n": 0}
    wd_ops: list[str] = []

    async def _sync_incremental() -> dict[str, Any]:
        sync_calls["n"] += 1
        acct_devs[:] = [rebound_info]
        return {"ok": True, "added_dids": [new_did], "updated_key_dids": [new_did]}

    async def _get_props(keys: list[Any], *, max_age: float | None = 0.0) -> list[PropValue]:
        assert max_age is None
        return [PropValue(key=keys[0], value=False, code=0)]

    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=SimpleNamespace(
            api=SimpleNamespace(_call=lambda *_a: None),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: list(acct_devs),
            cloud=lambda: {},
            async_record_device_room=lambda *_a: None,
            async_refresh_devices_incremental=_sync_incremental,
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(
            devices=hub_devs,
            device=lambda d: hub_devs.get(d),
            spec_for=lambda _d: None,
            merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows],
            get_props=_get_props,
        ),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None),
        async_add_device=lambda *_a, **_kw: None,
        async_set=lambda *_a: None,
        stop_ble_mesh_self_heal_watchdog=lambda: wd_ops.append("stop"),
        start_ble_mesh_self_heal_watchdog=lambda: wd_ops.append("start"),
        _flex_applied=set(),
        panel_push=lambda *_a: None,
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
    assert healer.note_reset_detected(mac) is not None
    assert wd_ops == ["stop", "start"]

    # Mesh 1.0 router scan finds no connect_type=16 hits, yet watchdog syncs cloud and restores automatically.
    res = asyncio.run(healer.async_check_and_heal(force=False))
    assert sync_calls["n"] == 1
    assert res["ok"] is True
    assert res["healed_count"] == 1
    assert res["healed"][0]["did"] == new_did
    assert res["healed"][0]["name"] == "次卧灯带"
    assert res["healed"][0]["room"] == "次卧"
    assert res["healed"][0]["gateway"] == "mi_home_app"
    assert not healer._pending_reset_macs
def test_cooldown_deferred_to_mesh_v1_flex_val_empty_name_and_multi_mac_debounce(monkeypatch) -> None:
    from types import SimpleNamespace as _NS

    from custom_components.unihome.core.mesh_self_heal import _is_flex_currently_on
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.ble.mesh_provision import ProvisionResult

    # 1. Non-1 flex target value comparisons
    assert _is_flex_currently_on(2, 2) is True
    assert _is_flex_currently_on(1, 2) is False
    assert _is_flex_currently_on(True) is True

    # 2. Failed MiIO gateway attempt must NOT stamp cooldown before Mesh 1.0 fallback runs
    mac = "AA:BB:CC:99:88:77"
    old_did = "9900112233"
    new_did = "9900112244"
    orig_info = DeviceInfo(
        did=old_did, model="lemesh.switch.sw0a02", name="客厅灯带", mac=mac,
        protocol="mesh", token="1" * 32, online=True, extra={"room": "客厅", "home": "我的家"},
    )
    gw_info = DeviceInfo(
        did="gw_1", model="xiaomi.router.rd08", name="书房BE6500", ip="10.20.30.99",
        token="a" * 32, protocol="lan", online=True,
    )
    rebound_info = DeviceInfo(
        did=new_did, model="lemesh.switch.sw0a02", name="", mac=mac,
        protocol="mesh", token="2" * 32, online=True, extra={"room": ""},
    )
    acct_devs = [orig_info, gw_info]
    hub_devs = {old_did: orig_info, gw_info.did: gw_info}
    meta_calls: list[tuple[str, str, int | None]] = []

    async def _fail_rpc(_ip: str, _tok: str, method: str, _params: Any, _timeout: float = 5.0) -> dict[str, Any]:
        if method == "miIO.miot_scan_device":
            return {"id": 1, "result": [{"mac": mac.lower(), "did": "blt.4.x", "pdid": 3169, "rssi": -55}]}
        return {"id": 2, "error": {"code": -1, "message": "bind rejected"}}

    async def _sync_inc() -> dict[str, Any]:
        acct_devs[:] = [rebound_info, gw_info]
        return {"ok": True, "added_dids": [new_did]}

    rt = _NS(
        _stopped=False,
        hass=None,
        entry=_NS(entry_id="e1"),
        excluded=set(),
        account=_NS(
            api=_NS(_call=lambda *_a: None),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: list(acct_devs),
            cloud=lambda: {},
            async_record_device_room=lambda *_a: None,
            async_refresh_devices_incremental=_sync_inc,
            async_restore_cloud_device_metadata=lambda did, name="", subclass_id=None: asyncio.sleep(
                0, result=meta_calls.append((did, name, subclass_id)) or {"ok": True}
            ),
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=_NS(
            devices=hub_devs,
            device=lambda d: hub_devs.get(d),
            spec_for=lambda _d: None,
            merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows],
            get_props=lambda keys, max_age=None: asyncio.sleep(0, result=[PropValue(key=keys[0], value=True, code=0)]),
        ),
        stack=_NS(ble=_NS(_unknown_seen={}), apply_account=None),
        _lookup_ha_device=lambda *_a: None,
        async_add_device=lambda *_a, **_kw: asyncio.sleep(0, result=1),
        async_set=lambda *_a: asyncio.sleep(0, result=True),
        stop_ble_mesh_self_heal_watchdog=lambda: None,
        start_ble_mesh_self_heal_watchdog=lambda: None,
        _flex_applied=set(),
        panel_push=lambda *_a: None,
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=_fail_rpc, poll_delays=(0.0,), rescan_delay_s=0.0)
    healer.refresh_known_snapshots()
    assert healer.note_reset_detected(mac) is not None

    async def _fake_v1_prov(_self, snap):
        return ProvisionResult(ok=True, mac=snap.mac, did=new_did, device_confirmed=True, cloud_done_confirmed=True), "rn01"

    monkeypatch.setattr(MeshResetSelfHealer, "_try_mesh_v1_secure_provision", _fake_v1_prov)
    res = asyncio.run(healer.async_check_and_heal(force=False))
    assert res["healed_count"] == 1
    assert res["healed"][0]["gateway"] == "rn01"
    # Even with rebound_info.name == "", original snap.name ("客厅灯带") is restored
    assert meta_calls == [(new_did, "客厅灯带", None)]

    # 3. schedule_ble_mesh_self_heal accumulates multiple reset MACs across debounce window
    async def _check_sched() -> None:
        mock_rt = _NS(
            _stopped=False,
            _self_heal_trigger_handle=None,
            _self_heal_pending_mac_set=set(),
            _self_heal_pending_force=False,
            option=lambda k, d=None: True if k == "ble_mesh_reset_self_heal" else d,
            _spawn=lambda c: c.close() if hasattr(c, "close") else None,
        )
        UniHomeRuntime.schedule_ble_mesh_self_heal(mock_rt, target_mac="AA:BB:CC:00:00:01", delay_s=5.0)
        UniHomeRuntime.schedule_ble_mesh_self_heal(mock_rt, target_mac="AA:BB:CC:00:00:02", delay_s=5.0)
        assert mock_rt._self_heal_pending_mac_set == {"AA:BB:CC:00:00:01", "AA:BB:CC:00:00:02"}
        if mock_rt._self_heal_trigger_handle is not None:
            mock_rt._self_heal_trigger_handle.cancel()

    asyncio.run(_check_sched())
