# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_esphome_mesh_health' == '__init__' else _il.import_module('.test_esphome_mesh_health', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def test_12_supply_binding_hardwired_vs_flex_and_shadow_mode() -> None:
    now = [0.0]
    cfg = HealthMonitorConfig(
        startup_grace_min_s=0.0,
        startup_grace_jitter_s=0.0,
        direct_jitter_max_s=0.0,
        probe_max_retries=1,
        shadow_mode=True,
    )
    tracker = MeshHealthTracker(cfg, clock=lambda: now[0], rng=lambda: 0.0)
    tracker.register("light_hw", PowerSource.MAINS, now=now[0])
    tracker.register("light_flex", PowerSource.MAINS, now=now[0])
    tracker.register_probe_candidate("light_hw", 2, 1, verified=True)
    tracker.register_supply_binding(
        PowerSupplyBinding("sw1", 2, ("light_hw",), SupplyBindingMode.EXPLICIT_HARDWIRED)
    )
    tracker.register_supply_binding(
        PowerSupplyBinding("sw2", 2, ("light_flex",), SupplyBindingMode.FLEX_SWITCH)
    )

    # Flex switch OFF does NOT trigger suspect.
    assert tracker.on_switch_state_change("sw2", 2, False, now=now[0]) == []
    assert tracker.state_of("light_flex") is HealthState.ONLINE

    # Hardwired switch OFF with is_flex_mode=True is ignored.
    assert tracker.on_switch_state_change("sw1", 2, False, is_flex_mode=True, now=now[0]) == []
    assert tracker.state_of("light_hw") is HealthState.ONLINE

    # Real hardwired switch OFF puts light into SUSPECT (NOT direct offline!).
    assert tracker.on_switch_state_change("sw1", 2, False, now=now[0]) == ["light_hw"]
    assert tracker.state_of("light_hw") is HealthState.SUSPECT

    # Shadow mode suppresses real offline transition while recording delta.
    res = tracker.record_probe_result("light_hw", outcome=ProbeOutcome.NO_RESPONSE, now=now[0])
    assert res is None
    assert tracker.state_of("light_hw") is HealthState.SUSPECT
    diag = tracker.diagnostics()
    assert diag["shadow_mode"] is True
    assert diag["shadow_deltas"] == 1
