from __future__ import annotations

from typing import Any


class FloorRegistry:
    def __init__(self) -> None:
        self.floors: dict[str, Any] = {}

    def async_get_floor(self, floor_id: str) -> Any:
        return self.floors.get(floor_id)


def async_get(hass: Any) -> FloorRegistry:
    return hass.data.setdefault("_floor_registry", FloorRegistry())
