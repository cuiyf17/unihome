"""Stub for homeassistant.components.camera matching HA 2026.12."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components._base import Entity, IntFlag
from homeassistant.components.camera.webrtc import (
    DATA_WEBRTC_PROVIDERS,
    CameraWebRTCProvider,
    WebRTCAnswer,
    WebRTCCandidate,
    WebRTCError,
    WebRTCSendMessage,
    async_register_webrtc_provider,
)

DOMAIN = "camera"


@dataclass
class Image:
    """Stub HA Camera Image."""

    content_type: str
    content: bytes


class CameraEntityFeature(IntFlag):
    ON_OFF = 1
    STREAM = 2


class Camera(Entity):
    _attr_is_on: bool | None = None
    _attr_is_recording: bool = False
    _attr_is_streaming: bool = False
    _attr_motion_detection_enabled: bool = False
    _attr_supported_features: CameraEntityFeature = CameraEntityFeature(0)
    _attr_frame_interval: float = 0.5
    _attr_brand: str | None = None
    _attr_model: str | None = None
    _webrtc_provider: CameraWebRTCProvider | None = None

    def __init__(self) -> None:
        self.stream = None
        self.stream_options: dict[str, Any] = {}
        self._webrtc_provider = None

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def is_recording(self) -> bool:
        return self._attr_is_recording

    @property
    def is_streaming(self) -> bool:
        return self._attr_is_streaming

    @property
    def motion_detection_enabled(self) -> bool:
        return self._attr_motion_detection_enabled

    @property
    def frame_interval(self) -> float:
        return self._attr_frame_interval

    @property
    def brand(self) -> str | None:
        return self._attr_brand

    @property
    def model(self) -> str | None:
        return self._attr_model

    @property
    def webrtc_provider(self) -> CameraWebRTCProvider | None:
        return getattr(self, "_webrtc_provider", None)

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        return None

    async def stream_source(self) -> str | None:
        return None

    async def async_turn_on(self) -> None:
        pass

    async def async_turn_off(self) -> None:
        pass

    async def async_enable_motion_detection(self) -> None:
        pass

    async def async_disable_motion_detection(self) -> None:
        pass

    async def async_refresh_providers(self, *, write_state: bool = True) -> None:
        """Refresh WebRTC provider bindings matching HA 2026.12 lifecycle."""
        old_provider = getattr(self, "_webrtc_provider", None)
        new_provider = None
        if not getattr(self, "_supports_native_async_webrtc", False) and self.hass is not None:
            providers = list(self.hass.data.get(DATA_WEBRTC_PROVIDERS) or ())
            source = await self.stream_source()
            if source:
                for prov in providers:
                    if prov.async_is_supported(source):
                        new_provider = prov
                        break
        if old_provider == new_provider:
            return
        if old_provider is not None:
            await old_provider.async_unregister_camera(self)
        if new_provider is not None:
            await new_provider.async_register_camera(self)
        self._webrtc_provider = new_provider
        if write_state and getattr(self, "hass", None) is not None:
            self.async_write_ha_state()


async def async_get_image(
    hass: Any,
    entity_id: str,
    timeout: int = 10,
    width: int | None = None,
    height: int | None = None,
) -> Image:
    """Stub async_get_image."""
    ent = (hass.data.get("_entities") or {}).get(entity_id) if hasattr(hass, "data") else None
    if ent is not None:
        raw = await ent.async_camera_image(width=width, height=height)
        if raw is not None:
            return Image(content_type="image/jpeg", content=raw)
    raise ValueError(f"Unable to get image for {entity_id}")


__all__ = [
    "Camera",
    "CameraEntityFeature",
    "CameraWebRTCProvider",
    "DATA_WEBRTC_PROVIDERS",
    "DOMAIN",
    "Image",
    "WebRTCAnswer",
    "WebRTCCandidate",
    "WebRTCError",
    "WebRTCSendMessage",
    "async_get_image",
    "async_register_webrtc_provider",
]
