"""Unified `EcosystemAdapter` abstract base class for third-party & cloud ecosystem controllers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class EcosystemAdapter(ABC):
    """Polymorphic lifecycle & health contract for managed ecosystem integrations (`__slots__ = ()`)."""

    __slots__ = ()

    @property
    @abstractmethod
    def ecosystem_id(self) -> str:
        """Stable snake_case identifier for this ecosystem adapter (e.g. `'haier_cloud'`, `'sgcc'`)."""

    @property
    @abstractmethod
    def is_ecosystem_active(self) -> bool:
        """Return whether the ecosystem adapter is currently configured and active."""

    def ecosystem_health_summary(self) -> dict[str, Any]:
        """Return a standardized, JSON-safe health summary without secret material."""
        return {
            "ecosystem_id": self.ecosystem_id,
            "active": bool(self.is_ecosystem_active),
        }

    async def async_ecosystem_shutdown(self) -> None:
        """Uniform async teardown hook delegating to adapter-specific stop/close/unload methods."""
        for attr in ("async_stop", "async_close", "async_unload", "close", "stop"):
            fn = getattr(self, attr, None)
            if callable(fn):
                res = fn()
                if hasattr(res, "__await__"):
                    await res
                return
