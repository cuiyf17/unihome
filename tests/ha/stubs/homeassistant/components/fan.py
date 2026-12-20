from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag


class FanEntityFeature(IntFlag):
    SET_SPEED = 1
    OSCILLATE = 2
    DIRECTION = 4
    PRESET_MODE = 8
    TURN_OFF = 16
    TURN_ON = 32


class FanEntity(Entity):
    _attr_is_on: bool | None = None
    _attr_percentage: int | None = None
    _attr_speed_count: int = 100
    _attr_oscillating: bool | None = None
    _attr_current_direction: str | None = None
    _attr_preset_mode: str | None = None
    _attr_preset_modes: list[str] | None = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def percentage(self) -> int | None:
        return self._attr_percentage

    @property
    def speed_count(self) -> int:
        return self._attr_speed_count

    @property
    def percentage_step(self) -> float:
        return 100 / self.speed_count

    @property
    def oscillating(self) -> bool | None:
        return self._attr_oscillating

    @property
    def current_direction(self) -> str | None:
        return self._attr_current_direction

    @property
    def preset_mode(self) -> str | None:
        return self._attr_preset_mode

    @property
    def preset_modes(self) -> list[str] | None:
        return self._attr_preset_modes
