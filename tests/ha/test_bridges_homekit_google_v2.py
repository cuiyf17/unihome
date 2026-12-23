# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for Lane 1F: Matter Bridge quick setup, HomeKit/Exposure introspection, WS commands, and core enhancements."""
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
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome import ecosystems as eco_mod
from custom_components.unihome.const import DOMAIN
from custom_components.unihome.core import display as disp
from custom_components.unihome.core import latency_store
from custom_components.unihome.core.cloud import CloudAccountManager
from custom_components.unihome.core.supervisor import CENTRAL_DOWN_GRACE_S, ISSUE_CENTRAL
from custom_components.unihome.ecosystems.matter_bridge import (
    INJECT_BRIDGE_CLIENT,
    MatterBridgeManager,
    _collect_ha_entities,
    async_quick_setup,
)
from unihome.core.types import TransportKind
from unihome.platforms.esphome import EspHomeManager
from unihome.platforms.matter_bridge import MatterBridgeClient

from .conftest import MemStore, light_info
_load_split_part('_test_bridges_homekit_google_v2_part_1', globals())
_load_split_part('_test_bridges_homekit_google_v2_part_2', globals())


async def test_esphome_panel_device_rows_and_stack_adapter_allow_shared_manager(
    hass: Any,
    harness: Any,
) -> None:
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
    from custom_components.unihome.const import DOMAIN
    from custom_components.unihome.core.stack_adapter import to_stack_options
    from unihome.platforms.esphome import EspHomeNodeSpec

    norm = to_stack_options({"esphome": {"enabled": True, "yaml_dir": "/tmp/esphome_yaml"}})
    assert norm["transports"]["esphome_mesh"]["options"]["allow_shared_manager"] is True

    entry = await harness.setup(options={"esphome": {"enabled": True}})
    rt = entry.runtime_data
    rt.esphome.set_specs([
        EspHomeNodeSpec(
            node_id="daikin-bry88ab151k",
            name="daikin-bry88ab151k",
            friendly_name="大金空气检测仪",
            host="10.0.0.51",
            mac="EC:62:60:FF:E2:40",
            project="DAIKIN.BRY88AB151K",
        ),
        EspHomeNodeSpec(
            node_id="desk-plug",
            name="desk-plug",
            friendly_name="书桌插排",
            host="10.0.0.52",
            mac="AA:BB:CC:DD:EE:10",
            project="ESP.Plug",
        ),
    ])

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    area_reg = ar.async_get(hass)
    area_study = area_reg.async_get_or_create("书房")

    aq_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "esphome:EC:62:60:FF:E2:40")},
        name="大金空气检测仪",
    )
    dev_reg.async_update_device(aq_dev.id, area_id=area_study.id)
    ent_reg.async_get_or_create("sensor", DOMAIN, "esphome_aq_co2", device_id=aq_dev.id, suggested_object_id="daikin_co2")
    ent_reg.async_get_or_create("sensor", DOMAIN, "esphome_aq_pm25", device_id=aq_dev.id, suggested_object_id="daikin_pm25")
    ent_reg.async_get_or_create("sensor", DOMAIN, "esphome_aq_tvoc", device_id=aq_dev.id, suggested_object_id="daikin_tvoc")
    ent_reg.async_get_or_create("number", DOMAIN, "esphome_aq_co2_thr", device_id=aq_dev.id, suggested_object_id="co2_threshold")
    states = _FakeStates()
    states.set("sensor.daikin_co2", "650", unit_of_measurement="ppm", device_class="carbon_dioxide", friendly_name="CO2")
    states.set("sensor.daikin_pm25", "18", unit_of_measurement="µg/m³", device_class="pm25", friendly_name="PM2.5")
    states.set("sensor.daikin_tvoc", "120", unit_of_measurement="ppb", device_class="volatile_organic_compounds", friendly_name="TVOC")
    states.set("number.co2_threshold", "1000", min=400, max=5000, step=100, unit_of_measurement="ppm")

    plug_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "esphome:AA:BB:CC:DD:EE:10")},
        name="书桌插排",
    )
    ent_reg.async_get_or_create("switch", DOMAIN, "esphome_plug_relay", device_id=plug_dev.id, suggested_object_id="desk_plug_relay")
    states.set("switch.desk_plug_relay", "on", friendly_name="总开关")
    hass.states = states

    payload = rt.devices_payload()
    by_did = {r["did"]: r for r in payload["devices"]}
    assert "书房" in payload["rooms"]

    aq_row = by_did["esphome:EC:62:60:FF:E2:40"]
    assert aq_row["room"] == "书房"
    assert aq_row["type"] == "sensor" and aq_row["category"] == "air_monitor"
    assert aq_row["protocol"] == "esphome" and aq_row["local"] is True
    assert aq_row["online"] is True
    thr_ent = next(e for e in aq_row["entities"] if e["entity_id"] == "number.co2_threshold")
    assert thr_ent["vrange"] == [400.0, 5000.0, 100.0]

    plug_row = by_did["esphome:AA:BB:CC:DD:EE:10"]
    assert plug_row["type"] == "plug"
    assert any(e["entity_id"] == "switch.desk_plug_relay" and e.get("primary") for e in plug_row["entities"])


async def test_esphome_scan_add_remove_node_and_non_ble_proxy_exclusion(
    hass: Any,
    harness: Any,
    ws: Any,
) -> None:
    from unihome.platforms.esphome import EspHomeNodeSpec

    entry = await harness.setup(options={"esphome": {"enabled": True}})
    rt = entry.runtime_data
    rt.esphome.set_specs([
        EspHomeNodeSpec("esp8266-plug", "esp8266-plug", "Plug 8266", "10.0.0.71"),
        EspHomeNodeSpec("daikin-aq", "daikin-aq", "Daikin AQ", "10.0.0.72"),
    ])
    # Mark esp8266-plug without BLE proxy or send_mesh_pdu, daikin-aq with both
    rt.esphome._nodes["esp8266-plug"].device_info = {"bluetooth_proxy_feature_flags": 0}
    rt.esphome._nodes["esp8266-plug"].services = {}
    rt.esphome._nodes["daikin-aq"].device_info = {"bluetooth_proxy_feature_flags": 7}
    rt.esphome._nodes["daikin-aq"].services = {"send_mesh_pdu": object()}
    rt.esphome._nodes["daikin-aq"].supports_mesh_service = True

    _, _, scan_px = await ws("unihome/esphome_action", action="scan_proxies")
    pids = {p["proxy_id"] for p in scan_px["proxies"]}
    assert "daikin-aq" in pids and "esp8266-plug" not in pids

    _, _, scan_n = await ws("unihome/esphome_action", action="scan_nodes")
    assert scan_n["ok"] is True and scan_n["count"] >= 2

    _, _, add_n = await ws(
        "unihome/esphome_action",
        action="add_node",
        host="10.0.0.79",
        port=6053,
        friendly_name="Lab Node",
        noise_psk="super-secret-psk",
    )
    assert add_n["ok"] is True and add_n["node_id"] == "lab-node"
    assert "super-secret-psk" not in json.dumps(add_n["payload"])
    assert any(n["node_id"] == "lab-node" and n.get("removable") is True for n in add_n["payload"]["esphome"]["nodes"])

    _, _, rm_n = await ws("unihome/esphome_action", action="remove_node", node_id="lab-node")
    assert rm_n["ok"] is True
    assert all(n["node_id"] != "lab-node" for n in rm_n["payload"]["esphome"]["nodes"])


async def test_esphome_yaml_only_node_removable_and_unignored(
    hass: Any,
    harness: Any,
    ws: Any,
    tmp_path: Path,
) -> None:
    cfg_dir = tmp_path / "ha_cfg"
    esp_dir = cfg_dir / "esphome"
    esp_dir.mkdir(parents=True)
    yaml_file = esp_dir / "ghost-plug.yaml"
    yaml_file.write_text(
        "esphome:\n  name: ghost-plug\n  friendly_name: Ghost Plug\n\n"
        "wifi:\n  manual_ip:\n    static_ip: 10.0.0.91\n",
        encoding="utf-8",
    )
    hass.config.config_dir = str(cfg_dir)

    entry = await harness.setup(options={"esphome": {"enabled": True, "yaml_dir": str(esp_dir)}})
    _, _, eco = await ws("unihome/ecosystems")
    ghost = next((n for n in eco["esphome"]["nodes"] if n["node_id"] == "ghost-plug"), None)
    assert ghost is not None and ghost.get("removable") is True

    _, _, rm = await ws("unihome/esphome_action", action="remove_node", node_id="ghost-plug")
    assert rm["ok"] is True
    assert all(n["node_id"] != "ghost-plug" for n in rm["payload"]["esphome"]["nodes"])
    assert yaml_file.exists()
    assert "ghost-plug" in (entry.options.get("esphome", {}).get("ignored_nodes") or [])

    # Stays hidden after refresh
    _, _, ref = await ws("unihome/esphome_action", action="refresh")
    assert all(n["node_id"] != "ghost-plug" for n in ref["payload"]["esphome"]["nodes"])

    # Re-adding via add_node un-ignores it
    _, _, add = await ws(
        "unihome/esphome_action",
        action="add_node",
        node_id="ghost-plug",
        host="10.0.0.91",
        port=6053,
        friendly_name="Ghost Plug",
    )
    assert add["ok"] is True
    assert any(n["node_id"] == "ghost-plug" for n in add["payload"]["esphome"]["nodes"])
    assert "ghost-plug" not in (entry.options.get("esphome", {}).get("ignored_nodes") or [])


async def test_esphome_remove_and_yaml_delete_push_panel_and_cleanup_bridge(
    hass: Any,
    harness: Any,
    ws: Any,
    tmp_path: Path,
) -> None:
    cfg_dir = tmp_path / "ha_cfg"
    esp_dir = cfg_dir / "esphome"
    esp_dir.mkdir(parents=True)
    (esp_dir / "ghost-plug.yaml").write_text(
        "esphome:\n  name: ghost-plug\n  friendly_name: Ghost Plug\n\n"
        "wifi:\n  manual_ip:\n    static_ip: 10.0.0.91\n",
        encoding="utf-8",
    )
    (esp_dir / "del-plug.yaml").write_text(
        "esphome:\n  name: del-plug\n  friendly_name: Del Plug\n\n"
        "wifi:\n  manual_ip:\n    static_ip: 10.0.0.92\n",
        encoding="utf-8",
    )
    hass.config.config_dir = str(cfg_dir)

    entry = await harness.setup(options={"esphome": {"enabled": True, "yaml_dir": str(esp_dir)}})
    rt = entry.runtime_data
    events: list[dict[str, Any]] = []
    unsub = rt.panel_subscribe(events.append)
    try:
        # Simulate bridged in-memory entities for both nodes
        bridge = rt.esphome_bridge
        bridge._entities_by_node["ghost-plug"] = [
            SimpleNamespace(unique_id="esphome:ghost-plug:sensor:p", entity_id="sensor.ghost_p", hass=None)
        ]
        bridge._entities_by_key[("ghost-plug", 1)] = bridge._entities_by_node["ghost-plug"][0]
        bridge._added_uids.add("esphome:ghost-plug:sensor:p")
        bridge._entities_by_node["del-plug"] = [
            SimpleNamespace(unique_id="esphome:del-plug:sensor:p", entity_id="sensor.del_p", hass=None)
        ]
        bridge._entities_by_key[("del-plug", 1)] = bridge._entities_by_node["del-plug"][0]
        bridge._added_uids.add("esphome:del-plug:sensor:p")

        # Register HA registry entries owned by UniHome for del-plug
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
        dev = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, "esphome:del-plug")},
            name="Del Plug",
        )
        dev.sw_version = ""
        ent_reg.async_get_or_create(
            "sensor",
            DOMAIN,
            "esphome:del-plug:sensor:p",
            config_entry=entry,
            device_id=dev.id,
        )

        # 1. remove_node cleans up bridge entities and pushes devices + status
        events.clear()
        _, _, rm = await ws("unihome/esphome_action", action="remove_node", node_id="ghost-plug")
        assert rm["ok"] is True
        assert "ghost-plug" not in bridge._entities_by_node
        assert ("ghost-plug", 1) not in bridge._entities_by_key
        assert "esphome:ghost-plug:sensor:p" not in bridge._added_uids
        ev_names = [e["event"] for e in events]
        assert "devices" in ev_names and "status" in ev_names
        dev_ev = next(e for e in events if e["event"] == "devices")
        assert all(d.get("did") != "esphome:ghost-plug" for d in dev_ev["data"]["devices"])

        # 2. yaml_delete cleans up bridge + HA registry entries and pushes devices + status
        events.clear()
        _, _, ydel = await ws("unihome/esphome_action", action="yaml_delete", filename="del-plug.yaml")
        assert ydel["ok"] is True
        assert "del-plug" not in bridge._entities_by_node
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, "esphome:del-plug:sensor:p") is None
        assert dev_reg.async_get_device(identifiers={(DOMAIN, "esphome:del-plug")}) is None
        ev_names2 = [e["event"] for e in events]
        assert "devices" in ev_names2 and "status" in ev_names2
        dev_ev2 = next(e for e in events if e["event"] == "devices")
        assert all(d.get("did") != "esphome:del-plug" for d in dev_ev2["data"]["devices"])
    finally:
        unsub()
