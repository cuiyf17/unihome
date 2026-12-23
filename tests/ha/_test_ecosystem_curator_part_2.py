# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_ecosystem_curator' == '__init__' else _il.import_module('.test_ecosystem_curator', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

# ---------------------------------------------------------------------------
# Suite 6: HomeKit Safe Hot Apply, SOURCE_IMPORT Guard, Rollback & Multi-Bridge
# ---------------------------------------------------------------------------


async def test_homekit_safe_apply_source_import_rollback_and_multibridge(
    hass: Any,
    harness: Any,
) -> None:
    area_reg = ar.async_get(hass)
    a_kit = area_reg.async_get_or_create("厨房")
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    d_plug = dev_reg.async_get_or_create(identifiers={(DOMAIN, "hk_p1")}, name="炖锅插座", model="zimi.plug.zncz01")
    dev_reg.async_update_device(d_plug.id, area_id=a_kit.id)
    ent_reg.async_get_or_create("switch", DOMAIN, "hk_p1", suggested_object_id="hk_kit_plug", device_id=d_plug.id)

    d_ac = dev_reg.async_get_or_create(identifiers={(DOMAIN, "hk_ac1")}, name="客厅空调")
    ent_reg.async_get_or_create("climate", DOMAIN, "hk_ac1", suggested_object_id="hk_lr_ac", device_id=d_ac.id)

    states = _MemStates()
    states.set("switch.hk_kit_plug", "on", friendly_name="炖锅插座")
    states.set("climate.hk_lr_ac", "cool", friendly_name="客厅空调")
    hass.states = states

    orig_opts = {
        "mode": "bridge",
        "exclude_accessory_mode": True,
        "devices": ["dev-1"],
        "filter": {"include_domains": ["switch", "climate", "light"], "exclude_entities": []},
        "entity_config": {"climate.hk_lr_ac": {"min_temp": 16, "max_temp": 30}},
    }
    hk_entry = SimpleNamespace(
        entry_id="hk-ui-1",
        domain="homekit",
        title="HASS Bridge:21064",
        data={"port": 21064},
        options=copy.deepcopy(orig_opts),
        source="user",
        state=SimpleNamespace(name="LOADED"),
        disabled_by=None,
        runtime_data=None,
    )
    updated_opts_log: list[dict[str, Any]] = []
    reset_calls: list[list[str]] = []

    async def _hk_call(dom: str, svc: str, data: dict[str, Any], blocking: bool = False) -> None:
        if dom == "homekit" and svc == "reset_accessory":
            reset_calls.append(list(data.get("entity_id") or ()))

    hass.services = SimpleNamespace(
        has_service=lambda d, s: d == "homekit" and s == "reset_accessory",
        async_call=_hk_call,
    )
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry
    orig_update = hass.config_entries.async_update_entry

    def _spy_update(entry: Any, *, options: Any = None, **kw: Any) -> Any:
        if entry is hk_entry and options is not None:
            updated_opts_log.append(copy.deepcopy(options))
            hk_entry.options = copy.deepcopy(options)
            return True
        return orig_update(entry, options=options, **kw)

    hass.config_entries.async_update_entry = _spy_update  # type: ignore[method-assign]

    # 1. Dry-run does NOT mutate entry or call reset_accessory
    dry = await async_curate_apply(hass, "homekit", options={"entry_id": "hk-ui-1"}, dry_run=True)
    assert dry["applied"] is False
    assert updated_opts_log == []
    assert dry["snapshots"] == []

    # 2. Hot apply updates filter to strict whitelist while preserving mode/devices/climate config
    res = await async_curate_apply(
        hass, "homekit", options={"entry_id": "hk-ui-1", "reset_changed_types": False}, dry_run=False
    )
    assert res["applied"] is True
    assert reset_calls == []  # default reset_changed_types=False preserves iOS rooms
    saved_opts = hk_entry.options
    assert saved_opts["mode"] == "bridge"
    assert saved_opts["devices"] == ["dev-1"]
    assert saved_opts["entity_config"]["climate.hk_lr_ac"] == {"min_temp": 16, "max_temp": 30}
    assert saved_opts["entity_config"]["switch.hk_kit_plug"]["type"] == "outlet"
    assert saved_opts["filter"] == {
        "include_domains": [],
        "include_entities": ["climate.hk_lr_ac", "switch.hk_kit_plug"],
        "exclude_domains": [],
        "exclude_entities": [],
    }

    # 3. Rollback restores exact previous options
    rb = await async_curate_rollback(hass, res["snapshot_id"])
    assert rb["ok"] is True
    assert hk_entry.options == orig_opts

    # 4. Explicit reset_changed_types=True triggers homekit.reset_accessory on changed outlets
    res2 = await async_curate_apply(
        hass, "homekit", options={"entry_id": "hk-ui-1", "reset_changed_types": True}, dry_run=False
    )
    assert res2["applied"] is True
    assert reset_calls == [["switch.hk_kit_plug"]]

    # 5. SOURCE_IMPORT HomeKit bridge refuses mutation and outputs YAML
    hk_import = SimpleNamespace(
        entry_id="hk-yaml-1",
        domain="homekit",
        title="YAML Bridge",
        data={},
        options=copy.deepcopy(orig_opts),
        source="import",
        state=SimpleNamespace(name="LOADED"),
        disabled_by=None,
        runtime_data=None,
    )
    hass.config_entries.entries[hk_import.entry_id] = hk_import
    yaml_res = await async_curate_apply(hass, "homekit", options={"entry_id": "hk-yaml-1"}, dry_run=False)
    assert yaml_res["applied"] is False
    assert yaml_res["reason"] == "yaml_import_read_only"
    assert "include_entities:" in yaml_res["yaml_preview"]

    # 6. >149 accessories multi-bridge split planner keeps every bridge <= 149
    for i in range(160):
        ent_reg.async_get_or_create("light", DOMAIN, f"bulk_l_{i}", suggested_object_id=f"bulk_l_{i}")
        states.set(f"light.bulk_l_{i}", "on", friendly_name=f"灯 {i}")
    big_plan = await async_curate_plan(
        hass, "homekit", options={"entry_id": "hk-ui-1"}, include_multi_bridge_plan=True
    )
    assert big_plan["over_budget"] is True
    assert len(big_plan["multi_bridge_plan"]) >= 2
    assert all(b["within_cap"] and b["entity_count"] <= 149 for b in big_plan["multi_bridge_plan"])
# ---------------------------------------------------------------------------
# Suite 7: Matter water_heater, Bridge Overview Drift, and WS End-to-End
# ---------------------------------------------------------------------------


async def test_matter_water_heater_bridge_overview_and_ws_commands(
    hass: Any,
    harness: Any,
    ws: Any,
) -> None:
    wh_spec = map_entity_to_matter(EntitySnapshot.from_mapping({
        "entity_id": "water_heater.re_shui",
        "domain": "water_heater",
        "name": "热水器",
        "state": "heat_pump",
    }))
    assert wh_spec is not None
    assert wh_spec.device_type == 0x050F
    assert wh_spec.device_type_name == "WaterHeater"

    area_reg = ar.async_get(hass)
    a_liv = area_reg.async_get_or_create("客厅")
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    await harness.setup()
    d_l1 = dev_reg.async_get_or_create(identifiers={(DOMAIN, "ov_l1")}, name="客厅主灯")
    dev_reg.async_update_device(d_l1.id, area_id=a_liv.id)
    ent_reg.async_get_or_create("light", DOMAIN, "ov_l1", suggested_object_id="ov_living_light", device_id=d_l1.id)
    ent_reg.async_get_or_create("light", DOMAIN, "ov_old", suggested_object_id="ov_old_disabled", disabled_by=er.RegistryEntryDisabler.USER)

    states = _MemStates()
    states.set("light.ov_living_light", "on", friendly_name="客厅主灯")
    hass.states = states

    hk_entry = ConfigEntry(
        domain="homekit",
        title="HASS Bridge:21064",
        data={"port": 21064},
        options={
            "mode": "bridge",
            "filter": {"include_entities": ["light.ov_old_disabled", "light.missing_gone"]},
        },
    )
    hk_entry.entry_id = "hk-drift-1"
    hk_entry.source = "user"  # type: ignore[attr-defined]
    hk_entry.state = "loaded"  # type: ignore[attr-defined]
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry

    ov = await async_bridge_overview(hass)
    assert any(x["entity_id"] == "light.ov_old_disabled" and x["reason"] == "disabled" for x in ov["stale_in_filter"])
    assert any(x["entity_id"] == "light.missing_gone" and x["reason"] == "missing" for x in ov["stale_in_filter"])
    assert any(x["entity_id"] == "light.ov_living_light" for x in ov["new_recommended"])

    _, _, rm_get = await ws("unihome/room_mapping_get")
    assert rm_get["ok"] is True
    assert len(rm_get["rooms"]) == 1

    _, _, rm_set = await ws("unihome/room_mapping_set", mapping={
        a_liv.id: {"ha_name": "客厅", "homekit_room": "客厅", "google_room": "Living Room", "matter_room": "客厅"}
    })
    assert rm_set["by_area_id"][a_liv.id]["google_room"] == "Living Room"

    _, _, cur_plan = await ws("unihome/ecosystem_curate_plan", target="homekit", entry_id="hk-drift-1")
    assert cur_plan["ok"] is True
    assert "light.ov_living_light" in cur_plan["recommended_entity_ids"]

    _, _, cur_apply = await ws(
        "unihome/ecosystem_curate_apply",
        target="homekit",
        entry_id="hk-drift-1",
        dry_run=False,
    )
    assert cur_apply["applied"] is True
    snap_id = cur_apply["snapshot_id"]

    _, _, cur_rb = await ws("unihome/ecosystem_curate_rollback", snapshot_id=snap_id)
    assert cur_rb["ok"] is True
    assert "light.missing_gone" in hk_entry.options["filter"]["include_entities"]
# ---------------------------------------------------------------------------
# Suite 8: Google room_lang selector, alias fixes, critical override & prefs
# ---------------------------------------------------------------------------


async def test_google_room_lang_aliases_and_critical_outlet_override(
    hass: Any,
    harness: Any,
    ws: Any,
) -> None:
    from custom_components.unihome.ecosystems.curator.engine import generate_voice_aliases

    # Alias deduplication, Ceiling Fan wording, and numeric suffix preservation
    assert "Balcony Light" in generate_voice_aliases("主阳台灯", "阳台", "阳台")
    assert "Balcony Balcony Light" not in generate_voice_aliases("主阳台灯", "阳台", "阳台")
    assert "Kitchen Ceiling Fan" in generate_voice_aliases("厨房凉霸", "厨房", "厨房")
    assert "Kitchen Bathroom Fan" not in generate_voice_aliases("厨房凉霸", "厨房", "厨房")
    assert "Living Room Spotlight 1" in generate_voice_aliases("客厅射灯1", "客厅", "客厅")
    assert "Master Bedroom Reading Light 2" in generate_voice_aliases("主卧阅读灯2", "主卧", "主卧")

    area_reg = ar.async_get(hass)
    a_liv = area_reg.async_get_or_create("客厅")
    a_kit = area_reg.async_get_or_create("厨房")
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    await harness.setup()
    # Cast device hints Dining / Living Room? Use area without hint to test zh vs en vs detected
    d_cast = dev_reg.async_get_or_create(identifiers={("cast", "c1")}, name="Living Room speaker")
    dev_reg.async_update_device(d_cast.id, area_id=a_liv.id)
    ent_reg.async_get_or_create(
        "media_player",
        "cast",
        "c1_mp",
        suggested_object_id="living_room_speaker",
        device_id=d_cast.id,
    )

    d_fridge = dev_reg.async_get_or_create(
        identifiers={(DOMAIN, "fridge_plug")},
        name="冰箱洗碗机插线板",
        model="cuco.plug.cp1",
    )
    dev_reg.async_update_device(d_fridge.id, area_id=a_kit.id)
    ent_reg.async_get_or_create(
        "switch",
        DOMAIN,
        "fridge_outlet",
        suggested_object_id="fridge_outlet",
        device_id=d_fridge.id,
    )

    states = _MemStates()
    states.set("switch.fridge_outlet", "on", friendly_name="冰箱洗碗机总电源")
    hass.states = states

    hk_entry = ConfigEntry(
        domain="homekit",
        title="HASS Bridge:21064",
        data={"port": 21064},
        options={"mode": "bridge", "filter": {"include_entities": []}},
    )
    hk_entry.entry_id = "hk-ov-1"
    hk_entry.source = "user"  # type: ignore[attr-defined]
    hk_entry.state = "loaded"  # type: ignore[attr-defined]
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry

    # Test google_room_lang switching via WS: zh -> en -> detected
    _, _, rm_zh = await ws("unihome/room_mapping_set", mapping={}, google_room_lang="zh")
    assert rm_zh["google_room_lang"] == "zh"
    assert rm_zh["by_area_id"][a_liv.id]["google_room"] == "客厅"
    assert rm_zh["by_area_id"][a_kit.id]["google_room"] == "厨房"

    _, _, rm_en = await ws("unihome/room_mapping_set", mapping={}, google_room_lang="en")
    assert rm_en["google_room_lang"] == "en"
    assert rm_en["by_area_id"][a_liv.id]["google_room"] == "Living Room"
    assert rm_en["by_area_id"][a_kit.id]["google_room"] == "Kitchen"

    _, _, rm_det = await ws("unihome/room_mapping_set", mapping={}, google_room_lang="detected")
    assert rm_det["google_room_lang"] == "detected"
    assert rm_det["by_area_id"][a_liv.id]["google_room"] == "Living Room"
    assert rm_det["by_area_id"][a_kit.id]["google_room"] == "厨房"

    # Override a critical-power-guarded plug switch -> kept in HK & GA, typed as outlet, customized, persisted
    ov = {"switch.fridge_outlet": True}
    hk_res = await async_curate_apply(
        hass,
        "homekit",
        options={"entry_id": "hk-ov-1", "light_group_policy": "prefer_group"},
        dry_run=False,
        overrides=ov,
    )
    assert hk_res["applied"] is True
    assert "switch.fridge_outlet" in hk_res["recommended_entity_ids"]
    assert hk_res["entity_config"]["switch.fridge_outlet"]["type"] == "outlet"

    gg_res = await async_curate_apply(
        hass,
        "google_assistant",
        options={"light_group_policy": "prefer_group"},
        dry_run=True,
        overrides=ov,
    )
    assert "switch.fridge_outlet" in gg_res["recommended_entity_ids"]
    assert any(w["entity_id"] == "switch.fridge_outlet" for w in gg_res["device_class_warnings"])
    assert "switch.fridge_outlet:\n      device_class: outlet" in gg_res["customize_outlet_yaml"]

    _, _, rm_after = await ws("unihome/room_mapping_get")
    assert rm_after["prefs"]["google_room_lang"] == "detected"
    assert rm_after["prefs"]["homekit"]["light_group_policy"] == "prefer_group"
    assert rm_after["prefs"]["homekit"]["overrides"] == {"switch.fridge_outlet": True}
async def test_comprehensive_mapping_rules_and_room_management(
    hass: Any,
    harness: Any,
    ws: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify HA Core HomeKit/Google rules, linked sensors, Matter fixes, cmpower outlets, Study detection & room_manage WS."""
    monkeypatch.setattr(ha_switch, "SwitchDeviceClass", SimpleNamespace(OUTLET="outlet"), raising=False)
    area_reg = ar.async_get(hass)
    a_study = area_reg.async_get_or_create("书房")
    a_master = area_reg.async_get_or_create("主卧")
    a_yard = area_reg.async_get_or_create("庭院")

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    # Device-only Cast Display (no entity) -> must detect Master Bedroom for 主卧
    dev_reg.async_get_or_create(identifiers={("cast", "master_disp_only")}, name="Master Bedroom Display", manufacturer="Google Inc.", model="Google Nest Hub")

    # Study devices: Middle AC (HeaterCooler), Valve switch, AirPurifier + 5 linked sensors, AQI vs CO2, minij washer, cmpower
    d_ac = dev_reg.async_get_or_create(identifiers={(DOMAIN, "zhonghong:1-2")}, name="书房空调", model="zhonghong.vrf.indoor")
    dev_reg.async_update_device(d_ac.id, area_id=a_study.id)
    ent_reg.async_get_or_create("climate", DOMAIN, "study_ac", suggested_object_id="study_ac", device_id=d_ac.id)

    d_pur = dev_reg.async_get_or_create(identifiers={(DOMAIN, "pur1")}, name="书房空气净化器", model="zhimi.airpurifier.mb4")
    dev_reg.async_update_device(d_pur.id, area_id=a_study.id)
    ent_reg.async_get_or_create("fan", DOMAIN, "pur_fan", suggested_object_id="study_purifier", device_id=d_pur.id)
    ent_reg.async_get_or_create("sensor", DOMAIN, "pur_pm25", suggested_object_id="study_purifier_pm25", device_id=d_pur.id, original_device_class="pm25")
    ent_reg.async_get_or_create("sensor", DOMAIN, "pur_hum", suggested_object_id="study_purifier_hum", device_id=d_pur.id, original_device_class="humidity")
    ent_reg.async_get_or_create("sensor", DOMAIN, "pur_temp", suggested_object_id="study_purifier_temp", device_id=d_pur.id, original_device_class="temperature")
    ent_reg.async_get_or_create("sensor", DOMAIN, "pur_flife", suggested_object_id="study_purifier_filter_life", device_id=d_pur.id, entity_category=EntityCategory.DIAGNOSTIC)
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "pur_find", suggested_object_id="study_purifier_filter_change", device_id=d_pur.id, entity_category=EntityCategory.DIAGNOSTIC)

    d_aq = dev_reg.async_get_or_create(identifiers={(DOMAIN, "daikin_st")}, name="大金空气检测仪", model="nodemcu-32s")
    dev_reg.async_update_device(d_aq.id, area_id=a_study.id)
    ent_reg.async_get_or_create("sensor", DOMAIN, "aq_aqi", suggested_object_id="study_aqi", device_id=d_aq.id, original_device_class="aqi")
    ent_reg.async_get_or_create("sensor", DOMAIN, "aq_co2", suggested_object_id="study_co2", device_id=d_aq.id, original_device_class="carbon_dioxide")

    d_safety = dev_reg.async_get_or_create(identifiers={(DOMAIN, "saf1")}, name="安全套件")
    dev_reg.async_update_device(d_safety.id, area_id=a_master.id)
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "gas_bs", suggested_object_id="kitchen_gas", device_id=d_safety.id, original_device_class="gas")
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "mot_bs", suggested_object_id="hall_motion", device_id=d_safety.id, original_device_class="motion")
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "smk_bs", suggested_object_id="kitchen_smoke", device_id=d_safety.id, original_device_class="smoke")

    d_valve = dev_reg.async_get_or_create(identifiers={(DOMAIN, "v1")}, name="庭院喷淋阀")
    dev_reg.async_update_device(d_valve.id, area_id=a_yard.id)
    ent_reg.async_get_or_create("switch", DOMAIN, "sprink_sw", suggested_object_id="yard_sprinkler", device_id=d_valve.id)

    d_wash = dev_reg.async_get_or_create(identifiers={(DOMAIN, "w1")}, name="迷你洗衣机", model="minij.washer.v20")
    dev_reg.async_update_device(d_wash.id, area_id=a_master.id)
    ent_reg.async_get_or_create("switch", DOMAIN, "washer_sw", suggested_object_id="bal_washer", device_id=d_wash.id)

    d_unassigned = dev_reg.async_get_or_create(identifiers={(DOMAIN, "un1")}, name="bookroom lamp")
    ent_reg.async_get_or_create("light", DOMAIN, "un_lamp", suggested_object_id="unassigned_lamp", device_id=d_unassigned.id)

    # ESPHome cmpower prefix sets SwitchDeviceClass.OUTLET at Layer 1
    esp_mgr = SimpleNamespace(_nodes={"cmp1": SimpleNamespace(device_info={"name": "书房打印机", "model": "esp12e"})})
    cmp_sw = UniHomeEspSwitch(
        SimpleNamespace(manager=esp_mgr),
        "cmp1",
        "DC:4F:22:27:14:C2",
        SimpleNamespace(key=1, name="书房打印机电源", object_id="cmpower_w1_a1_kai_guan"),
        "switch",
    )
    assert cmp_sw.device_class == "outlet"

    states = _MemStates()
    states.set("climate.study_ac", "cool", friendly_name="书房空调", supported_features=41, fan_modes=["auto", "low", "medium", "high"], swing_modes=["off", "vertical"])
    states.set("fan.study_purifier", "on", friendly_name="书房空气净化器")
    states.set("sensor.study_purifier_pm25", "12", friendly_name="PM2.5", device_class="pm25")
    states.set("sensor.study_purifier_hum", "50", friendly_name="湿度", device_class="humidity", unit_of_measurement="%")
    states.set("sensor.study_purifier_temp", "24", friendly_name="温度", device_class="temperature", unit_of_measurement="°C")
    states.set("sensor.study_purifier_filter_life", "80", friendly_name="滤芯寿命")
    states.set("binary_sensor.study_purifier_filter_change", "off", friendly_name="滤芯更换")
    states.set("sensor.study_aqi", "25", friendly_name="AQI", device_class="aqi")
    states.set("sensor.study_co2", "650", friendly_name="CO2", device_class="carbon_dioxide")
    states.set("binary_sensor.kitchen_gas", "off", friendly_name="燃气告警", device_class="gas")
    states.set("binary_sensor.hall_motion", "off", friendly_name="人体移动", device_class="motion")
    states.set("binary_sensor.kitchen_smoke", "off", friendly_name="烟雾告警", device_class="smoke")
    states.set("switch.yard_sprinkler", "off", friendly_name="庭院喷淋")
    states.set("switch.bal_washer", "off", friendly_name="洗衣机开关")
    states.set("light.unassigned_lamp", "off", friendly_name="bookroom lamp")
    hass.states = states

    await harness.setup()

    # 1. Room mapping detects device-only Master Bedroom Display + provides Study EN candidates & assigns bookroom
    conn0, mid0, rm0 = await ws("unihome/room_mapping_get")
    assert mid0 not in conn0.errors
    assert rm0["by_area_id"][a_master.id]["detected_google_hint"] == "Master Bedroom"
    assert rm0["by_area_id"][a_study.id]["detected_google_hint"] == ""
    assert rm0["by_area_id"][a_study.id]["en_candidates"][:3] == ["Study", "Office", "Home Office"]
    assert "Bookroom" in rm0["by_area_id"][a_study.id]["en_candidates"]
    assert any(u["entity_id"] == "light.unassigned_lamp" and u["suggested_area_name"] == "书房" for u in rm0["audit"]["unassigned_entities"])

    # 2. HomeKit curation: HeaterCooler, AirPurifier + 5 linked sensors, Sprinkler valve, minij washer folded, AQI excluded
    hk_plan = await async_curate_plan(hass, "homekit", options={"include_climate_sensors": True, "include_safety_sensors": True})
    hk_by = {it["entity_id"]: it for it in hk_plan["items"]}
    assert hk_by["climate.study_ac"]["mapping"]["accessory_type"] == "HeaterCooler"
    assert hk_by["fan.study_purifier"]["mapping"]["accessory_type"] == "AirPurifier"
    assert hk_plan["entity_config"]["fan.study_purifier"]["type"] == "air_purifier"
    assert hk_plan["entity_config"]["fan.study_purifier"]["linked_pm25_sensor"] == "sensor.study_purifier_pm25"
    assert hk_plan["entity_config"]["fan.study_purifier"]["linked_filter_life_level_sensor"] == "sensor.study_purifier_filter_life"
    assert hk_by["sensor.study_purifier_pm25"]["reason"] == "folded_by_homekit_linked_sensor"
    assert hk_by["sensor.study_co2"]["decision"] == "include"
    assert hk_by["sensor.study_aqi"]["decision"] == "exclude"
    assert "aqi" in hk_by["sensor.study_aqi"]["reason"]
    assert hk_by["switch.yard_sprinkler"]["mapping"]["config_type"] == "sprinkler"
    assert hk_plan["entity_config"]["switch.yard_sprinkler"]["type"] == "sprinkler"
    assert hk_by["switch.bal_washer"]["reason"] == "appliance_power_switch"

    # 3. Google curation: smoke included; gas & motion rejected by Google trait contract
    gg_plan = await async_curate_plan(hass, "google_assistant", options={"include_safety_sensors": True, "include_climate_sensors": True})
    gg_by = {it["entity_id"]: it for it in gg_plan["items"]}
    assert gg_by["binary_sensor.kitchen_smoke"]["decision"] == "include"
    assert gg_by["binary_sensor.kitchen_gas"]["decision"] == "exclude"
    assert gg_by["binary_sensor.hall_motion"]["decision"] == "exclude"
    assert gg_by["sensor.study_aqi"]["decision"] == "include"

    # 4. Room management WS: create_area, rename_area, assign_area, delete_area (guard non-empty, allow empty)
    conn_cr, mid_cr, res_cr = await ws("unihome/room_manage", action="create_area", name="电竞房", google_room="Gaming Room")
    assert mid_cr not in conn_cr.errors and res_cr["action_result"]["name"] == "电竞房"
    new_aid = res_cr["action_result"]["area_id"]
    assert res_cr["by_area_id"][new_aid]["google_room"] == "Gaming Room"

    conn_rn, mid_rn, res_rn = await ws("unihome/room_manage", action="rename_area", area_id=new_aid, name="游戏室")
    assert mid_rn not in conn_rn.errors and res_rn["by_area_id"][new_aid]["ha_name"] == "游戏室"

    conn_as, mid_as, res_as = await ws("unihome/room_manage", action="assign_area", area_id=new_aid, entity_ids=["light.unassigned_lamp"])
    assert mid_as not in conn_as.errors and res_as["by_area_id"][new_aid]["entity_count"] == 1

    conn_del, mid_del, err_del = await ws("unihome/room_manage", action="delete_area", area_id=new_aid)
    assert mid_del in conn_del.errors and err_del[0] == "invalid_args"

    conn_clr, mid_clr, _ = await ws("unihome/room_manage", action="assign_area", area_id="", entity_ids=["light.unassigned_lamp"])
    assert mid_clr not in conn_clr.errors
    conn_del2, mid_del2, res_del = await ws("unihome/room_manage", action="delete_area", area_id=new_aid)
    assert mid_del2 not in conn_del2.errors and new_aid not in res_del["by_area_id"]
async def test_category_audit_attachable_only_registry_fallbacks_and_future_profiles(
    hass: Any,
    harness: Any,
) -> None:
    """Verify full 15-category audit: capabilities fallback, attachable-only HomeKit rules, orphans, phantoms & future schema."""
    from custom_components.unihome.ecosystems.curator.mapping_rules import resolve_ecosystem_mapping

    area_reg = ar.async_get(hass)
    a_study = area_reg.async_get_or_create("书房")
    a_kit = area_reg.async_get_or_create("厨房")
    a_liv = area_reg.async_get_or_create("客厅")
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    # 1. Registry-only capabilities/supported_features without live state: Climate -> HeaterCooler, Light -> ColorTemperatureLight
    d_ac = dev_reg.async_get_or_create(identifiers={(DOMAIN, "zh_study")}, name="书房空调", model="zhonghong.vrf.indoor")
    dev_reg.async_update_device(d_ac.id, area_id=a_study.id)
    ent_reg.async_get_or_create(
        "climate",
        DOMAIN,
        "zh_study_ac",
        suggested_object_id="zhong_hong_hvac_1_2",
        device_id=d_ac.id,
        capabilities={"fan_modes": ["Auto", "Low", "Medium", "High"]},
        supported_features=393,
    )
    d_lt = dev_reg.async_get_or_create(identifiers={(DOMAIN, "st_lt1")}, name="书房射灯1", model="lemesh.light.wy0c15")
    dev_reg.async_update_device(d_lt.id, area_id=a_study.id)
    ent_reg.async_get_or_create(
        "light",
        DOMAIN,
        "st_lt1",
        suggested_object_id="study_spot_1",
        device_id=d_lt.id,
        capabilities={"supported_color_modes": ["color_temp"]},
        supported_features=4,
    )

    # 2. Non-hardware mobile_app & internal appliance sensors (heater tank, purifier temp) must be excluded
    d_mob = dev_reg.async_get_or_create(identifiers={("mobile_app", "ip1")}, name="iPhone", model="iPhone18,4")
    ent_reg.async_get_or_create("sensor", "mobile_app", "ip_press", suggested_object_id="iphone_pressure", device_id=d_mob.id, original_device_class="pressure")

    d_wp = dev_reg.async_get_or_create(identifiers={(DOMAIN, "wp1")}, name="小米即热净水器Q600", model="chunmi.waterpuri.600j6")
    dev_reg.async_update_device(d_wp.id, area_id=a_kit.id)
    ent_reg.async_get_or_create("sensor", DOMAIN, "wp_temp", suggested_object_id="waterpuri_temp", device_id=d_wp.id, original_device_class="temperature", original_name="净水器温度")

    # 3. Smart lock: active door sensor + battery remain linkable; unknown gas/smoke BLE phantom sensors excluded
    d_lock = dev_reg.async_get_or_create(identifiers={(DOMAIN, "lk1")}, name="入户门锁", model="小米智能门锁 1S (lumi.lock.bmcn04)")
    dev_reg.async_update_device(d_lock.id, area_id=a_liv.id)
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "lk_door", suggested_object_id="front_lock_door", device_id=d_lock.id, original_device_class="door")
    ent_reg.async_get_or_create("binary_sensor", DOMAIN, "lk_gas", suggested_object_id="front_lock_gas", device_id=d_lock.id, original_device_class="gas")
    ent_reg.async_get_or_create("sensor", DOMAIN, "lk_bat", suggested_object_id="front_lock_bat", device_id=d_lock.id, original_device_class="battery")

    # 4. Small-appliance auxiliary switches (kettle beep/warm, scrubber self-clean) -> auxiliary_setting_switch
    d_ket = dev_reg.async_get_or_create(identifiers={(DOMAIN, "ket1")}, name="米家智能多功能养生壶 P1")
    dev_reg.async_update_device(d_ket.id, area_id=a_kit.id)
    ent_reg.async_get_or_create("switch", DOMAIN, "ket_beep", suggested_object_id="kettle_beep", device_id=d_ket.id, original_name="提示音")
    d_scr = dev_reg.async_get_or_create(identifiers={(DOMAIN, "scr1")}, name="米家高温无线洗地机")
    dev_reg.async_update_device(d_scr.id, area_id=a_kit.id)
    ent_reg.async_get_or_create("switch", DOMAIN, "scr_clean", suggested_object_id="scrubber_self_clean", device_id=d_scr.id, original_name="开始/停止自清洁")

    # 5. Event doorbell -> direct Google/Matter check
    ent_doorbell = ent_reg.async_get_or_create("event", DOMAIN, "doorbell_evt", suggested_object_id="front_doorbell", original_device_class="doorbell")

    states = _MemStates()
    states.set("binary_sensor.front_lock_door", "on", friendly_name="入户门锁 门状态", device_class="door")
    states.set("binary_sensor.front_lock_gas", "unknown", friendly_name="入户门锁 燃气告警", device_class="gas")
    states.set("sensor.front_lock_bat", "85", friendly_name="入户门锁 电池电量", device_class="battery", unit_of_measurement="%")
    states.set("sensor.waterpuri_temp", "25", friendly_name="小米即热净水器Q600 净水器温度", device_class="temperature")
    states.set("sensor.iphone_pressure", "1013", friendly_name="iPhone Pressure", device_class="pressure")
    # State-only restored/unavailable ghost entities MUST be flagged orphaned_restored_entity
    states.set("switch.yang_sheng_hu_old", "unavailable", friendly_name="养生壶 提示音", restored=True)
    states.set("sensor.hotwater_tank_temperature", "unavailable", friendly_name="热水器水箱实测温度")
    hass.states = states

    await harness.setup()

    hk_plan = await async_curate_plan(hass, "homekit", options={"include_climate_sensors": True, "include_safety_sensors": True})
    hk_by = {it["entity_id"]: it for it in hk_plan["items"]}
    assert hk_by["climate.zhong_hong_hvac_1_2"]["mapping"]["accessory_type"] == "HeaterCooler"
    assert hk_by["climate.zhong_hong_hvac_1_2"]["mapping"]["semantic_profile"]["future_google_type"] == "AC_UNIT"
    assert hk_by["climate.zhong_hong_hvac_1_2"]["mapping"]["semantic_profile"]["future_matter_type"] == "0x0072 RoomAirConditioner"
    assert hk_by["light.study_spot_1"]["mapping"]["semantic_profile"]["semantic_type"] == "color_temp_light"
    assert hk_by["switch.yang_sheng_hu_old"]["reason"] == "orphaned_restored_entity"
    assert hk_by["sensor.hotwater_tank_temperature"]["reason"] == "orphaned_restored_entity"
    assert hk_by["switch.kettle_beep"]["reason"] == "auxiliary_setting_switch"
    assert hk_by["switch.kettle_beep"]["mapping"]["semantic_profile"]["homekit_attachable_only"] is True
    assert hk_by["switch.kettle_beep"]["mapping"]["semantic_profile"]["future_google_type"] == "KETTLE"
    assert hk_by["switch.scrubber_self_clean"]["reason"] == "auxiliary_setting_switch"
    assert hk_by["switch.scrubber_self_clean"]["mapping"]["semantic_profile"]["future_google_type"] == "MOP"
    assert hk_by["sensor.waterpuri_temp"]["reason"] == "appliance_internal_sensor"
    assert hk_by["binary_sensor.front_lock_gas"]["reason"] == "phantom_unreported_sensor"
    assert hk_by["binary_sensor.front_lock_door"]["decision"] == "include"
    assert hk_plan["entity_config"]["binary_sensor.front_lock_door"]["linked_battery_sensor"] == "sensor.front_lock_bat"

    mt_plan = await async_curate_plan(hass, "matter_bridge", options={"include_climate_sensors": True, "include_safety_sensors": True})
    mt_by = {it["entity_id"]: it for it in mt_plan["items"]}
    assert mt_by["light.study_spot_1"]["mapping"]["device_type_name"] == "ColorTemperatureLight"
    assert mt_by["sensor.iphone_pressure"]["reason"] == "non_home_hardware_platform"

    from custom_components.unihome.ecosystems.curator.engine import _collect_entity_records
    recs = _collect_entity_records(hass)
    db_rec = recs[ent_doorbell.entity_id]
    db_gg = resolve_ecosystem_mapping(db_rec, (), "google_assistant")
    db_mt = resolve_ecosystem_mapping(db_rec, (), "matter_bridge")
    assert db_gg["supported"] is True and db_gg["google_type"] == "DOORBELL"
    assert db_mt["supported"] is True and db_mt["device_type_hex"] == "0x0148"
