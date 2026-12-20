"""Regression tests for UniHome audit slice S6_mig_esp ([16, 53, 66, 75, 118, 119, 206])."""
from __future__ import annotations

import asyncio
import enum
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.components import button as ha_button
from homeassistant.components import climate as ha_climate
from homeassistant.components import cover as ha_cover
from homeassistant.components import lock as ha_lock
from homeassistant.components import number as ha_number
from homeassistant.components import switch as ha_switch
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.unihome.bridges.esphome import (
    EspHomeHaBridge,
    UniHomeEspButton,
    UniHomeEspClimate,
    UniHomeEspCover,
    UniHomeEspLock,
    UniHomeEspNumber,
    UniHomeEspSensor,
    UniHomeEspSwitch,
    _copy_missing_metadata,
    _rebind_entity_id_clean,
    _snapshot_entry_metadata,
)
from custom_components.unihome.const import DOMAIN
from custom_components.unihome.migration import (
    _snapshot_hass_state,
    async_apply_migration,
    async_restore_backup,
    async_scan_migration,
)
from custom_components.unihome.migration.switch_as_x import (
    _write_storage_backups,
    async_migrate_switch_as_x,
)
from unihome.cli.migrate_match import DeviceSnapshot, extract_device_keys, match_devices
from unihome.cli.migrate_offline import _reassign_entity_id, offline_apply_migration
from unihome.platforms.esphome import EspHomeManager, EspHomeNodeSpec


class _ComputedNameSentinel:
    def __repr__(self) -> str:
        return "<COMPUTED_NAME>"


def _add_entry(
    hass: HomeAssistant,
    domain: str,
    title: str,
    unique_id: str | None = None,
    *,
    entry_id: str | None = None,
) -> ConfigEntry:
    entry = ConfigEntry(domain=domain, title=title, unique_id=unique_id or domain)
    if entry_id is not None:
        entry.entry_id = entry_id
    entry.state = "loaded"  # type: ignore[attr-defined]
    hass.config_entries.entries[entry.entry_id] = entry
    return entry


def _install_strict_ha_2026_12_registry(monkeypatch: pytest.MonkeyPatch, ent_reg: er.EntityRegistry) -> dict[str, Any]:
    """Enforce real HA 2026.12 EntityRegistry invariants (list aliases, COMPUTED_NAME, own-area check)."""
    computed = _ComputedNameSentinel()
    monkeypatch.setattr(er, "COMPUTED_NAME", computed, raising=False)
    orig_update = ent_reg.async_update_entity
    recorded_aliases: list[tuple[str, Any]] = []

    def strict_update(entity_id: str, **kw: Any) -> er.RegistryEntry:
        entry = ent_reg.entities[entity_id]
        if "aliases" in kw:
            raw_aliases = kw["aliases"]
            if not isinstance(raw_aliases, list):
                raise TypeError(f"RegistryEntry.aliases must be list, got {type(raw_aliases).__name__}")
            # Real HA / Assist indexes entry.aliases[0]
            if raw_aliases:
                _ = raw_aliases[0]
            recorded_aliases.append((entity_id, list(raw_aliases)))
        if "area_id" in kw and kw["area_id"] is not None:
            eff_name = kw["name"] if "name" in kw else entry.name
            if entry.device_id is not None and not eff_name and not entry.original_name:
                raise ValueError("Cannot set area_id on device entity without own name")
        saved_aliases = list(kw["aliases"]) if "aliases" in kw else None
        res = orig_update(entity_id, **kw)
        if saved_aliases is not None:
            res.aliases = saved_aliases  # type: ignore[assignment]
        return res

    monkeypatch.setattr(ent_reg, "async_update_entity", strict_update)
    return {"computed": computed, "recorded_aliases": recorded_aliases}


# ---------------------------------------------------------------------------
# [16] Two-step rename rollback, device area_id guard, deleted ConfigEntry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_s6_16_rename_step2_failure_rolls_back_and_retries_cleanly(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.config_dir = str(tmp_path)  # type: ignore[attr-defined]
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))  # type: ignore[attr-defined]

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    xh_entry = _add_entry(hass, "xiaomi_home", "Xiaomi Home", "xh_16")
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_16")

    d_xh = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "u1_2001")}, config_entry_id=xh_entry.entry_id, name="Lamp"
    )
    d_uh = dev_reg.async_get_or_create(
        identifiers={(DOMAIN, "2001")}, config_entry_id=uh_entry.entry_id, name="Lamp"
    )
    src = ent_reg.async_get_or_create(
        "light", "xiaomi_home", "xiaomi_home.light_2001_s_2",
        config_entry=xh_entry, suggested_object_id="hall_lamp", device_id=d_xh.id,
    )
    ent_reg.async_update_entity(src.entity_id, name="Hall Lamp", area_id="hallway")
    tgt = ent_reg.async_get_or_create(
        "light", DOMAIN, "2001_light_2",
        config_entry=uh_entry, suggested_object_id="2001_light_2", device_id=d_uh.id,
    )

    plan = await async_scan_migration(hass, sources=["xiaomi_home"])
    orig_update = ent_reg.async_update_entity
    fail_once = {"armed": True}

    def flaky_update(entity_id: str, **kw: Any) -> er.RegistryEntry:
        if fail_once["armed"] and entity_id == tgt.entity_id and kw.get("new_entity_id") == "light.hall_lamp":
            fail_once["armed"] = False
            raise RuntimeError("simulated step-2 rename failure")
        return orig_update(entity_id, **kw)

    monkeypatch.setattr(ent_reg, "async_update_entity", flaky_update)
    with pytest.raises(RuntimeError, match="simulated step-2 rename failure"):
        await async_apply_migration(hass, plan, backup=False, sources=["xiaomi_home"])

    # Source entity must be rolled back to its original entity_id and enabled state.
    restored_src = ent_reg.async_get("light.hall_lamp")
    assert restored_src is not None
    assert restored_src.platform == "xiaomi_home"
    assert restored_src.disabled_by is None
    assert ent_reg.async_get("light.2001_light_2") is not None

    # Idempotent retry succeeds completely.
    res = await async_apply_migration(hass, plan, backup=False, sources=["xiaomi_home"])
    assert res["applied"] is True
    assert ent_reg.async_get("light.hall_lamp").platform == DOMAIN


@pytest.mark.asyncio
async def test_s6_16_unnamed_device_entity_skips_area_id_and_restore_skips_deleted_entry(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass.config.config_dir = str(tmp_path)  # type: ignore[attr-defined]
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))  # type: ignore[attr-defined]

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    xh_entry = _add_entry(hass, "xiaomi_home", "Xiaomi Home", "xh_16b")
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_16b")

    d_xh = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "u1_2002")}, config_entry_id=xh_entry.entry_id, name="Plug"
    )
    d_uh = dev_reg.async_get_or_create(
        identifiers={(DOMAIN, "2002")}, config_entry_id=uh_entry.entry_id, name="Plug"
    )
    src = ent_reg.async_get_or_create(
        "switch", "xiaomi_home", "xiaomi_home.switch_2002_s_2",
        config_entry=xh_entry, suggested_object_id="unnamed_plug", device_id=d_xh.id,
    )
    # Source had area_id (and an original_name), while target is bound to device with no own name.
    ent_reg.async_update_entity(src.entity_id, area_id="kitchen")
    ent_reg.async_get_or_create(
        "switch", DOMAIN, "2002_switch_2",
        config_entry=uh_entry, suggested_object_id="2002_switch_2", device_id=d_uh.id,
    )

    _install_strict_ha_2026_12_registry(monkeypatch, ent_reg)

    async def strict_set_disabled_by(entry_id: str, disabled_by: Any) -> None:
        if entry_id not in hass.config_entries.entries:
            raise KeyError(f"UnknownEntry: {entry_id}")
        hass.config_entries.entries[entry_id].disabled_by = disabled_by

    hass.config_entries.async_set_disabled_by = strict_set_disabled_by  # type: ignore[attr-defined]

    plan = await async_scan_migration(hass, sources=["xiaomi_home"])
    res = await async_apply_migration(
        hass, plan, backup=True, disable_source_entries=True, sources=["xiaomi_home"]
    )
    assert res["applied"] is True
    migrated = ent_reg.async_get("switch.unnamed_plug")
    assert migrated is not None and migrated.platform == DOMAIN
    # area_id omitted rather than triggering HA 2026.12 _has_own_area_without_own_name ValueError
    assert migrated.area_id is None

    # Simulate deleted source ConfigEntry before backup restore -> must warn & skip, not raise UnknownEntry.
    hass.config_entries.entries.pop(xh_entry.entry_id)
    with caplog.at_level("WARNING"):
        rb = await async_restore_backup(hass, res["backup_id"])
    assert rb["restored"] is True
    assert xh_entry.entry_id not in rb["restored_config_entries"]
    assert any(xh_entry.entry_id in rec.message for rec in caplog.records)


# ---------------------------------------------------------------------------
# [53] & [206] list aliases, COMPUTED_NAME preservation, real HA 2026.12 checks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_s6_53_206_aliases_list_computed_name_and_esphome_metadata(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.config_dir = str(tmp_path)  # type: ignore[attr-defined]
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))  # type: ignore[attr-defined]

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    strict_info = _install_strict_ha_2026_12_registry(monkeypatch, ent_reg)
    computed = strict_info["computed"]

    xh_entry = _add_entry(hass, "xiaomi_home", "Xiaomi Home", "xh_53")
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_53")

    d_xh = dev_reg.async_get_or_create(
        identifiers={("xiaomi_home", "u1_3001")}, config_entry_id=xh_entry.entry_id, name="Desk Light"
    )
    d_uh = dev_reg.async_get_or_create(
        identifiers={(DOMAIN, "3001")}, config_entry_id=uh_entry.entry_id, name="Desk Light"
    )
    src = ent_reg.async_get_or_create(
        "light", "xiaomi_home", "xiaomi_home.light_3001_s_2",
        config_entry=xh_entry, suggested_object_id="desk_lamp_53", device_id=d_xh.id,
    )
    ent_reg.async_update_entity(
        src.entity_id,
        name="Desk Lamp",
        aliases=[computed, "Study Light", "Study Light"],
    )
    ent_reg.async_get_or_create(
        "light", DOMAIN, "3001_light_2",
        config_entry=uh_entry, suggested_object_id="3001_light_2", device_id=d_uh.id,
    )

    snap = _snapshot_hass_state(hass, sources=["xiaomi_home"])
    src_snap = snap["all_entities_by_id"][src.entity_id]
    # COMPUTED_NAME must NOT be corrupted to str(COMPUTED_NAME) in snapshots
    assert src_snap.aliases == ["Study Light"]

    plan = await async_scan_migration(hass, sources=["xiaomi_home"])
    res = await async_apply_migration(hass, plan, backup=True, sources=["xiaomi_home"])
    assert res["applied"] is True

    migrated = ent_reg.async_get("light.desk_lamp_53")
    assert isinstance(migrated.aliases, list)
    assert migrated.aliases[0] is computed
    assert "Study Light" in migrated.aliases

    rb = await async_restore_backup(hass, res["backup_id"])
    assert rb["restored"] is True
    assert all(isinstance(vals, list) for _eid, vals in strict_info["recorded_aliases"])

    # esphome._copy_missing_metadata and _snapshot_entry_metadata must pass list aliases (never set)
    esphome_updates: list[dict[str, Any]] = []
    src_obj = SimpleNamespace(
        name="Ceiling",
        icon="mdi:lightbulb",
        area_id="bedroom",
        aliases=[computed, "Top Light", "Top Light"],
        labels={"main"},
        original_name="Ceiling",
        config_entry_id="ce_1",
    )
    snap_meta = _snapshot_entry_metadata(src_obj)
    assert isinstance(snap_meta.aliases, list)
    assert snap_meta.aliases == ["Top Light"]

    _copy_missing_metadata(
        lambda eid, **kw: esphome_updates.append({"eid": eid, **kw}),
        "light.ceiling",
        src_obj,
        SimpleNamespace(name=None, icon=None, area_id=None, aliases=[], labels=set()),
    )
    assert len(esphome_updates) == 1
    assert isinstance(esphome_updates[0]["aliases"], list)
    assert esphome_updates[0]["aliases"] == ["Top Light"]

    # [206] esphome enum mapping works both with stub defaults and when HA enums are populated
    class _FakeSwitchDC(enum.StrEnum):
        OUTLET = "outlet"

    class _FakeNumberDC(enum.StrEnum):
        TEMPERATURE = "temperature"

    class _FakeButtonDC(enum.StrEnum):
        RESTART = "restart"

    class _FakeHVACAction(enum.StrEnum):
        HEATING = "heating"

    class _FakeLockFeature(enum.IntFlag):
        OPEN = 1

    monkeypatch.setattr(ha_switch, "SwitchDeviceClass", _FakeSwitchDC, raising=False)
    monkeypatch.setattr(ha_number, "NumberDeviceClass", _FakeNumberDC, raising=False)
    monkeypatch.setattr(ha_button, "ButtonDeviceClass", _FakeButtonDC, raising=False)
    monkeypatch.setattr(ha_climate, "HVACAction", _FakeHVACAction, raising=False)
    monkeypatch.setattr(ha_cover, "ATTR_TILT_POSITION", "tilt_position", raising=False)
    monkeypatch.setattr(ha_lock, "LockEntityFeature", _FakeLockFeature, raising=False)

    mgr = EspHomeManager(persistent=False)
    spec = EspHomeNodeSpec(node_id="n1", name="n1", friendly_name="Node 1", host="127.0.0.1", mac="AA:BB:CC:DD:EE:01")
    mgr.set_specs([spec])
    bridge = EspHomeHaBridge(SimpleNamespace(hass=hass, esphome=mgr, entry=uh_entry))
    sw_ent = UniHomeEspSwitch(bridge, "n1", spec.mac, SimpleNamespace(key=1, name="Relay", device_class="outlet"), "switch")
    num_ent = UniHomeEspNumber(bridge, "n1", spec.mac, SimpleNamespace(key=2, name="Target", device_class="temperature"), "number")
    btn_ent = UniHomeEspButton(bridge, "n1", spec.mac, SimpleNamespace(key=3, name="Reboot", device_class="restart"), "button")
    lock_ent = UniHomeEspLock(bridge, "n1", spec.mac, SimpleNamespace(key=4, name="Door", supports_open=True), "lock")
    clim_ent = UniHomeEspClimate(bridge, "n1", spec.mac, SimpleNamespace(key=5, name="AC", supported_modes=[1]), "climate")
    mgr._nodes["n1"].raw_states[5] = SimpleNamespace(mode=1, action=3, missing_state=False)
    cov_calls: list[Any] = []
    mgr.send_cover = lambda nid, key, **kw: asyncio.sleep(0, result=cov_calls.append(kw))  # type: ignore[method-assign]
    cov_ent = UniHomeEspCover(bridge, "n1", spec.mac, SimpleNamespace(key=6, name="Blind", supports_tilt=False), "cover")
    await cov_ent.async_set_cover_tilt_position(tilt_position=45)

    assert sw_ent._attr_device_class == _FakeSwitchDC.OUTLET
    assert num_ent._attr_device_class == _FakeNumberDC.TEMPERATURE
    assert btn_ent._attr_device_class == _FakeButtonDC.RESTART
    assert lock_ent._attr_supported_features == _FakeLockFeature.OPEN
    assert clim_ent.hvac_action == _FakeHVACAction.HEATING
    assert cov_calls == [{"tilt": 0.45}]
    bridge.close()


# ---------------------------------------------------------------------------
# [66] switch_as_x backup 0o600 permissions & unload/platform failure isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_s6_66_switch_as_x_backup_mode_600_and_unload_failure_isolated(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.config_dir = str(tmp_path)  # type: ignore[attr-defined]
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))  # type: ignore[attr-defined]

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    # 1. Fallback backup writes files with mode 0o600 and leaves no .tmp artifacts
    bkp = _write_storage_backups(
        tmp_path,
        {
            "core.config_entries": {"data": {"entries": [{"token": "secret"}]}},
            "core.entity_registry": {"data": {"entities": []}},
        },
    )
    for fpath_str in bkp["files"].values():
        fpath = Path(fpath_str)
        assert fpath.is_file()
        assert stat.S_IMODE(os.stat(fpath).st_mode) == 0o600
    assert list(Path(bkp["backup_dir"]).glob("*.tmp")) == []

    # 2. Unload failure / entity_sources exception isolates only failing entry and finishes batch
    rebuilt: list[str] = []

    async def _rebuild(did: str) -> int:
        rebuilt.append(did)
        return 1

    uh_rt = SimpleNamespace(
        _rebuild_entities=_rebuild,
        attached_smartcore=None,
        async_stop=lambda: asyncio.sleep(0),
    )
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_66", entry_id="uh_66")
    uh_entry.runtime_data = uh_rt  # type: ignore[attr-defined]

    d_1 = dev_reg.async_get_or_create(identifiers={(DOMAIN, "did_a")}, name="Switch A")
    d_2 = dev_reg.async_get_or_create(identifiers={(DOMAIN, "did_b")}, name="Switch B")
    sw_a = ent_reg.async_get_or_create(
        "switch", DOMAIN, "did_a_switch_2_1", suggested_object_id="sw_a", config_entry=uh_entry, device_id=d_1.id
    )
    sw_b = ent_reg.async_get_or_create(
        "switch", DOMAIN, "did_b_switch_2_1", suggested_object_id="sw_b", config_entry=uh_entry, device_id=d_2.id
    )

    sax_fail = _add_entry(hass, "switch_as_x", "Fail Lamp", "sax_fail", entry_id="sax_fail")
    sax_fail.options = {"entity_id": sw_a.entity_id, "target_domain": "light"}
    sax_ok = _add_entry(hass, "switch_as_x", "OK Lamp", "sax_ok", entry_id="sax_ok")
    sax_ok.options = {"entity_id": sw_b.entity_id, "target_domain": "light"}

    ent_reg.async_get_or_create(
        "light", "switch_as_x", "sax_fail_uid", suggested_object_id="fail_lamp", config_entry=sax_fail
    )
    ent_reg.async_get_or_create(
        "light", "switch_as_x", "sax_ok_uid", suggested_object_id="ok_lamp", config_entry=sax_ok
    )

    async def fake_unload(entry_id: str) -> bool:
        if entry_id == "sax_fail":
            raise RuntimeError("unload exploded")
        return True

    async def fake_remove(entry_id: str) -> None:
        hass.config_entries.entries.pop(entry_id, None)

    monkeypatch.setattr(hass.config_entries, "async_unload", fake_unload, raising=False)
    monkeypatch.setattr(hass.config_entries, "async_remove", fake_remove, raising=False)

    def update_platform(
        entity_id: str,
        new_platform: str,
        *,
        new_config_entry_id: str | None = None,
        new_unique_id: str | None = None,
        new_device_id: str | None = None,
    ) -> er.RegistryEntry:
        entry = ent_reg.entities[entity_id]
        entry.platform = new_platform
        if new_config_entry_id is not None:
            entry.config_entry_id = new_config_entry_id
        if new_unique_id is not None:
            entry.unique_id = new_unique_id
        if new_device_id is not None:
            entry.device_id = new_device_id
        return entry

    monkeypatch.setattr(ent_reg, "async_update_entity_platform", update_platform, raising=False)

    res = await async_migrate_switch_as_x(hass, uh_entry)
    assert len(res["migrated"]) == 1
    assert res["migrated"][0]["sax_entry_id"] == "sax_ok"
    assert any(c["sax_entry_id"] == "sax_fail" and c["reason"] == "unload_failed" for c in res["conflicts"])
    assert uh_entry.options["display"]["did_b_switch_2_1"] == {"expose_as_light": True}
    assert "sax_ok" not in hass.config_entries.entries
    assert "sax_fail" in hass.config_entries.entries
    assert rebuilt == ["did_b"]


# ---------------------------------------------------------------------------
# [75] ESPHome sensor force_update / text_sensor, clean rebind state, sync refresh
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_s6_75_esphome_sensor_force_update_text_tail_and_rebind_metadata(
    hass: HomeAssistant,
) -> None:
    states: dict[int, Any] = {
        1: SimpleNamespace(state=42.0, missing_state=False),
        2: SimpleNamespace(state="A" * 260 + "1", missing_state=False),
    }

    class _Mgr:
        _nodes = {"n1": SimpleNamespace(connected=True, client=object(), raw_states=states)}

        def add_state_listener(self, _cb: Any) -> Any:
            return lambda: None

        def add_node_listener(self, _cb: Any) -> Any:
            return lambda: None

    bridge = EspHomeHaBridge(SimpleNamespace(esphome=_Mgr(), hass=hass))

    class _FakeLoop:
        def call_later(self, _delay: float, _cb: Any) -> Any:
            raise AssertionError("force_update and text_sensor must not coalesce with 5s timer")

    fake_hass = SimpleNamespace(loop=_FakeLoop())

    # 1a. force_update=True writes immediately even for identical values
    f_info = SimpleNamespace(key=1, name="Pulse", force_update=True, unit_of_measurement="W", accuracy_decimals=0)
    f_sensor = UniHomeEspSensor(bridge, "n1", "AA:BB:CC:DD:EE:01", f_info, "sensor")
    f_writes: list[Any] = []
    f_sensor.hass = fake_hass
    f_sensor.async_write_ha_state = lambda: f_writes.append(f_sensor.native_value)  # type: ignore[method-assign]
    f_sensor.notify_state()
    f_sensor.notify_state()
    assert f_writes == [42.0, 42.0]

    # 1b. text_sensor writes immediately and detects >255-char tail changes
    t_info = SimpleNamespace(key=2, name="Log")
    t_sensor = UniHomeEspSensor(bridge, "n1", "AA:BB:CC:DD:EE:01", t_info, "text_sensor")
    t_writes: list[Any] = []
    t_sensor.hass = fake_hass
    t_sensor.async_write_ha_state = lambda: t_writes.append(t_sensor.extra_state_attributes)  # type: ignore[method-assign]
    t_sensor.notify_state()
    states[2] = SimpleNamespace(state="A" * 260 + "2", missing_state=False)
    t_sensor.notify_state()
    assert len(t_writes) == 2
    assert t_writes[0] == {"full_value": "A" * 260 + "1"}
    assert t_writes[1] == {"full_value": "A" * 260 + "2"}
    bridge.close()

    # 2. _rebind_entity_id_clean preserves options, hidden_by, disabled_by, categories when not is_live
    ent_reg = er.async_get(hass)
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_75", entry_id="uh_75")
    uid = "esphome:AA:BB:CC:DD:EE:01:sensor:Power"
    cur = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        uid,
        config_entry=uh_entry,
        suggested_object_id="node_power_2",
        original_name="Power",
        disabled_by=er.RegistryEntryDisabler.USER,
        hidden_by=er.RegistryEntryHider.USER,
    )
    ent_reg.async_update_entity_options(cur.entity_id, "recorder", {"include": True})
    ent_reg.async_update_entity(cur.entity_id, categories={"entity": "cat_energy"})

    ok, rebound = _rebind_entity_id_clean(
        hass,
        ent_reg,
        ent_reg.async_update_entity,
        "sensor",
        uid,
        "sensor.node_power_2",
        "sensor.node_power",
        entry=uh_entry,
        original_name="Power",
        is_live=False,
    )
    assert ok is True
    assert rebound.entity_id == "sensor.node_power"
    assert rebound.disabled_by == er.RegistryEntryDisabler.USER
    assert rebound.hidden_by == er.RegistryEntryHider.USER
    assert rebound.options == {"recorder": {"include": True}}
    assert getattr(rebound, "categories", None) == {"entity": "cat_energy"}


@pytest.mark.asyncio
async def test_s6_75_sync_node_entities_refreshes_ce_entries_after_reclaim(
    hass: HomeAssistant,
) -> None:
    ent_reg = er.async_get(hass)
    uh_entry = _add_entry(hass, DOMAIN, "UniHome", "uh_75b", entry_id="uh_75b")
    mac = "AA:BB:CC:DD:EE:75"
    active_uid = f"esphome:{mac}:sensor:Temp"
    stale_uid = f"esphome:{mac}:sensor:RemovedSensor"

    # Official disabled entity that will be adopted, reclaiming sensor.node_temp_2 -> sensor.node_temp
    off_entry = _add_entry(hass, "esphome", "Node 75", "aabbccddee75", entry_id="off_75")
    off_entry.disabled_by = ConfigEntryDisabler.USER
    off_entry.state = "not_loaded"  # type: ignore[attr-defined]
    ent_reg.async_get_or_create(
        "sensor",
        "esphome",
        "aabbccddee75-sensor-temp",
        config_entry=off_entry,
        suggested_object_id="node_temp",
        original_name="Temp",
    )
    ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        active_uid,
        config_entry=uh_entry,
        suggested_object_id="node_temp_2",
        original_name="Temp",
    )
    stale_ent = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        stale_uid,
        config_entry=uh_entry,
        suggested_object_id="node_removed",
        original_name="RemovedSensor",
    )

    mgr = EspHomeManager(persistent=False)
    spec = EspHomeNodeSpec(
        node_id="n75", name="n75", friendly_name="Node 75", host="127.0.0.1", mac=mac, ha_entry_id=off_entry.entry_id
    )
    mgr.set_specs([spec])
    mgr._nodes["n75"].connected = True
    mgr._nodes["n75"].raw_infos = {
        1: type("SensorInfo", (), {"key": 1, "name": "Temp", "object_id": "node_temp"})(),
    }
    bridge = EspHomeHaBridge(SimpleNamespace(hass=hass, esphome=mgr, entry=uh_entry))
    bridge._adders["sensor"] = lambda _ents: None
    bridge.sync_node_entities("n75")

    # Even though sensor.node_temp_2 was rebound to sensor.node_temp mid-sync, stale_ent must still be pruned!
    stale_after = ent_reg.async_get(stale_ent.entity_id)
    assert stale_after is not None
    assert stale_after.disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert ent_reg.async_get("sensor.node_temp") is not None
    bridge.close()


# ---------------------------------------------------------------------------
# [118] lumi.<zero-prefixed IEEE> extraction uses removeprefix("0x")
# ---------------------------------------------------------------------------


def test_s6_118_lumi_zero_prefixed_ieee_preserved_in_device_matching() -> None:
    src = DeviceSnapshot(
        id="dev_src",
        identifiers=[("xiaomi_home", "lumi.00158d0001234567")],
        model="lumi.sensor_ht.v1",
        name="Temp",
    )
    src_hex = DeviceSnapshot(
        id="dev_src_hex",
        identifiers=[("xiaomi_gateway3", "lumi.0x00158d0001234567")],
        model="lumi.sensor_ht.v1",
        name="Temp",
    )
    tgt = DeviceSnapshot(
        id="dev_tgt",
        identifiers=[(DOMAIN, "00158d0001234567")],
        connections=[("zigbee", "0x00158d0001234567")],
        model="lumi.sensor_ht.v1",
        name="Temp",
    )
    assert "00158d0001234567" in extract_device_keys(src)["dids"]
    assert "00158d0001234567" in extract_device_keys(src_hex)["dids"]
    matched, unmatched = match_devices([src], [tgt])
    assert unmatched == []
    assert matched["dev_src"][0].id == "dev_tgt"
    assert matched["dev_src"][1] == "did"


# ---------------------------------------------------------------------------
# [119] offline_apply_migration / _reassign_entity_id reference-counted eids
# ---------------------------------------------------------------------------


def test_s6_119_offline_reassign_preserves_existing_eids_when_still_occupied(tmp_path: Path) -> None:
    # Direct _reassign_entity_id check with eid_counts + by_eid when two rows share old_eid
    row_a = {"entity_id": "light.shared", "platform": "xiaomi_home", "unique_id": "u1"}
    row_b = {"entity_id": "light.shared", "platform": "unihome", "unique_id": "u2"}
    existing_eids = {"light.shared"}
    eid_counts = {"light.shared": 2}
    by_eid = {"light.shared": row_a}

    _reassign_entity_id(row_a, "light.shared", "light.moved", existing_eids, by_eid=by_eid, eid_counts=eid_counts)
    assert "light.shared" in existing_eids
    assert "light.moved" in existing_eids

    _reassign_entity_id(row_b, "light.shared", "light.moved_2", existing_eids, by_eid=by_eid, eid_counts=eid_counts)
    assert "light.shared" not in existing_eids

    # Full offline_apply_migration with chained target/source entity_ids
    storage = tmp_path / ".storage"
    storage.mkdir(parents=True)
    (storage / "core.config_entries").write_text(
        json.dumps(
            {
                "version": 1,
                "data": {
                    "entries": [
                        {"entry_id": "ce_xh", "domain": "xiaomi_home", "title": "XH", "disabled_by": None},
                        {"entry_id": "ce_uh", "domain": DOMAIN, "title": "UH", "disabled_by": None},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (storage / "core.device_registry").write_text(
        json.dumps({"version": 1, "data": {"devices": []}}),
        encoding="utf-8",
    )
    (storage / "core.entity_registry").write_text(
        json.dumps(
            {
                "version": 1,
                "data": {
                    "entities": [
                        {
                            "id": "r1",
                            "entity_id": "light.room_a",
                            "platform": "xiaomi_home",
                            "unique_id": "xiaomi_home.light_1_s_2",
                            "config_entry_id": "ce_xh",
                        },
                        {
                            "id": "r2",
                            "entity_id": "light.room_b",
                            "platform": DOMAIN,
                            "unique_id": "1_light_2",
                            "config_entry_id": "ce_uh",
                        },
                        {
                            "id": "r3",
                            "entity_id": "light.room_b_migrated_backup",
                            "platform": "other",
                            "unique_id": "o1",
                            "config_entry_id": "ce_other",
                        },
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    plan = {
        "sources": ["xiaomi_home"],
        "source_entries": [{"entry_id": "ce_xh", "domain": "xiaomi_home"}],
        "target_entries": [{"entry_id": "ce_uh", "domain": DOMAIN}],
        "device_matches": [],
        "matches": [
            {
                "sources": ["xiaomi_home"],
                "source_platform": "xiaomi_home",
                "source_unique_id": "xiaomi_home.light_1_s_2",
                "source_entity_id": "light.room_a",
                "target_platform": DOMAIN,
                "target_unique_id": "1_light_2",
                "target_entity_id": "light.room_b",
            }
        ],
    }
    res = offline_apply_migration(tmp_path, plan=plan, backup=False, sources=["xiaomi_home"])
    assert res["applied"] is True
    after_doc = json.loads((storage / "core.entity_registry").read_text(encoding="utf-8"))
    eids = [row["entity_id"] for row in after_doc["data"]["entities"]]
    assert len(eids) == len(set(eids))
    assert "light.room_a" in eids
