"""Unified `ManagedBridge` abstract base class for all Home Assistant / SmartCore protocol bridges."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ManagedBridge(ABC):
    """Polymorphic lifecycle & diagnostics contract for managed protocol bridges (`__slots__ = ()`)."""

    __slots__ = ()

    @property
    @abstractmethod
    def bridge_id(self) -> str:
        """Stable snake_case identifier for this protocol bridge (e.g. `'omni'`, `'hap'`, `'matter'`)."""

    @property
    @abstractmethod
    def is_bridge_running(self) -> bool:
        """Return whether the bridge runtime / listener is currently active."""

    def bridge_health_summary(self) -> dict[str, Any]:
        """Return a standardized, JSON-safe health summary without secret material."""
        return {
            "bridge_id": self.bridge_id,
            "running": bool(self.is_bridge_running),
        }

    async def async_bridge_shutdown(self) -> None:
        """Uniform async shutdown hook delegating to bridge-specific stop/close methods."""
        for attr in ("async_stop", "async_close", "close", "stop"):
            fn = getattr(self, attr, None)
            if callable(fn):
                res = fn()
                if hasattr(res, "__await__"):
                    await res
                return
