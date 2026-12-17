from __future__ import annotations

from homeassistant.components._base import StrEnum
from homeassistant.helpers.entity import Entity


class SwitchDeviceClass(StrEnum):
    OUTLET = "outlet"
    SWITCH = "switch"


class SwitchEntity(Entity):
    _attr_is_on: bool | None = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on
