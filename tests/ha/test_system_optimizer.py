"""Tests for universal System Optimizer (HAOS/Container/Native) and Issues #111 & #115."""
from __future__ import annotations

from collections import UserDict
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.unihome import runtime as rt_mod
from custom_components.unihome.const import DOMAIN
from unihome.core.entities import build_entities
from unihome.core.spec import DeviceSpec, SpecAction, SpecEvent, SpecProperty, SpecService, Urn
from unihome.core.types import TransportKind


def _mk_entry(
    domain: str,
    title: str,
    entry_id: str,
    *,
    disabled_by: ConfigEntryDisabler | None = None,
    source: str | None = None,
    **kw: object,
) -> ConfigEntry:
    entry = ConfigEntry(domain, title=title, **kw)
    entry.entry_id = entry_id
    if disabled_by is not None:
        entry.disabled_by = disabled_by
    if source is not None:
        entry.source = source
    return entry


def test_allocator_trim_prefers_jemalloc_mallctl_on_haos(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bytes] = []

    class _FakeMallctl:
        argtypes: object = None
        restype: object = None

        def __call__(self, name: bytes, oldp: object, oldlenp: object, newp: object, newlen: int) -> int:
            calls.append(name)
            return 0

    fake_proc = SimpleNamespace(mallctl=_FakeMallctl())
    monkeypatch.setattr("ctypes.CDLL", lambda path=None: fake_proc if path is None else None)
    res = rt_mod._gc_and_trim_os_allocator()
    assert res == {"allocator": "jemalloc", "purged": True}
    assert calls == [b"arena.4096.purge", b"arena.4096.decay"]


async def test_system_optimizer_scan_and_apply_protects_refs_and_purges_orphans(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.ecosystems.system_optimizer import (
        async_apply_ha_optimization,
        async_scan_ha_system,
    )

    cfg_dir = tmp_path / "ha_cfg"
    storage_dir = cfg_dir / ".storage"
    storage_dir.mkdir(parents=True)
    hass.config.config_dir = str(cfg_dir)

    # Active lovelace resource does NOT use /hacsfiles/; apple_tv & ollama are referenced.
    (cfg_dir / "configuration.yaml").write_text("default_config:\n", encoding="utf-8")
    (cfg_dir / "automations.yaml").write_text(
        "- alias: Play Kids\n  action:\n    target:\n      entity_id: media_player.ke_ting\n",
        encoding="utf-8",
    )
    (storage_dir / "lovelace_resources").write_text(
        json.dumps({"data": {"items": [{"url": "/local/community/card-mod.js"}]}}),
        encoding="utf-8",
    )
    (storage_dir / "assist_pipeline.pipelines").write_text(
        json.dumps({"data": {"items": [{"conversation_engine": "conversation.ollama"}]}}),
        encoding="utf-8",
    )
    (storage_dir / "core.entity_registry").write_text("{}", encoding="utf-8")

    # Populate config entries: unihome, bluetooth (redundant), marketplace (safe idle), plex (idle),
    # apple_tv (protected via automation), and already-disabled matter (re-enableable).
    unihome_entry = _mk_entry(DOMAIN, "UniHome", "e_uh")
    bt_entry = _mk_entry("bluetooth", "Bluetooth", "e_bt")
    hacs_entry = _mk_entry("marketplace", "Marketplace", "e_mkt")
    plex_entry = _mk_entry("plex", "Plex", "e_plex")
    atv_entry = _mk_entry("apple_tv", "Apple TV", "e_atv")
    matter_entry = _mk_entry("matter", "Matter", "e_mat", disabled_by=ConfigEntryDisabler.USER)
    for e in (unihome_entry, bt_entry, hacs_entry, plex_entry, atv_entry, matter_entry):
        hass.config_entries.entries[e.entry_id] = e

    # Stub config_entries disable/enable
    async def _set_disabled(eid: str, disabler: ConfigEntryDisabler | None) -> bool:
        hass.config_entries.entries[eid].disabled_by = disabler
        return True

    monkeypatch.setattr(hass.config_entries, "async_set_disabled_by", _set_disabled, raising=False)

    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create("media_player", "apple_tv", "atv_1", config_entry=atv_entry, suggested_object_id="ke_ting")

    # Inject orphaned + active + YAML/manual (config_entry_id=None) deleted entries
    # using a UserDict container for _deleted_devices (matching HA Core DeletedDeviceRegistryItems).
    if hasattr(ent_reg, "deleted_entities"):
        ent_reg.deleted_entities[("sensor", "old", "orphan_1")] = SimpleNamespace(
            config_entry_id="missing_entry",
            orphaned_timestamp=100.0,
        )
        ent_reg.deleted_entities[("sensor", "unihome", "keep_1")] = SimpleNamespace(
            config_entry_id="e_uh",
            orphaned_timestamp=None,
        )
        ent_reg.deleted_entities[("sensor", "yaml", "manual_1")] = SimpleNamespace(
            config_entry_id=None,
            orphaned_timestamp=None,
        )
    ent_reg.async_schedule_save = MagicMock()

    dev_reg = dr.async_get(hass)
    if not hasattr(dev_reg, "_deleted_devices"):
        dev_reg._deleted_devices = UserDict()
    dev_reg._deleted_devices["dev_orphan_1"] = SimpleNamespace(
        id="dev_orphan_1",
        config_entry_id="missing_entry",
        orphaned_timestamp=100.0,
    )
    dev_reg._deleted_devices["dev_manual_1"] = SimpleNamespace(
        id="dev_manual_1",
        config_entry_id=None,
        orphaned_timestamp=None,
    )
    dev_reg.async_schedule_save = MagicMock()

    # Fake sys.modules having aioesphomeapi + ignored esphome entry to verify mDNS warning.
    hass.config_entries.entries["e_esp"] = _mk_entry("esphome", "ESP1", "e_esp", source="ignore")
    monkeypatch.setitem(sys.modules, "aioesphomeapi", SimpleNamespace())

    fake_rt = SimpleNamespace(
        entry=unihome_entry,
        option=lambda k: {"auto_trim_enabled": True, "trim_interval_hours": 6} if k == "system_optimizer" else None,
        async_trim_memory=lambda: rt_mod.UniHomeRuntime.async_trim_memory(fake_rt),
        trim_runtime_caches=MagicMock(),
    )

    scan = await async_scan_ha_system(hass, fake_rt)
    assert scan["esphome_mdns_warning"] is True
    assert scan["storage"]["deleted_entities_orphan"] == 1
    assert scan["storage"]["deleted_devices_orphan"] == 1

    redundant_ids = {row["entry_id"] for row in scan["redundant_entries"]}
    idle_rows = {row["domain"]: row for row in scan["idle_entries"]}
    protected_domains = {row["domain"] for row in scan["protected_entries"]}
    disabled_ids = {row["entry_id"] for row in scan["disabled_entries"]}

    assert "e_bt" in redundant_ids
    assert idle_rows["marketplace"]["safe"] is True
    assert idle_rows["plex"]["safe"] is True
    assert {"apple_tv", "unihome"} <= protected_domains
    assert "e_mat" in disabled_ids
    assert scan["guides"]

    # If /hacsfiles/ IS referenced, marketplace must be protected (safe=False / moved to protected).
    (storage_dir / "lovelace_resources").write_text(
        json.dumps({"data": {"items": [{"url": "/hacsfiles/mushroom/mushroom.js"}]}}),
        encoding="utf-8",
    )
    scan_hacs = await async_scan_ha_system(hass, fake_rt)
    assert "marketplace" in {row["domain"] for row in scan_hacs["protected_entries"]}

    # Apply: trim memory, purge orphans, refuse disabling unihome, disable plex, re-enable matter.
    res = await async_apply_ha_optimization(
        hass,
        fake_rt,
        {
            "trim_memory": True,
            "purge_deleted_registry": True,
            "disable_entry_ids": ["e_uh", "e_plex"],
            "enable_entry_ids": ["e_mat"],
        },
    )
    assert res["ok"] is True
    assert "allocator_info" in res["trim_memory"]
    fake_rt.trim_runtime_caches.assert_called_once()
    assert res["purge_deleted_registry"]["purged_entities"] == 1
    assert res["purge_deleted_registry"]["purged_devices"] == 1
    assert ("sensor", "unihome", "keep_1") in ent_reg.deleted_entities
    assert ("sensor", "yaml", "manual_1") in ent_reg.deleted_entities
    assert "dev_manual_1" in dev_reg._deleted_devices
    ent_reg.async_schedule_save.assert_called()
    dev_reg.async_schedule_save.assert_called()
    assert hass.config_entries.entries["e_uh"].disabled_by is None
    assert hass.config_entries.entries["e_plex"].disabled_by == ConfigEntryDisabler.USER
    assert hass.config_entries.entries["e_mat"].disabled_by is None


async def test_optimize_memory_service_and_ws_endpoints(hass, harness, ws) -> None:
    harness.add(TransportKind.XIAOMIHUB, [])
    await harness.setup()

    svc_res = await hass.services.async_call(
        DOMAIN,
        "optimize_memory",
        {"purge_deleted_registry": False},
        blocking=True,
        return_response=True,
    )
    assert svc_res["ok"] is True
    assert "allocator_info" in svc_res["trim_memory"]

    conn, _, scan = await ws("unihome/system_optimizer_scan")
    assert not conn.errors and isinstance(scan, dict) and "memory" in scan and "storage" in scan

    conn2, _, cfg = await ws("unihome/system_optimizer_config", auto_trim_enabled=False, trim_interval_hours=12)
    assert (
        not conn2.errors
        and cfg["ok"] is True
        and cfg["system_optimizer"]["auto_trim_enabled"] is False
        and cfg["system_optimizer"]["trim_interval_hours"] == 12
    )


def test_issue_115_gateway_virtual_service_exposed_while_router_skipped() -> None:
    gw_spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:gateway:0000A019:xiaomi-hub1:3"),
        description="Gateway Hub",
        services={
            4: SpecService(
                siid=4,
                urn=Urn.parse("urn:miot-spec-v2:service:virtual-service:000078E0:xiaomi-hub1:3"),
                description="Virtual Service",
                properties={
                    1: SpecProperty(
                        siid=4,
                        piid=1,
                        urn=Urn.parse("urn:miot-spec-v2:property:virtual-param:00000001:xiaomi-hub1:3"),
                        description="Param",
                        format="string",
                        access=("read", "write"),
                    ),
                },
                actions={
                    1: SpecAction(
                        siid=4,
                        aiid=1,
                        urn=Urn.parse("urn:miot-spec-v2:action:emit-virtual-event:000028A1:xiaomi-hub1:3"),
                        description="Emit Virtual Event",
                        in_=(1,),
                    ),
                },
                events={
                    1: SpecEvent(
                        siid=4,
                        eiid=1,
                        urn=Urn.parse("urn:miot-spec-v2:event:virtual-event:00005069:xiaomi-hub1:3"),
                        description="Virtual Event",
                        arguments=(1,),
                    ),
                },
            ),
        },
    )
    gw_keys = {e.key: e for e in build_entities(gw_spec, "xiaomi.gateway.hub1")}
    assert "event_4_1" in gw_keys and gw_keys["event_4_1"].disabled is False
    assert "notify_4_1" in gw_keys and gw_keys["notify_4_1"].disabled is False
    assert "sensor_4_1" not in gw_keys and "text_4_1" not in gw_keys

    # Built-in Central Hub routers (e.g. BE6500 Pro xiaomi.router.rd08 with 000078E0) expose virtual-service too
    router_hub_spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:router:0000A036:xiaomi-rd08:1"),
        description="Router",
        services={7: SpecService(
            siid=7,
            urn=Urn.parse("urn:miot-spec-v2:service:virtual-service:000078E0:xiaomi-rd08:1"),
            description="Virtual Service",
            properties={1: SpecProperty(siid=7, piid=1, urn=Urn.parse("urn:miot-spec-v2:property:virtual-param:00000259:xiaomi-rd08:1"), description="Param", format="string", access=())},
            actions={1: SpecAction(siid=7, aiid=1, urn=Urn.parse("urn:miot-spec-v2:action:emit-virtual-event:000028A1:xiaomi-rd08:1"), description="Emit Virtual Event", in_=(1,))},
            events={1: SpecEvent(siid=7, eiid=1, urn=Urn.parse("urn:miot-spec-v2:event:virtual-event:00005069:xiaomi-rd08:1"), description="Virtual Event", arguments=(1,))},
        )},
    )
    r_keys = {e.key: e for e in build_entities(router_hub_spec, "xiaomi.router.rd08")}
    assert "notify_7_1" in r_keys and r_keys["notify_7_1"].disabled is False
    assert "event_7_1" in r_keys and r_keys["event_7_1"].disabled is False

    non_hub_router_spec = DeviceSpec(
        urn=Urn.parse("urn:miot-spec-v2:device:router:0000A036:xiaomi-rn06:1"),
        description="Router",
        services={7: SpecService(
            siid=7,
            urn=Urn.parse("urn:miot-spec-v2:service:virtual-service:00007899:xiaomi-rn06:1"),
            description="Non-Central Virtual",
            actions={1: SpecAction(siid=7, aiid=1, urn=Urn.parse("urn:miot-spec-v2:action:post-event:00002801:xiaomi-rn06:1"), description="Post", in_=(1,))},
        )},
    )
    assert build_entities(non_hub_router_spec, "xiaomi.router.rn06") == []


def test_issue_111_last_day_cost_sensor_and_hub(tmp_path: Path) -> None:
    from custom_components.unihome.ecosystems.sgcc_hub import SgccHub
    from custom_components.unihome.ecosystems.sgcc_sensor import (
        UniHomeSgccSensor,
        _SGCC_METRICS,
    )

    desc_by_key = {d.key: d for d in _SGCC_METRICS}
    assert "last_day_cost" in desc_by_key
    assert "last_day_cost_estimated" in UniHomeSgccSensor._unrecorded_attributes

    # Verify both estimated (SGCC) and exact (CSG) last_day_cost
    records = {
        "acct1": {
            "uid": "acct1",
            "tag": "Home",
            "org_name": "深圳供电局",
            "provider": "csg",
            "last_day_usage": 10.0,
            "last_day_date": "2026-12-15",
            "last_day_cost": 6.63,
            "last_day_cost_estimated": False,
            "month": {},
        }
    }
    bridge = SimpleNamespace(record=lambda uid: records.get(uid))
    ent = UniHomeSgccSensor(bridge, "acct1", desc_by_key["last_day_cost"])
    assert ent.native_value == 6.63
    assert ent.extra_state_attributes == {
        "last_day_date": "2026-12-15",
        "last_day_usage": 10.0,
        "last_day_cost_estimated": False,
    }

    # Verify SgccHub._build_account_record emits last_day_cost via daily_costs
    hub = object.__new__(SgccHub)
    snap = {
        "meta": {"org_name": "深圳供电局", "province": "csg_09"},
        "months": [],
        "daily": [{"date": "2026-12-15", "total_usage": 10.0, "charge": 6.628}],
        "balance": {"amount_due": 50.0},
        "synced_at": 1700000000.0,
    }
    hub._store_obj = SimpleNamespace(account_snapshot=lambda _uid: snap, version=1)
    hub._get_calibrated_tariff = lambda _uid, _s, _ov: SimpleNamespace(
        key="sz_resident_winter",
        name="深圳阶梯",
        tier_limits=(200.0, 400.0),
        tier_prices=(0.6628, 0.7128, 0.9628),
        adjust={},
        source="test",
        annual=False,
        tier_of=lambda k: 0,
        price=lambda t, p: 0.6628,
        adj=lambda p: 0.0,
    )
    rec = hub._build_account_record("1234567890", "")
    assert rec["last_day_cost"] == 6.63
    assert rec["last_day_cost_estimated"] is False


async def test_takeover_plan_navigation_targets_match_guides_and_subtabs(
    hass,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.unihome.ecosystems.system_optimizer import async_scan_ha_system

    cfg_dir = tmp_path / "ha_cfg_nav"
    cfg_dir.mkdir(parents=True)
    hass.config.config_dir = str(cfg_dir)
    hass.config_entries.entries["e_xm"] = _mk_entry("xiaomi_home", "Xiaomi Home", "e_xm")
    hass.config_entries.entries["e_voice"] = _mk_entry("assist_pipeline", "Assist", "e_voice")
    hass.config_entries.entries["e_mcp"] = _mk_entry("mcp_server", "MCP", "e_mcp")
    monkeypatch.setitem(sys.modules, "mcp", SimpleNamespace())

    fake_rt = SimpleNamespace(
        entry=_mk_entry(DOMAIN, "UniHome", "e_uh"),
        option=lambda _k: None,
    )
    scan = await async_scan_ha_system(hass, fake_rt)
    plan_by_id = {it["id"]: it for it in scan["takeover_plan"]}
    guide_ids = {g["id"] for g in scan["guides"]}

    assert plan_by_id["migrate_xiaomi_ecosystems"]["target_view"] == "migrate"
    assert plan_by_id["migrate_xiaomi_ecosystems"]["target_subtab"] == "migrate"

    assert plan_by_id["voice_pipeline_slim"]["target_subtab"] == "optimizer"
    assert plan_by_id["voice_pipeline_slim"]["target_guide"] == "voice_pipeline_slim"
    assert "voice_pipeline_slim" in guide_ids

    assert plan_by_id["mcp_sidecar_offload"]["target_subtab"] == "optimizer"
    assert plan_by_id["mcp_sidecar_offload"]["target_guide"] == "mcp_sidecar"
    assert "mcp_sidecar" in guide_ids
