# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_mesh_v1_self_heal' == '__init__' else _il.import_module('.test_mesh_v1_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_subclass_id_preserved_and_cloud_metadata_restored(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace
    from custom_components.unihome.core.cloud import CloudAccountManager, snapshot_to_dict
    from unihome.transports.cloud.api import parse_device

    raw_row = {
        "did": "990009876",
        "model": "linju.switch.sw0a01",
        "name": "Bedroom Strip",
        "mac": "AA:BB:CC:12:34:56",
        "pid": 16,
        "subclass_id": 3,
        "spec_type": "urn:miot-spec-v2:device:switch:0000A003:linju-sw0a01:1:0000C808",
    }
    parsed = parse_device(raw_row)
    assert parsed is not None
    assert parsed.extra["subclass_id"] == 3

    snap_dict = snapshot_to_dict(SimpleNamespace(devices=[parsed], homes=[], scenes=[], miio_tokens={}, ble_bindkeys={}, central_cert=None))
    assert snap_dict["devices"][0]["subclass_id"] == 3

    calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeLegacyApi:
        style = "legacy"

        async def _call(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
            calls.append((path, dict(body)))
            return {"code": 0, "message": "ok", "result": True}

        async def close(self) -> None:
            pass

    acct = CloudAccountManager(hass=SimpleNamespace(data={}))
    acct.api = SimpleNamespace(style="oauth")
    acct.data = {"region": "cn", "user_id": "100", "devices": [{"did": "990009876", "model": "linju.switch.sw0a01", "name": "Default Relay", "subclass_id": 3}]}
    monkeypatch.setattr(acct, "_open_sibling_legacy_api", lambda: asyncio.sleep(0, result=_FakeLegacyApi()))

    dev_from_mgr = next(iter(acct.devices()))
    assert dev_from_mgr.extra["subclass_id"] == 3

    res = await acct.async_restore_cloud_device_metadata("990009876", name="Bedroom Strip", subclass_id=3)
    assert res == {"ok": True, "renamed": True, "subclass_restored": True}
    assert ("/v2/device/rename", {"did": "990009876", "newName": "Bedroom Strip"}) in calls
    assert ("/v2/device/set_sub_class", {"did": "990009876", "type": "update", "class_id": 3}) in calls
    assert acct.data["devices"][0]["name"] == "Bedroom Strip"

    # Self-heal captures subclass_id and restores metadata on cloud & HA
    rt, dev, _fake_acct, _writes, _named, state = _build_self_heal_env(
        target_mac="AA:BB:CC:12:34:56",
        target_did="990009876",
    )
    dev.name = "Bedroom Strip"
    dev.room = "Bedroom"
    dev.extra["subclass_id"] = 3
    restored_meta: list[tuple[str, str, int | None]] = []

    async def _fake_restore_meta(did: str, *, name: str = "", subclass_id: int | None = None) -> dict[str, Any]:
        restored_meta.append((did, name, subclass_id))
        return {"ok": True, "renamed": True, "subclass_restored": True}

    rt.account.async_restore_cloud_device_metadata = _fake_restore_meta
    healer = MeshResetSelfHealer(rt, store=_MemStore("mh_sub"), poll_delays=(0.0,))
    snaps = healer.refresh_known_snapshots()
    snap = snaps["aa:bb:cc:12:34:56"]
    assert snap.subclass_id == 3

    class _AfterResetDev:
        did = "990009876"
        model = "linju.switch.sw0a01"
        name = "Default Relay"
        mac = "AA:BB:CC:12:34:56"
        extra: dict[str, Any] = {}
        online = True

    ok = await healer._restore_runtime_and_ha(snap, "990009876", _AfterResetDev())
    assert ok is True
    assert restored_meta == [("990009876", "Bedroom Strip", 3)]
