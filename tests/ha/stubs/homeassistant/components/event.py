"""Stub for homeassistant.components.event matching HA 2026.12."""
from __future__ import annotations

from typing import Any, final

from homeassistant.components._base import StrEnum
from homeassistant.helpers.entity import Entity


class EventDeviceClass(StrEnum):
    DOORBELL = "doorbell"
    BUTTON = "button"
    MOTION = "motion"


class EventEntity(Entity):
    _attr_event_types: list[str]

    @property
    def event_types(self) -> list[str]:
        if hasattr(self, "_attr_event_types"):
            return self._attr_event_types
        desc = getattr(self, "entity_description", None)
        if desc is not None and hasattr(desc, "event_types"):
            return desc.event_types
        return []

    @final
    def _trigger_event(self, event_type: str, event_attributes: dict[str, Any] | None = None) -> None:
        if event_type not in self.event_types:
            raise ValueError(event_type)
        self.__dict__["last_event"] = (event_type, dict(event_attributes or {}))
