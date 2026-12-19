from __future__ import annotations

from typing import Any


class FloorRegistry:
    def __init__(self) -> None:
        self.floors: dict[str, Any] = {}


def async_get(hass: Any) -> FloorRegistry:
    return hass.data.setdefault("_floor_registry", FloorRegistry())
