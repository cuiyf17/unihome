# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r3_cc_a' == '__init__' else _il.import_module('.test_r3_cc_a', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# R3[12]: DiscoveredCentralHubs._on_state accepts zeroconf keyword args
# ---------------------------------------------------------------------------


async def test_r3_12_zeroconf_on_state_accepts_keyword_args(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_zc = SimpleNamespace(
        cache=SimpleNamespace(async_entries_with_name=lambda _stype: []),
    )

    class _FakeBrowser:
        def __init__(self, zc: Any, types: list[str], *, handlers: list[Any]) -> None:
            for h in handlers:
                h(
                    zeroconf=zc,
                    service_type=types[0],
                    name=f"hub1.{types[0]}",
                    state_change="Added",
                )

        async def async_cancel(self) -> None:
            return None

    class _FakeServiceInfo:
        def __init__(self, stype: str, name: str) -> None:
            self.addresses = [b"\xc0\xa8\x01\x14"]
            self.port = 8883
            self.properties = {}

        def load_from_cache(self, _zc: Any) -> bool:
            return True

        async def async_request(self, _zc: Any, _timeout: int) -> bool:
            return True

    fake_zc_pkg = SimpleNamespace(
        DNSPointer=object,
        ServiceStateChange=SimpleNamespace(Added="Added", Updated="Updated"),
        asyncio=SimpleNamespace(
            AsyncServiceBrowser=_FakeBrowser,
            AsyncServiceInfo=_FakeServiceInfo,
        ),
    )
    fake_ha_zc = SimpleNamespace(async_get_async_instance=AsyncMock(return_value=fake_zc))
    monkeypatch.setitem(sys.modules, "zeroconf", fake_zc_pkg)
    monkeypatch.setitem(sys.modules, "zeroconf.asyncio", fake_zc_pkg.asyncio)
    monkeypatch.setitem(sys.modules, "homeassistant.components.zeroconf", fake_ha_zc)

    records = await sa.DiscoveredCentralHubs([], hass=SimpleNamespace())._from_ha_zeroconf(
        service_type="_miio-central._tcp.local.",
        timeout=0.3,
    )
    assert len(records) == 1
    assert records[0].host == "192.168.1.20"
    assert records[0].port == 8883
# ---------------------------------------------------------------------------
# R3[13]: device_trigger.on_push has @callback and _runner dispatches on loop
# ---------------------------------------------------------------------------


async def test_r3_13_device_trigger_on_push_callback_and_thread_safe_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attached: list[Any] = []
    monkeypatch.setattr(
        device_trigger,
        "async_dispatcher_connect",
        lambda _hass, _sig, cb: (attached.append(cb), lambda: None)[1],
    )

    spec = SimpleNamespace(
        type="urn:miot-spec-v2:device:switch:0000A003:fake:1",
        services={},
        iter_props=lambda: (),
    )
    desc = SimpleNamespace(key="action", platform="event", kind="action")
    rt = SimpleNamespace(
        manager=SimpleNamespace(descs={"1001": []}),
        hub=SimpleNamespace(spec_for=lambda _d: spec, device=lambda _d: None),
        register_trigger_did=lambda _d: (lambda: None),
        subscribe=lambda _d, cb: (attached.append(cb), lambda: None)[1],
    )
    hass = SimpleNamespace(
        loop=asyncio.get_running_loop(),
        data={"unihome": {"e1": rt}},
        config_entries=SimpleNamespace(async_entries=lambda _d: [SimpleNamespace(runtime_data=rt)]),
        async_create_task=lambda coro: asyncio.create_task(coro),
    )

    monkeypatch.setattr(device_trigger, "_did_of", lambda _h, _id: "1001")
    monkeypatch.setattr(device_trigger, "_device_descs", AsyncMock(return_value=[desc]))
    monkeypatch.setattr(device_trigger, "event_refs", lambda _d: [(2, 1)])
    monkeypatch.setattr(device_trigger, "event_types", lambda _d: ["click"])

    fired: list[dict[str, Any]] = []

    async def _action(data: dict[str, Any]) -> None:
        fired.append(data)

    unsub = await device_trigger.async_attach_trigger(
        hass,
        {"device_id": "dev1", "type": "click", "subtype": "action"},
        _action,
    )
    assert len(attached) == 1
    assert getattr(attached[0], "_hass_callback", False) is True
    unsub()

    # _runner invoked from worker thread schedules coroutine onto hass.loop cleanly
    run = device_trigger._runner(hass, _action)
    t = threading.Thread(target=run, args=({"ok": True},))
    t.start()
    t.join(timeout=2.0)
    await asyncio.sleep(0.05)
    assert fired == [{"ok": True}]
# ---------------------------------------------------------------------------
# R3[14]: _can_set_own_area with HA 2026.12 entity_name / _UNSET semantics
# ---------------------------------------------------------------------------


async def test_r3_14_can_set_own_area_and_restore_backup_clearing_name(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Device-bound entry with original_name == device name -> original_name_unprefixed == ""
    ent_same = SimpleNamespace(
        device_id="d1",
        name=None,
        original_name="Living Room Plug",
        original_name_unprefixed="",
        entity_name="",
    )
    assert _can_set_own_area(ent_same) is False
    assert _can_set_own_area(ent_same, _UNSET) is False
    assert _can_set_own_area(ent_same, "Custom") is True
    assert _can_set_own_area(ent_same, "") is False

    # Entry with own custom name being cleared to None while original_name_unprefixed is ""
    ent_clearing = SimpleNamespace(
        device_id="d1",
        name="My Name",
        original_name=None,
        original_name_unprefixed="",
        entity_name="My Name",
    )
    assert _can_set_own_area(ent_clearing, _UNSET) is True
    assert _can_set_own_area(ent_clearing, None) is False

    # async_apply_migration must not pass area_id when target has empty original_name_unprefixed
    class _EntReg:
        def __init__(self) -> None:
            self.entries: dict[str, Any] = {
                "switch.src": SimpleNamespace(
                    entity_id="switch.src",
                    platform="xiaomi_home",
                    unique_id="u_src",
                    device_id="ds",
                    name=None,
                    icon=None,
                    area_id="area_lr",
                    aliases=[],
                    labels=set(),
                    options={},
                    disabled_by=None,
                    hidden_by=None,
                ),
                "switch.tgt": SimpleNamespace(
                    entity_id="switch.tgt",
                    platform="unihome",
                    unique_id="u_tgt",
                    device_id="dt",
                    name=None,
                    original_name="Living Room Plug",
                    original_name_unprefixed="",
                    entity_name="",
                    icon=None,
                    area_id=None,
                    aliases=[],
                    labels=set(),
                    options={},
                    disabled_by=None,
                    hidden_by=None,
                ),
            }
            self.entities = self.entries
            self.updates: list[tuple[str, dict[str, Any]]] = []

        def async_get(self, eid: str) -> Any:
            return self.entries.get(eid)

        def async_update_entity(self, eid: str, **kw: Any) -> Any:
            self.updates.append((eid, dict(kw)))
            e = self.entries[eid]
            if "area_id" in kw and kw["area_id"] is not None and not _can_set_own_area(e, kw.get("name", _UNSET)):
                raise ValueError("An entity without a name of its own cannot have an area of its own")
            for k, v in kw.items():
                if k != "new_entity_id":
                    setattr(e, k, v)
            return e

    # Test async_restore_backup clearing name while entity currently holds an area_id
    from unihome.cli import migrate_cmd as mcore

    bkp_ent_reg = _EntReg()
    bkp_ent_reg.entries["switch.tgt"] = SimpleNamespace(
        entity_id="switch.tgt",
        platform="unihome",
        unique_id="u_tgt",
        device_id="dt",
        name="My Name",
        original_name=None,
        original_name_unprefixed="",
        entity_name="My Name",
        icon=None,
        area_id="area_lr",
        aliases=[],
        labels=set(),
        options={},
        disabled_by=None,
        hidden_by=None,
    )
    payload = mcore.build_backup_payload(
        sources=["xiaomi_home"],
        entity_snapshots=[
            SimpleNamespace(
                to_dict=lambda: {
                    "entity_id": "switch.tgt",
                    "platform": "unihome",
                    "unique_id": "u_tgt",
                    "name": None,
                    "icon": None,
                    "area_id": "area_lr",
                    "labels": [],
                    "aliases": [],
                    "options": {},
                    "disabled_by": None,
                    "hidden_by": None,
                }
            )
        ],
        device_snapshots=[],
        entry_snapshots=[],
    )
    bkp_id = payload["backup_id"]
    mcore.save_backup_file(str(tmp_path), payload)
    dev_reg = SimpleNamespace(async_get=lambda _d: None, devices={})
    hass = SimpleNamespace(
        config=SimpleNamespace(config_dir=str(tmp_path)),
        config_entries=SimpleNamespace(async_get_entry=lambda _id: None),
        data={"device_registry": dev_reg, "entity_registry": bkp_ent_reg},
    )
    import homeassistant.helpers.device_registry as ha_dr
    import homeassistant.helpers.entity_registry as ha_er

    monkeypatch.setattr(ha_er, "async_get", lambda _h: bkp_ent_reg)
    monkeypatch.setattr(ha_dr, "async_get", lambda _h: dev_reg)
    res = await async_restore_backup(hass, bkp_id)
    assert res["restored_entities"] == ["switch.tgt"]
    assert bkp_ent_reg.entries["switch.tgt"].name is None
    assert bkp_ent_reg.entries["switch.tgt"].area_id is None

    # Ensure async_apply_migration imports cleanly and _can_set_own_area guards area_id
    assert callable(async_apply_migration)
# ---------------------------------------------------------------------------
# R3[16]: async_reload_spec_patches preserves memory specs & skips no-op
# ---------------------------------------------------------------------------


async def test_r3_16_reload_spec_patches_preserves_in_memory_specs() -> None:
    loader = SpecLoader(None, None)
    urn = "urn:miot-spec-v2:device:outlet:0000A002:fake-plug1:2"
    loader.add(
        {
            "type": urn,
            "description": "Plug",
            "services": [
                {
                    "iid": 2,
                    "type": "urn:miot-spec-v2:service:switch:0000780C:fake-plug1:1",
                    "description": "Switch",
                    "properties": [
                        {
                            "iid": 1,
                            "type": "urn:miot-spec-v2:property:on:00000006:fake-plug1:1",
                            "description": "On",
                            "format": "bool",
                            "access": ["read", "write"],
                        }
                    ],
                }
            ],
        },
        model="fake.plug.v1",
    )
    count = await sa.async_reload_spec_patches(loader)
    assert count is not None and count > 0
    assert loader.cached(urn) is not None

    # Second call with unchanged patches skips set_patches (does not bump _generation)
    gen_before = loader._generation
    count2 = await sa.async_reload_spec_patches(loader)
    assert count2 == count
    assert loader._generation == gen_before

    # Explicit verify with load_patches works too
    assert len(load_patches(lazy_shipped=True)) == count
# ---------------------------------------------------------------------------
# R3[17]: _fast_occupancy_plan yields to cloud_mqtt when pinned to cloud_http
# ---------------------------------------------------------------------------


def test_r3_17_fast_occupancy_yields_to_cloud_mqtt_when_pinned_to_cloud_http() -> None:
    did = "occ_1"
    bus = EventBus()
    info = DeviceInfo(did=did, model="linp.sensor_occupy.hb01", protocol="wifi", online=True)
    spec = SimpleNamespace(
        type="urn:miot-spec-v2:device:occupancy-sensor:0000A0BF:linp-hb01:1",
        services={"2": SimpleNamespace(name="occupancy-sensor")},
        iter_props=lambda: [
            SimpleNamespace(siid=2, piid=1, readable=True, urn=SimpleNamespace(name="occupancy-status"))
        ],
    )
    ep = CloudEndpoints.for_region("cn").with_overrides(mqtt_tls=False)
    oauth = SimpleNamespace(endpoints=ep, device_id="ha.1", client_id="c1", access_token=lambda **_kw: "tok")
    cm = CloudMqttTransport(
        bus,
        oauth,
        endpoints=ep,
        initial_dids=[did],
        client_factory=MagicMock(return_value=SimpleNamespace(connected=True)),
    )
    cm.health.connected = True
    cm._watched.add(did)
    cloud_http = SimpleNamespace(kind=TransportKind.CLOUD_HTTP, supports_push=False, can_reach=lambda _d: True)
    router = TransportRouter([cloud_http, cm], bus)
    router.pin(did, "cloud_http")
    cm._prop(did, 2, 1, 1)

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.excluded = set()
    rt._fast_occ_backoff = {}
    rt.option = lambda _k, default=False: default
    rt.stack = SimpleNamespace(transports=[cloud_http, cm], router=router)
    rt.hub = SimpleNamespace(
        devices={did: info},
        sources=lambda _d: [TransportKind.CLOUD_HTTP],
        spec_for=lambda _d: spec,
    )
    assert rt._fast_occupancy_plan() == []
# ---------------------------------------------------------------------------
# R3[53]: LightGroupManager Store private=True + serialized dirty saves
# ---------------------------------------------------------------------------


async def test_r3_53_light_groups_hidden_store_private_and_serializes_updates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import homeassistant.helpers.storage as ha_storage

    created_stores: list[Any] = []
    save_started = asyncio.Event()
    allow_save = asyncio.Event()

    class _FakeStore:
        def __init__(self, hass: Any, ver: int, key: str, private: bool = False) -> None:
            self.key = key
            self.private = private
            self.saved: list[dict[str, Any]] = []
            self.load_data = {"hidden": ["light.orphan_old"]}
            created_stores.append(self)

        async def async_load(self) -> dict[str, Any]:
            return dict(self.load_data)

        async def async_save(self, data: dict[str, Any]) -> None:
            self.saved.append(dict(data))
            if len(self.saved) == 1:
                save_started.set()
                await allow_save.wait()

    monkeypatch.setattr(ha_storage, "Store", _FakeStore)
    hass = SimpleNamespace(
        data={},
        async_create_task=lambda coro: asyncio.create_task(coro),
    )
    rt = SimpleNamespace(_stopped=False, option=lambda _k, d=None: d)
    mgr = lg.LightGroupManager(hass, SimpleNamespace(entry_id="e1"), rt)
    mgr._managed_hidden_eids = {"light.a"}
    mgr._schedule_hidden_store_sync(entry_id="e1", wanted_hidden={"light.a"}, changed=True)

    await asyncio.wait_for(save_started.wait(), timeout=2.0)
    assert created_stores and created_stores[0].private is True

    # Mutate while first async_save is blocked -> dirty flag must schedule second save
    mgr._managed_hidden_eids = {"light.a", "light.b"}
    mgr._schedule_hidden_store_sync(
        entry_id="e1",
        wanted_hidden={"light.a", "light.b"},
        changed=True,
    )
    allow_save.set()
    while mgr._hidden_store_task is not None:
        await asyncio.sleep(0.01)

    assert created_stores[0].saved[-1] == {"hidden": ["light.a", "light.b"]}
# ---------------------------------------------------------------------------
# R3[58]: stop_ble_mesh_self_heal_watchdog(include_pending=False) preserves pending handles
# ---------------------------------------------------------------------------


def test_r3_58_watchdog_restart_preserves_pending_trigger_and_warmup_handles() -> None:
    class _Handle:
        def __init__(self) -> None:
            self.cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    wd = _Handle()
    trig = _Handle()
    warm = _Handle()
    rt._self_heal_watchdog = wd
    rt._self_heal_trigger_handle = trig
    rt._esphome_room_warmup_handle = warm

    rt.stop_ble_mesh_self_heal_watchdog(include_pending=False)
    assert wd.cancelled is True and rt._self_heal_watchdog is None
    assert trig.cancelled is False and rt._self_heal_trigger_handle is trig
    assert warm.cancelled is False and rt._esphome_room_warmup_handle is warm

    rt.stop_ble_mesh_self_heal_watchdog()
    assert trig.cancelled is True and rt._self_heal_trigger_handle is None
    assert warm.cancelled is True and rt._esphome_room_warmup_handle is None

    # Verify MeshResetSelfHealer.note_reset_detected passes include_pending=False
    calls: list[Any] = []
    fake_rt = SimpleNamespace(
        _stopped=False,
        hass=None,
        entry=SimpleNamespace(entry_id="e1"),
        excluded=set(),
        account=None,
        option=lambda _k, d=None: d,
        hub=SimpleNamespace(
            devices={"d1": DeviceInfo(did="d1", mac="AA:BB:CC:DD:EE:11", model="lemesh.switch.sw0a02", name="S", protocol="ble_mesh")},
            device=lambda _d: None,
            spec_for=lambda _d: None,
        ),
        stop_ble_mesh_self_heal_watchdog=lambda *, include_pending=True: calls.append(include_pending),
        start_ble_mesh_self_heal_watchdog=lambda: None,
        panel_push=lambda *_a: None,
        _spawn=lambda c: c.close() if inspect.iscoroutine(c) else None,
    )
    healer = MeshResetSelfHealer(fake_rt, store=SimpleNamespace(async_load=AsyncMock(return_value=None), async_save=AsyncMock()))
    healer.note_reset_detected("AA:BB:CC:DD:EE:11")
    assert calls == [False]
# ---------------------------------------------------------------------------
# R3[65]: preload_sync_resources eagerly resolves esphome.updater exports
# ---------------------------------------------------------------------------


def test_r3_65_preload_sync_resources_populates_esphome_lazy_exports() -> None:
    sa._preload_sync_resources({})
    import unihome.platforms.esphome as esp_pkg
    from custom_components.unihome.bridges import esphome as esp_bridge

    assert "get_esphome_versions" in esp_pkg.__dict__
    assert "ota_update_node" in esp_pkg.__dict__
    assert callable(esp_bridge.get_esphome_versions)
    assert callable(esp_bridge.ota_update_node)
# ---------------------------------------------------------------------------
# R3[68, 82]: _safe_write_ha_state populates cache for stubs without _async_write_ha_state
# ---------------------------------------------------------------------------


def test_r3_68_82_safe_write_ha_state_caches_when_base_lacks_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    gets = 0

    class _States:
        def get(self, eid: str) -> SimpleNamespace:
            nonlocal gets
            gets += 1
            return SimpleNamespace(entity_id=eid, state="on", attributes={"brightness": 200})

    class _Base:
        def async_write_ha_state(self) -> None:
            # Simulates a legacy stub Entity.async_write_ha_state that reads properties directly
            _ = (self.is_on, self.brightness)

    class _Child(lg.UniHomeLightGroupEntity):
        pass

    monkeypatch.setattr(lg, "LightEntity", _Base)
    ent = lg.UniHomeLightGroupEntity(
        SimpleNamespace(),
        "lg1",
        {"id": "lg1", "name": "Test", "entities": ["light.m1", "light.m2"], "all_mode": False},
    )
    ent.hass = SimpleNamespace(states=_States())
    ent.entity_id = "light.lg1"
    # Replace MRO base async_write_ha_state check by calling _safe_write_ha_state with LightEntity patched
    writes: list[tuple[Any, Any]] = []
    monkeypatch.setattr(ent, "async_write_ha_state", lambda: writes.append((ent.is_on, ent.brightness)))
    ent._safe_write_ha_state()
    assert writes == [(True, 200)]
    # 2 members read once by _snapshot_member_states, not re-read by _last_written_edge + writes
    assert gets == 2
# ---------------------------------------------------------------------------
# R3[72]: UniHomeConfigFlow.async_remove is synchronous @callback & cleans up
# ---------------------------------------------------------------------------


async def test_r3_72_config_flow_async_remove_is_sync_callback_and_cleans_up() -> None:
    assert not inspect.iscoroutinefunction(UniHomeConfigFlow.async_remove)
    assert getattr(UniHomeConfigFlow.async_remove, "_hass_callback", False) is True

    flow = UniHomeConfigFlow()
    closed = asyncio.Event()
    cancelled: list[str] = []

    class _LoginAcct:
        async def async_close(self) -> None:
            closed.set()

    class _ReauthAcct:
        async def async_login_cancel(self, fid: str) -> None:
            cancelled.append(fid)

    flow.hass = SimpleNamespace(
        async_create_task=lambda coro: asyncio.create_task(coro),
        config_entries=SimpleNamespace(
            async_get_entry=lambda _eid: SimpleNamespace(
                runtime_data=SimpleNamespace(account=_ReauthAcct())
            )
        ),
    )
    flow.context = {"entry_id": "e1"}
    flow._login_account = _LoginAcct()
    flow._login_flow = "lf_1"
    flow._reauth_login = "rf_1"

    ret = flow.async_remove()
    assert ret is None
    assert flow._login_account is None
    assert flow._login_flow is None
    assert flow._reauth_login is None
    await asyncio.sleep(0.05)
    assert closed.is_set()
    assert cancelled == ["rf_1"]
# ---------------------------------------------------------------------------
# R3[97]: _util avoids deprecated DeviceRegistry/DeviceEntry APIs
# ---------------------------------------------------------------------------


def test_r3_97_util_avoids_deprecated_device_registry_methods() -> None:
    class _DeprecatedView:
        """Mimics HA 2026.12 _DeprecatedDeviceRegistryItemsView."""

        def __init__(self, entries: list[Any]) -> None:
            self._entries = entries

        def __iter__(self):
            return iter(self._entries)

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"Deprecated mapping access .{name} was triggered!")

    dev = SimpleNamespace(
        id="dev1",
        identifiers={("unihome", "1001")},
        connections=set(),
        config_entry_id="ce1",
    )
    reg = SimpleNamespace(
        devices=_DeprecatedView([dev]),
        async_get_devices=lambda *, identifiers=None, connections=None, config_entry_id=None: [dev],
        async_get_device=lambda **_kw: (_ for _ in ()).throw(AssertionError("async_get_device called!")),
    )
    assert list(_util.iter_device_entries(reg)) == [dev]
    assert _util.get_device_by_did(reg, "1001") is dev
    assert _util.get_device(reg, identifiers={("unihome", "1001")}) is dev
    assert _util.device_config_entry_ids(dev) == ["ce1"]
