# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'test_r15_ha_entities' == '__init__' else _il.import_module('.test_r15_ha_entities', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def test_customizes_wiring_across_platforms():
    # icon + string-key values + duplicate/empty option disambiguation
    rt = FakeRt()
    rt.lists[(2, 1)] = [(0, ""), (1, "Normal"), (2, "Normal")]
    ent, _ = make(
        UniHomeEntity,
        {"value": (2, 1)},
        rt=rt,
        icon="mdi:fan",
        value_labels={"0": "Zero", 1: "Normal", "2": "Normal"},
    )
    assert ent.icon == "mdi:fan"
    assert ent.labels() == [(0, "Zero"), (1, "Normal (1)"), (2, "Normal (2)")]
    assert ent.label_of("value", 2) == "Normal (2)"
    assert ent.lookup_label("value", "Normal (2)") == 2

    # string-key values fallback in entity.vlist
    rt2 = FakeRt()
    ent2, _ = make(UniHomeEntity, {"value": (2, 1)}, rt=rt2, values={"0": "Off", "1": "On"})
    assert ent2.describe("value", 1) == "On"

    # alarm_control_panel string-key fallback
    alarm, _ = make(
        UniHomeAlarm,
        {"mode": (2, 1)},
        platform=Platform.ALARM_CONTROL_PANEL,
        arm_states={"0": "disarmed", "1": "armed_home"},
    )
    alarm.rt.values[(2, 1)] = 1
    assert alarm.alarm_state == "armed_home"

    # reverse_state on binary_sensor, binary_text, and device_trigger
    bs, rt_bs = make(
        UniHomeBinarySensor,
        {"value": (2, 1)},
        platform=Platform.BINARY_SENSOR,
        reverse_state=True,
    )
    rt_bs.values[(2, 1)] = True
    assert bs.is_on is False
    bt = UniHomeBinaryText(rt_bs, INFO, desc(Platform.SENSOR, {"value": (2, 1)}, reverse_state=True))
    assert bt.native_value == "Off"
    assert device_trigger._resolve_state_bool(rt_bs, "9001", bs.desc, "binary_sensor", True) is False

    # value_ratio on sensor and number
    sen = UniHomeSensor(rt_bs, INFO, desc(Platform.SENSOR, {"value": (2, 1)}, value_ratio=0.01))
    rt_bs.values[(2, 1)] = 1234
    assert sen.native_value == 12.34

    num, rt_num = make(
        UniHomeNumber,
        {"value": (2, 1)},
        platform=Platform.NUMBER,
        min=0,
        max=100,
        step=1,
        value_ratio=0.1,
    )
    assert (num.native_min_value, num.native_max_value, num.native_step) == (0.0, 10.0, 0.1)
    rt_num.values[(2, 1)] = 45
    assert num.native_value == 4.5
    await num.async_set_native_value(4.5)
    assert rt_num.last == {(2, 1): 45}

    # button params
    btn, rt_btn = make(
        UniHomeButton,
        {},
        actions={"press": (2, 1)},
        platform=Platform.BUTTON,
        params=[42, "ok"],
    )
    await btn.async_press()
    assert rt_btn.actions == [(2, 1, (42, "ok"))]

    # cover customizes + status-based is_closed
    cov, rt_cov = make(
        UniHomeCover,
        {"motor": (2, 1), "position": (2, 2), "target_position": (2, 3), "status": (2, 4)},
        platform=Platform.COVER,
        motor_values={"open": 1, "close": 2, "stop": 0},
        motor_reverse=True,
        position_reverse=True,
        cover_position_mapping={0: 0, 1: 50, 2: 100},
        deviated_position=3,
    )
    rt_cov.lists[(2, 4)] = [(1, "Closed"), (2, "Opened")]
    rt_cov.values[(2, 2)] = 1
    assert cov.current_cover_position == 50
    rt_cov.values[(2, 2)] = 0  # reversed -> 100, within deviated_position=3 -> 100
    assert cov.current_cover_position == 100
    rt_cov.values[(2, 4)] = 1  # status "Closed" with position_reverse -> is_closed=False
    assert cov.is_closed is False
    await cov.async_open_cover()
    assert rt_cov.last == {(2, 1): 2}  # motor_reverse sends close command

    # target2current_position
    cov2, rt_cov2 = make(
        UniHomeCover,
        {"position": (2, 2), "target_position": (2, 3)},
        platform=Platform.COVER,
        target2current_position=True,
    )
    rt_cov2.values.update({(2, 2): 10, (2, 3): 80})
    assert cov2.current_cover_position == 80
