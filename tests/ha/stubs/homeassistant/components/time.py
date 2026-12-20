from __future__ import annotations

from datetime import time

from homeassistant.components._base import Entity


class TimeEntity(Entity):
    _attr_native_value: time | None = None

    @property
    def native_value(self) -> time | None:
        return self._attr_native_value
