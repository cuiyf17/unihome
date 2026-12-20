from __future__ import annotations

from homeassistant.components._base import IntFlag
from homeassistant.helpers.entity import Entity


class LockEntityFeature(IntFlag):
    OPEN = 1


class LockEntity(Entity):
    _attr_is_locked: bool | None = None
    _attr_is_locking: bool | None = None
    _attr_is_unlocking: bool | None = None
    _attr_is_jammed: bool | None = None
    _attr_is_open: bool | None = None
    _attr_changed_by: str | None = None

    @property
    def is_locked(self) -> bool | None:
        return self._attr_is_locked

    @property
    def is_locking(self) -> bool | None:
        return self._attr_is_locking

    @property
    def is_unlocking(self) -> bool | None:
        return self._attr_is_unlocking

    @property
    def is_jammed(self) -> bool | None:
        return self._attr_is_jammed

    @property
    def is_open(self) -> bool | None:
        return self._attr_is_open

    @property
    def changed_by(self) -> str | None:
        return self._attr_changed_by
