from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum


class HumidifierAction(StrEnum):
    HUMIDIFYING = "humidifying"
    DRYING = "drying"
    IDLE = "idle"
    OFF = "off"


class HumidifierDeviceClass(StrEnum):
    HUMIDIFIER = "humidifier"
    DEHUMIDIFIER = "dehumidifier"


class HumidifierEntityFeature(IntFlag):
    MODES = 1


class HumidifierEntity(Entity):
    _attr_is_on: bool | None = None
    _attr_current_humidity: int | None = None
    _attr_target_humidity: int | None = None
    _attr_min_humidity: int = 0
    _attr_max_humidity: int = 100
    _attr_mode: str | None = None
    _attr_available_modes: list[str] | None = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def current_humidity(self) -> int | None:
        return self._attr_current_humidity

    @property
    def target_humidity(self) -> int | None:
        return self._attr_target_humidity

    @property
    def min_humidity(self) -> int:
        return self._attr_min_humidity

    @property
    def max_humidity(self) -> int:
        return self._attr_max_humidity

    @property
    def mode(self) -> str | None:
        return self._attr_mode

    @property
    def available_modes(self) -> list[str] | None:
        return self._attr_available_modes
