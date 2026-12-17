from __future__ import annotations

from homeassistant.components._base import Entity, IntFlag, StrEnum


class UpdateDeviceClass(StrEnum):
    FIRMWARE = "firmware"


class UpdateEntityFeature(IntFlag):
    INSTALL = 1
    SPECIFIC_VERSION = 2
    PROGRESS = 4
    BACKUP = 8
    RELEASE_NOTES = 16


class UpdateEntity(Entity):
    _attr_installed_version: str | None = None
    _attr_latest_version: str | None = None
    _attr_in_progress: bool = False
    _attr_release_summary: str | None = None
    _attr_release_url: str | None = None
    _attr_title: str | None = None

    @property
    def installed_version(self) -> str | None:
        return self._attr_installed_version

    @property
    def latest_version(self) -> str | None:
        return self._attr_latest_version

    @property
    def in_progress(self) -> bool:
        return self._attr_in_progress

    @property
    def release_summary(self) -> str | None:
        return self._attr_release_summary

    @property
    def release_url(self) -> str | None:
        return self._attr_release_url

    @property
    def title(self) -> str | None:
        return self._attr_title
