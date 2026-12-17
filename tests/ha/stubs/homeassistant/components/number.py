from __future__ import annotations

from homeassistant.components._base import Entity, StrEnum


class NumberMode(StrEnum):
    AUTO = "auto"
    BOX = "box"
    SLIDER = "slider"


class NumberEntity(Entity):
    _attr_mode: NumberMode = NumberMode.AUTO
    _attr_native_min_value: float = 0.0
    _attr_native_max_value: float = 100.0
    _attr_native_step: float | None = None
    _attr_native_unit_of_measurement: str | None = None
    _attr_native_value: float | None = None

    @property
    def mode(self) -> NumberMode:
        return self._attr_mode

    @property
    def native_min_value(self) -> float:
        return self._attr_native_min_value

    @property
    def native_max_value(self) -> float:
        return self._attr_native_max_value

    @property
    def native_step(self) -> float | None:
        return self._attr_native_step

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._attr_native_unit_of_measurement

    @property
    def native_value(self) -> float | None:
        return self._attr_native_value
