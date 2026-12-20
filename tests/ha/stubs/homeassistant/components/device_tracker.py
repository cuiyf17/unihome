from typing import Any

from homeassistant.components._base import Entity, StrEnum


class SourceType(StrEnum):
    GPS = "gps"
    ROUTER = "router"
    BLUETOOTH = "bluetooth"
    BLUETOOTH_LE = "bluetooth_le"


class TrackerEntity(Entity):
    @property
    def source_type(self) -> Any:
        return getattr(self, "_attr_source_type", None)
