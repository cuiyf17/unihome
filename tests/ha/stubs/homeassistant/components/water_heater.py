from __future__ import annotations


from homeassistant.components._base import Entity, IntFlag

STATE_ECO = "eco"


class WaterHeaterEntityFeature(IntFlag):
    TARGET_TEMPERATURE = 1
    OPERATION_MODE = 2
    AWAY_MODE = 4
    ON_OFF = 8


class WaterHeaterEntity(Entity):
    _attr_native_temperature_unit: str | None = None
    _attr_native_current_temperature: float | None = None
    _attr_native_target_temperature: float | None = None
    _attr_native_target_temperature_high: float | None = None
    _attr_native_target_temperature_low: float | None = None
    _attr_min_temp: float = 43.0
    _attr_max_temp: float = 60.0
    _attr_precision: float = 1.0
    _attr_target_temperature_step: float | None = None
    _attr_current_operation: str | None = None
    _attr_operation_list: list[str] | None = None
    _attr_is_away_mode_on: bool | None = None

    @property
    def native_temperature_unit(self) -> str | None:
        return getattr(self, "_attr_native_temperature_unit", getattr(self, "_attr_temperature_unit", None))

    @property
    def temperature_unit(self) -> str | None:
        return self.native_temperature_unit

    @property
    def native_current_temperature(self) -> float | None:
        return self._attr_native_current_temperature

    @property
    def current_temperature(self) -> float | None:
        return self.native_current_temperature

    @property
    def native_target_temperature(self) -> float | None:
        return self._attr_native_target_temperature

    @property
    def target_temperature(self) -> float | None:
        return self.native_target_temperature

    @property
    def native_target_temperature_high(self) -> float | None:
        return self._attr_native_target_temperature_high

    @property
    def native_target_temperature_low(self) -> float | None:
        return self._attr_native_target_temperature_low

    @property
    def min_temp(self) -> float:
        return self._attr_min_temp

    @property
    def max_temp(self) -> float:
        return self._attr_max_temp

    @property
    def precision(self) -> float:
        return self._attr_precision

    @property
    def target_temperature_step(self) -> float | None:
        return self._attr_target_temperature_step

    @property
    def current_operation(self) -> str | None:
        return self._attr_current_operation

    @property
    def operation_list(self) -> list[str] | None:
        return self._attr_operation_list

    @property
    def is_away_mode_on(self) -> bool | None:
        return self._attr_is_away_mode_on
