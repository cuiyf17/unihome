from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum

ATTR_POSITION = "position"


class CoverDeviceClass(StrEnum):
    CURTAIN = "curtain"
    WINDOW = "window"
    SHADE = "shade"
    BLIND = "blind"


class CoverEntityFeature(IntFlag):
    OPEN = 1
    CLOSE = 2
    SET_POSITION = 4
    STOP = 8


class CoverEntity(Entity):
    _attr_current_cover_position: int | None = None
    _attr_current_cover_tilt_position: int | None = None
    _attr_is_closed: bool | None = None
    _attr_is_opening: bool | None = None
    _attr_is_closing: bool | None = None

    @property
    def current_cover_position(self) -> int | None:
        return self._attr_current_cover_position

    @property
    def current_cover_tilt_position(self) -> int | None:
        return self._attr_current_cover_tilt_position

    @property
    def is_closed(self) -> bool | None:
        return self._attr_is_closed

    @property
    def is_opening(self) -> bool | None:
        return self._attr_is_opening

    @property
    def is_closing(self) -> bool | None:
        return self._attr_is_closing
