from __future__ import annotations

from homeassistant.helpers.entity import Entity


class SwitchEntity(Entity):
    _attr_is_on: bool | None = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on
