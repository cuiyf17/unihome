from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag

ATTR_TONE = "tone"
ATTR_DURATION = "duration"
ATTR_VOLUME_LEVEL = "volume_level"


class SirenEntityFeature(IntFlag):
    TURN_ON = 1
    TURN_OFF = 2
    TONES = 4
    VOLUME_SET = 8
    DURATION = 16


class SirenEntity(Entity):
    _attr_is_on: bool | None = None
    _attr_available_tones: list[int | str] | dict[int, str] | None = None
    _attr_supported_features: SirenEntityFeature = SirenEntityFeature(0)

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def available_tones(self) -> list[int | str] | dict[int, str] | None:
        return self._attr_available_tones
