"""Binary link to the local xiaomihub: Unix socket or one TCP stream, MQTT as fallback."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .client import Endpoint, LinkAuthError, LinkClient, LinkError, LinkRemoteError
    from .config import LinkConfig
    from .transport import LinkedXiaomiHubTransport

__all__ = [
    "Endpoint",
    "LinkAuthError",
    "LinkClient",
    "LinkConfig",
    "LinkError",
    "LinkRemoteError",
    "LinkedXiaomiHubTransport",
]

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "Endpoint": (".client", "Endpoint"),
    "LinkAuthError": (".client", "LinkAuthError"),
    "LinkClient": (".client", "LinkClient"),
    "LinkConfig": (".config", "LinkConfig"),
    "LinkError": (".client", "LinkError"),
    "LinkRemoteError": (".client", "LinkRemoteError"),
    "LinkedXiaomiHubTransport": (".transport", "LinkedXiaomiHubTransport"),
}

def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    if mod_name == ".client":
        from . import client as mod
    elif mod_name == ".config":
        from . import config as mod
    else:
        from . import transport as mod
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
