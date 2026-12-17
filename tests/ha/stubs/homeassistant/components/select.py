from __future__ import annotations

from homeassistant.helpers.entity import Entity


class SelectEntity(Entity):
    _attr_current_option: str | None = None
    _attr_options: list[str] = []

    @property
    def current_option(self) -> str | None:
        return self._attr_current_option

    @property
    def options(self) -> list[str]:
        return self._attr_options
