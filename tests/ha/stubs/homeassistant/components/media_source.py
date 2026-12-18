from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from homeassistant.exceptions import HomeAssistantError


class MediaSourceError(HomeAssistantError):
    pass


class Unresolvable(MediaSourceError):
    pass


@dataclass
class PlayMedia:
    url: str
    mime_type: str
    path: Path | None = field(kw_only=True, default=None)


class BrowseMediaSource:
    def __init__(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)


@dataclass
class MediaSourceItem:
    hass: Any
    domain: str | None
    identifier: str
    target_media_player: str | None


class MediaSource:
    name: str | None = None

    def __init__(self, domain: str) -> None:
        self.domain = domain
