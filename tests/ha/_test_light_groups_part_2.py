# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_light_groups' == '__init__' else _il.import_module('.test_light_groups', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_light_group_sync_adaptive_debounce_ha_fast_vs_local_vs_flex_skew(hass, monkeypatch):
    """Verify HA-fast (0.03s), local non-Mesh (0.12s), mesh/cloud (0.20s), flex-skew EWMA & clean-sync decay."""
    import custom_components.unihome.core.light_groups as lg_mod

    hass.states = _FakeStates()
    for eid in ("light.l1", "light.l2", "light.l3"):
        hass.states.async_set(eid, "off", {})

    transports = {"d1": "miio_lan", "d2": "xiaomihub", "d3": "esphome_mesh"}
    rt = SimpleNamespace(
        manager=SimpleNamespace(
            objects={
                "u1": SimpleNamespace(entity_id="light.l1", did="d1"),
                "u2": SimpleNamespace(entity_id="light.l2", did="d2"),
                "u3": SimpleNamespace(entity_id="light.l3", did="d3"),
            }
        ),
        route=lambda did: {"kind": transports[did]},
    )
    ent, _ = _mk_sync_group(hass, ["light.l1", "light.l2", "light.l3"], rt=rt)
    ent._refresh_consensus()

    scheduled: list[float] = []
    orig_sched = ent._schedule_sync_check

    def _spy_sched(delay_s: float) -> None:
        scheduled.append(round(float(delay_s), 4))
        orig_sched(delay_s)

    monkeypatch.setattr(ent, "_schedule_sync_check", _spy_sched)

    # 1. All 3 available (d3 is esphome_mesh) + external push -> _SYNC_DEBOUNCE_MESH_CLOUD_S (0.20s).
    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            }
        )
    )
    assert scheduled[-1] == lg_mod._SYNC_DEBOUNCE_MESH_CLOUD_S

    # 2. Reset unanimous, mark l3 unavailable -> all available members are local non-Mesh -> 0.12s.
    ent._cancel_sync_work()
    hass.states.async_set("light.l1", "off", {})
    hass.states.async_set("light.l2", "off", {})
    hass.states.async_set("light.l3", "unavailable", {})
    ent._on_member_event()
    scheduled.clear()

    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            }
        )
    )
    assert scheduled[-1] == lg_mod._SYNC_DEBOUNCE_LOCAL_S

    # 3. HA-originated single-member control (Context with user_id) -> 0.03s!
    ent._cancel_sync_work()
    hass.states.async_set("light.l1", "off", {})
    ent._on_member_event()
    scheduled.clear()

    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            context=Context(user_id="user_abc"),
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            },
        )
    )
    assert scheduled[-1] == lg_mod._SYNC_DEBOUNCE_HA_S

    # 4. Flex-switch skew: l3 back online as local too, l1 flips ON then l2 flips ON within <= 1.0s.
    ent._cancel_sync_work()
    transports["d3"] = "central_mips"
    for eid in ("light.l1", "light.l2", "light.l3"):
        hass.states.async_set(eid, "off", {})
    ent._on_member_event()
    scheduled.clear()

    hass.states.async_set("light.l1", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l1",
                "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
            }
        )
    )
    assert scheduled[-1] == lg_mod._SYNC_DEBOUNCE_LOCAL_S
    # 2nd member l2 flips ON within <= 1.0s -> bumps _flex_skew_s, resets _flex_clean_syncs, caps sliding window!
    hass.states.async_set("light.l2", "on", {})
    ent._on_member_event(
        SimpleNamespace(
            data={
                "entity_id": "light.l2",
                "old_state": SimpleNamespace(entity_id="light.l2", state="off"),
                "new_state": SimpleNamespace(entity_id="light.l2", state="on"),
            }
        )
    )
    expected_skew = round(min(0.55, lg_mod._SYNC_DEBOUNCE_LOCAL_S * 1.4 + 0.04), 4)
    assert round(ent._flex_skew_s, 4) == expected_skew
    assert ent._flex_clean_syncs == 0
    assert scheduled[-1] <= expected_skew

    # 5. Consecutive single-member-only syncs decay _flex_skew_s slowly back toward base.
    ent._cancel_sync_work()
    skew_before_decay = ent._flex_skew_s
    for step_idx in range(4):
        for eid in ("light.l1", "light.l2", "light.l3"):
            hass.states.async_set(eid, "off", {})
        ent._on_member_event()
        hass.states.async_set("light.l1", "on", {})
        ent._on_member_event(
            SimpleNamespace(
                data={
                    "entity_id": "light.l1",
                    "old_state": SimpleNamespace(entity_id="light.l1", state="off"),
                    "new_state": SimpleNamespace(entity_id="light.l1", state="on"),
                }
            )
        )
        # Simulate sync completing cleanly with l2/l3 turning on.
        async def _complete_sync(_eids, turn_on):
            for eid in ("light.l2", "light.l3"):
                hass.states.async_set(eid, "on" if turn_on else "off", {})

        monkeypatch.setattr(ent, "_async_call_eids_on_off", _complete_sync)
        await ent._async_enforce_sync_on_off()
        assert ent._flex_clean_syncs == step_idx + 1
    assert ent._flex_skew_s < skew_before_decay
    ent._cancel_sync_work()
