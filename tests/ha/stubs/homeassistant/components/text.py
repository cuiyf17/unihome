from __future__ import annotations

from homeassistant.components._base import Entity, StrEnum


class TextMode(StrEnum):
    TEXT = "text"
    PASSWORD = "password"


class TextEntity(Entity):
    _attr_mode: TextMode = TextMode.TEXT
    _attr_native_min: int = 0
    _attr_native_max: int = 255
    _attr_native_value: str | None = None
    _attr_pattern: str | None = None

    @property
    def mode(self) -> TextMode:
        return self._attr_mode

    @property
    def native_min(self) -> int:
        return self._attr_native_min

    @property
    def native_max(self) -> int:
        return self._attr_native_max

    @property
    def native_value(self) -> str | None:
        return self._attr_native_value

    @property
    def pattern(self) -> str | None:
        return self._attr_pattern
