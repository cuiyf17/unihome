"""Kettle water_heater driver tests (yunmi.kettle.v19 style keep-warm)."""
from __future__ import annotations

from custom_components.unihome.water_heater import (
    KETTLE_BOIL_TEMP,
    KETTLE_KEEP_WARM_MINUTES,
    UniHomeKettleWaterHeater,
    UniHomeWaterHeater,
    _water_heater_factory,
)
from tests.tha2.conftest import FakeRt, INFO, desc, make
from unihome.core.entities import Platform

ROLES = {
    "current_temperature": (2, 1),
    "target_temperature": (2, 2),
    "heat_temperature": (2, 3),
    "auto_keep_warm": (2, 4),
    "keep_warm_time": (2, 5),
    "target_mode": (2, 6),
    "heat_mode": (2, 7),
    "boil_mode": (2, 8),
    "status": (2, 9),
}


def _kettle(rt: FakeRt | None = None):
    return make(
        UniHomeKettleWaterHeater,
        ROLES,
        rt=rt,
        platform=Platform.WATER_HEATER,
        temp_range=(40, 99, 1),
        actions={"stop": (3, 1)},
    )


def test_water_heater_factory_selects_kettle_driver():
    rt = FakeRt()
    kettle_desc = desc(Platform.WATER_HEATER, ROLES, temp_range=(40, 99, 1), kettle=True)
    base_desc = desc(Platform.WATER_HEATER, ROLES, temp_range=(40, 99, 1))
    assert isinstance(_water_heater_factory(rt, INFO, kettle_desc), UniHomeKettleWaterHeater)
    assert type(_water_heater_factory(rt, INFO, base_desc)) is UniHomeWaterHeater


def test_kettle_operation_list():
    wh, rt = _kettle()
    rt.values[(2, 9)] = 1
    assert wh.operation_list == ["off", "on", "boil"]
    assert wh.current_operation == "on"
    rt.values[(2, 9)] = 0
    assert wh.current_operation == "off"


async def test_kettle_boil_bundle_when_water_is_cold():
    wh, rt = _kettle()
    rt.values.update({(2, 1): 45, (2, 2): 55, (2, 5): 720, (2, 9): 1})
    await wh.async_set_temperature(temperature=60)
    assert rt.last == {
        (2, 3): KETTLE_BOIL_TEMP,
        (2, 4): True,
        (2, 2): 60,
        (2, 5): KETTLE_KEEP_WARM_MINUTES,
        (2, 6): 1,
        (2, 8): f"{KETTLE_BOIL_TEMP},1,60,{KETTLE_KEEP_WARM_MINUTES}",
    }
    await wh.async_set_operation_mode("boil")
    assert rt.last == {(2, 3): KETTLE_BOIL_TEMP}
    await wh.async_turn_off()
    assert rt.actions[-1] == (3, 1, ())


async def test_kettle_heat_mode_when_water_is_already_hot():
    wh, rt = _kettle()
    rt.values.update({(2, 1): 80, (2, 2): 55, (2, 5): 90, (2, 9): 1})
    await wh.async_set_temperature(temperature=60)
    assert rt.last == {
        (2, 3): 60,
        (2, 4): True,
        (2, 2): 60,
        (2, 5): 90,
        (2, 6): 0,
        (2, 7): "60,1,60,90",
    }
