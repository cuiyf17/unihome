from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum


class HVACMode(StrEnum):
    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    HEAT_COOL = "heat_cool"
    AUTO = "auto"
    DRY = "dry"
    FAN_ONLY = "fan_only"


class HVACAction(StrEnum):
    COOLING = "cooling"
    DEFROSTING = "defrosting"
    DRYING = "drying"
    FAN = "fan"
    HEATING = "heating"
    IDLE = "idle"
    OFF = "off"
    PREHEATING = "preheating"


class ClimateEntityFeature(IntFlag):
    TARGET_TEMPERATURE = 1
    TARGET_TEMPERATURE_RANGE = 2
    TARGET_HUMIDITY = 4
    FAN_MODE = 8
    PRESET_MODE = 16
    SWING_MODE = 32
    TURN_OFF = 128
    TURN_ON = 256
    SWING_HORIZONTAL_MODE = 512


class ClimateEntity(Entity):
    _attr_native_temperature_unit: str | None = None
    _attr_hvac_mode: HVACMode | str | None = None
    _attr_hvac_modes: list[HVACMode | str] = []
    _attr_hvac_action: str | None = None
    _attr_fan_mode: str | None = None
    _attr_fan_modes: list[str] | None = None
    _attr_preset_mode: str | None = None
    _attr_preset_modes: list[str] | None = None
    _attr_swing_mode: str | None = None
    _attr_swing_modes: list[str] | None = None
    _attr_swing_horizontal_mode: str | None = None
    _attr_swing_horizontal_modes: list[str] | None = None
    _attr_min_temp: float = 7.0
    _attr_max_temp: float = 35.0
    _attr_min_humidity: float = 30.0
    _attr_max_humidity: float = 99.0
    _attr_target_temperature_step: float | None = None
    _attr_precision: float = 0.1
    _attr_current_humidity: float | None = None
    _attr_target_humidity: float | None = None
    native_current_temperature: float | None = None
    native_target_temperature: float | None = None
    native_target_temperature_high: float | None = None
    native_target_temperature_low: float | None = None

    @property
    def native_temperature_unit(self):
        return getattr(self, "_attr_native_temperature_unit", getattr(self, "_attr_temperature_unit", None))

    @property
    def temperature_unit(self):
        return self.native_temperature_unit

    @property
    def current_temperature(self):
        return self.native_current_temperature

    @property
    def target_temperature(self):
        return self.native_target_temperature

    @property
    def hvac_mode(self):
        return self._attr_hvac_mode

    @property
    def hvac_modes(self):
        return self._attr_hvac_modes

    @property
    def hvac_action(self):
        return self._attr_hvac_action

    @property
    def fan_mode(self):
        return self._attr_fan_mode

    @property
    def fan_modes(self):
        return self._attr_fan_modes

    @property
    def preset_mode(self):
        return self._attr_preset_mode

    @property
    def preset_modes(self):
        return self._attr_preset_modes

    @property
    def swing_mode(self):
        return self._attr_swing_mode

    @property
    def swing_modes(self):
        return self._attr_swing_modes

    @property
    def min_temp(self):
        return self._attr_min_temp

    @property
    def max_temp(self):
        return self._attr_max_temp

    @property
    def target_temperature_step(self):
        return self._attr_target_temperature_step

    @property
    def precision(self):
        return self._attr_precision

    @property
    def current_humidity(self):
        return self._attr_current_humidity

    @property
    def target_humidity(self):
        return self._attr_target_humidity

    @property
    def min_humidity(self):
        return self._attr_min_humidity

    @property
    def max_humidity(self):
        return self._attr_max_humidity
