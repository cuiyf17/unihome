"""Unit tests for the native kettle water_heater driver (e.g. yunmi.kettle.v19)."""
from __future__ import annotations

import pytest
from homeassistant.components.water_heater import WaterHeaterEntityFeature
from homeassistant.const import STATE_OFF

from custom_components.unihome.water_heater import (
    KETTLE_OP_BOIL,
    KETTLE_OP_KEEP_WARM,
    UniHomeKettleWaterHeater,
    UniHomeWaterHeater,
    _water_heater_factory,
)
from tests.tha2.conftest import INFO, FakeRt, desc
from unihome.core.entities import Platform

KETTLE_ROLES = {
    "status": (2, 1),
    "current_temperature": (2, 2),
    "target_temperature": (2, 3),
    "auto_keep_warm": (2, 4),
    "keep_warm_temperature": (2, 5),
    "keep_warm_time": (2, 6),
    "target_mode": (2, 7),
    "heat_mode": (2, 8),
    "boil_mode": (2, 9),
}


def _make_kettle(*, state: dict | None = None, actions: dict | None = None, extra_roles: dict | None = None):
    rt = FakeRt()
    rt.lists[(2, 1)] = [(1, "Idle"), (2, "Heating"), (3, "Keep Warm"), (4, "Cooling")]
    rt.lists[(2, 7)] = [(0, "Heat"), (1, "Boil")]
    if state:
        rt.values.update(state)
    roles = {**KETTLE_ROLES, **(extra_roles or {})}
    act = {"stop_work": (2, 1)} if actions is None else actions
    d = desc(
        Platform.WATER_HEATER,
        roles,
        actions=act,
        unit="°C",
        temp_range=(40, 99, 1),
        kettle=True,
    )
    ent = _water_heater_factory(rt, INFO, d)
    assert isinstance(ent, UniHomeKettleWaterHeater)
    return ent, rt


def test_water_heater_factory_selection():
    rt = FakeRt()
    regular_desc = desc(
        Platform.WATER_HEATER,
        {"on": (2, 1), "target_temperature": (2, 2), "current_temperature": (2, 3)},
        unit="°C",
        temp_range=(30, 75, 1),
    )
    kettle_desc = desc(
        Platform.WATER_HEATER,
        KETTLE_ROLES,
        actions={"stop_work": (2, 1)},
        unit="°C",
        temp_range=(40, 99, 1),
        kettle=True,
    )
    assert isinstance(_water_heater_factory(rt, INFO, regular_desc), UniHomeWaterHeater)
    assert isinstance(_water_heater_factory(rt, INFO, kettle_desc), UniHomeKettleWaterHeater)


def test_kettle_status_mapping_and_features():
    ent, rt = _make_kettle(state={(2, 1): 1, (2, 2): 25, (2, 3): 99, (2, 4): True, (2, 5): 55, (2, 6): 120})
    assert ent.operation_list == [STATE_OFF, KETTLE_OP_KEEP_WARM, KETTLE_OP_BOIL]
    assert ent.supported_features == (
        WaterHeaterEntityFeature.TARGET_TEMPERATURE
        | WaterHeaterEntityFeature.OPERATION_MODE
        | WaterHeaterEntityFeature.ON_OFF
    )
    assert ent.native_current_temperature == 25.0
    assert ent.native_target_temperature == 55.0
    assert ent.current_operation == STATE_OFF

    rt.values[(2, 1)] = 2
    assert ent.current_operation == KETTLE_OP_BOIL
    # With auto_keep_warm=True while boiling, target stays the keep-warm target (55).
    assert ent.native_target_temperature == 55.0
    # One-shot boil shows boil target (99).
    rt.values[(2, 4)] = False
    assert ent.native_target_temperature == 99.0

    rt.values[(2, 1)] = 3
    assert ent.current_operation == KETTLE_OP_KEEP_WARM
    rt.values[(2, 1)] = 4
    assert ent.current_operation == KETTLE_OP_KEEP_WARM

    # Raw numeric status fallback when no value list is present.
    rt.lists.pop((2, 1))
    rt.values[(2, 1)] = 1
    assert ent.current_operation == STATE_OFF
    rt.values[(2, 1)] = 2
    assert ent.current_operation == KETTLE_OP_BOIL
    rt.values[(2, 1)] = 3
    assert ent.current_operation == KETTLE_OP_KEEP_WARM
    rt.values[(2, 1)] = None
    assert ent.current_operation is None


async def test_kettle_cooling_keep_warm_bundle_atomic():
    ent, rt = _make_kettle(state={(2, 1): 1, (2, 2): 85, (2, 6): 120})
    await ent.async_set_temperature(temperature=55)
    assert len(rt.writes) == 1
    assert rt.writes[0] == {
        (2, 3): 55,
        (2, 4): True,
        (2, 5): 55,
        (2, 6): 120,
        (2, 7): 0,
        (2, 8): "55,1,55,120",
    }


async def test_kettle_heating_boil_keep_warm_bundle_atomic():
    ent, rt = _make_kettle(state={(2, 1): 1, (2, 2): 25, (2, 6): 180})
    await ent.async_set_temperature(temperature=55)
    assert len(rt.writes) == 1
    assert rt.writes[0] == {
        (2, 3): 99,
        (2, 4): True,
        (2, 5): 55,
        (2, 6): 180,
        (2, 7): 1,
        (2, 9): "99,1,55,180",
    }


async def test_kettle_keep_warm_time_capped_at_8h():
    ent, rt = _make_kettle(state={(2, 1): 1, (2, 2): 25, (2, 6): 1440})
    await ent.async_set_temperature(temperature=60)
    assert len(rt.writes) == 1
    assert rt.writes[0][(2, 6)] == 480
    assert rt.writes[0][(2, 9)] == "99,1,60,480"

    rt.writes.clear()
    rt.values[(2, 2)] = 90
    rt.values[(2, 6)] = 0
    await ent.async_set_temperature(temperature=60)
    assert len(rt.writes) == 1
    assert rt.writes[0][(2, 6)] == 480
    assert rt.writes[0][(2, 8)] == "60,1,60,480"


async def test_kettle_boil_keep_warm_and_turn_off_stop_work():
    ent, rt = _make_kettle(state={(2, 1): 1, (2, 2): 30, (2, 5): 50, (2, 6): 240})
    await ent.async_set_operation_mode(KETTLE_OP_BOIL)
    assert rt.writes == [{
        (2, 3): 99,
        (2, 4): False,
        (2, 7): 1,
        (2, 9): "99,0,50,240",
    }]

    rt.writes.clear()
    await ent.async_set_operation_mode(KETTLE_OP_KEEP_WARM)
    assert rt.writes == [{
        (2, 3): 99,
        (2, 4): True,
        (2, 5): 50,
        (2, 6): 240,
        (2, 7): 1,
        (2, 9): "99,1,50,240",
    }]

    await ent.async_set_operation_mode(STATE_OFF)
    await ent.async_turn_off()
    assert rt.actions == [(2, 1, ()), (2, 1, ())]

    with pytest.raises(ValueError):
        await ent.async_set_operation_mode("invalid")

    # Property fallback when stop_work is exposed as a property instead of an action.
    ent_prop, rt_prop = _make_kettle(
        state={(2, 1): 2},
        actions={},
        extra_roles={"stop_work": (2, 10)},
    )
    await ent_prop.async_turn_off()
    assert rt_prop.writes == [{(2, 10): True}]
    assert rt_prop.actions == []
