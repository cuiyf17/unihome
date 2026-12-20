"""Regression tests for UniHome audit slice S5b (curator, system_optimizer, ws)."""
from __future__ import annotations

from collections import UserDict
import copy
import sys
from pathlib import Path
from types import SimpleNamespace

from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest

from custom_components.unihome.const import DOMAIN
from custom_components.unihome.ecosystems.curator import (
    CurateOptions,
    CuratorStore,
    async_curate_apply,
    async_curate_rollback,
    async_delete_ha_area,
    async_get_room_mapping,
    async_set_room_mapping,
)
from custom_components.unihome.ecosystems.curator.google_adapter import async_apply_google
from custom_components.unihome.ecosystems.curator.homekit_adapter import (
    _find_homekit_entry,
    async_apply_homekit,
)
from custom_components.unihome.ecosystems.curator.matter_adapter import async_apply_matter
from custom_components.unihome.ecosystems.system_optimizer import (
    _is_orphaned_deleted_device,
    _is_orphaned_deleted_entity,
    async_apply_ha_optimization,
    read_process_memory_info,
)
from unihome.core.types import TransportKind


class _State:
    def __init__(self, entity_id: str, state: str = "on", **attrs: object) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = dict(attrs)


class _MemStates:
    def __init__(self) -> None:
        self._data: dict[str, _State] = {}

    def set(self, entity_id: str, state: str = "on", **attrs: object) -> None:
        self._data[entity_id] = _State(entity_id, state, **attrs)

    def get(self, entity_id: str) -> _State | None:
        return self._data.get(entity_id)

    def async_all(self, domain: str | None = None) -> list[_State]:
        if not domain:
            return list(self._data.values())
        prefix = f"{domain}."
        return [st for eid, st in self._data.items() if eid.startswith(prefix)]


def _mk_hk_entry(entry_id: str, title: str, options: dict) -> SimpleNamespace:
    return SimpleNamespace(
        entry_id=entry_id,
        domain="homekit",
        title=title,
        data={},
        options=copy.deepcopy(options),
        source="user",
        state=SimpleNamespace(name="LOADED"),
        disabled_by=None,
        runtime_data=None,
        _update_listeners=[],
    )


async def test_12_find_homekit_entry_no_fallback_on_missing_id(hass) -> None:
    hk_other = _mk_hk_entry("hk-other", "Other Bridge", {"filter": {"include_entities": ["light.keep"]}})
    hass.config_entries.entries["hk-other"] = hk_other

    assert _find_homekit_entry(hass, "hk-deleted") is None
    assert _find_homekit_entry(hass, "") is hk_other

    store = CuratorStore(hass)
    snap = await store.async_save_snapshot(
        "homekit",
        entry_id="hk-deleted",
        mode="options",
        previous_data={"filter": {"include_entities": ["light.old"]}},
    )
    rb = await async_curate_rollback(hass, snap["snapshot_id"])
    assert rb["ok"] is False
    assert rb["reason"] == "homekit_entry_not_found"
    assert hk_other.options == {"filter": {"include_entities": ["light.keep"]}}


async def test_154_homekit_reset_accessory_runs_before_options_update(hass) -> None:
    events: list[str] = []
    hk_entry = _mk_hk_entry(
        "hk-1",
        "Bridge",
        {
            "mode": "bridge",
            "filter": {"include_entities": ["switch.plug_1"]},
            "entity_config": {"switch.plug_1": {"type": "switch"}},
        },
    )
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry

    orig_update = hass.config_entries.async_update_entry

    def _spy_update(entry, *, options=None, **kw):
        if entry is hk_entry and options is not None:
            events.append("update_entry")
            hk_entry.options = copy.deepcopy(options)
            return True
        return orig_update(entry, options=options, **kw)

    hass.config_entries.async_update_entry = _spy_update  # type: ignore[method-assign]

    async def _fake_svc(dom: str, svc: str, data: dict, blocking: bool = False) -> None:
        if dom == "homekit" and svc == "reset_accessory":
            events.append("reset_accessory")

    hass.services = SimpleNamespace(
        has_service=lambda d, s: d == "homekit" and s == "reset_accessory",
        async_call=_fake_svc,
    )

    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create("switch", DOMAIN, "plug_1", suggested_object_id="plug_1")
    states = _MemStates()
    states.set("switch.plug_1", "on", friendly_name="厨房插座")
    hass.states = states

    store = CuratorStore(hass)
    res = await async_apply_homekit(
        hass,
        CurateOptions(target="homekit", entry_id="hk-1", reset_changed_types=True),
        store,
        dry_run=False,
    )
    assert res["applied"] is True
    assert res["reset_executed"] == ["switch.plug_1"]
    assert events == ["reset_accessory", "update_entry"]


async def test_87_google_sync_aliases_handles_non_registry_entities(hass, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import ModuleType

    import homeassistant.components as ha_comps

    exposed_calls: list[tuple[str, bool]] = []
    data_key = "homeassistant.exposed_entities"
    hass.data[data_key] = {}
    ha_comp = ModuleType("homeassistant.components.homeassistant")
    ee_mod = ModuleType("homeassistant.components.homeassistant.exposed_entities")
    ee_mod.DATA_EXPOSED_ENTITIES = data_key  # type: ignore[attr-defined]
    ee_mod.async_get_assistant_settings = lambda _h, _a: {}  # type: ignore[attr-defined]
    ee_mod.async_should_expose = lambda _h, _a, _eid: False  # type: ignore[attr-defined]
    ee_mod.async_expose_entity = lambda _h, _a, eid, val: exposed_calls.append((eid, val))  # type: ignore[attr-defined]
    ha_comp.exposed_entities = ee_mod  # type: ignore[attr-defined]
    monkeypatch.setattr(ha_comps, "homeassistant", ha_comp, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.components.homeassistant", ha_comp)
    monkeypatch.setitem(sys.modules, "homeassistant.components.homeassistant.exposed_entities", ee_mod)

    area_reg = ar.async_get(hass)
    a_liv = area_reg.async_get_or_create("客厅")
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create("light", DOMAIN, "z_real", suggested_object_id="z_real")
    ent_reg.async_update_entity("light.z_real", area_id=a_liv.id)
    states = _MemStates()
    states.set("light.a_yaml_missing", "on", friendly_name="客厅吸顶灯")
    states.set("light.z_real", "on", friendly_name="客厅台灯")
    hass.states = states

    store = CuratorStore(hass)
    await store.async_set_pref("google_room_lang", "en")
    res = await async_apply_google(
        hass,
        CurateOptions(target="google_assistant", bilingual_aliases=True),
        store,
        dry_run=False,
        sync_aliases=True,
    )
    assert res["applied"] is True
    assert "light.a_yaml_missing" in res["recommended_entity_ids"]
    real_entry = ent_reg.async_get("light.z_real")
    assert real_entry is not None and len(real_entry.aliases) >= 1


async def test_88_scoped_room_mapping_does_not_freeze_other_ecosystems(hass) -> None:
    area_reg = ar.async_get(hass)
    a_liv = area_reg.async_get_or_create("客厅")

    res_hk = await async_set_room_mapping(
        hass,
        {a_liv.id: {"ha_name": "客厅", "homekit_room": "Apple 客厅"}},
        scope="homekit",
        google_room_lang="en",
    )
    assert res_hk["by_area_id"][a_liv.id]["homekit_room"] == "Apple 客厅"
    assert res_hk["by_area_id"][a_liv.id]["google_room"] == "Living Room"

    res_zh = await async_set_room_mapping(hass, {}, google_room_lang="zh", scope="google_assistant")
    assert res_zh["by_area_id"][a_liv.id]["google_room"] == "客厅"
    assert res_zh["by_area_id"][a_liv.id]["homekit_room"] == "Apple 客厅"


async def test_193_curate_apply_persists_include_cameras_and_prefix_policy(hass) -> None:
    hk_entry = _mk_hk_entry("hk-p1", "Bridge", {"mode": "bridge", "filter": {}})
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry
    hass.states = _MemStates()

    res = await async_curate_apply(
        hass,
        "homekit",
        options={
            "entry_id": "hk-p1",
            "include_cameras": True,
            "name_prefix_policy": "strip",
        },
        dry_run=False,
    )
    assert res["applied"] is True
    rm = await async_get_room_mapping(hass)
    hk_prefs = rm["prefs"]["homekit"]
    assert hk_prefs["include_cameras"] is True
    assert hk_prefs["name_prefix_policy"] == "strip"


async def test_194_delete_area_guards_non_primary_deviceless_entities(hass) -> None:
    area_reg = ar.async_get(hass)
    a_bal = area_reg.async_get_or_create("阳台")
    ent_reg = er.async_get(hass)
    e = ent_reg.async_get_or_create("sensor", DOMAIN, "balcony_lux", suggested_object_id="balcony_lux")
    ent_reg.async_update_entity(e.entity_id, area_id=a_bal.id)

    store = CuratorStore(hass)
    with pytest.raises(ValueError, match="not empty"):
        await async_delete_ha_area(hass, store, a_bal.id, force=False)
    assert area_reg.async_get_area(a_bal.id) is not None


async def test_211_curator_apply_runs_curate_entities_once_per_apply(
    hass,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import custom_components.unihome.ecosystems.curator.google_adapter as ga_mod
    import custom_components.unihome.ecosystems.curator.homekit_adapter as hk_mod
    import custom_components.unihome.ecosystems.curator.matter_adapter as mt_mod

    hass.states = _MemStates()
    hk_entry = _mk_hk_entry("hk-once", "Bridge", {"mode": "bridge", "filter": {}})
    hass.config_entries.entries[hk_entry.entry_id] = hk_entry

    counts = {"hk": 0, "ga": 0, "mt": 0}
    orig_hk = hk_mod.curate_entities
    orig_ga = ga_mod.curate_entities
    orig_mt = mt_mod.curate_entities

    def _wrap(key: str, fn):
        def _inner(*a, **kw):
            counts[key] += 1
            return fn(*a, **kw)
        return _inner

    monkeypatch.setattr(hk_mod, "curate_entities", _wrap("hk", orig_hk))
    monkeypatch.setattr(ga_mod, "curate_entities", _wrap("ga", orig_ga))
    monkeypatch.setattr(mt_mod, "curate_entities", _wrap("mt", orig_mt))

    store = CuratorStore(hass)
    await async_apply_homekit(hass, CurateOptions(target="homekit", entry_id="hk-once"), store, dry_run=True)
    await async_apply_google(hass, CurateOptions(target="google_assistant"), store, dry_run=True)
    await async_apply_matter(hass, CurateOptions(target="matter_bridge"), store, dry_run=True)

    assert counts == {"hk": 1, "ga": 1, "mt": 1}


async def test_52_94_95_system_optimizer_fixes(hass, monkeypatch: pytest.MonkeyPatch) -> None:
    # [95] None config_entry_id + None orphaned_timestamp is NOT orphaned
    assert _is_orphaned_deleted_entity(SimpleNamespace(config_entry_id=None, orphaned_timestamp=None), {"e1"}) is False
    assert _is_orphaned_deleted_entity(SimpleNamespace(config_entry_id="gone", orphaned_timestamp=None), {"e1"}) is True
    assert _is_orphaned_deleted_device(SimpleNamespace(config_entry_id=None, orphaned_timestamp=None), {"e1"}) is False
    assert _is_orphaned_deleted_device(SimpleNamespace(config_entry_id="gone", orphaned_timestamp=None), {"e1"}) is True
    assert _is_orphaned_deleted_device(SimpleNamespace(config_entry_id="e1", orphaned_timestamp=None), {"e1"}) is False

    # [52] MutableMapping (UserDict) works for deleted_entities and _deleted_devices
    ent_reg = er.async_get(hass)
    ent_reg.deleted_entities = UserDict({  # type: ignore[assignment]
        ("sensor", "old", "orphan_1"): SimpleNamespace(config_entry_id="gone", orphaned_timestamp=10.0),
        ("sensor", "yaml", "keep_none"): SimpleNamespace(config_entry_id=None, orphaned_timestamp=None),
    })
    dev_reg = dr.async_get(hass)
    dev_reg._deleted_devices = UserDict({
        "d_orphan": SimpleNamespace(id="d_orphan", config_entry_id="gone", orphaned_timestamp=None),
        "d_none": SimpleNamespace(id="d_none", config_entry_id=None, orphaned_timestamp=None),
    })
    res = await async_apply_ha_optimization(hass, SimpleNamespace(), {"purge_deleted_registry": True})
    assert res["purge_deleted_registry"] == {"purged_entities": 1, "purged_devices": 1}
    assert ("sensor", "yaml", "keep_none") in ent_reg.deleted_entities
    assert "d_none" in dev_reg._deleted_devices

    # [94] darwin ps avoids unsupported thcount and populates rss_mb + threads
    import subprocess as sp_mod

    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kw):
        seen_cmds.append(list(cmd))
        assert "thcount" not in " ".join(cmd)
        if "-o" in cmd:
            return SimpleNamespace(returncode=0, stdout="102400\n")
        return SimpleNamespace(returncode=0, stdout="USER PID\nu 1\n  1\n  1\n")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sp_mod, "run", _fake_run)
    mem = read_process_memory_info()
    assert mem["rss_mb"] == 100.0
    assert mem["threads"] == 3
    assert len(seen_cmds) == 2


async def test_20_ws_sgcc_save_preserves_token_when_keep_token_omitted(harness, ws) -> None:
    entry = await harness.setup()
    _, _, r1 = await ws("unihome/sgcc_save", enabled=True, provider="csg", auth_token="secret_tok_123")
    assert r1["ok"] is True
    assert entry.options["sgcc"]["auth_token"] == "secret_tok_123"

    _, _, r2 = await ws("unihome/sgcc_save", enabled=True, provider="csg", fresh_hours=12)
    assert r2["ok"] is True
    assert entry.options["sgcc"]["auth_token"] == "secret_tok_123"

    _, _, r3 = await ws("unihome/sgcc_save", enabled=True, provider="csg", auth_token="", keep_token=False)
    assert r3["ok"] is True
    assert entry.options["sgcc"]["auth_token"] == ""


async def test_174_lazy_ws_stub_offloads_import_and_xiaoai_dead_code_removed(hass, ws, monkeypatch: pytest.MonkeyPatch) -> None:
    import custom_components.unihome.ws as ws_pkg
    import custom_components.unihome.ws.xiaoai as ws_xiaoai

    assert not hasattr(ws_xiaoai, "async_register")

    ws_pkg._SUBMOD_CACHE.pop("panel", None)
    ws_pkg._LAZY_STUBS = None
    hass.data.pop("_ws", None)
    hass.data.pop(DOMAIN, None)

    stub_by_cmd = {
        getattr(c, "_ws_command", None): c
        for c in ws_pkg._build_lazy_stubs()
    }
    assert not getattr(stub_by_cmd["unihome/status"], "_hass_callback", False)

    exec_calls: list[str] = []
    orig_run_blocking = ws_pkg.run_blocking

    async def _spy_run_blocking(h, fn, *args, **kwargs):
        if fn is ws_pkg._import_submod and args:
            exec_calls.append(args[0])
        return await orig_run_blocking(h, fn, *args, **kwargs)

    monkeypatch.setattr(ws_pkg, "run_blocking", _spy_run_blocking)
    ws_pkg.async_register_commands(hass)
    _, _, err = await ws("unihome/status")
    assert err[0] == "not_loaded"
    assert exec_calls == ["panel"]


async def test_182_ws_esphome_yaml_dir_restricted_to_config_dir(
    hass,
    harness,
    ws,
    tmp_path: Path,
) -> None:
    cfg_dir = tmp_path / "ha_cfg"
    esp_dir = cfg_dir / "esphome"
    outside_dir = tmp_path / "outside"
    esp_dir.mkdir(parents=True)
    outside_dir.mkdir(parents=True)
    (outside_dir / "secret.yaml").write_text("secret: 1\n", encoding="utf-8")
    hass.config.config_dir = str(cfg_dir)

    harness.add(TransportKind.XIAOMIHUB, [])
    await harness.setup(options={"esphome": {"enabled": True, "yaml_dir": str(esp_dir)}})

    for action in ("yaml_list", "yaml_read", "yaml_save", "yaml_validate", "yaml_delete", "save_config"):
        _, _, err = await ws(
            "unihome/esphome_action",
            action=action,
            yaml_dir=str(outside_dir),
            filename="secret.yaml",
            content="a: 1\n",
        )
        assert err[0] == "invalid_args"
        assert err[1] == "yaml_dir_outside_config_dir"

    # Relative path escaping config_dir is also rejected
    _, _, err_rel = await ws("unihome/esphome_action", action="yaml_list", yaml_dir="../outside")
    assert err_rel == ("invalid_args", "yaml_dir_outside_config_dir")

    # Valid subdir inside config_dir works
    _, _, ok_list = await ws("unihome/esphome_action", action="yaml_list", yaml_dir=str(esp_dir))
    assert ok_list["ok"] is True


async def test_182b_ws_esphome_saved_external_and_allowlisted_yaml_dir(
    hass,
    harness,
    ws,
    tmp_path: Path,
) -> None:
    cfg_dir = tmp_path / "ha_cfg"
    ext_dir = tmp_path / "ext_esphome"
    other_dir = tmp_path / "other"
    allow_dir = tmp_path / "allow_esphome"
    cfg_dir.mkdir(parents=True)
    ext_dir.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    allow_dir.mkdir(parents=True)
    (ext_dir / "node-a.yaml").write_text("esphome:\n  name: node-a\n", encoding="utf-8")
    (ext_dir / "node-b.yaml").write_text("esphome:\n  name: node-b\n", encoding="utf-8")
    (other_dir / "secret.yaml").write_text("secret: 1\n", encoding="utf-8")
    hass.config.config_dir = str(cfg_dir)

    harness.add(TransportKind.XIAOMIHUB, [])
    entry = await harness.setup(options={"esphome": {"enabled": True, "yaml_dir": str(ext_dir)}})

    # Pre-saved external dir works when yaml_dir is omitted or matches saved dir
    _, _, ok_list_omit = await ws("unihome/esphome_action", action="yaml_list")
    assert ok_list_omit["ok"] is True
    assert {f["filename"] for f in ok_list_omit["files"]} == {"node-a.yaml", "node-b.yaml"}

    _, _, ok_list_same = await ws("unihome/esphome_action", action="yaml_list", yaml_dir=str(ext_dir))
    assert ok_list_same["ok"] is True

    _, _, ok_read = await ws("unihome/esphome_action", action="yaml_read", filename="node-a.yaml")
    assert ok_read["ok"] is True and "node-a" in ok_read["content"]

    _, _, ok_del = await ws("unihome/esphome_action", action="yaml_delete", filename="node-b.yaml")
    assert ok_del["ok"] is True and not (ext_dir / "node-b.yaml").exists()

    # save_config keeping the exact same pre-saved dir succeeds
    _, _, ok_save_same = await ws("unihome/esphome_action", action="save_config", yaml_dir=str(ext_dir))
    assert ok_save_same["esphome"]["yaml_dir"] == str(ext_dir.resolve())

    # Sibling external dir and relative traversal are rejected
    _, _, err_sib = await ws("unihome/esphome_action", action="yaml_list", yaml_dir=str(other_dir))
    assert err_sib == ("invalid_args", "yaml_dir_outside_configured_dir")
    _, _, err_rel = await ws("unihome/esphome_action", action="yaml_list", yaml_dir="../other")
    assert err_rel == ("invalid_args", "yaml_dir_outside_configured_dir")

    # save_config with a different outside dir is still rejected
    _, _, err_save_other = await ws("unihome/esphome_action", action="save_config", yaml_dir=str(other_dir))
    assert err_save_other == ("invalid_args", "yaml_dir_outside_config_dir")

    # Forbidden system root is rejected even when pre-saved
    entry.options = {**entry.options, "esphome": {"enabled": True, "yaml_dir": "/etc"}}
    _, _, err_sys = await ws("unihome/esphome_action", action="yaml_list")
    assert err_sys == ("invalid_args", "yaml_dir_outside_config_dir")

    # Allowlisted external dir can be saved & listed while non-allowlisted remains rejected
    hass.config.allowlist_external_dirs = {str(allow_dir)}
    _, _, err_non_allow = await ws("unihome/esphome_action", action="save_config", yaml_dir=str(other_dir))
    assert err_non_allow == ("invalid_args", "yaml_dir_outside_config_dir")

    _, _, ok_save_allow = await ws("unihome/esphome_action", action="save_config", yaml_dir=str(allow_dir))
    assert ok_save_allow["esphome"]["yaml_dir"] == str(allow_dir.resolve())
    _, _, ok_list_allow = await ws("unihome/esphome_action", action="yaml_list")
    assert ok_list_allow["ok"] is True


async def test_183_ws_handlers_sanitize_unexpected_exceptions_via_fail(
    hass,
    harness,
    ws,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness.add(TransportKind.XIAOMIHUB, [])
    entry = await harness.setup(options={"esphome": {"enabled": True}})
    rt = entry.runtime_data

    secret_leak = "https://api.example/token=SUPER_SECRET_TOKEN_XYZ"

    # 1. ble_discover_join / ble_self_heal
    async def _boom_async(*_a, **_kw):
        raise RuntimeError(secret_leak)

    monkeypatch.setattr(rt, "async_discover_and_join_ble_mesh", _boom_async, raising=False)
    _, _, err1 = await ws("unihome/esphome_action", action="ble_discover_join")
    assert err1 == ("failed", "failed: RuntimeError")
    assert secret_leak not in str(err1)

    import custom_components.unihome.ws.ecosystems as ws_eco

    monkeypatch.setattr(ws_eco, "_ble_self_heal_result", _boom_async)
    _, _, err2 = await ws("unihome/esphome_action", action="ble_self_heal")
    assert err2 == ("failed", "failed: RuntimeError")

    # 2. ws_esphome_action node connect failure
    monkeypatch.setattr(rt.esphome, "get_spec", lambda _nid: SimpleNamespace(yaml_path=""))
    monkeypatch.setattr(rt.esphome, "connect", _boom_async)
    _, _, err3 = await ws("unihome/esphome_action", action="connect", node_id="n1")
    assert err3 == ("failed", "failed: RuntimeError")

    # 3. ws_sgcc_sync / ws_csg_* / ws_sgcc_sms_*
    for attr, cmd, kw in (
        ("async_sync", "unihome/sgcc_sync", {"force": True}),
        ("async_csg_qr_start", "unihome/csg_qr_start", {"channel": "app"}),
        ("async_csg_qr_poll", "unihome/csg_qr_poll", {"login_id": "id1"}),
        ("async_csg_sms_send", "unihome/csg_sms_send", {"phone": "13800138000"}),
        ("async_csg_sms_login", "unihome/csg_sms_login", {"phone": "13800138000", "code": "123456"}),
        ("async_sgcc_sms_send", "unihome/sgcc_sms_send", {"phone": "13800138000"}),
        ("async_sgcc_sms_login", "unihome/sgcc_sms_login", {"phone": "13800138000", "code": "123456"}),
    ):
        monkeypatch.setattr(rt.sgcc, attr, _boom_async)
        _, _, err_sgcc = await ws(cmd, **kw)
        assert err_sgcc == ("failed", "failed: RuntimeError"), cmd

    # Dedicated ApiError still returns domain error code
    from unihome.platforms.sgcc.client import ApiError

    async def _api_err(*_a, **_kw):
        raise ApiError("invalid_sms_code", "bad_code")

    monkeypatch.setattr(rt.sgcc, "async_sgcc_sms_send", _api_err)
    _, _, err_api = await ws("unihome/sgcc_sms_send", phone="13800138000")
    assert err_api == ("sgcc_auth_failed", "invalid_sms_code")

    # 4. ws_gateway_control unexpected exception
    import custom_components.unihome.services as svc_mod

    monkeypatch.setattr(svc_mod, "_gateway_transport", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError(secret_leak)))
    _, _, err_gw = await ws("unihome/gateway_control", action="pair")
    assert err_gw == ("failed", "failed: RuntimeError")

    # 5. ws_migration_delete unexpected exception
    import custom_components.unihome.migration as mig_mod

    monkeypatch.setattr(mig_mod, "delete_backup", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError(secret_leak)))
    _, _, err_mig = await ws("unihome/migration_delete", backup_id="b1")
    assert err_mig == ("failed", "failed: RuntimeError")
