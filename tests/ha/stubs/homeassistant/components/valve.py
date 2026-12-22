from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum

ATTR_CURRENT_POSITION = "current_position"
ATTR_POSITION = "position"


class ValveDeviceClass(StrEnum):
    WATER = "water"
    GAS = "gas"


class ValveEntityFeature(IntFlag):
    OPEN = 1
    CLOSE = 2
    SET_POSITION = 4
    STOP = 8


class ValveEntity(Entity):
    _attr_current_valve_position: int | None = None
    _attr_is_closed: bool | None = None
    _attr_is_opening: bool | None = None
    _attr_is_closing: bool | None = None
    _attr_reports_position: bool = False
    _attr_supported_features: ValveEntityFeature = ValveEntityFeature(0)

    @property
    def reports_position(self) -> bool:
        return self._attr_reports_position

    @property
    def current_valve_position(self) -> int | None:
        return self._attr_current_valve_position

    @property
    def is_closed(self) -> bool | None:
        return self._attr_is_closed

    @property
    def is_opening(self) -> bool | None:
        return self._attr_is_opening

    @property
    def is_closing(self) -> bool | None:
        return self._attr_is_closing
