"""Update platform: MIoT & UniHome hub firmware OTA entities plus ESPHome OTA entities."""
from __future__ import annotations

from typing import Any

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.const import EntityCategory

from unihome.core.values import safe_bool, safe_int

from ._platform_helpers import make_platform_setup, unsupported_error
from .entity import UniHomeEntity
from .runtime import sw_version


class UniHomeUpdate(UniHomeEntity, UpdateEntity):
    """Firmware update entity for MIoT OTA services and UniHome-managed hubs."""

    __slots__ = ("_installing",)

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, rt: Any, info: Any, desc: Any, use_device_name: bool = False) -> None:
        super().__init__(rt, info, desc, use_device_name)
        self._installing = False
        features = UpdateEntityFeature(0)
        if self.has_action("install"):
            features |= UpdateEntityFeature.INSTALL
        if self.has("progress") or self.has("in_progress"):
            features |= UpdateEntityFeature.PROGRESS
        self._attr_supported_features = features

    @property
    def installed_version(self) -> str | None:
        if self.has("installed_version"):
            raw = self.pv("installed_version")
            if raw is not None and str(raw).strip():
                return str(raw).strip()
        return sw_version(self.info)

    @property
    def latest_version(self) -> str | None:
        if self.has("latest_version"):
            raw = self.pv("latest_version")
            if raw is not None and str(raw).strip():
                return str(raw).strip()
        extra = getattr(self.info, "extra", None) or {}
        latest = extra.get("latest_fw_version") or extra.get("latest_version")
        if latest is not None and str(latest).strip():
            return str(latest).strip()
        return self.installed_version

    @property
    def in_progress(self) -> bool | int:
        if self.has("progress"):
            pct = safe_int(self.pv("progress"))
            if pct is not None and 0 < pct < 100:
                return pct
        if self.has("in_progress"):
            v = safe_bool(self.pv("in_progress"))
            if v is not None:
                return v
            desc = (self.pv_describe("in_progress") or "").strip().lower()
            if any(k in desc for k in ("upgrading", "downloading", "installing", "升级中", "下载中")):
                return True
        return self._installing

    @property
    def release_summary(self) -> str | None:
        if self.has("release_summary"):
            raw = self.pv("release_summary")
            if raw is not None and str(raw).strip():
                return str(raw).strip()
        extra = getattr(self.info, "extra", None) or {}
        summary = extra.get("fw_changelog") or extra.get("release_summary")
        return str(summary).strip() if summary else None

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        if not self.has_action("install"):
            raise unsupported_error(self, "install")
        self._installing = True
        if getattr(self, "hass", None) is not None:
            self.async_write_ha_state()
        try:
            await self.async_run_action("install")
        finally:
            self._installing = False
            if getattr(self, "hass", None) is not None:
                self.async_write_ha_state()


async_setup_entry = make_platform_setup("update", UniHomeUpdate, esphome=True)
