# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_ble_mesh_self_heal' == '__init__' else _il.import_module('.test_ble_mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_false_positive_reset_prevention_and_auto_clearance() -> None:
    """Regression suite for false-positive '已重置 · 待米家重绑' on provisioned lightstrips."""
    import time
    from custom_components.unihome.core.proximity_room import is_ble_or_mesh_device
    from unihome.ble.mibeacon import build_frame, parse_frame
    from unihome.ble.sources import BleakSource, NativeMacosBleSource
    from unihome.core.types import TransportKind

    mac = "54:EF:44:AA:BB:01"
    did = "1088776655"
    key16 = b"\x5a" * 16

    # 1. Encrypted v5 Mesh frame with mesh_info=0x0000 and trailer-less v5 Mesh frame are NEVER unprovisioned
    enc_zero_info = parse_frame(
        build_frame(
            version=5,
            product_id=3169,
            frame_cnt=4,
            mac=mac,
            objects=b"\x04\x10\x02\xf5\x00",
            bindkey=key16,
            registered=True,
            mesh_info=0x0000,
        )
    )
    assert enc_zero_info.encrypted is True
    assert enc_zero_info.mesh_unprovisioned is False

    # Header-only v5 is_mesh=1 frame without 2-byte mesh_info trailer (11 bytes total: 5 hdr + 6 mac)
    hdr_only_v5 = struct.pack("<HHB", (5 << 12) | 0x0080 | 0x0010, 3169, 5) + bytes.fromhex(mac.replace(":", ""))[::-1]
    parsed_hdr_only = parse_frame(hdr_only_v5)
    assert parsed_hdr_only.has_mesh_info is False
    assert parsed_hdr_only.mesh_unprovisioned is False

    # 2. CoreBluetooth BleakSource & NativeMacosBleSource: provisioned FE95 followed by cached bare 0x1827 UUID
    adp = BleAdapter(EventBus(), _MapKeyProvider({mac: BleKeyInfo(mac=mac, did=did, model="yeelink.light.strip8", bindkey=key16)}))
    unknown_events: list[dict[str, Any]] = []
    prov_events: list[str] = []
    adp.on_unknown_device = lambda rec: unknown_events.append(dict(rec))
    adp.on_provisioned_device = lambda m: prov_events.append(m)

    bsrc = BleakSource(adp)
    cb_dev = SimpleNamespace(address="CB-STRIP-UUID-1", name="BedroomStrip")
    reg_raw = build_frame(version=5, product_id=3169, frame_cnt=1, mac=mac, mesh_info=0x0028, registered=True)
    bsrc._process_detect(cb_dev, SimpleNamespace(service_data={"0000fe95-0000-1000-8000-00805f9b34fb": reg_raw}, service_uuids=[], rssi=-52))
    assert adp.has_fresh_registered(mac) is True
    assert mac in prov_events

    # Cached bare 0x1827 GATT UUID arrives on next CoreBluetooth scan response -> must NOT mark unprovisioned!
    bsrc._process_detect(cb_dev, SimpleNamespace(service_data={}, service_uuids=["00001827-0000-1000-8000-00805f9b34fb"], rssi=-53))
    assert adp.has_fresh_registered(mac) is True
    assert not any(c.get("unprovisioned") for c in adp.unknown_candidates())
    assert not any(e.get("unprovisioned") for e in unknown_events)

    # NativeMacosBleSource with simultaneous 0x1827 + 0x1828 or fresh registered also suppresses bare 0x1827 & fake 0x00 beacon
    nsrc = NativeMacosBleSource(adp, scanner_factory=lambda **_kw: None)
    fake_bcn = b"\x00\x03\x8f\x0c\x61" + b"\x00" * 13
    nsrc._ingest_drained([("CB-STRIP-UUID-1", int(mac.replace(":", ""), 16), -54, "BedroomStrip", (0x1827, 0x1828), [], [], [fake_bcn])])
    assert adp.has_fresh_registered(mac) is True
    assert not any(c.get("unprovisioned") for c in adp.unknown_candidates())

    # 3. Wi-Fi / LAN dual-mode lightstrip with ':ble' in URN and IP address is excluded from BLE/Mesh self-heal
    wifi_strip = DeviceInfo(
        did="55667788",
        model="yeelink.light.strip6",
        name="主卧WiFi灯带",
        mac="54:EF:44:AA:BB:99",
        ip="192.168.31.88",
        protocol="wifi",
        urn="urn:miot-spec-v2:device:light:0000A001:yeelink-strip6:1:ble",
        online=True,
    )
    assert is_ble_or_mesh_device(wifi_strip) is False

    # 4. Live transport activity & reloaded .storage auto-purge for poisoned '主卧背景灯'
    mesh_strip = DeviceInfo(
        did=did,
        model="yeelink.light.strip8",
        name="主卧背景灯",
        mac=mac,
        protocol="mesh",
        online=True,
        extra={"room": "主卧", "home": "我的家"},
    )
    hub_devs = {did: mesh_strip, wifi_strip.did: wifi_strip}
    central_tr = SimpleNamespace(
        kind=TransportKind.CENTRAL_MIPS,
        can_reach=lambda d: d == did,
        get_props=lambda keys: asyncio.sleep(0, result=[PropValue(key=keys[0], value=True, code=0, source=TransportKind.CENTRAL_MIPS)]),
    )
    saved_payloads: list[dict[str, Any]] = []
    persisted = {
        "pending": {
            mac.lower(): {"ts": time.time() - 30.0, "stage": "mesh_v1_prov_failed", "target_did": "", "last_error": "timeout"},
            wifi_strip.mac.lower(): {"ts": time.time() - 30.0, "stage": "detected", "target_did": "", "last_error": ""},
        },
        "snapshots": {
            mac.lower(): {"old_did": did, "mac": mac.lower(), "model": mesh_strip.model, "name": "主卧背景灯", "room": "主卧", "home": "我的家"},
            wifi_strip.mac.lower(): {"old_did": wifi_strip.did, "mac": wifi_strip.mac.lower(), "model": wifi_strip.model, "name": wifi_strip.name, "room": "主卧", "home": "我的家"},
        },
        "history": [],
    }

    async def _store_load() -> dict[str, Any]:
        return persisted

    async def _store_save(data: dict[str, Any]) -> None:
        saved_payloads.append(data)

    fake_store = SimpleNamespace(async_load=_store_load, async_save=_store_save)
    pushes: list[str] = []
    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=SimpleNamespace(
            api=object(),
            data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
            devices=lambda: [mesh_strip, wifi_strip],
            async_refresh_devices_incremental=lambda **_kw: asyncio.sleep(0, result={"ok": True, "added_dids": [], "updated_key_dids": []}),
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), transports=(central_tr,)),
        ble_discovered_candidates=lambda: [],
        panel_push=lambda ev, _p=None: pushes.append(ev),
        devices_payload=lambda: [],
        _notify=lambda *_a: None,
        _spawn=lambda c: c.close() if hasattr(c, "close") else None,
    )
    healer = MeshResetSelfHealer(rt, store=fake_store, rpc_fn=lambda *_a: asyncio.sleep(0, result={"result": []}), poll_delays=(0.0,), rescan_delay_s=0.0)
    asyncio.run(healer.async_load())
    # Wi-Fi device was dropped immediately on async_load!
    assert wifi_strip.mac.lower() not in healer._pending_reset_macs
    assert healer.is_pending_reset_did(wifi_strip.did) is False

    # Mesh strip is cleared by async_check_and_heal when zero unprovisioned ads exist and Central Hub answers live!
    assert healer.is_pending_reset_did(did) is True
    res = asyncio.run(healer.async_check_and_heal(force=False))
    assert res["ok"] is True
    assert healer.is_pending_reset_did(did) is False
    assert not healer._pending_reset_macs
    assert res["pending_manual"] == []
    assert "devices" in pushes

    # 5. metadata_pending stage never marks is_pending_reset_did=True or pending_manual
    healer._snapshots[mac.lower()] = healer.refresh_known_snapshots()[mac.lower()]
    healer._pending_reset_macs[mac.lower()] = {"ts": time.time(), "stage": "metadata_pending", "target_did": did}
    assert healer.is_pending_reset_did(did) is False
    assert healer._pending_manual_rows() == []

    # 6. Instant live activity clears detected stage (but cloud_http shadow poll does NOT)
    healer._pending_reset_macs[mac.lower()] = {"ts": time.time(), "mono_ts": time.monotonic() - 2.0, "stage": "detected", "target_did": ""}
    assert healer.is_pending_reset_did(did) is True
    assert healer.note_live_device_activity(did=did, source="cloud_http") is False
    assert healer.is_pending_reset_did(did) is True
    assert healer.note_live_device_activity(did=did, source="central_mips") is True
    assert healer.is_pending_reset_did(did) is False
