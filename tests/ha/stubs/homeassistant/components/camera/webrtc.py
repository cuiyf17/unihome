"""Stub for homeassistant.components.camera.webrtc matching HA 2026.12."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import Camera

DATA_WEBRTC_PROVIDERS = "camera_webrtc_providers"


@dataclass(frozen=True)
class WebRTCAnswer:
    """Stub HA 2026.12 WebRTCAnswer message."""

    answer: str


@dataclass(frozen=True)
class WebRTCCandidate:
    """Stub HA 2026.12 WebRTCCandidate message."""

    candidate: object


@dataclass(frozen=True)
class WebRTCError:
    """Stub HA 2026.12 WebRTCError message."""

    code: str
    message: str


WebRTCSendMessage = Callable[[WebRTCAnswer | WebRTCCandidate | WebRTCError], None]


class CameraWebRTCProvider(ABC):
    """WebRTC provider ABC matching HA 2026.12."""

    @property
    @abstractmethod
    def domain(self) -> str:
        """Return the integration domain of the provider."""

    @abstractmethod
    def async_is_supported(self, stream_source: str) -> bool:
        """Determine if the provider supports the stream source."""

    @abstractmethod
    async def async_handle_async_webrtc_offer(
        self,
        camera: Camera,
        offer_sdp: str,
        session_id: str,
        send_message: WebRTCSendMessage,
    ) -> None:
        """Handle the WebRTC offer and return the answer via the provided callback."""

    @abstractmethod
    async def async_on_webrtc_candidate(
        self, session_id: str, candidate: Any
    ) -> None:
        """Handle the WebRTC candidate."""

    def async_close_session(self, session_id: str) -> None:
        """Close the session."""
        return None

    async def async_get_image(
        self,
        camera: Camera,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes | None:
        """Get an image from the camera."""
        return None

    async def async_register_camera(self, camera: Camera) -> None:
        """Will be called when the provider is registered for a camera."""
        return None

    async def async_unregister_camera(self, camera: Camera) -> None:
        """Will be called when the provider is unregistered for a camera."""
        return None

    async def async_on_camera_prefs_update(self, camera: Camera) -> None:
        """Will be called when the camera preferences are updated."""
        return None


def async_register_webrtc_provider(
    hass: Any,
    provider: CameraWebRTCProvider,
) -> Callable[[], None]:
    """Register a WebRTC provider matching HA 2026.12 contract."""
    if "camera" not in hass.data:
        raise ValueError("Unexpected state, camera not loaded")

    providers: set[Any] = hass.data.setdefault(DATA_WEBRTC_PROVIDERS, set())
    if provider in providers:
        raise ValueError("Provider already registered")

    providers.add(provider)

    def remove_provider() -> None:
        providers.discard(provider)

    return remove_provider
