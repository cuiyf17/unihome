from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum
from homeassistant.exceptions import HomeAssistantError


class MediaPlayerState(StrEnum):
    OFF = "off"
    ON = "on"
    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"


class MediaPlayerDeviceClass(StrEnum):
    TV = "tv"
    SPEAKER = "speaker"
    RECEIVER = "receiver"


class MediaPlayerEntityFeature(IntFlag):
    PAUSE = 1
    VOLUME_SET = 4
    VOLUME_MUTE = 8
    PREVIOUS_TRACK = 16
    NEXT_TRACK = 32
    TURN_ON = 128
    TURN_OFF = 256
    STOP = 4096
    PLAY = 16384


class MediaPlayerEntity(Entity):
    _attr_state: MediaPlayerState | None = None
    _attr_volume_level: float | None = None
    _attr_is_volume_muted: bool | None = None
    _attr_media_title: str | None = None
    _attr_source: str | None = None
    _attr_source_list: list[str] | None = None

    @property
    def volume_level(self) -> float | None:
        return self._attr_volume_level

    @property
    def is_volume_muted(self) -> bool | None:
        return self._attr_is_volume_muted

    @property
    def media_title(self) -> str | None:
        return self._attr_media_title

    @property
    def source(self) -> str | None:
        return self._attr_source

    @property
    def source_list(self) -> list[str] | None:
        return self._attr_source_list


class BrowseError(HomeAssistantError):
    pass


class MediaClass(StrEnum):
    DIRECTORY = "directory"
    VIDEO = "video"
    IMAGE = "image"
    MUSIC = "music"
    TRACK = "track"
    URL = "url"


class MediaType(StrEnum):
    VIDEO = "video"
    IMAGE = "image"
    MUSIC = "music"
    URL = "url"
