# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_ble_mesh_self_heal' == '__init__' else _il.import_module('.test_ble_mesh_self_heal', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class _MapKeyProvider(KeyProvider):
    def __init__(self, entries: dict[str, Any]) -> None:
        self._entries = entries

    def lookup(self, mac: str):
        return self._entries.get(mac.upper())
def _unprovisioned_fe95(mac: str, pdid: int = 0x0C80) -> bytes:
    fctrl = (5 << 12) | 0x0080 | 0x0010
    mac_le = bytes.fromhex(mac.replace(":", ""))[::-1]
    return struct.pack("<HHB", fctrl, pdid, 1) + mac_le + struct.pack("<H", 0x0000)
def test_ble_adapter_detects_known_unprovisioned_and_clears_on_mesh_pdu():
    mac_fe95 = "A4:C1:38:AA:BB:CC"
    mac_1827 = "A4:C1:38:AA:BB:CD"
    mac_2b = "A4:C1:38:AA:BB:CE"
    net_key = bytes.fromhex("7dd7364cd842ad18c17c2b820c84c3d6")
    app_key = bytes.fromhex("63964771734fbd76e3b40519d1d94a48")
    kp = _MapKeyProvider(
        {
            mac_fe95: BleKeyInfo(mac=mac_fe95, did="1100110011", model="lemesh.switch.sw0a02", bindkey=b"\x22" * 16),
            mac_1827: BleKeyInfo(mac=mac_1827, did="1100110012", model="lemesh.switch.sw0a02", bindkey=b"\x33" * 16),
            mac_2b: BleKeyInfo(mac=mac_2b, did="1100110013", model="linju.switch.sw0a01", bindkey=b"\x44" * 16),
        }
    )
    adp = BleAdapter(EventBus(), kp)
    seen_cb: list[dict[str, Any]] = []
    adp.on_unknown_device = lambda rec: seen_cb.append(dict(rec))

    # 1. Known device broadcasting unprovisioned 0xFE95 Mesh beacon.
    adp.ingest_advertisement(
        Advertisement(mac=mac_fe95, rssi=-52, service_data={0xFE95: _unprovisioned_fe95(mac_fe95)}),
        source_node="proxy_bed",
    )
    # 2. Known device broadcasting GATT Mesh Provisioning service 0x1827.
    adp.ingest_advertisement(
        Advertisement(mac=mac_1827, rssi=-60, service_data={0x1827: b"\x00" * 18}),
        source_node="proxy_hall",
    )
    # 3. Known device broadcasting AD 0x2B SIG Mesh Unprovisioned Device Beacon (0x00 + Xiaomi 0x038f pdid 0x0c80).
    adp.ingest_advertisement(
        Advertisement(mac=mac_2b, rssi=-64, mesh_beacons=(b"\x00\x03\x8f\x0c\x80" + b"\x00" * 12,)),
        source_node="proxy_hall",
    )

    cands = {c["mac"]: c for c in adp.unknown_candidates()}
    assert set(cands) == {mac_fe95, mac_1827, mac_2b}
    for m in (mac_fe95, mac_1827, mac_2b):
        assert cands[m]["unprovisioned"] is True
        assert cands[m]["was_known"] is True
        assert cands[m]["reason"] == "mesh_unprovisioned"
    assert len(seen_cb) == 3

    # Provisioned Mesh Network PDU for mac_fe95 clears its reset marker.
    dec = MeshDecoder(net_key, app_key, iv_index=0, own_address=0x0001)
    adp.set_mesh(dec, [MeshNode(address=0x0123, did="1100110011")])
    pdu = build_unsegmented_access_pdu(
        net_key=net_key,
        app_key=app_key,
        iv_index=0,
        seq=7,
        src=0x0123,
        dst=0x0001,
        access=OP_ONOFF_STATUS + b"\x01",
    )
    adp.ingest_mesh_pdu(pdu, source_node="proxy_bed", rssi=-50, adv_mac=mac_fe95)

    remaining = {c["mac"] for c in adp.unknown_candidates()}
    assert mac_fe95 not in remaining
    assert remaining == {mac_1827, mac_2b}
def test_mesh_reset_self_healer_picks_strongest_gateway_and_restores_all():
    assert DEFAULT_OPTIONS["ble_mesh_reset_self_heal"] is True
    assert "ble_mesh_reset_self_heal" in LIVE_KEYS

    mac = "A4:C1:38:AA:BB:CC"
    old_did = "1100110011"
    new_did = "1100110099"
    scan_did = "blt.4.reset01"
    token_a = "a" * 32
    token_b = "b" * 32

    spec = SimpleNamespace(
        urn=SimpleNamespace(name="switch"),
        services={
            3: SimpleNamespace(
                siid=3,
                properties={
                    5: SimpleNamespace(
                        siid=3,
                        piid=5,
                        name="inteligent-switch",
                        description="灵动开关",
                        writable=True,
                        is_bool=False,
                        format="uint8",
                        value_list=[
                            SimpleNamespace(value=0, description="关闭"),
                            SimpleNamespace(value=1, description="开启"),
                        ],
                    ),
                    8: SimpleNamespace(
                        siid=3,
                        piid=8,
                        name="default-power-on-state",
                        description="默认上电状态",
                        writable=True,
                        is_bool=False,
                        format="uint8",
                        value_list=[],
                    ),
                },
            )
        },
    )

    old_dev = DeviceInfo(
        did=old_did,
        model="lemesh.switch.sw0a02",
        name="儿童房主灯开关",
        mac=mac,
        protocol="mesh",
        extra={"room": "儿童房", "home": "我的家"},
    )
    gw_weak = DeviceInfo(
        did="gw_hall",
        model="xiaomi.router.rd08",
        name="客厅BE6500Pro",
        ip="10.20.30.10",
        token=token_a,
        protocol="lan",
    )
    gw_near = DeviceInfo(
        did="gw_study",
        model="xiaomi.router.rd08",
        name="书房BE6500Pro",
        ip="10.20.30.11",
        token=token_b,
        protocol="lan",
    )
    hub_devs: dict[str, DeviceInfo] = {
        old_did: old_dev,
        gw_weak.did: gw_weak,
        gw_near.did: gw_near,
    }
    acct_devs: list[DeviceInfo] = [old_dev, gw_weak, gw_near]

    nick_calls: list[tuple[str, dict[str, Any]]] = []
    room_calls: list[tuple[str, str, str]] = []
    set_calls: list[tuple[str, dict[tuple[int, int], Any]]] = []
    add_calls: list[str] = []
    apply_calls: list[int] = []
    rpc_calls: list[tuple[str, str, dict[str, Any]]] = []
    panel_events: list[tuple[str, Any]] = []

    class _FakeApi:
        async def _call(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
            nick_calls.append((path, dict(payload)))
            return {"code": 0, "result": True}

    async def _refresh_inc() -> dict[str, Any]:
        # Simulate Xiaomi Cloud assigning new_did while keeping default model name on fresh bind.
        acct_devs[:] = [
            DeviceInfo(
                did=new_did,
                model="lemesh.switch.sw0a02",
                name="单火开关",
                mac=mac,
                protocol="mesh",
                extra={"room": "", "home": "我的家"},
            ),
            gw_weak,
            gw_near,
        ]
        return {"updated_keys": 1, "total_keys": 10}

    acct = SimpleNamespace(
        api=_FakeApi(),
        data={"devices": []},
        devices=lambda: list(acct_devs),
        cloud=lambda: {"user_id": "u1"},
        async_refresh_devices_incremental=_refresh_inc,
        async_record_device_room=lambda did, room, home: _record_room(did, room, home),
    )

    async def _record_room(did: str, room: str, home: str) -> None:
        room_calls.append((did, room, home))

    async def _async_add_device(did: str, force_retry: bool = False) -> None:
        add_calls.append(did)
        assert force_retry is True

    async def _async_set(did: str, mapping: dict[tuple[int, int], Any]) -> None:
        set_calls.append((did, dict(mapping)))

    def _merge(_src: Any, rows: list[DeviceInfo]) -> None:
        for r in rows:
            hub_devs[r.did] = r

    async def _fake_rpc(ip: str, token: str, method: str, params: dict[str, Any], _timeout: float) -> dict[str, Any]:
        rpc_calls.append((ip, method, dict(params)))
        if method == "miIO.miot_scan_device":
            assert params["connect_type"] == 16
            rssi = -72 if ip == "10.20.30.10" else -48
            return {"id": 1, "result": [{"did": scan_did, "pdid": 3200, "mac": mac, "rssi": rssi}]}
        if method == "miIO.miot_bind_device":
            assert ip == "10.20.30.11"
            assert token == token_b
            assert params == {"connect_type": 16, "list": [{"did": scan_did, "mac": mac, "pdid": 3200}]}
            return {"id": 2, "result": {"unknown_dev": []}}
        raise AssertionError(f"unexpected RPC {method}")

    def _value(did: str, siid: int, piid: int) -> Any:
        if did == old_did and (siid, piid) == (3, 5):
            return 1
        if did == old_did and (siid, piid) == (3, 8):
            return 2
        return None

    live_read_calls: list[tuple[list[PropKey], Any]] = []

    async def _get_props(keys: list[PropKey], *, max_age: float | None = 0.0) -> list[PropValue]:
        live_read_calls.append((list(keys), max_age))
        return [PropValue(key=keys[0], value=False, code=0)]

    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        excluded=set(),
        account=acct,
        option=lambda k, d=None: {"auto_enable_switch_flex_mode": False}.get(k, d),
        value=_value,
        hub=SimpleNamespace(
            devices=hub_devs,
            device=lambda d: hub_devs.get(d),
            spec_for=lambda _d: spec,
            merge_devices=_merge,
            get_props=_get_props,
        ),
        stack=SimpleNamespace(
            ble=SimpleNamespace(_unknown_seen={mac: {"mac": mac}}),
            apply_account=lambda _k, _s: apply_calls.append(1),
        ),
        _lookup_ha_device=lambda _dr, _did: None,
        async_add_device=_async_add_device,
        async_set=_async_set,
        _flex_applied={old_did},
        panel_push=lambda ev, data: panel_events.append((ev, data)),
    )

    healer = MeshResetSelfHealer(
        rt,
        rpc_fn=_fake_rpc,
        poll_delays=(0.0,),
        rescan_delay_s=0.0,
        config_retry_delay_s=0.0,
    )
    res = asyncio.run(healer.async_check_and_heal(target_mac=mac))
    assert res["ok"] is True
    assert res["healed_count"] == 1
    assert len(live_read_calls) == 1
    assert live_read_calls[0][1] is None  # max_age=None bypasses cache without writing/toggling power
    assert all((2, 1) not in m for _d, m in set_calls)
    entry = res["healed"][0]
    assert entry["mac"] == mac.lower()
    assert not rt.stack.ble._unknown_seen
    assert entry["old_did"] == old_did
    assert entry["did"] == new_did
    assert entry["name"] == "儿童房主灯开关"
    assert entry["room"] == "儿童房"
    assert entry["gateway"] == "书房BE6500Pro"
    assert entry["flex_restored"] is True

    assert old_did not in hub_devs
    assert hub_devs[new_did].name == "儿童房主灯开关"
    assert hub_devs[new_did].extra["room"] == "儿童房"
    assert nick_calls == [("/v2/device/rename", {"did": new_did, "newName": "儿童房主灯开关"})]
    assert room_calls == [(new_did, "儿童房", "我的家")]
    assert add_calls == [new_did]
    assert len(apply_calls) == 1
    assert (new_did, {(3, 5): 1}) in set_calls
    assert (new_did, {(3, 8): 2}) in set_calls
    assert len(healer.history_list()) == 1
    assert any(m == "miIO.miot_bind_device" and ip == "10.20.30.11" for ip, m, _ in rpc_calls)
def test_miio_udp_id_monotonically_increments(monkeypatch) -> None:
    import json
    from unihome.transports.gateway_root import root as gw_root

    ids = [gw_root._next_miio_udp_id() for _ in range(5)]
    assert len(set(ids)) == 5
    assert all(ids[i] < ids[i + 1] for i in range(4))
    assert all(x > 1 for x in ids)

    encoded_ids: list[int] = []

    class _FakeHello:
        did = 12345
        stamp = 10

    class _FakeCodec:
        def __init__(self, _tok: str) -> None:
            pass

        def pack(self, _did: int, _stamp: int, body: bytes) -> bytes:
            encoded_ids.append(json.loads(body.decode("utf-8"))["id"])
            return b"pkt"

        def unpack(self, _raw: bytes) -> tuple[int, int, bytes]:
            return 12345, 11, b'{"result":[]}'

    class _FakeSock:
        def settimeout(self, _t: float) -> None:
            pass

        def connect(self, _addr: tuple[str, int]) -> None:
            pass

        def send(self, _data: bytes) -> int:
            return len(_data)

        def recv(self, _n: int) -> bytes:
            return b"hello"

        def close(self) -> None:
            pass

    monkeypatch.setattr(gw_root.socket, "socket", lambda *_a, **_kw: _FakeSock())
    monkeypatch.setattr("unihome.transports.miio_lan.protocol.parse_hello_reply", lambda _d: _FakeHello())
    monkeypatch.setattr("unihome.transports.miio_lan.protocol.Codec", _FakeCodec)

    gw_root._send_miio_udp_sync("10.20.30.2", "a" * 32, "miIO.miot_scan_device", '{"connect_type":16}', 1.0)
    gw_root._send_miio_udp_sync("10.20.30.2", "a" * 32, "miIO.miot_scan_device", '{"connect_type":16}', 1.0)
    assert len(encoded_ids) == 2
    assert encoded_ids[0] != 1 and encoded_ids[1] != 1
    assert encoded_ids[1] > encoded_ids[0]
def test_bleak_source_correlates_macos_uuid_for_0x1827_and_gateway_router_tokens() -> None:
    from custom_components.unihome.core.mesh_self_heal import _looks_like_mesh_gateway
    from unihome.ble.sources import BleakSource

    for mdl in ("xiaomi.router.rd08", "xiaomi.router.rp03", "xiaomi.router.rn01", "xiaomi.router.be6500"):
        assert _looks_like_mesh_gateway(mdl), mdl
    assert not _looks_like_mesh_gateway("lemesh.switch.sw0a02")
    assert not _looks_like_mesh_gateway("linju.switch.sw0a01")

    mac = "B4:60:ED:E8:C6:62"
    kp = _MapKeyProvider({
        mac: BleKeyInfo(mac=mac, did="1091735886", model="lemesh.switch.sw0a02", bindkey=b"\x11" * 16),
    })
    adp = BleAdapter(EventBus(), kp)
    src = BleakSource(adp)

    # First CoreBluetooth callback under random UUID carrying 0xFE95 with embedded LE MAC.
    cb_uuid = "7E564E8F-0000-1111-2222-333344445555"
    fe95_payload = _unprovisioned_fe95(mac, pdid=3169)
    dev_obj = SimpleNamespace(address=cb_uuid, name="MeshStrip")
    src._process_detect(dev_obj, SimpleNamespace(service_data={"0000fe95-0000-1000-8000-00805f9b34fb": fe95_payload}, rssi=-58))

    # Subsequent callback under the SAME CoreBluetooth UUID carries only 0x1827 PB-GATT!
    src._process_detect(dev_obj, SimpleNamespace(service_data={"00001827-0000-1000-8000-00805f9b34fb": b"\xa8\x01" + b"\x00" * 16}, rssi=-57))
    cands = {c["mac"]: c for c in adp.unknown_candidates()}
    assert mac in cands
    assert cands[mac]["unprovisioned"] is True
def test_forget_device_and_mesh_v1_pending_manual_restore() -> None:
    mac = "B4:60:ED:E8:C6:62"
    old_did = "1091735886"
    new_did = "1091799999"
    hub_devs: dict[str, DeviceInfo] = {
        old_did: DeviceInfo(
            did=old_did,
            model="lemesh.switch.sw0a02",
            name="儿童房灯带",
            mac=mac,
            protocol="mesh",
            extra={"room": "儿童房", "home": "我的家"},
        )
    }
    acct_devs: list[DeviceInfo] = [hub_devs[old_did]]
    nick_calls: list[tuple[str, dict[str, Any]]] = []
    room_calls: list[tuple[str, str, str]] = []
    set_calls: list[tuple[str, dict[tuple[int, int], Any]]] = []

    class _FakeApi:
        async def _call(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
            nick_calls.append((path, dict(payload)))
            return {"code": 0}

    async def _rec_room(did: str, room: str, home: str) -> None:
        room_calls.append((did, room, home))

    async def _aset(did: str, mapping: dict[tuple[int, int], Any]) -> None:
        set_calls.append((did, dict(mapping)))

    acct = SimpleNamespace(
        api=_FakeApi(),
        data={"devices": []},
        devices=lambda: list(acct_devs),
        cloud=lambda: {"user_id": "u1"},
        async_record_device_room=_rec_room,
    )
    async def _get_props_ok(keys: list[PropKey], *, max_age: float | None = 0.0) -> list[PropValue]:
        assert max_age is None
        return [PropValue(key=keys[0], value=False, code=0)]

    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        excluded=set(),
        account=acct,
        option=lambda k, d=None: {"auto_enable_switch_flex_mode": False}.get(k, d),
        value=lambda _d, _s, _p: None,
        hub=SimpleNamespace(
            devices=hub_devs,
            device=lambda d: hub_devs.get(d),
            spec_for=lambda _d: None,
            merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows],
            get_props=_get_props_ok,
        ),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={mac: {"mac": mac}}), apply_account=None),
        _lookup_ha_device=lambda _dr, _d: None,
        async_add_device=None,
        async_set=_aset,
        _flex_applied=set(),
        panel_push=lambda *_a: None,
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0, config_retry_delay_s=0.0)

    # 1. Mesh 1.0 reset detected -> snapshot created & pending_manual surfaced when scan finds nothing.
    snap = healer.note_reset_detected(mac)
    assert snap is not None and snap.name == "儿童房灯带"
    pending_res = asyncio.run(healer.async_check_and_heal(target_mac=mac))
    assert pending_res["ok"] is True and pending_res["healed_count"] == 0
    assert len(pending_res["pending_manual"]) == 1
    assert pending_res["pending_manual"][0]["mac"] == mac.lower()
    assert pending_res["pending_manual"][0]["reason"] == "mesh_v1_manual_rebind"

    # 2. User re-adds Mesh 1.0 device in Mi Home App -> async_restore_rebound_devices restores name & room.
    acct_devs[:] = [
        DeviceInfo(did=new_did, model="lemesh.switch.sw0a02", name="Mesh灯带", mac=mac, protocol="mesh", extra={"room": "", "home": "我的家"})
    ]
    restored = asyncio.run(healer.async_restore_rebound_devices(added_dids=[new_did], updated_keys=1))
    assert len(restored) == 1
    assert restored[0]["did"] == new_did
    assert restored[0]["gateway"] == "mi_home_app"
    assert nick_calls == [("/v2/device/rename", {"did": new_did, "newName": "儿童房灯带"})]
    assert room_calls == [(new_did, "儿童房", "我的家")]

    # 3. forget_device clears both normalized MAC and old_did snapshots + pending reset state.
    healer.note_reset_detected(mac)
    healer._snapshots[mac.lower()] = snap
    healer.forget_device(did=old_did, mac=mac.lower())
    assert not healer._snapshots
    assert not healer._pending_reset_macs
def test_stale_cache_timeout_and_failed_live_read_never_false_succeed() -> None:
    mac = "B4:60:ED:E8:C6:62"
    old_did = "1091735886"
    new_did = "1091799888"
    old_dev = DeviceInfo(did=old_did, model="lemesh.switch.sw0a02", name="儿童房灯带", mac=mac, protocol="mesh", extra={"room": "儿童房"})
    hub_devs: dict[str, DeviceInfo] = {old_did: old_dev}
    acct_devs: list[DeviceInfo] = [old_dev]

    async def _inc_other() -> dict[str, Any]:
        # Stale old_did only, unrelated global updated_keys=3.
        return {"ok": True, "added_dids": [], "updated_keys": 3, "updated_key_dids": ["other_did"]}

    async def _get_props_fail(keys: list[PropKey], *, max_age: float | None = 0.0) -> list[PropValue]:
        assert max_age is None
        return [PropValue(key=keys[0], value=None, code=-1)]

    async def _fake_rpc(ip: str, token: str, method: str, params: dict[str, Any], _t: float) -> dict[str, Any]:
        if method == "miIO.miot_scan_device":
            return {"result": [{"did": "blt.x", "pdid": 3200, "mac": mac, "rssi": -45}]}
        return {"result": {"unknown_dev": []}}

    acct = SimpleNamespace(
        api=SimpleNamespace(_call=lambda *_a: None),
        data={"devices": [], "bindkeys": {}, "ble_mesh_keys": {}},
        devices=lambda: list(acct_devs),
        async_refresh_devices_incremental=_inc_other,
    )
    gw = DeviceInfo(did="gw1", model="xiaomi.router.rd08", name="客厅路由", ip="10.20.30.1", token="c" * 32, protocol="lan")
    hub_devs[gw.did] = gw
    acct_devs.append(gw)
    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        excluded=set(),
        account=acct,
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None, merge_devices=lambda _s, rows: [hub_devs.__setitem__(r.did, r) for r in rows], get_props=_get_props_fail),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None),
        _lookup_ha_device=lambda *_a: None,
        async_add_device=None,
        async_set=None,
        _flex_applied=set(),
        panel_push=lambda *_a: None,
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=_fake_rpc, poll_delays=(0.0, 0.0), rescan_delay_s=0.0, config_retry_delay_s=0.0)

    # 1. Timeout on stale old_did must NOT report healed even if gateway RPC returned ok.
    r1 = asyncio.run(healer.async_check_and_heal(target_mac=mac, force=True))
    assert r1["healed_count"] == 0
    assert not healer.history_list()
    assert mac.lower() in healer._pending_reset_macs
    assert old_did in hub_devs

    # 2. Even when new_did appears, failed live read (code=-1) keeps old_did & pending intact.
    async def _inc_new() -> dict[str, Any]:
        acct_devs[0] = DeviceInfo(did=new_did, model="lemesh.switch.sw0a02", name="单火开关", mac=mac, protocol="mesh")
        return {"ok": True, "added_dids": [new_did], "updated_keys": 1, "updated_key_dids": [new_did]}

    acct.async_refresh_devices_incremental = _inc_new
    r2 = asyncio.run(healer.async_check_and_heal(target_mac=mac, force=True))
    assert r2["healed_count"] == 0
    assert not healer.history_list()
    assert mac.lower() in healer._pending_reset_macs
    assert old_did in hub_devs
def test_unrelated_device_update_does_not_trigger_restore() -> None:
    mac = "B4:60:ED:E8:C6:62"
    old_did = "1091735886"
    dev = DeviceInfo(
        did=old_did,
        model="lemesh.switch.sw0a02",
        name="儿童房灯带",
        mac=mac,
        token="1" * 32,
        protocol="mesh",
        extra={"room": "儿童房", "home": "佳佳的家"},
    )
    hub_devs = {old_did: dev}
    rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        excluded=set(),
        account=SimpleNamespace(
            api=SimpleNamespace(),
            data={"devices": [], "bindkeys": {old_did: "bk1"}, "ble_mesh_keys": {}},
            devices=lambda: [dev],
        ),
        option=lambda _k, d=None: d,
        value=lambda *_a: None,
        hub=SimpleNamespace(devices=hub_devs, device=lambda d: hub_devs.get(d), spec_for=lambda _d: None, get_props=lambda *_a, **_kw: []),
        stack=SimpleNamespace(ble=SimpleNamespace(_unknown_seen={}), apply_account=None),
    )
    healer = MeshResetSelfHealer(rt, rpc_fn=lambda *_a: None, poll_delays=(0.0,), rescan_delay_s=0.0)
    healer.note_reset_detected(mac)
    res = asyncio.run(
        healer.async_restore_rebound_devices(
            added_dids=["unrelated_999"],
            updated_keys=5,
            updated_key_dids=["unrelated_999"],
        )
    )
    assert res == []
    assert mac.lower() in healer._pending_reset_macs
    assert not healer.history_list()
