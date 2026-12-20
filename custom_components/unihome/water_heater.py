"""Water heater platform: on/off, target temperature, operation mode."""
from __future__ import annotations

from typing import Any

from homeassistant.components.water_heater import WaterHeaterEntity, WaterHeaterEntityFeature
from homeassistant.const import ATTR_TEMPERATURE, STATE_OFF

from unihome.core.values import safe_bool, safe_float

from ._platform_helpers import alias_legacy_temperature_props, const_role_method, make_platform_setup
from .entity import UniHomeEntity

F = WaterHeaterEntityFeature
DEFAULT_MODE = "on"
KETTLE_DEFAULT_TARGET = 55
KETTLE_MIN_TEMP = 40
KETTLE_MAX_TEMP = 99
KETTLE_BOIL_TEMP = 99
KETTLE_KEEP_WARM_MINUTES = 480
KETTLE_BOIL_MODE = "boil"


class UniHomeWaterHeater(UniHomeEntity, WaterHeaterEntity):
    __slots__ = ()

    async_turn_on = const_role_method("on", True)
    async_turn_off = const_role_method("on", False)

    @property
    def native_target_temperature(self) -> float | None:
        return safe_float(self.pv("target_temperature"))

    @property
    def native_current_temperature(self) -> float | None:
        return safe_float(self.pv("current_temperature"))

    def __init__(self, rt, info, desc, use_device_name=False) -> None:
        super().__init__(rt, info, desc, use_device_name)
        self.init_temperature_range(WaterHeaterEntity, desc, with_step=True)
        has_on = self.has("on")
        mode_descs = self.vlist_descriptions("mode")
        modes = mode_descs or ([DEFAULT_MODE] if has_on else [])
        self._attr_operation_list = ([STATE_OFF] if has_on else []) + modes
        f = F(0)
        if self.has("target_temperature"):
            f |= F.TARGET_TEMPERATURE
        if has_on:
            f |= F.ON_OFF
        if has_on or mode_descs:
            f |= F.OPERATION_MODE
        self._attr_supported_features = f

    @property
    def current_operation(self) -> str | None:
        on_b = safe_bool(self.pv("on")) if self.has("on") else None
        if on_b is False:
            return STATE_OFF
        desc = self.pv_describe("mode")
        if desc is not None:
            return desc
        return DEFAULT_MODE if on_b else None

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if ATTR_TEMPERATURE in kwargs:
            await self.async_set_roles({"target_temperature": kwargs[ATTR_TEMPERATURE]})

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        if operation_mode == STATE_OFF:
            if self.has("on"):
                await self.async_set_roles({"on": False})
                return
            for v, d in self.vlist("mode"):
                if d.strip().lower() in ("off", "idle", "stop"):
                    await self.async_set_roles({"mode": v})
                    return
            return
        values: dict[str, Any] = {"on": True} if self.has("on") else {}
        if operation_mode != DEFAULT_MODE and self.vlist("mode"):
            values["mode"] = self.lookup("mode", operation_mode)
        await self.async_set_roles(values)


alias_legacy_temperature_props(UniHomeWaterHeater, WaterHeaterEntity)


class UniHomeKettleWaterHeater(UniHomeWaterHeater):
    """Thermostatic kettle such as ``yunmi.kettle.v19``.

    The kettle has no ``on`` property. Keep-warm is capped at 8 hours and
    the device stops itself; a dedicated ``boil`` operation performs a
    one-shot boil without entering the keep-warm state machine. It leaves
    ``Idle`` only when
    ``target-temperature``, ``auto-keep-warm``, ``keep-warm-temperature``,
    ``keep-warm-time``, ``target-mode`` and ``heat-mode``/``boil-mode`` arrive in one
    ``set_properties`` frame, so every start is written as a single bundle.

    Water already hotter than the target is left to cool down to it (``heat-mode``
    with ``target-mode = 0``); colder water is boiled first and then falls back to
    the target (``boil-mode`` with ``target-mode = 1``).
    """

    __slots__ = ()

    def __init__(self, rt, info, desc, use_device_name=False) -> None:
        super().__init__(rt, info, desc, use_device_name)
        self._attr_operation_list = [STATE_OFF, DEFAULT_MODE, KETTLE_BOIL_MODE]
        self._attr_supported_features = F.TARGET_TEMPERATURE | F.ON_OFF | F.OPERATION_MODE

    @property
    def current_operation(self) -> str | None:
        status = safe_float(self.pv("status"))
        if status is not None and int(status) == 0:
            return STATE_OFF
        return DEFAULT_MODE

    async def async_turn_on(self) -> None:
        await self._async_start(self.native_target_temperature or KETTLE_DEFAULT_TARGET)

    async def async_turn_off(self) -> None:
        if self.has_action("stop"):
            await self.async_run_action("stop")

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if ATTR_TEMPERATURE in kwargs:
            await self._async_start(kwargs[ATTR_TEMPERATURE])

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        if operation_mode == STATE_OFF:
            await self.async_turn_off()
        elif operation_mode == KETTLE_BOIL_MODE:
            await self._async_boil()
        else:
            await self.async_turn_on()

    def _keep_warm_minutes(self) -> int:
        raw = safe_float(self.pv("keep_warm_time"))
        if raw is None or raw < 60:
            return KETTLE_KEEP_WARM_MINUTES
        return min(KETTLE_KEEP_WARM_MINUTES, int(raw))

    async def _async_boil(self) -> None:
        """Start a one-shot boil without enabling keep-warm."""
        await self.async_set_roles({"heat_temperature": KETTLE_BOIL_TEMP})

    async def _async_start(self, target: Any) -> None:
        raw = safe_float(target)
        t = KETTLE_DEFAULT_TARGET if raw is None else int(round(raw))
        t = max(KETTLE_MIN_TEMP, min(KETTLE_MAX_TEMP, t))
        minutes = self._keep_warm_minutes()
        current = safe_float(self.pv("current_temperature")) or 0.0
        boil = current < t
        heat = KETTLE_BOIL_TEMP if boil else t
        values: dict[str, Any] = {
            # 顺序即下发顺序：2.4, 2.5, 2.6, 3.1, 3.11, 3.12/3.13
            "heat_temperature": heat,
            "auto_keep_warm": True,
            "target_temperature": t,
            "keep_warm_time": minutes,
            "target_mode": 1 if boil else 0,
        }
        if boil:
            values["boil_mode"] = f"{KETTLE_BOIL_TEMP},1,{t},{minutes}"
        else:
            values["heat_mode"] = f"{t},1,{t},{minutes}"
        await self.async_set_roles(values)


def _water_heater_factory(rt, info, desc, use_device_name=False):
    cls = UniHomeKettleWaterHeater if desc.options.get("kettle") else UniHomeWaterHeater
    return cls(rt, info, desc, use_device_name)


async_setup_entry = make_platform_setup("water_heater", _water_heater_factory, esphome=True)
