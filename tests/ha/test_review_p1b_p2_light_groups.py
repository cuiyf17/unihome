"""Red-first regression tests for Gemini review items P1-B (light group member identity & caps) and P2 (all_mode)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from custom_components.unihome.core.light_groups import UniHomeLightGroupEntity, normalize_light_groups
from tests.ha.test_light_groups import _FakeStates
from unihome.core.types import DeviceInfo, TransportKind


async def test_p2_partial_edit_preserves_all_mode_and_allows_explicit_false(hass, harness, ws) -> None:
    """Reproduces P2: partial unihome/light_group_save omitting all_mode must preserve existing all_mode=True."""
    hass.states = _FakeStates()
    harness.add(
        TransportKind.XIAOMIHUB,
        [DeviceInfo(did="fixture", model="lemesh.light.wy0c15", name="Fixture", protocol="cloud_http")],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    await harness.setup()

    eids = ["light.external", "light.fixture"]
    for eid in eids:
        hass.states.async_set(eid, "off", {})

    _, _, a = await ws(
        "unihome/light_group_save",
        name="Example",
        entities=eids,
        member_dids=["fixture"],
        all_mode=True,
        sync_on_off=True,
        hide_members=True,
    )
    g = a["group"]
    assert [g[k] for k in ("all_mode", "sync_on_off", "hide_members")] == [True, True, True]

    # Partial update omitting all optional boolean flags must preserve all three!
    _, _, b = await ws(
        "unihome/light_group_save",
        group_id=g["id"],
        name="Rename",
        entities=eids,
        member_dids=["fixture"],
    )
    assert [b["group"][k] for k in ("all_mode", "sync_on_off", "hide_members")] == [True, True, True]

    # Explicit all_mode=False turns off all_mode while preserving the other omitted flags.
    _, _, c = await ws(
        "unihome/light_group_save",
        group_id=g["id"],
        name="Rename2",
        entities=eids,
        all_mode=False,
    )
    assert [c["group"][k] for k in ("all_mode", "sync_on_off", "hide_members")] == [False, True, True]


async def test_p1b_explicit_eid_did_binding_external_mix_reorder_and_legacy(hass, harness, ws) -> None:
    """Reproduces P1-B identity bug: partial compressed member_dids must never misbind unrelated entity_ids."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    hass.states = _FakeStates()
    harness.add(
        TransportKind.XIAOMIHUB,
        [DeviceInfo(did="fixture", model="lemesh.light.wy0c15", name="Fixture", protocol="cloud_http")],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Register real entity/device for light.fixture while light.external stays an external/unbound entity.
    dreg = dr.async_get(hass)
    ereg = er.async_get(hass)
    ha_dev = dreg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("unihome", "fixture")},
        name="Fixture",
    )
    ereg.async_get_or_create(
        "light",
        "unihome",
        "fixture_light",
        suggested_object_id="fixture",
        device_id=ha_dev.id,
        config_entry=entry,
    )

    eids = ["light.external", "light.fixture"]
    for eid in eids:
        hass.states.async_set(eid, "off", {})

    # Compressed partial member_dids=["fixture"] must NEVER bind "fixture" to light.external!
    _, _, saved = await ws(
        "unihome/light_group_save",
        name="MixGroup",
        entities=eids,
        member_dids=["fixture"],
    )
    g = saved["group"]
    ent = rt.light_groups._entities[g["id"]]
    assert ent._members.member("light.external").identity.did == ""
    assert ent._members.member("light.fixture").identity.did == "fixture"
    assert g.get("member_did_map") == {"light.fixture": "fixture"}

    # Reordering members keeps explicit eid -> did bindings aligned!
    reordered = ["light.fixture", "light.external"]
    _, _, res_reordered = await ws(
        "unihome/light_group_save",
        group_id=g["id"],
        name="MixGroup",
        entities=reordered,
        member_dids=["fixture"],
    )
    assert ent._members.member("light.fixture").identity.did == "fixture"
    assert ent._members.member("light.external").identity.did == ""
    assert res_reordered["group"].get("member_did_map") == {"light.fixture": "fixture"}

    # Legacy stored config without member_did_map & mismatched compressed list must leave unknown empty.
    legacy_cfg = normalize_light_groups(
        {
            "legacy_g": {
                "id": "legacy_g",
                "name": "Legacy",
                "entities": ["light.external_unknown", "light.other_unknown"],
                "member_dids": ["only_one_did"],
            }
        }
    )["legacy_g"]
    legacy_ent = UniHomeLightGroupEntity(SimpleNamespace(), "legacy_g", legacy_cfg)
    assert legacy_ent._members.member("light.external_unknown").identity.did == ""
    assert legacy_ent._members.member("light.other_unknown").identity.did == ""


async def test_p1b_offline_preserves_caps_but_did_replacement_clears_stale_effects_and_commands(hass) -> None:
    """Reproduces P1-B stale effect bug: transient offline keeps caps; DID change clears caps/effects/commands."""
    from homeassistant.components.light import ColorMode

    hass.states = _FakeStates()
    hass.states.async_set("light.external", "off", {"supported_color_modes": ["onoff"]})
    hass.states.async_set(
        "light.fixture",
        "on",
        {"supported_color_modes": ["rgb"], "effect_list": ["Demo"], "supported_features": 4},
    )

    cfg = normalize_light_groups(
        {
            "g1": {
                "id": "g1",
                "name": "Mix",
                "entities": ["light.external", "light.fixture"],
                "member_dids": ["", "fixture"],
                "member_did_map": {"light.fixture": "fixture"},
            }
        }
    )["g1"]
    ent = UniHomeLightGroupEntity(SimpleNamespace(), "g1", cfg)
    ent.hass = hass
    ent.async_write_ha_state = lambda *a, **kw: None  # type: ignore[method-assign]

    assert "Demo" in (ent.effect_list or [])
    assert ent._members.member_caps("light.fixture").effect_list == ["Demo"]

    # 1) Same device briefly unavailable with empty attrs preserves learned caps.
    hass.states.async_set("light.fixture", "unavailable", {})
    assert "Demo" in (ent.effect_list or [])
    assert ColorMode.RGB in ent.supported_color_modes

    # Record command + pending sync on fixture before replacing the underlying device.
    ent._members.mark_command("light.fixture", now=123.0)
    ent._pending_sync_eids = {"light.fixture"}

    # 2) Same entity_id replaced by a brightness-only bulb (different DID "replacement").
    hass.states.async_set("light.fixture", "on", {"supported_color_modes": ["brightness"], "supported_features": 0})
    ent.update_group_config({**cfg, "member_dids": ["other", "replacement"], "member_did_map": {"light.external": "other", "light.fixture": "replacement"}})

    rec = ent._members.member("light.fixture")
    assert rec is not None and rec.identity.did == "replacement"
    assert rec.capabilities.effect_list == []
    assert rec.control.last_command_at == 0.0
    assert "light.fixture" not in ent._pending_sync_eids
    assert ent.effect_list is None

    calls: list[dict[str, Any]] = []

    async def _record(_domain: str, _service: str, data: dict[str, Any], **_kwargs: Any) -> None:
        calls.append(dict(data))

    with patch.object(hass.services, "async_call", _record):
        await ent.async_turn_on(effect="Demo")

    assert calls
    assert all("effect" not in c for c in calls), f"stale effect leaked after DID swap: {calls}"


async def test_p1b_hide_members_single_light_settings_and_ungroup(hass, harness, ws) -> None:
    """Verify hide_members hides in HA registry, keeps panel device row resolvable for settings, and restores on delete."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    hass.states = _FakeStates()
    harness.add(
        TransportKind.XIAOMIHUB,
        [
            DeviceInfo(did="l1", model="lemesh.light.wy0c15", name="主灯1", protocol="cloud_http", extra={"room": "书房"}),
            DeviceInfo(did="l2", model="lemesh.light.wy0c15", name="主灯2", protocol="cloud_http", extra={"room": "书房"}),
        ],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()

    dreg = dr.async_get(hass)
    ereg = er.async_get(hass)
    eids: list[str] = []
    for did, name in (("l1", "主灯1"), ("l2", "主灯2")):
        d = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("unihome", did)}, name=name)
        e = ereg.async_get_or_create("light", "unihome", f"{did}_light", suggested_object_id=did, device_id=d.id, config_entry=entry)
        eids.append(e.entity_id)
        hass.states.async_set(e.entity_id, "on", {"supported_color_modes": ["color_temp"]})

    _, _, save_res = await ws(
        "unihome/light_group_save",
        name="书房隐藏灯组",
        entities=eids,
        hide_members=True,
    )
    gid = save_res["group"]["id"]
    for eid in eids:
        assert ereg.async_get(eid).hidden_by == er.RegistryEntryHider.INTEGRATION

    # Panel devices payload keeps member devices resolvable so frontend lg_member_settings can open & edit them.
    _, _, payload = await ws("unihome/devices")
    by_did = {d["did"]: d for d in payload["devices"]}
    assert "l1" in by_did and "l2" in by_did and f"group.uh_{gid}" in by_did

    # Simulate user entering single-light settings while grouped/hidden, saving changes, and reading back.
    _, _, home_res = await ws("unihome/device_home_set", did="l1", home="书房之家", room="书房")
    assert home_res["ok"] is True
    d1 = dreg.async_get_device(identifiers={("unihome", "l1")})
    assert d1 is not None
    dreg.async_update_device(d1.id, name_by_user="书房吸顶主灯")
    _, _, payload2 = await ws("unihome/devices")
    by_did2 = {d["did"]: d for d in payload2["devices"]}
    assert by_did2["l1"]["name"] == "书房吸顶主灯"
    assert by_did2["l1"].get("home") == "书房之家"

    # Also verify non-UniHome / manager-registered hidden member entities keep working through light_groups.
    _, _, del_res = await ws("unihome/light_group_delete", group_id=gid)
    assert del_res["ok"] is True
    for eid in eids:
        assert ereg.async_get(eid).hidden_by is None
