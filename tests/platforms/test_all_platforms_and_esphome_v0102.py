# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for ESPHome Mesh v0.9.6-v0.10.2 parity, all-platform LAN readback/backoff, and unified appliance bridging."""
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
import struct
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from unihome.ble import mesh as meshmod
from unihome.ble.mibeacon import build_frame, decrypt_payload, is_placeholder_bindkey, parse_frame, parse_objects
from unihome.ble.objects import decode_object
from unihome.core.bus import EventBus, PROP
from unihome.core.types import DeviceInfo, PropKey, PropValue
from unihome.platforms._lan_common import BaseLanPlatformTransport
from unihome.transports.cloud.account import CloudAccount
from unihome.transports.cloud.api import CloudApi
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport
_load_split_part('_test_all_platforms_and_esphome_v0102_part_1', globals())
_load_split_part('_test_all_platforms_and_esphome_v0102_part_2', globals())


@pytest.mark.asyncio
async def test_ecosystems_ha_translation_enrichment(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import homeassistant.helpers as ha_helpers
    from custom_components.unihome.ecosystems import _async_enrich_ha_translations

    calls: list[tuple[str, str, set[str] | None]] = []

    async def fake_get_tr(_hass, language, category, integrations=None, **_kw):
        calls.append((language, category, set(integrations) if integrations else None))
        return {
            "component.home_connect.entity.select.selected_program.state.dishcare_dishwasher_program_custom": "定制洗",
            "component.home_connect.entity.sensor.operation_state.state.ready": "就绪",
        }

    tr_mod = SimpleNamespace(async_get_translations=fake_get_tr)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.translation", tr_mod)
    monkeypatch.setattr(ha_helpers, "translation", tr_mod, raising=False)
    payload = {
        "appliances": [
            {
                "id": "d1",
                "domain": "home_connect",
                "hero": {"state": "ready", "state_raw": "ready", "program": "dishcare_dishwasher_program_custom", "program_raw": "dishcare_dishwasher_program_custom"},
                "entities": [
                    {
                        "entity_id": "select.dw_prog",
                        "domain": "select",
                        "platform": "home_connect",
                        "translation_key": "selected_program",
                        "state": "dishcare_dishwasher_program_custom",
                        "options": ["dishcare_dishwasher_program_custom", "dishcare_dishwasher_program_eco_50"],
                    },
                    {
                        "entity_id": "sensor.dw_op",
                        "domain": "sensor",
                        "platform": "home_connect",
                        "translation_key": "operation_state",
                        "state": "ready",
                    },
                ],
            }
        ],
        "ble": [],
        "cameras": [],
        "protocols": {},
    }
    hass_stub = SimpleNamespace(config=SimpleNamespace(language="zh-Hans"))
    await _async_enrich_ha_translations(hass_stub, payload)

    assert calls == [("zh-Hans", "entity", {"home_connect"})]
    sel = payload["appliances"][0]["entities"][0]
    assert sel["option_labels"] == {"dishcare_dishwasher_program_custom": "定制洗"}
    assert payload["appliances"][0]["hero"]["program"] == "定制洗"
    assert payload["appliances"][0]["hero"]["state"] == "就绪"

    # When translation lookup fails on a minimal stub, it degrades safely
    async def boom(*_a, **_kw):
        raise RuntimeError("no translations")

    boom_mod = SimpleNamespace(async_get_translations=boom)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.translation", boom_mod)
    monkeypatch.setattr(ha_helpers, "translation", boom_mod, raising=False)
    await _async_enrich_ha_translations(SimpleNamespace(), payload)


def test_same_model_bosch_appliances_do_not_merge_or_steal_room_and_name() -> None:
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
    from custom_components.unihome.ecosystems.appliances import collect_bridged_ha_devices
    from custom_components.unihome.runtime import UniHomeRuntime
    from unihome.core.types import DeviceInfo

    uh_entries: list[object] = []
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom: (
                [SimpleNamespace(entry_id="hc_e1", disabled_by=None, source="user")]
                if dom == "home_connect"
                else (uh_entries if dom == "unihome" else [])
            )
        ),
        states=SimpleNamespace(get=lambda _eid: SimpleNamespace(state="ready", attributes={})),
        data={},
    )
    dev_reg = dr.async_get(hass)
    _ = er.async_get(hass)
    area_reg = ar.async_get(hass)
    area_reg.areas["kitchen"] = SimpleNamespace(id="kitchen", name="厨房")
    area_reg.areas["balcony"] = SimpleNamespace(id="balcony", name="阳台")

    # External appliance B is listed BEFORE A to verify exact ID match beats VIB order.
    dev_b = SimpleNamespace(
        id="hc_dev_b",
        config_entries={"hc_e1"},
        connections=set(),
        identifiers={("home_connect", "294050535841002222")},
        name="Dishwasher B",
        name_by_user="阳台洗碗机",
        model="SJS4HMB99C",
        manufacturer="Bosch",
        sw_version="",
        area_id="balcony",
        disabled_by=None,
    )
    dev_a = SimpleNamespace(
        id="hc_dev_a",
        config_entries={"hc_e1"},
        connections=set(),
        identifiers={("home_connect", "294050535841001111")},
        name="Dishwasher A",
        name_by_user="厨房洗碗机",
        model="SJS4HMB99C",
        manufacturer="Bosch",
        sw_version="",
        area_id="kitchen",
        disabled_by=None,
    )
    dev_reg.devices["hc_dev_b"] = dev_b
    dev_reg.devices["hc_dev_a"] = dev_a

    # 1. Native A must NOT merge/hide external B or steal B's room when A isn't registered with A in HA yet.
    native_a_only = {
        "did": "homeconnect:294050535841001111",
        "ha_id": "294050535841001111",
        "mac": "c8:d7:78:ec:81:11",
        "vib": "SJS4HMB99C",
        "name": "Bosch SJS4HMB99C",
        "model": "bosch.dishwasher.sjs4hmb99c",
        "room": "",
    }
    bridged_1 = collect_bridged_ha_devices(hass, [native_a_only])
    assert [r["ha_device_id"] for r in bridged_1] == ["hc_dev_b"]
    assert native_a_only["room"] == "厨房"

    # 2. Only external B exists while native A is present: conflicting ha_id refuses VIB fallback.
    del dev_reg.devices["hc_dev_a"]
    native_a_no_room = dict(native_a_only, room="")
    bridged_2 = collect_bridged_ha_devices(hass, [native_a_no_room])
    assert [r["ha_device_id"] for r in bridged_2] == ["hc_dev_b"]
    assert native_a_no_room["room"] == ""

    # 3. Hyphenated BSH identifiers sharing VIB in parts[1] never merge across different serials.
    dev_reg.devices["hc_dev_b"].identifiers = {("home_connect", "BOSCH-SJS4HMB99C-222222")}
    native_hyphen_a = {
        "did": "homeconnect:BOSCH-SJS4HMB99C-111111",
        "ha_id": "BOSCH-SJS4HMB99C-111111",
        "vib": "SJS4HMB99C",
        "name": "Bosch SJS4HMB99C",
        "model": "bosch.dishwasher.sjs4hmb99c",
        "room": "",
    }
    bridged_3 = collect_bridged_ha_devices(hass, [native_hyphen_a])
    assert [r["ha_device_id"] for r in bridged_3] == ["hc_dev_b"]
    assert native_hyphen_a["room"] == ""

    # 4. Ambiguous 1:N legacy MAC-keyed native row (no ha_id) against two SJS4HMB99C HA devices refuses fallback.
    dev_reg.devices["hc_dev_b"].identifiers = {("home_connect", "294050535841002222")}
    dev_reg.devices["hc_dev_a"] = dev_a
    legacy_mac_row = {
        "did": "homeconnect:c8:d7:78:ec:81:ef",
        "name": "Bosch SJS4HMB99C",
        "model": "bosch.dishwasher.hc",
        "room": "",
    }
    bridged_4 = collect_bridged_ha_devices(hass, [legacy_mac_row])
    assert {r["ha_device_id"] for r in bridged_4} == {"hc_dev_a", "hc_dev_b"}
    assert legacy_mac_row["room"] == ""

    # 5. Runtime _find_matching_external_ha_device prefers exact ID even if another same-VIB device appears first,
    #    and returns None when only a conflicting same-VIB device exists.
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.hass = hass
    rt.entry = SimpleNamespace(entry_id="uh_e1")
    info_a = DeviceInfo(
        did="homeconnect:294050535841001111",
        model="bosch.dishwasher.sjs4hmb99c",
        name="Bosch SJS4HMB99C",
        mac="c8:d7:78:ec:81:11",
        protocol="homeconnect",
        extra={"manufacturer": "Bosch", "ha_id": "294050535841001111", "vib": "SJS4HMB99C"},
    )
    info_b = DeviceInfo(
        did="homeconnect:294050535841002222",
        model="bosch.dishwasher.sjs4hmb99c",
        name="Bosch SJS4HMB99C",
        mac="c8:d7:78:ec:81:22",
        protocol="homeconnect",
        extra={"manufacturer": "Bosch", "ha_id": "294050535841002222", "vib": "SJS4HMB99C"},
    )
    rt.hub = SimpleNamespace(devices={info_a.did: info_a, info_b.did: info_b})
    assert rt._find_matching_external_ha_device(dev_reg, info_a) is dev_a
    assert rt._find_matching_external_ha_device(dev_reg, info_b) is dev_b

    del dev_reg.devices["hc_dev_a"]
    assert rt._find_matching_external_ha_device(dev_reg, info_a) is None


def test_entity_settings_group_time_and_diagnostic_classification() -> None:
    from unihome.core.entities import Platform, build_entities
    from unihome.core.spec import parse_spec

    spec = parse_spec({
        "type": "urn:miot-spec-v2:device:cooker:0000A00B:xiaomi-p1:1",
        "description": "Cooker",
        "services": [
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:cooker:00007815:xiaomi-p1:1",
                "description": "Cooker",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:status:00000007:xiaomi-p1:1", "description": "Status", "format": "uint8", "access": ["read", "notify"], "value-list": [{"value": 1, "description": "Idle"}]},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:reservation-left-time:00000048:xiaomi-p1:1", "description": "Reservation", "format": "uint16", "access": ["read", "write"], "unit": "minutes", "value-range": [0, 720, 1]},
                    {"iid": 3, "type": "urn:miot-spec-v2:property:filter-left-time:0000003C:xiaomi-p1:1", "description": "Filter Left Time", "format": "uint16", "access": ["read", "notify"], "unit": "minutes", "value-range": [0, 360, 1]},
                    {"iid": 4, "type": "urn:miot-spec-v2:property:auto-keep-warm:0000002B:xiaomi-p1:1", "description": "Keep Warm", "format": "bool", "access": ["read", "write"]},
                    {"iid": 5, "type": "urn:xiaomi-spec:property:sleep-config:00000090:vendor-p1:1", "description": "字节[0] bitmask", "format": "uint32", "access": ["read", "write"], "value-range": [0, 2147483647, 1]},
                ],
                "actions": [
                    {"iid": 1, "type": "urn:miot-spec-v2:action:reset-filter:00002801:vendor-p1:1", "description": "Reset Filter", "in": [], "out": []},
                ],
            },
            {
                "iid": 3,
                "type": "urn:miot-spec-v2:service:indicator-light:00007803:xiaomi-p1:1",
                "description": "Indicator",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006:xiaomi-p1:1", "description": "On", "format": "bool", "access": ["read", "write"]},
                ],
            },
        ],
    })
    ents = {e.key: e for e in build_entities(spec, "xiaomi.cooker.p1")}

    # Writable *-left-time stays editable NUMBER (not TimeEntity and not diagnostic)
    resn = ents["number_2_2"]
    assert resn.platform is Platform.NUMBER
    assert resn.options.get("entity_category") == "config"
    assert resn.options.get("settings_group") == "feature"

    # Read-only consumable *-left-time remains diagnostic SENSOR
    ro_left = ents["sensor_2_3"]
    assert ro_left.platform is Platform.SENSOR
    assert ro_left.options.get("entity_category") == "diagnostic"

    # Feature boolean auto-keep-warm routes to feature settings
    keep_warm = ents["switch_2_4"]
    assert keep_warm.options.get("entity_category") == "config"
    assert keep_warm.options.get("settings_group") == "feature"

    # Disabled bitmask / full-int32 register routes to noise
    bitmask_num = ents["number_2_5"]
    assert bitmask_num.disabled is True
    assert bitmask_num.options.get("settings_group") == "noise"

    # Reset button routes to device settings with entity_category='config'
    rst_btn = ents["button_2_1"]
    assert rst_btn.options.get("entity_category") == "config"
    assert rst_btn.options.get("settings_group") == "device"

    # Indicator light is classified as config device setting
    ind = ents["light_3"]
    assert ind.options.get("entity_category") == "config"
    assert ind.options.get("settings_group") == "device"


def test_bosch_homeconnect_cloud_fallback_and_extra_entity_merge():
    from types import SimpleNamespace
    from custom_components.unihome.ecosystems.appliances import collect_bridged_ha_devices
    from custom_components.unihome.ws.panel import ws_path_set
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

    uh_entries: list[object] = []
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom: (
                [SimpleNamespace(entry_id="hc_e1", disabled_by=None, source="user")]
                if dom == "home_connect"
                else (uh_entries if dom == "unihome" else [])
            )
        ),
        states=SimpleNamespace(
            get=lambda eid: SimpleNamespace(
                state={"switch.hc_power": "on", "switch.hc_extra_dry": "on", "number.hc_start_in": "30"}.get(eid, "off"),
                attributes={"min": 0, "max": 1440, "step": 1} if eid == "number.hc_start_in" else {},
            )
        ),
        data={},
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    area_reg.areas["kitchen"] = SimpleNamespace(id="kitchen", name="厨房")
    dev_reg.devices["hc_dev_1"] = SimpleNamespace(
        id="hc_dev_1",
        config_entries={"hc_e1"},
        connections=set(),
        identifiers={("home_connect", "294050535841001629")},
        name_by_user=None,
        name="洗碗机",
        model="SJS4HMB99C",
        manufacturer="Bosch",
        sw_version="",
        area_id="kitchen",
        disabled_by=None,
    )
    for eid, dom, nm, tk in [
        ("switch.hc_power", "switch", "电源", "power"),
        ("switch.hc_extra_dry", "switch", "超干", "extra_dry"),
        ("switch.hc_hygiene", "switch", "卫生 +", "hygiene_plus"),
        ("switch.hc_zone", "switch", "强化区", "intensiv_zone"),
        ("number.hc_start_in", "number", "相对开始", "start_in_relative"),
        ("binary_sensor.hc_remote", "binary_sensor", "远程启动", "remote_start"),
    ]:
        ent_reg.entities[eid] = SimpleNamespace(
            entity_id=eid, device_id="hc_dev_1", domain=dom, name=nm, original_name=nm,
            translation_key=tk, device_class="", entity_category=None, disabled_by=None, supported_features=0,
        )

    native_row = {
        "did": "homeconnect:294050535841001629",
        "name": "Bosch SJS4HMB99C",
        "model": "bosch.dishwasher.sjs4hmb99c",
        "room": "",
        "path": "homeconnect:192.0.2.244:443",
        "kind": "miio_lan",
        "fallbacks": [],
        "paths": [{"name": "homeconnect:192.0.2.244:443", "kind": "miio_lan", "p50_ms": 8.0, "available": True}],
        "entities": [
            {"key": "switch_2_1", "platform": "switch", "name": "洗碗机开关", "entity_id": "switch.bosch_kai_guan"},
        ],
        "entity_groups": {"control": 1, "sensor": 0, "config": 0, "diagnostic": 0},
    }
    assert collect_bridged_ha_devices(hass, [native_row]) == []
    assert native_row["room"] == "厨房"
    assert "home_connect" in native_row["fallbacks"]
    hc_path = next(p for p in native_row["paths"] if p["name"] == "home_connect")
    assert hc_path["routable"] is False and hc_path["available"] is True
    merged_keys = {e["translation_key"] for e in native_row["entities"] if e.get("bridged_ha")}
    assert {"extra_dry", "hygiene_plus", "intensiv_zone", "start_in_relative", "remote_start"} <= merged_keys
    assert "power" not in merged_keys

    # Pinning non-routable HA fallback path is rejected cleanly by ws_path_set
    errors: list[tuple] = []
    conn = SimpleNamespace(
        user=SimpleNamespace(is_admin=True),
        send_error=lambda *a: errors.append(a),
        send_result=lambda *a: None,
    )
    rt = SimpleNamespace(
        hub=SimpleNamespace(
            devices={"homeconnect:294050535841001629": object()},
            device=lambda d: object() if d == "homeconnect:294050535841001629" else None,
        ),
        excluded=set(),
        device_payload=lambda _did: native_row,
    )
    uh_entries.append(SimpleNamespace(entry_id="uh_e1", runtime_data=rt))
    ws_path_set(hass, conn, {"id": 1, "did": "homeconnect:294050535841001629", "path": "home_connect"})
    assert errors and errors[0][1] == "invalid_path"
