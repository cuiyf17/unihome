"""Tests for native switch-as-light support and safe switch_as_x migration."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
for p in (str(HERE / "stubs"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402

from custom_components.unihome.const import DOMAIN  # noqa: E402
from custom_components.unihome.core import display as disp  # noqa: E402
from custom_components.unihome.ecosystems.curator import async_curate_plan  # noqa: E402
from custom_components.unihome.entity import effective_platform  # noqa: E402
from custom_components.unihome.light import UniHomeLight  # noqa: E402
from custom_components.unihome.migration.switch_as_x import (  # noqa: E402
    async_migrate_switch_as_x,
    async_scan_switch_as_x,
)
from unihome.core.entities import EntityDesc, Platform, PropRef  # noqa: E402
from unihome.core.types import DeviceInfo  # noqa: E402


def _make_entry(
    entry_id: str,
    domain: str,
    title: str,
    *,
    options: dict[str, Any] | None = None,
    disabled_by: str | None = None,
    runtime_data: Any = None,
) -> ConfigEntry:
    ce = ConfigEntry(domain=domain, title=title, options=options or {})
    ce.entry_id = entry_id
    ce.disabled_by = disabled_by
    ce.runtime_data = runtime_data  # type: ignore[attr-defined]
    return ce


def _install_update_platform(ent_reg: er.EntityRegistry) -> None:
    """Attach HA 2026.12 ``async_update_entity_platform`` semantics onto the test stub."""

    def async_update_entity_platform(
        entity_id: str,
        new_platform: str,
        *,
        new_config_entry_id: str | None = None,
        new_unique_id: str | None = None,
        new_device_id: str | None = None,
    ) -> er.RegistryEntry:
        entry = ent_reg.entities[entity_id]
        if new_unique_id is not None and new_unique_id != entry.unique_id:
            if ent_reg.async_get_entity_id(entry.domain, new_platform, new_unique_id) is not None:
                raise ValueError("unique id taken")
            entry.unique_id = new_unique_id
        entry.platform = new_platform
        if new_config_entry_id is not None:
            entry.config_entry_id = new_config_entry_id
        if new_device_id is not None:
            entry.device_id = new_device_id
        return entry

    ent_reg.async_update_entity_platform = async_update_entity_platform  # type: ignore[attr-defined]


def test_display_invert_and_effective_platform() -> None:
    assert disp.OPTIONAL_DEFAULTS["switch"] == {"expose_as_light": False, "invert": False}
    assert disp.normalize_one("switch", {"expose_as_light": True, "invert": True}) == {
        "expose_as_light": True,
        "invert": True,
    }
    assert disp.normalize_one("switch", {"invert": False}) == {}
    with pytest.raises(disp.DisplayError):
        disp.normalize_one("switch", {"invert": "nope"})

    sw_desc = EntityDesc(
        platform=Platform.SWITCH,
        key="switch_2_1",
        name="Wall Switch",
        siid=2,
        props={"on": PropRef(2, 1)},
    )
    assert effective_platform(sw_desc) == "switch"
    sw_desc.options["expose_as_light"] = True
    assert effective_platform(sw_desc) == "light"


@pytest.mark.asyncio
async def test_unihome_light_value_role_invert_and_restore() -> None:
    writes: list[tuple[str, dict[tuple[int, int], Any]]] = []
    values: dict[tuple[int, int], Any] = {}

    class _Rt:
        manager = None

        def value(self, _did: str, siid: int, piid: int) -> Any:
            return values.get((siid, piid))

        def available(self, _did: str) -> bool:
            return True

        def device_info(self, info: DeviceInfo) -> dict[str, Any]:
            return {"identifiers": {(DOMAIN, info.did)}, "name": info.name}

        def subscribe(self, _did: str, _cb: Any):
            return lambda: None

        async def async_set(self, did: str, mapping: dict[tuple[int, int], Any]) -> None:
            writes.append((did, dict(mapping)))
            values.update(mapping)

    info = DeviceInfo(did="did1", model="lumi.switch.b2", name="Hall Switch")
    desc = EntityDesc(
        platform=Platform.SWITCH,
        key="switch_2_1",
        name="Hall Light",
        siid=2,
        props={"value": PropRef(2, 1)},
        options={"expose_as_light": True, "invert": True},
    )
    light = UniHomeLight(_Rt(), info, desc)

    # RestoreEntity restores last state before first poll
    async def _fake_last_state():
        return SimpleNamespace(state="on")

    light.async_get_last_state = _fake_last_state  # type: ignore[method-assign]
    await light.async_added_to_hass()
    assert light.is_on is True

    # Invert=True writes False for turn_on and True for turn_off, and flips is_on
    await light.async_turn_off()
    assert writes[-1] == ("did1", {(2, 1): True})
    assert light.is_on is False

    await light.async_turn_on()
    assert writes[-1] == ("did1", {(2, 1): False})
    assert light.is_on is True


@pytest.mark.asyncio
async def test_curator_recommends_native_expose_as_light(hass: Any, harness: Any) -> None:
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    d = dev_reg.async_get_or_create(identifiers={(DOMAIN, "strip1")}, name="客厅灯带")
    ent_reg.async_get_or_create("switch", DOMAIN, "strip1_switch_2_1", suggested_object_id="lr_strip", device_id=d.id)

    plan = await async_curate_plan(hass, "homekit")
    assert any(
        w["entity_id"] == "switch.lr_strip"
        for w in plan["switch_as_x_warnings"]
    )
    rec = next(r for r in plan["items"] if r["entity_id"] == "switch.lr_strip")
    assert "expose_as_light" in rec["advisory"]


@pytest.mark.asyncio
async def test_switch_as_x_scan_dry_run_duplicates_and_migrate(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)  # type: ignore[attr-defined]
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))  # type: ignore[attr-defined]

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    _install_update_platform(ent_reg)

    rebuilt: list[str] = []
    synced: list[str] = []
    hap_refreshed: list[bool] = []

    async def _rebuild(did: str) -> int:
        rebuilt.append(did)
        return 1

    smartcore = SimpleNamespace(
        sync_all_to_switchboard=lambda origin="ha": synced.append(origin) or [],
        _hap=SimpleNamespace(_running=True, async_refresh_devices=lambda: asyncio.sleep(0, result=hap_refreshed.append(True))),
        _matter=None,
    )
    uh_rt = SimpleNamespace(_rebuild_entities=_rebuild, attached_smartcore=smartcore)
    uh_entry = _make_entry(
        "uh_main",
        DOMAIN,
        "UniHome",
        options={
            "light_groups": {
                "living": {
                    "id": "living",
                    "name": "Living Lights",
                    "entities": ["switch.hall_raw_1", "light.other"],
                    "member_did_map": {"switch.hall_raw_1": "did_hall"},
                }
            }
        },
        runtime_data=uh_rt,
    )
    hass.config_entries.entries[uh_entry.entry_id] = uh_entry  # type: ignore[attr-defined]

    d_hall = dev_reg.async_get_or_create(identifiers={(DOMAIN, "did_hall")}, name="Hall Switch")
    src_sw = ent_reg.async_get_or_create(
        "switch",
        DOMAIN,
        "did_hall_switch_2_1",
        suggested_object_id="hall_raw_1",
        config_entry=uh_entry,
        device_id=d_hall.id,
    )

    # Two active split-brain switch_as_x entries for switch.hall_raw_1 + one disabled duplicate
    sax_a = _make_entry(
        "sax_a",
        "switch_as_x",
        "Hall Lamp A",
        options={"entity_id": src_sw.entity_id, "target_domain": "light", "invert": True},
    )
    sax_b = _make_entry(
        "sax_b",
        "switch_as_x",
        "Hall Lamp B",
        options={"entity_id": src_sw.entity_id, "target_domain": "light"},
    )
    sax_dis = _make_entry(
        "sax_dis",
        "switch_as_x",
        "Hall Lamp Disabled",
        disabled_by="user",
        options={"entity_id": src_sw.entity_id, "target_domain": "light"},
    )
    # Non-light switch_as_x should be skipped
    sax_cover = _make_entry(
        "sax_cover",
        "switch_as_x",
        "Cover",
        options={"entity_id": src_sw.entity_id, "target_domain": "cover"},
    )
    for ce in (sax_a, sax_b, sax_dis, sax_cover):
        hass.config_entries.entries[ce.entry_id] = ce  # type: ignore[attr-defined]

    ent_a = ent_reg.async_get_or_create(
        "light", "switch_as_x", "sax_a_uid", suggested_object_id="hall_lamp", config_entry=sax_a
    )
    ent_reg.async_update_entity(ent_a.entity_id, area_id="living", labels={"ceiling"}, aliases={"Hall Lamp"})
    ent_reg.async_update_entity_options(ent_a.entity_id, "switch_as_x", {"entity_id": src_sw.entity_id})

    ent_reg.async_get_or_create(
        "light", "switch_as_x", "sax_b_uid", suggested_object_id="hall_lamp_dup", config_entry=sax_b
    )
    ent_reg.async_get_or_create(
        "light",
        "switch_as_x",
        "sax_dis_uid",
        suggested_object_id="hall_lamp_old",
        config_entry=sax_dis,
        disabled_by=er.RegistryEntryDisabler.USER,
    )

    # 1. Scan detects ambiguous active split-brain and light_group rewrite
    scan = await async_scan_switch_as_x(hass, uh_entry)
    assert scan["counts"]["unihome_candidates"] == 3
    assert scan["counts"]["ambiguous_active_duplicates"] == 1
    assert any(d["kind"] == "active_split_brain" for d in scan["ambiguous_duplicates"])

    # 2. Migrate refuses ambiguous active split-brain without keep_canonical_map (and creates no backup)
    refused = await async_migrate_switch_as_x(hass, uh_entry, apply_changes=True)
    assert refused["ok"] is False
    assert refused["error"] == "ambiguous_active_duplicate"
    assert not (tmp_path / ".storage" / "unihome_backups").exists()

    # 3. Dry run with keep_canonical_map plans cleanly without mutating
    dry = await async_migrate_switch_as_x(
        hass,
        uh_entry,
        keep_canonical_map={src_sw.entity_id: "sax_a"},
        apply_changes=False,
    )
    assert dry["ok"] is True and dry["dry_run"] is True
    assert len(dry["plan"]["migrate"]) == 1
    assert dry["plan"]["migrate"][0]["sax_entry_id"] == "sax_a"
    assert len(dry["plan"]["remove_duplicates"]) == 2
    assert dry["plan"]["light_group_rewrites"][0]["to"] == "light.hall_lamp"
    assert not (tmp_path / ".storage" / "unihome_backups").exists()

    # 4. Apply with keep_canonical_map performs safe in-place transfer, backup, cleanup, & refresh
    res = await async_migrate_switch_as_x(
        hass,
        uh_entry,
        keep_canonical_map={src_sw.entity_id: "sax_a"},
        apply_changes=True,
    )
    assert res["ok"] is True and res["applied"] is True
    assert len(res["migrated"]) == 1
    assert len(res["removed_duplicates"]) == 2
    assert res["rebuilt_dids"] == ["did_hall"]
    assert res["smartcore_refreshed"] is True
    assert synced == ["ha"] and hap_refreshed == [True]

    # Backups written under .storage/unihome_backups/
    bkp_files = res["backup"]["files"]
    assert Path(bkp_files["core.config_entries"]).is_file()
    assert Path(bkp_files["core.entity_registry"]).is_file()
    assert json.loads(Path(bkp_files["core.entity_registry"]).read_text())["data"]["entities"]

    # Entity transferred in-place preserving entity_id & metadata, switch_as_x options cleared
    migrated_ent = ent_reg.async_get("light.hall_lamp")
    assert migrated_ent is not None
    assert migrated_ent.platform == DOMAIN
    assert migrated_ent.unique_id == "did_hall_switch_2_1"
    assert migrated_ent.config_entry_id == uh_entry.entry_id
    assert migrated_ent.device_id == d_hall.id
    assert migrated_ent.area_id == "living"
    assert migrated_ent.labels == {"ceiling"}
    assert "switch_as_x" not in migrated_ent.options

    # Duplicate sax entries & wrapper entities removed
    assert "sax_a" not in hass.config_entries.entries
    assert "sax_b" not in hass.config_entries.entries
    assert "sax_dis" not in hass.config_entries.entries
    assert ent_reg.async_get("light.hall_lamp_dup") is None

    # Display & light_groups updated
    assert uh_entry.options["display"]["did_hall_switch_2_1"] == {
        "expose_as_light": True,
        "invert": True,
    }
    assert uh_entry.options["light_groups"]["living"]["entities"] == ["light.hall_lamp", "light.other"]
    assert uh_entry.options["light_groups"]["living"]["member_did_map"] == {"light.hall_lamp": "did_hall"}
