# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_ecosystem_curator' == '__init__' else _il.import_module('.test_ecosystem_curator', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_independent_ecosystem_room_scopes_and_batch_assign(
    hass: Any,
    harness: Any,
    ws: Any,
) -> None:
    """Verify HomeKit/Google/Matter room systems save independently without overwriting each other."""
    area_reg = ar.async_get(hass)
    a_liv = area_reg.async_get_or_create("客厅")
    a_study = area_reg.async_get_or_create("书房")
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create("light", DOMAIN, "un_living", suggested_object_id="un_living")
    ent_reg.async_get_or_create("light", DOMAIN, "liv_ceiling", suggested_object_id="liv_ceiling")
    ent_reg.async_update_entity("light.liv_ceiling", area_id=a_liv.id)

    states = _MemStates()
    states.set("light.un_living", "off", friendly_name="客厅灯带")
    states.set("light.liv_ceiling", "on", friendly_name="客厅吸顶灯")
    hass.states = states

    await harness.setup()

    # 1. Save Apple HomeKit room table independently
    _, _, hk_res = await ws(
        "unihome/room_mapping_set",
        scope="homekit",
        homekit_room_lang="zh",
        mapping={
            a_liv.id: {"ha_name": "客厅", "homekit_room": "HomeKit 客厅", "name_prefix_policy": "strip_for_hk_keep_for_voice"},
            a_study.id: {"ha_name": "书房", "homekit_room": "书房"},
        },
    )
    assert hk_res["ok"] is True
    assert hk_res["homekit_room_lang"] == "zh"

    # 2. Save Google room table independently -> MUST NOT clobber Apple HomeKit rooms
    _, _, gg_res = await ws(
        "unihome/room_mapping_set",
        scope="google_assistant",
        google_room_lang="en",
        mapping={
            a_liv.id: {"ha_name": "客厅", "google_room": "Living Room"},
            a_study.id: {"ha_name": "书房", "google_room": "Study"},
        },
    )
    assert gg_res["ok"] is True
    assert gg_res["google_room_lang"] == "en"
    assert gg_res["by_area_id"][a_liv.id]["homekit_room"] == "HomeKit 客厅"
    assert gg_res["by_area_id"][a_liv.id]["google_room"] == "Living Room"

    # 3. Save Matter room table independently -> MUST preserve both HomeKit and Google
    _, _, mt_res = await ws(
        "unihome/room_mapping_set",
        scope="matter_bridge",
        matter_room_lang="en",
        mapping={
            a_liv.id: {"ha_name": "客厅", "matter_room": "Matter Living"},
            a_study.id: {"ha_name": "书房", "matter_room": "Study"},
        },
    )
    assert mt_res["ok"] is True
    assert mt_res["matter_room_lang"] == "en"
    row_liv = mt_res["by_area_id"][a_liv.id]
    assert row_liv["homekit_room"] == "HomeKit 客厅"
    assert row_liv["google_room"] == "Living Room"
    assert row_liv["matter_room"] == "Matter Living"

    # 4. Batch assign unassigned entity via WS room_manage
    _, _, ba_res = await ws(
        "unihome/room_manage",
        action="batch_assign",
        assignments=[{"area_id": a_liv.id, "entity_ids": ["light.un_living"]}],
    )
    assert ba_res["ok"] is True
    assert ba_res["action"] == "batch_assign"
    assert "light.un_living" in ba_res["action_result"]["updated_entities"]
    assert ba_res["audit"]["counts"]["unassigned"] == 0

    # 5. async_curate_apply(homekit, dry_run=True) exposes setup_sheet
    plan_res = await async_curate_apply(hass, "homekit", dry_run=True)
    assert "setup_sheet" in plan_res
    assert isinstance(plan_res["setup_sheet"], list)

    # 6. WS ecosystem_curate_plan accepts reset_changed_types across all targets without schema error
    _, _, gg_plan = await ws(
        "unihome/ecosystem_curate_plan",
        target="google_assistant",
        reset_changed_types=False,
        include_multi_bridge_plan=True,
    )
    assert gg_plan["target"] == "google_assistant"
    _, _, mt_plan = await ws(
        "unihome/ecosystem_curate_plan",
        target="matter_bridge",
        reset_changed_types=False,
        include_multi_bridge_plan=True,
    )
    assert mt_plan["target"] == "matter_bridge"
