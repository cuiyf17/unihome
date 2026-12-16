from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components._base import Entity, IntFlag


@dataclass(frozen=True)
class WebRTCAnswer:
    """Stub HA 2026.9+ WebRTCAnswer message."""

    answer: str


@dataclass(frozen=True)
class WebRTCCandidate:
    """Stub HA 2026.9+ WebRTCCandidate message."""

    candidate: object


@dataclass(frozen=True)
class WebRTCError:
    """Stub HA 2026.9+ WebRTCError message."""

    code: str
    message: str


WebRTCSendMessage = Callable[[WebRTCAnswer | WebRTCCandidate | WebRTCError], None]


class CameraEntityFeature(IntFlag):
    ON_OFF = 1
    STREAM = 2


class Camera(Entity):
    _attr_is_on: bool | None = None
    _attr_is_recording: bool = False
    _attr_is_streaming: bool = False
    _attr_motion_detection_enabled: bool = False
    _attr_supported_features: CameraEntityFeature = CameraEntityFeature(0)

    def __init__(self) -> None:
        self.stream = None
        self.stream_options: dict = {}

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
