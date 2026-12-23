# ruff: noqa: E402, F401, F811, F821, F822
"""Comprehensive tests for UniHome Migration & Rollback Assistant ("切换助理")."""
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


import json
import shutil
import subprocess
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.unihome import migration
from custom_components.unihome.migration import (
    MigrationIntegrityError,
    async_apply_migration,
    async_create_backup,
    async_restore_backup,
    async_scan_migration,
    delete_backup,
    export_backup,
    import_backup,
    list_backups,
)
from unihome.cli import main as cli
_load_split_part('_test_migration_part_1', globals())
_load_split_part('_test_migration_part_2', globals())


def _run_migration_view(script: str, ok_marker: str) -> None:
    """Run ``script`` as an ES module in node with MIGRATION_VIEW_PATH set; it must print ``ok_marker``."""
    import os
    r = subprocess.run(
        ["node", "--input-type=module"],
        input=script,
        env={**os.environ, "MIGRATION_VIEW_PATH": str(FE_DIR / "migration-view.js")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert ok_marker in r.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_migration_view_js_renders_and_handles_actions():
    script = """
import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.env.MIGRATION_VIEW_PATH).href);
const icon = (n) => `<svg data-icon="${n}"></svg>`;
const esc = (v) => String(v ?? "");
for (const lang of ["zh", "en"]) {
  const emptyHtml = mod.render({ data: null, busy: new Set(), esc, icon, lang, draft: {} });
  if (emptyHtml.includes("undefined") || emptyHtml.includes("NaN") || emptyHtml.includes("[object ")) {
    throw new Error("bad empty render: " + lang);
  }
  const fullHtml = mod.render({
    data: {
      plan: {
        counts: { matched_devices: 1, source_devices: 1, matched_entities: 1, cross_domain: 1, references_preserved: 1, references_total: 2, references_warn: 1 },
        by_source: { xiaomi_home: { devices: 1, matched_devices: 1, entities: 2, exact_matches: 1, cross_domain: 1, unmatched: 0 } },
        matches: [{ source_entity_id: "light.a", target_entity_id: "light.1001_light_2", match_reason: "exact_siid_service", source_platform: "xiaomi_home" }],
        cross_domain: [{ source_entity_id: "switch.b", target_entity_id: "light.1001_light_3", source_domain: "switch", target_domain: "light" }],
        references: [{ entity_id: "light.a", status: "preserved", locations: [{ file: "automations.yaml", count: 1 }] }],
      },
      backups: [{ backup_id: "mig_1", created_at: "2026-12-03T00:00:00Z", entity_count: 2, sha256: "abcdef1234567890", valid: true, tag: "t1" }],
    },
    busy: new Set(),
    esc,
    icon,
    lang,
    draft: {},
  });
  if (!fullHtml.includes("light.a") || !fullHtml.includes("mig_1") || fullHtml.includes("undefined") || fullHtml.includes("NaN")) {
    throw new Error("bad full render: " + lang);
  }
}
const calls = [];
const panel = {
  _s: { lazyDraft: {} },
  _busy: new Set(),
  t: { saved: "saved" },
  _render() {},
  _toast() {},
  async _ws(type, payload) { calls.push([type, payload]); return type.endsWith("backups") ? [] : { ok: true }; },
};
await mod.handleAction({ fn: "scan", ds: {}, panel, WS: {} });
await mod.handleAction({ fn: "dry_run", ds: {}, panel, WS: {} });
await mod.handleAction({ fn: "apply", ds: {}, panel, WS: {} });
await mod.handleAction({ fn: "restore", ds: { id: "mig_1" }, panel, WS: {} });
if (calls.length < 5) throw new Error("expected ws calls");
console.log("migration_view_ok");
"""
    _run_migration_view(script, "migration_view_ok")


def test_migration_constants_present():
    assert set(migration.SUPPORTED_SOURCES) == {
        "xiaomi_home",
        "xiaomi_miot",
        "xiaomi_miio",
        "xiaomi_ble",
        "aqara_gateway",
        "xiaomi_gateway3",
    }


async def _setup_single_lamp_for_regression(hass, *, with_reg_ids: bool = False):
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    xh_entry = _add_entry(hass, "xiaomi_home", "Xiaomi Home", "xh_1")
    uh_entry = _add_entry(hass, "unihome", "UniHome", "unihome")

    d_xh = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "u1_1001")},
        config_entry_id=xh_entry.entry_id,
        name="Study Lamp",
        model="yeelink.light.lamp1",
    )
    d_uh = dev_reg.async_get_or_create(
        identifiers={("unihome", "1001")},
        config_entry_id=uh_entry.entry_id,
        name="Desk Lamp",
        model="yeelink.light.lamp1",
    )
    e_xh = ent_reg.async_get_or_create(
        "light", "xiaomi_home", "xiaomi_home.light_1001_s_2",
        config_entry=xh_entry, suggested_object_id="study_lamp", device_id=d_xh.id,
    )
    ent_reg.async_update_entity(
        e_xh.entity_id,
        name="Custom Study Lamp",
        aliases=[er.COMPUTED_NAME, "Desk"],
        labels={"fav"},
    )
    ent_reg.async_update_entity_options(e_xh.entity_id, "recorder", {"include": True})

    e_uh = ent_reg.async_get_or_create(
        "light", "unihome", "1001_light_2",
        config_entry=uh_entry, suggested_object_id="1001_light_2", device_id=d_uh.id,
    )
    if with_reg_ids:
        e_xh.id = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
        e_uh.id = "0f9e8d7c6b5a49382716152433425160"
    return {
        "xh_entry": xh_entry,
        "uh_entry": uh_entry,
        "d_xh": d_xh,
        "d_uh": d_uh,
        "e_xh": e_xh,
        "e_uh": e_uh,
    }


async def test_reapply_same_plan_is_idempotent_and_never_disables_unihome(hass, tmp_path):
    await _setup_single_lamp_for_regression(hass, with_reg_ids=True)
    ent_reg = er.async_get(hass)

    plan = await async_scan_migration(hass)
    m = plan["matches"][0]
    assert m["source_unique_id"] == "xiaomi_home.light_1001_s_2"
    assert m["source_registry_id"] == "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    assert m["target_unique_id"] == "1001_light_2"
    assert m["target_registry_id"] == "0f9e8d7c6b5a49382716152433425160"
    assert set(m["sources"]) == set(migration.SUPPORTED_SOURCES)

    res1 = await async_apply_migration(hass, plan, backup=True, disable_source_entries=True)
    assert res1["applied"] is True
    assert len(list_backups(hass)) == 1

    # Re-apply exact same plan: MUST be an idempotent no-op, never disabling UniHome!
    res2 = await async_apply_migration(hass, plan, backup=True, disable_source_entries=True)
    assert res2["applied"] is False
    assert res2["already_migrated"] is True
    assert res2["already_migrated_count"] == 1
    assert len(list_backups(hass)) == 1  # zero side effects

    uh_live = ent_reg.async_get("light.study_lamp")
    assert uh_live is not None
    assert uh_live.platform == "unihome"
    assert uh_live.unique_id == "1001_light_2"
    assert uh_live.disabled_by is None

    xh_parked = ent_reg.async_get("light.study_lamp_migrated_backup")
    assert xh_parked is not None
    assert xh_parked.platform == "xiaomi_home"
    assert xh_parked.disabled_by == "user"

    # Offline CLI idempotent re-apply
    ha_dir = tmp_path / "ha_offline"
    _build_offline_ha_config(ha_dir)
    from unihome.cli.migrate_cmd import offline_apply_migration, offline_scan

    off_plan = offline_scan(ha_dir)
    off1 = offline_apply_migration(ha_dir, off_plan, backup=True, disable_source_entries=True)
    assert off1["applied"] is True
    off2 = offline_apply_migration(ha_dir, off_plan, backup=True, disable_source_entries=True)
    assert off2["applied"] is False
    assert off2["already_migrated"] is True
    assert off2["already_migrated_count"] == 1
    ent_doc = json.loads((ha_dir / ".storage" / "core.entity_registry").read_text(encoding="utf-8"))
    by_uid = {e["unique_id"]: e for e in ent_doc["data"]["entities"]}
    assert by_uid["1001_light_2"]["entity_id"] == "light.study_lamp"
    assert by_uid["1001_light_2"]["disabled_by"] is None


async def test_stale_plan_error_on_sources_or_identity_mismatch(hass, tmp_path):
    ctx = await _setup_single_lamp_for_regression(hass, with_reg_ids=True)
    plan = await async_scan_migration(hass)

    assert migration.MigrationStalePlanError.code == "stale_plan"

    # Mismatched sources arg
    with pytest.raises(migration.MigrationStalePlanError):
        await async_apply_migration(hass, plan, sources=["xiaomi_miot"])

    # Registry id mismatch
    ctx["e_xh"].id = "ffffffffffffffffffffffffffffffff"
    with pytest.raises(migration.MigrationStalePlanError):
        await async_apply_migration(hass, plan)

    # Offline stale plan check
    ha_dir = tmp_path / "ha_offline_stale"
    _build_offline_ha_config(ha_dir)
    from unihome.cli.migrate_cmd import MigrationStalePlanError, offline_apply_migration, offline_scan

    off_plan = offline_scan(ha_dir)
    with pytest.raises(MigrationStalePlanError):
        offline_apply_migration(ha_dir, off_plan, sources=["xiaomi_miot"])


async def test_apply_conflict_leaves_third_party_entity_untouched(hass):
    ctx = await _setup_single_lamp_for_regression(hass)
    ent_reg = er.async_get(hass)
    hue_entry = _add_entry(hass, "hue", "Philips Hue", "hue_1")

    plan = await async_scan_migration(hass)

    # Move source entity aside and let third-party Hue take light.study_lamp
    ent_reg.async_update_entity(ctx["e_xh"].entity_id, new_entity_id="light.study_lamp_old")
    hue_ent = ent_reg.async_get_or_create(
        "light", "hue", "hue_lamp_1", config_entry=hue_entry, suggested_object_id="study_lamp",
    )
    ent_reg.async_update_entity(
        hue_ent.entity_id, name="Hue Study", aliases=["Hue Alias"], labels={"hue_lbl"},
    )
    ent_reg.async_update_entity_options(hue_ent.entity_id, "hue", {"keep": True})

    res = await async_apply_migration(hass, plan, backup=False)
    assert res["applied"] is False
    assert len(res["conflicts"]) == 1
    c = res["conflicts"][0]
    assert c["reason"] == "occupied_by_third_party"
    assert c["entity_id"] == "light.study_lamp"
    assert c["occupant_platform"] == "hue"
    assert c["occupant_unique_id"] == "hue_lamp_1"

    hue_after = ent_reg.async_get("light.study_lamp")
    assert hue_after is not None
    assert hue_after.platform == "hue"
    assert hue_after.name == "Hue Study"
    assert hue_after.disabled_by is None
    assert hue_after.aliases == ["Hue Alias"]
    assert hue_after.labels == {"hue_lbl"}
    assert hue_after.options == {"hue": {"keep": True}}


async def test_restore_conflict_leaves_third_party_entity_untouched(hass, tmp_path):
    # Multi-entity scenario: study_lamp conflicts with hue, kettle_plug restores cleanly -> partial=True
    await _populate_full_ha_scenario(hass)
    ent_reg = er.async_get(hass)
    hue_entry = _add_entry(hass, "hue", "Philips Hue", "hue_1")

    plan = await async_scan_migration(hass)
    res = await async_apply_migration(hass, plan, backup=True)
    bid = res["backup_id"]

    # Remove UniHome entity from light.study_lamp and replace with third-party Hue
    ent_reg.async_remove("light.study_lamp")
    hue_ent = ent_reg.async_get_or_create(
        "light", "hue", "hue_lamp_99", config_entry=hue_entry, suggested_object_id="study_lamp",
    )
    ent_reg.async_update_entity(
        hue_ent.entity_id, name="Hue Untouched", aliases=["KeepMe"], labels={"hue"},
    )
    ent_reg.async_update_entity_options(hue_ent.entity_id, "hue", {"scene": "warm"})

    rb = await async_restore_backup(hass, bid)
    assert rb["restored"] is False
    assert rb["partial"] is True
    assert "switch.kettle_plug" in rb["restored_entities"]
    assert len(rb["conflicts"]) == 1
    assert rb["conflicts"][0]["entity_id"] == "light.study_lamp"
    assert rb["conflicts"][0]["occupant_platform"] == "hue"

    hue_after = ent_reg.async_get("light.study_lamp")
    assert hue_after is not None
    assert hue_after.platform == "hue"
    assert hue_after.unique_id == "hue_lamp_99"
    assert hue_after.name == "Hue Untouched"
    assert hue_after.disabled_by is None
    assert hue_after.aliases == ["KeepMe"]
    assert hue_after.labels == {"hue"}
    assert hue_after.options == {"hue": {"scene": "warm"}}

    # Source xiaomi_home entity remains parked rather than clobbering hue
    xh_parked = ent_reg.async_get("light.study_lamp_migrated_backup")
    assert xh_parked is not None and xh_parked.platform == "xiaomi_home"

    # Offline CLI restore conflict
    ha_dir = tmp_path / "ha_offline_restore_conflict"
    _build_offline_ha_config(ha_dir)
    from unihome.cli.migrate_cmd import offline_apply_migration, offline_restore_backup

    off_res = offline_apply_migration(ha_dir, backup=True)
    off_bid = off_res["backup_id"]
    ent_path = ha_dir / ".storage" / "core.entity_registry"
    ent_doc = json.loads(ent_path.read_text(encoding="utf-8"))
    ent_doc["data"]["entities"] = [
        e for e in ent_doc["data"]["entities"] if e["unique_id"] != "1001_light_2"
    ]
    ent_doc["data"]["entities"].append({
        "entity_id": "light.study_lamp",
        "unique_id": "hue_lamp_off",
        "platform": "hue",
        "name": "Hue Offline",
        "aliases": ["HueA"],
        "labels": ["hl"],
        "disabled_by": None,
        "hidden_by": None,
        "options": {"hue": {"v": 1}},
    })
    ent_path.write_text(json.dumps(ent_doc), encoding="utf-8")

    off_rb = offline_restore_backup(ha_dir, off_bid)
    assert off_rb["restored"] is False
    assert len(off_rb["conflicts"]) == 1
    ent_after = json.loads(ent_path.read_text(encoding="utf-8"))
    hue_rows = [e for e in ent_after["data"]["entities"] if e["unique_id"] == "hue_lamp_off"]
    assert len(hue_rows) == 1
    assert hue_rows[0]["entity_id"] == "light.study_lamp"
    assert hue_rows[0]["name"] == "Hue Offline"
    assert hue_rows[0]["options"] == {"hue": {"v": 1}}


async def test_reference_scanner_split_yaml_ids_security_and_dynamic_options(hass, tmp_path):
    ctx = await _setup_single_lamp_for_regression(hass, with_reg_ids=True)
    cfg_dir = Path(hass.config.path())

    # Outside secret file that must NOT be read via ../ or symlink
    outside = tmp_path / "outside_secret.yaml"
    outside.write_text("- id: leak\n  entity_id: light.study_lamp\n", encoding="utf-8")

    (cfg_dir / "configuration.yaml").write_text(
        "automation manual: !include custom/my_auto.yaml\n"
        "automation dir: !include_dir_merge_list automations/\n"
        "script: !include_dir_named scripts/\n"
        "scene: !include_dir_list scenes/\n"
        "homeassistant:\n"
        "  packages: !include_dir_merge_named packages/\n"
        "bad_escape: !include ../outside_secret.yaml\n"
        "cycle_a: !include cycle_a.yaml\n",
        encoding="utf-8",
    )
    (cfg_dir / "cycle_a.yaml").write_text("next: !include cycle_b.yaml\n", encoding="utf-8")
    (cfg_dir / "cycle_b.yaml").write_text("back: !include cycle_a.yaml\n", encoding="utf-8")

    (cfg_dir / "custom").mkdir()
    (cfg_dir / "custom" / "my_auto.yaml").write_text(
        f"- alias: RegIdRef\n  action:\n    - target:\n        entity_id: {ctx['e_xh'].id}\n",
        encoding="utf-8",
    )
    (cfg_dir / "automations" / "room").mkdir(parents=True)
    (cfg_dir / "automations" / "room" / "lamp.yaml").write_text(
        f"- alias: DevIdRef\n  trigger:\n    - platform: device\n      device_id: {ctx['d_xh'].id}\n",
        encoding="utf-8",
    )
    (cfg_dir / "scripts" / "sub").mkdir(parents=True)
    (cfg_dir / "scripts" / "sub" / "night.yaml").write_text(
        "sequence:\n  - service: light.turn_off\n    target:\n      entity_id: light.study_lamp\n",
        encoding="utf-8",
    )
    (cfg_dir / "scenes").mkdir()
    (cfg_dir / "scenes" / "relax.yaml").write_text(
        "entities:\n  light.study_lamp: 'on'\n", encoding="utf-8",
    )
    (cfg_dir / "packages").mkdir()
    (cfg_dir / "packages" / "lighting.yaml").write_text(
        "automation:\n  - trigger:\n      - platform: state\n        entity_id: light.study_lamp\n",
        encoding="utf-8",
    )
    # Symlink escaping config_dir
    escape_link = cfg_dir / "automations" / "escape_link.yaml"
    escape_link.symlink_to(outside)

    plan = await async_scan_migration(hass)
    unscanned_files = {u["file"] for u in plan.get("unscanned", [])}
    assert any("outside_secret.yaml" in f for f in unscanned_files)
    assert any("escape_link.yaml" in f for f in unscanned_files)

    refs = plan["references"]
    # Text entity_id from scripts/sub/night.yaml, scenes/relax.yaml, packages/lighting.yaml (NOT outside_secret.yaml!)
    eid_refs = [r for r in refs if r.get("ref_type") == "entity_id" and r.get("entity_id") == "light.study_lamp"]
    assert len(eid_refs) == 1
    eid_files = {loc["file"] for loc in eid_refs[0]["locations"]}
    assert "scripts/sub/night.yaml" in eid_files
    assert "scenes/relax.yaml" in eid_files
    assert "packages/lighting.yaml" in eid_files
    assert not any("outside_secret" in f for f in eid_files)
    assert eid_refs[0]["category"] == "preserved"

    # 32-hex entity registry id ref -> needs_manual_update
    reg_refs = [r for r in refs if r.get("ref_type") == "entity_registry_id"]
    assert len(reg_refs) == 1
    assert reg_refs[0]["category"] == "needs_manual_update"

    # Matched source device_id ref -> needs_manual_update
    dev_refs = [r for r in refs if r.get("ref_type") == "device_id"]
    assert len(dev_refs) == 1
    assert dev_refs[0]["device_id"] == ctx["d_xh"].id
    assert dev_refs[0]["category"] == "needs_manual_update"

    # Dry-run with rename_entity_ids=False moves text entity_id ref to needs_manual_update
    dry_no_rename = await async_apply_migration(hass, plan, dry_run=True, rename_entity_ids=False)
    dry_eid_ref = [
        r for r in dry_no_rename["references"]
        if r.get("ref_type") == "entity_id" and r.get("entity_id") == "light.study_lamp"
    ][0]
    assert dry_eid_ref["category"] == "needs_manual_update"
    assert len(dry_no_rename["needs_manual_update"]) == 3
    assert len(dry_no_rename["preserved"]) == 0


async def test_async_migration_nonblocking_event_loop(hass, monkeypatch):
    import asyncio
    import time

    from unihome.cli import migrate_cmd

    await _setup_single_lamp_for_regression(hass)
    orig_assemble = migrate_cmd.assemble_migration_plan
    orig_save = migrate_cmd.save_backup_file
    orig_load = migrate_cmd.load_backup_file

    def slow_assemble(*args, **kwargs):
        time.sleep(0.08)
        return orig_assemble(*args, **kwargs)

    def slow_save(*args, **kwargs):
        time.sleep(0.08)
        return orig_save(*args, **kwargs)

    def slow_load(*args, **kwargs):
        time.sleep(0.08)
        return orig_load(*args, **kwargs)

    monkeypatch.setattr(migration, "assemble_migration_plan", slow_assemble)
    monkeypatch.setattr(migration, "save_backup_file", slow_save)
    monkeypatch.setattr(migration, "load_backup_file", slow_load)

    ticks = 0
    stop = asyncio.Event()

    async def ticker():
        nonlocal ticks
        while not stop.is_set():
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(ticker())
    try:
        plan = await async_scan_migration(hass)
        bkp = await async_create_backup(hass, plan)
        await async_restore_backup(hass, bkp["backup_id"])
    finally:
        stop.set()
        await task

    # With ~0.24s total blocking I/O on executor, ticker must have run many times (>= 5)
    assert ticks >= 5, f"Event loop was blocked during migration I/O (ticks={ticks})"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_migration_view_js_stale_plan_hygiene_and_dynamic_categories():
    script = """
import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.env.MIGRATION_VIEW_PATH).href);
const icon = (n) => `<svg data-icon="${n}"></svg>`;
const esc = (v) => String(v ?? "");

// 1. Dynamic option preview: rename_entity_ids=false shifts preserved entity_id ref into needs_manual_update
const plan = {
  sources: ["xiaomi_home"],
  counts: { matched_devices: 1, source_devices: 1, matched_entities: 1, cross_domain: 0, references_preserved: 1, references_total: 2, references_warn: 1 },
  by_source: { xiaomi_home: { devices: 1, matched_devices: 1, entities: 1, exact_matches: 1, cross_domain: 0, unmatched: 0 } },
  matches: [{ source_entity_id: "light.a", target_entity_id: "light.1001_light_2", match_reason: "exact_siid_service", source_platform: "xiaomi_home" }],
  cross_domain: [],
  references: [
    { entity_id: "light.a", ref_type: "entity_id", status: "preserved", category: "preserved", locations: [{ file: "automations.yaml", count: 1 }] },
    { device_id: "dev_xh_1", ref_type: "device_id", status: "rename_warning", category: "needs_manual_update", locations: [{ file: "automations.yaml", count: 1 }] },
  ],
  unscanned: [{ file: "../secret.yaml", reason: "outside_config_dir" }],
};
const htmlRenameOn = mod.render({
  data: { plan, backups: [], last_apply: { applied: false, already_migrated: true, already_migrated_count: 1, conflicts: [{ entity_id: "light.c", reason: "occupied_by_third_party", occupant_platform: "hue" }] } },
  busy: new Set(), esc, icon, lang: "en", draft: { rename_entity_ids: true },
});
const htmlRenameOff = mod.render({
  data: { plan, backups: [] },
  busy: new Set(), esc, icon, lang: "en", draft: { rename_entity_ids: false },
});
if (!htmlRenameOn.includes("1/2") || !htmlRenameOff.includes("0/2")) {
  throw new Error("Dynamic reference count did not update with rename_entity_ids");
}
if (!htmlRenameOn.includes("../secret.yaml") || !htmlRenameOn.includes("light.c") || !htmlRenameOn.includes("hue")) {
  throw new Error("unscanned or conflicts not rendered");
}
if (htmlRenameOn.includes("undefined") || htmlRenameOn.includes("NaN") || htmlRenameOn.includes("[object ")) {
  throw new Error("bad render output");
}

// 2. Stale plan cleared on src_toggle / src_all and auto-rescanned on apply / restore
const calls = [];
const panel = {
  _s: {
    lazyDraft: { migration: {} },
    migration: { plan: { sources: ["xiaomi_home"] }, dry_run: { dry_run: true }, backups: [] },
  },
  _busy: new Set(),
  t: { saved: "saved" },
  _render() {},
  _toast() {},
  async _ws(type, payload) {
    calls.push([type, payload]);
    if (type.endsWith("scan")) return { sources: payload?.sources || ["xiaomi_home", "xiaomi_miot"], counts: {}, by_source: {} };
    if (type.endsWith("backups")) return [];
    return { applied: true };
  },
};
await mod.handleAction({ fn: "src_toggle", ds: { src: "xiaomi_home" }, panel, WS: {} });
if (panel._s.migration.plan !== null || panel._s.migration.dry_run !== null) {
  throw new Error("src_toggle must clear cur.plan and cur.dry_run");
}
await mod.handleAction({ fn: "scan", ds: {}, panel, WS: {} });
panel._s.migration.dry_run = { dry_run: true };
await mod.handleAction({ fn: "src_all", ds: {}, panel, WS: {} });
if (panel._s.migration.plan !== null || panel._s.migration.dry_run !== null) {
  throw new Error("src_all must clear cur.plan and cur.dry_run");
}
await mod.handleAction({ fn: "scan", ds: {}, panel, WS: {} });
calls.length = 0;
await mod.handleAction({ fn: "apply", ds: {}, panel, WS: {} });
if (!calls.some(([t]) => t === "unihome/migration_scan")) {
  throw new Error("apply must auto re-scan");
}
calls.length = 0;
await mod.handleAction({ fn: "restore", ds: { id: "mig_1" }, panel, WS: {} });
if (!calls.some(([t]) => t === "unihome/migration_scan")) {
  throw new Error("restore must auto re-scan");
}
console.log("hygiene_ok");
"""
    _run_migration_view(script, "hygiene_ok")


def test_snapshot_handles_mapping_proxy_entity_options(hass):
    from types import MappingProxyType
    from homeassistant.helpers import entity_registry as er
    from custom_components.unihome.migration import _snapshot_hass_state

    reg = er.async_get(hass)
    ent = reg.async_get_or_create("sensor", "xiaomi_home", "uid_proxy_1")
    ent.options = MappingProxyType({"sensor": MappingProxyType({"precision": 2})})
    snap = _snapshot_hass_state(hass, sources=("xiaomi_home",))
    got = snap["all_entities_by_id"][ent.entity_id]
    assert got.options == {"sensor": {"precision": 2}}
