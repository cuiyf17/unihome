# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_migration' == '__init__' else _il.import_module('.test_migration', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

ROOT = Path(__file__).resolve().parents[2]
FE_DIR = ROOT / "custom_components" / "unihome" / "frontend"
def _add_entry(hass, domain: str, title: str, unique_id: str | None = None) -> ConfigEntry:
    entry = ConfigEntry(domain=domain, title=title, unique_id=unique_id or domain)
    entry.state = "loaded"
    hass.config_entries.entries[entry.entry_id] = entry
    return entry
def _write_ha_refs(config_dir: Path) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "automations.yaml").write_text(
        "- id: a1\n  trigger:\n    - platform: state\n      entity_id: light.study_lamp\n"
        "  action:\n    - service: switch.turn_on\n      target:\n        entity_id: switch.kettle_plug\n",
        encoding="utf-8",
    )
    (config_dir / "scripts.yaml").write_text(
        "morning:\n  sequence:\n    - service: button.press\n      target:\n        entity_id: button.lamp_toggle\n",
        encoding="utf-8",
    )
    (config_dir / "scenes.yaml").write_text(
        "- id: s1\n  entities:\n    light.study_lamp: 'on'\n    sensor.orphan_temp: '22'\n",
        encoding="utf-8",
    )
    storage = config_dir / ".storage"
    storage.mkdir(parents=True, exist_ok=True)
    (storage / "lovelace").write_text(
        json.dumps({"data": {"config": {"views": [{"cards": [{"entity": "sensor.ble_temp"}, {"entity": "switch.cross_lamp"}]}]}}}),
        encoding="utf-8",
    )
async def _populate_full_ha_scenario(hass):
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    study_area = area_reg.async_get_or_create("Study")
    living_area = area_reg.async_get_or_create("Living Room")

    cfg_dir = Path(hass.config.path())
    _write_ha_refs(cfg_dir)

    xh_entry = _add_entry(hass, "xiaomi_home", "Xiaomi Home", "xh_1")
    miot_entry = _add_entry(hass, "xiaomi_miot", "Xiaomi Miot", "miot_1")
    miio_entry = _add_entry(hass, "xiaomi_miio", "Xiaomi Miio", "miio_1")
    ble_entry = _add_entry(hass, "xiaomi_ble", "Xiaomi BLE", "ble_1")
    aqara_entry = _add_entry(hass, "aqara_gateway", "Aqara GW", "aqara_1")
    gw3_entry = _add_entry(hass, "xiaomi_gateway3", "Gateway 3", "gw3_1")
    uh_entry = _add_entry(hass, "unihome", "UniHome", "unihome")

    # 1. xiaomi_home -> UniHome (DID match): light (_s_2), button (_a_3_1), event (_e_4_1), prop (_p_5_1)
    d_xh = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "u1_1001")},
        config_entry_id=xh_entry.entry_id,
        name="Study Lamp",
        model="yeelink.light.lamp1",
    )
    dev_reg.async_update_device(d_xh.id, area_id=study_area.id, name_by_user="My Study Lamp", labels={"lighting"})

    d_uh_1001 = dev_reg.async_get_or_create(
        identifiers={("unihome", "1001")},
        config_entry_id=uh_entry.entry_id,
        name="Desk Lamp",
        model="yeelink.light.lamp1",
    )

    e_xh_light = ent_reg.async_get_or_create(
        "light", "xiaomi_home", "xiaomi_home.light_1001_s_2",
        config_entry=xh_entry, suggested_object_id="study_lamp", device_id=d_xh.id,
    )
    ent_reg.async_update_entity(
        e_xh_light.entity_id,
        name="Custom Study Lamp",
        icon="mdi:desk-lamp",
        area_id=study_area.id,
        aliases=[er.COMPUTED_NAME, "Reading Light", "Desk Light"],
        labels={"fav", "study"},
    )
    ent_reg.async_update_entity_options(e_xh_light.entity_id, "recorder", {"include": True})
    ent_reg.async_update_entity_options(e_xh_light.entity_id, "homekit", {"name": "Desk Lamp"})

    e_xh_btn = ent_reg.async_get_or_create(
        "button", "xiaomi_home", "xiaomi_home.button_1001_a_3_1",
        config_entry=xh_entry, suggested_object_id="lamp_toggle", device_id=d_xh.id,
    )
    e_xh_evt = ent_reg.async_get_or_create(
        "event", "xiaomi_home", "xiaomi_home.event_1001_e_4_1",
        config_entry=xh_entry, suggested_object_id="lamp_click", device_id=d_xh.id,
    )
    e_xh_prop = ent_reg.async_get_or_create(
        "sensor", "xiaomi_home", "xiaomi_home.sensor_1001_p_5_1",
        config_entry=xh_entry, suggested_object_id="lamp_power", device_id=d_xh.id,
    )

    ent_reg.async_get_or_create(
        "light", "unihome", "1001_light_2",
        config_entry=uh_entry, suggested_object_id="1001_light_2", device_id=d_uh_1001.id,
    )
    ent_reg.async_get_or_create(
        "button", "unihome", "1001_button_3_1",
        config_entry=uh_entry, suggested_object_id="1001_button_3_1", device_id=d_uh_1001.id,
    )
    ent_reg.async_get_or_create(
        "event", "unihome", "1001_event_4_1",
        config_entry=uh_entry, suggested_object_id="1001_event_4_1", device_id=d_uh_1001.id,
    )
    ent_reg.async_get_or_create(
        "sensor", "unihome", "1001_sensor_5_1",
        config_entry=uh_entry, suggested_object_id="1001_sensor_5_1", device_id=d_uh_1001.id,
    )

    # 2. xiaomi_miot -> UniHome (MAC match + cross-domain test): <did>-<siid>.<prop>-<piid>, <did>-<siid>, <did>-<attr>
    d_miot = dev_reg.async_get_or_create(
        identifiers={("xiaomi_miot", "aabbccddeeff-1002")},
        config_entry_id=miot_entry.entry_id,
        name="Kettle Plug",
        model="chuangmi.plug.v3",
    )
    d_uh_1002 = dev_reg.async_get_or_create(
        identifiers={("unihome", "1002")},
        config_entry_id=uh_entry.entry_id,
        name="Kettle Plug",
        model="chuangmi.plug.v3",
    )
    dev_reg.async_update_device(d_uh_1002.id, new_connections={("mac", "aa:bb:cc:dd:ee:ff")})

    ent_reg.async_get_or_create(
        "switch", "xiaomi_miot", "1002-2",
        config_entry=miot_entry, suggested_object_id="kettle_plug", device_id=d_miot.id,
    )
    ent_reg.async_get_or_create(
        "sensor", "xiaomi_miot", "1002-3.power-2",
        config_entry=miot_entry, suggested_object_id="kettle_power", device_id=d_miot.id,
    )
    ent_reg.async_get_or_create(
        "sensor", "xiaomi_miot", "1002-temperature",
        config_entry=miot_entry, suggested_object_id="kettle_temp", device_id=d_miot.id,
        original_device_class="temperature",
    )
    # Cross-domain: source switch at 4.1 while UniHome modeled 4 as light
    ent_reg.async_get_or_create(
        "switch", "xiaomi_miot", "1002-4.on-1",
        config_entry=miot_entry, suggested_object_id="cross_lamp", device_id=d_miot.id,
    )

    ent_reg.async_get_or_create(
        "switch", "unihome", "1002_switch_2",
        config_entry=uh_entry, suggested_object_id="1002_switch_2", device_id=d_uh_1002.id,
    )
    ent_reg.async_get_or_create(
        "sensor", "unihome", "1002_sensor_3_2",
        config_entry=uh_entry, suggested_object_id="1002_sensor_3_2", device_id=d_uh_1002.id,
    )
    ent_reg.async_get_or_create(
        "sensor", "unihome", "1002_sensor_5_1",
        config_entry=uh_entry, suggested_object_id="1002_sensor_5_1", device_id=d_uh_1002.id,
        original_device_class="temperature",
    )
    ent_reg.async_get_or_create(
        "light", "unihome", "1002_light_4",
        config_entry=uh_entry, suggested_object_id="1002_light_4", device_id=d_uh_1002.id,
    )

    # 3. xiaomi_ble -> UniHome (BLE MAC match)
    d_ble = dev_reg.async_get_or_create(
        identifiers={("xiaomi_ble", "A4:C1:38:11:22:33")},
        config_entry_id=ble_entry.entry_id,
        name="BLE Thermo",
        model="miaomiaoce.sensor_ht.t2",
    )
    d_uh_ble = dev_reg.async_get_or_create(
        identifiers={("unihome", "blt.3.abc123")},
        config_entry_id=uh_entry.entry_id,
        name="BLE Thermo",
        model="miaomiaoce.sensor_ht.t2",
    )
    dev_reg.async_update_device(d_uh_ble.id, new_connections={("bluetooth", "a4:c1:38:11:22:33")})
    ent_reg.async_get_or_create(
        "sensor", "xiaomi_ble", "A4:C1:38:11:22:33_temperature",
        config_entry=ble_entry, suggested_object_id="ble_temp", device_id=d_ble.id,
        original_device_class="temperature",
    )
    ent_reg.async_get_or_create(
        "sensor", "unihome", "blt.3.abc123_sensor_2_1",
        config_entry=uh_entry, suggested_object_id="blt_temp", device_id=d_uh_ble.id,
        original_device_class="temperature",
    )

    # 4. xiaomi_miio -> UniHome (model+name heuristic fallback)
    d_miio = dev_reg.async_get_or_create(
        identifiers={("xiaomi_miio", "miio_opaque_99")},
        config_entry_id=miio_entry.entry_id,
        name="Living Air Purifier",
        model="zhimi.airpurifier.mb3",
    )
    dev_reg.async_update_device(d_miio.id, area_id=living_area.id)
    d_uh_miio = dev_reg.async_get_or_create(
        identifiers={("unihome", "2001")},
        config_entry_id=uh_entry.entry_id,
        name="Living Air Purifier",
        model="zhimi.airpurifier.mb3",
    )
    ent_reg.async_get_or_create(
        "fan", "xiaomi_miio", "miio_opaque_99",
        config_entry=miio_entry, suggested_object_id="living_purifier", device_id=d_miio.id,
    )
    ent_reg.async_get_or_create(
        "fan", "unihome", "2001_fan_2",
        config_entry=uh_entry, suggested_object_id="2001_fan_2", device_id=d_uh_miio.id,
    )

    # 5. aqara_gateway & xiaomi_gateway3 -> UniHome (lumi IEEE & DID match)
    d_aq = dev_reg.async_get_or_create(
        identifiers={("aqara_gateway", "0x158d0001234567")},
        config_entry_id=aqara_entry.entry_id,
        name="Door Sensor",
        model="lumi.sensor_magnet.aq2",
    )
    d_uh_aq = dev_reg.async_get_or_create(
        identifiers={("unihome", "lumi.158d0001234567")},
        config_entry_id=uh_entry.entry_id,
        name="Door Sensor",
        model="lumi.sensor_magnet.aq2",
    )
    ent_reg.async_get_or_create(
        "binary_sensor", "aqara_gateway", "0x158d0001234567_contact",
        config_entry=aqara_entry, suggested_object_id="front_door", device_id=d_aq.id,
        original_device_class="door",
    )
    ent_reg.async_get_or_create(
        "binary_sensor", "unihome", "lumi.158d0001234567_binary_sensor_2_1",
        config_entry=uh_entry, suggested_object_id="aq_door", device_id=d_uh_aq.id,
        original_device_class="door",
    )

    d_gw3 = dev_reg.async_get_or_create(
        identifiers={("xiaomi_gateway3", "3001")},
        config_entry_id=gw3_entry.entry_id,
        name="Hall Motion",
        model="lumi.sensor_motion.aq2",
    )
    d_uh_gw3 = dev_reg.async_get_or_create(
        identifiers={("unihome", "3001")},
        config_entry_id=uh_entry.entry_id,
        name="Hall Motion",
        model="lumi.sensor_motion.aq2",
    )
    ent_reg.async_get_or_create(
        "binary_sensor", "xiaomi_gateway3", "3001_motion",
        config_entry=gw3_entry, suggested_object_id="hall_motion", device_id=d_gw3.id,
        original_device_class="motion",
    )
    ent_reg.async_get_or_create(
        "binary_sensor", "unihome", "3001_binary_sensor_2_1",
        config_entry=uh_entry, suggested_object_id="gw3_motion", device_id=d_uh_gw3.id,
        original_device_class="motion",
    )

    # 6. Unmatched orphan entity
    d_orphan = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "999999")},
        config_entry_id=xh_entry.entry_id,
        name="Orphan Sensor",
    )
    ent_reg.async_get_or_create(
        "sensor", "xiaomi_home", "xiaomi_home.sensor_999999_p_2_1",
        config_entry=xh_entry, suggested_object_id="orphan_temp", device_id=d_orphan.id,
    )

    return {
        "xh_entry": xh_entry,
        "miot_entry": miot_entry,
        "uh_entry": uh_entry,
        "d_xh": d_xh,
        "d_uh_1001": d_uh_1001,
        "e_xh_light": e_xh_light,
        "e_xh_btn": e_xh_btn,
        "e_xh_evt": e_xh_evt,
        "e_xh_prop": e_xh_prop,
    }
async def test_scan_matches_all_six_sources_cross_domain_and_refs(hass):
    await _populate_full_ha_scenario(hass)

    plan = await async_scan_migration(hass)

    assert plan["counts"]["matched_devices"] == 6
    assert plan["counts"]["source_devices"] == 7

    by_src_eid = {m["source_entity_id"]: m for m in plan["matches"]}
    assert by_src_eid["light.study_lamp"]["target_entity_id"] == "light.1001_light_2"
    assert by_src_eid["button.lamp_toggle"]["target_entity_id"] == "button.1001_button_3_1"
    assert by_src_eid["event.lamp_click"]["target_entity_id"] == "event.1001_event_4_1"
    assert by_src_eid["sensor.lamp_power"]["target_entity_id"] == "sensor.1001_sensor_5_1"
    assert by_src_eid["switch.kettle_plug"]["target_entity_id"] == "switch.1002_switch_2"
    assert by_src_eid["sensor.kettle_power"]["target_entity_id"] == "sensor.1002_sensor_3_2"
    assert by_src_eid["sensor.kettle_temp"]["target_entity_id"] == "sensor.1002_sensor_5_1"
    assert by_src_eid["sensor.ble_temp"]["target_entity_id"] == "sensor.blt_temp"
    assert by_src_eid["fan.living_purifier"]["target_entity_id"] == "fan.2001_fan_2"
    assert by_src_eid["binary_sensor.front_door"]["target_entity_id"] == "binary_sensor.aq_door"
    assert by_src_eid["binary_sensor.hall_motion"]["target_entity_id"] == "binary_sensor.gw3_motion"

    # Cross-domain detection
    assert len(plan["cross_domain"]) == 1
    assert plan["cross_domain"][0]["source_entity_id"] == "switch.cross_lamp"
    assert plan["cross_domain"][0]["target_entity_id"] == "light.1002_light_4"
    assert plan["cross_domain"][0]["can_preserve_entity_id"] is False

    # Unmatched detection
    assert [u["entity_id"] for u in plan["unmatched"]] == ["sensor.orphan_temp"]
    assert plan["unmatched"][0]["reason"] == "device_not_matched"

    # Reference scanner: preserved vs warnings
    refs = {r["entity_id"]: r for r in plan["references"]}
    assert refs["light.study_lamp"]["status"] == "preserved"
    assert {loc["file"] for loc in refs["light.study_lamp"]["locations"]} == {"automations.yaml", "scenes.yaml"}
    assert refs["switch.kettle_plug"]["status"] == "preserved"
    assert refs["button.lamp_toggle"]["status"] == "preserved"
    assert refs["sensor.ble_temp"]["status"] == "preserved"
    assert refs["switch.cross_lamp"]["status"] == "rename_warning"
    assert refs["sensor.orphan_temp"]["status"] == "rename_warning"
async def test_dry_run_apply_and_lossless_one_click_rollback(hass):
    ctx = await _populate_full_ha_scenario(hass)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    plan = await async_scan_migration(hass)

    # Dry-run: zero mutations and zero backup files written
    dry = await async_apply_migration(hass, plan, dry_run=True, disable_source_entries=True)
    assert dry["dry_run"] is True
    assert dry["applied"] is False
    assert len(dry["entity_handovers"]) == 11
    assert len(dry["skipped_cross_domain"]) == 1
    assert list_backups(hass) == []
    assert ent_reg.async_get("light.study_lamp").platform == "xiaomi_home"

    # Live apply with full cutover
    res = await async_apply_migration(
        hass,
        plan,
        backup=True,
        disable_source_entries=True,
        disable_source_entities=True,
        rename_entity_ids=True,
        copy_metadata=True,
        tag="pre_cutover",
    )
    assert res["applied"] is True
    backup_id = res["backup_id"]
    assert backup_id

    # Original entity_id now belongs to UniHome with all metadata copied
    new_lamp = ent_reg.async_get("light.study_lamp")
    assert new_lamp is not None
    assert new_lamp.platform == "unihome"
    assert new_lamp.unique_id == "1001_light_2"
    assert new_lamp.name == "Custom Study Lamp"
    assert new_lamp.icon == "mdi:desk-lamp"
    assert new_lamp.area_id == ctx["d_xh"].area_id
    assert isinstance(new_lamp.aliases, list)
    assert new_lamp.aliases == [er.COMPUTED_NAME, "Reading Light", "Desk Light"]
    assert new_lamp.labels == {"fav", "study"}
    assert new_lamp.options == {"recorder": {"include": True}, "homekit": {"name": "Desk Lamp"}}

    # Source entity parked and disabled
    parked_lamp = ent_reg.async_get("light.study_lamp_migrated_backup")
    assert parked_lamp is not None
    assert parked_lamp.platform == "xiaomi_home"
    assert parked_lamp.disabled_by == "user"

    # Cross-domain entity was NOT touched / corrupted
    assert ent_reg.async_get("switch.cross_lamp").platform == "xiaomi_miot"
    assert ent_reg.async_get("light.1002_light_4").platform == "unihome"

    # Target device inherited area, user name, and labels
    uh_dev = dev_reg.async_get(ctx["d_uh_1001"].id)
    assert uh_dev.area_id == ctx["d_xh"].area_id
    assert uh_dev.name_by_user == "My Study Lamp"
    assert uh_dev.labels == {"lighting"}

    # Source config entries disabled
    assert ctx["xh_entry"].disabled_by == ConfigEntryDisabler.USER
    assert ctx["miot_entry"].disabled_by == ConfigEntryDisabler.USER

    # One-click lossless rollback
    rb = await async_restore_backup(hass, backup_id)
    assert rb["restored"] is True
    assert "light.study_lamp" in rb["restored_entities"]

    restored_xh = ent_reg.async_get("light.study_lamp")
    assert restored_xh is not None
    assert restored_xh.platform == "xiaomi_home"
    assert restored_xh.unique_id == "xiaomi_home.light_1001_s_2"
    assert restored_xh.disabled_by is None
    assert restored_xh.name == "Custom Study Lamp"
    assert isinstance(restored_xh.aliases, list)
    assert sorted(restored_xh.aliases) == ["Desk Light", "Reading Light"]
    assert restored_xh.labels == {"fav", "study"}
    assert restored_xh.options == {"recorder": {"include": True}, "homekit": {"name": "Desk Lamp"}}

    restored_uh = ent_reg.async_get("light.1001_light_2")
    assert restored_uh is not None
    assert restored_uh.platform == "unihome"
    assert restored_uh.name is None
    assert isinstance(restored_uh.aliases, list)
    assert restored_uh.aliases == []
    assert restored_uh.labels == set()
    assert restored_uh.options == {}

    # Source config entries re-enabled
    assert ctx["xh_entry"].disabled_by is None
    assert ctx["miot_entry"].disabled_by is None

    # Idempotent second restore works cleanly
    rb2 = await async_restore_backup(hass, backup_id)
    assert rb2["restored"] is True
async def test_backup_sha256_integrity_export_import_and_delete(hass, tmp_path):
    await _populate_full_ha_scenario(hass)
    plan = await async_scan_migration(hass)

    bkp = await async_create_backup(hass, plan, tag="golden")
    bid = bkp["backup_id"]
    assert len(bkp["sha256"]) == 64

    backups = list_backups(hass)
    assert len(backups) == 1
    assert backups[0]["backup_id"] == bid
    assert backups[0]["valid"] is True
    assert backups[0]["tag"] == "golden"

    export_path = tmp_path / "exported.json"
    exported = export_backup(hass, bid, export_path)
    assert exported["sha256"] == bkp["sha256"]
    assert export_path.is_file()

    # Delete and re-import verified copy
    assert delete_backup(hass, bid) is True
    assert delete_backup(hass, bid) is False
    assert list_backups(hass) == []

    imported = import_backup(hass, export_path)
    assert imported["backup_id"] == bid
    assert len(list_backups(hass)) == 1

    # Tamper with exported JSON -> import_backup must reject
    tampered = json.loads(export_path.read_text(encoding="utf-8"))
    tampered["tag"] = "tampered"
    with pytest.raises(MigrationIntegrityError, match="SHA-256"):
        import_backup(hass, tampered)

    # Tamper on disk -> async_restore_backup must reject before touching registries
    on_disk = Path(hass.config.path(".storage", "unihome_migration", f"{bid}.json"))
    disk_doc = json.loads(on_disk.read_text(encoding="utf-8"))
    disk_doc["summary"]["entity_count"] = 999
    on_disk.write_text(json.dumps(disk_doc), encoding="utf-8")

    listed = list_backups(hass)
    assert listed[0]["valid"] is False
    with pytest.raises(MigrationIntegrityError, match="SHA-256"):
        await async_restore_backup(hass, bid)

    # Path traversal rejected
    with pytest.raises(MigrationIntegrityError):
        delete_backup(hass, "../evil")
def _build_offline_ha_config(ha_dir: Path) -> None:
    storage = ha_dir / ".storage"
    storage.mkdir(parents=True, exist_ok=True)
    _write_ha_refs(ha_dir)

    (storage / "core.config_entries").write_text(
        json.dumps({
            "version": 1,
            "key": "core.config_entries",
            "data": {
                "entries": [
                    {"entry_id": "e_xh", "domain": "xiaomi_home", "title": "Xiaomi Home", "disabled_by": None},
                    {"entry_id": "e_uh", "domain": "unihome", "title": "UniHome", "disabled_by": None},
                ]
            },
        }),
        encoding="utf-8",
    )
    (storage / "core.device_registry").write_text(
        json.dumps({
            "version": 1,
            "key": "core.device_registry",
            "data": {
                "devices": [
                    {
                        "id": "dev_xh_1",
                        "identifiers": [["xiaomi_home", "u1_1001"]],
                        "connections": [],
                        "config_entries": ["e_xh"],
                        "area_id": "study",
                        "name": "Study Lamp",
                        "name_by_user": "Desk Lamp",
                        "model": "yeelink.light.lamp1",
                        "labels": ["fav"],
                    },
                    {
                        "id": "dev_uh_1",
                        "identifiers": [["unihome", "1001"]],
                        "connections": [],
                        "config_entries": ["e_uh"],
                        "area_id": None,
                        "name": "Desk Lamp",
                        "name_by_user": None,
                        "model": "yeelink.light.lamp1",
                        "labels": [],
                    },
                ]
            },
        }),
        encoding="utf-8",
    )
    (storage / "core.entity_registry").write_text(
        json.dumps({
            "version": 1,
            "key": "core.entity_registry",
            "data": {
                "entities": [
                    {
                        "entity_id": "light.study_lamp",
                        "unique_id": "xiaomi_home.light_1001_s_2",
                        "platform": "xiaomi_home",
                        "config_entry_id": "e_xh",
                        "device_id": "dev_xh_1",
                        "name": "My Study Lamp",
                        "icon": "mdi:lamp",
                        "area_id": "study",
                        "labels": ["lighting"],
                        "aliases": ["Reading Light"],
                        "disabled_by": None,
                        "hidden_by": None,
                        "options": {"recorder": {"include": True}},
                    },
                    {
                        "entity_id": "light.1001_light_2",
                        "unique_id": "1001_light_2",
                        "platform": "unihome",
                        "config_entry_id": "e_uh",
                        "device_id": "dev_uh_1",
                        "name": None,
                        "icon": None,
                        "area_id": None,
                        "labels": [],
                        "aliases": [],
                        "disabled_by": None,
                        "hidden_by": None,
                        "options": {},
                    },
                ]
            },
        }),
        encoding="utf-8",
    )
