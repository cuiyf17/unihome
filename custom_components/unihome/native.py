"""Component-level re-export of the fail-fast ``unihome_core`` native bridge."""

from __future__ import annotations

from typing import Any

from unihome.core.native import (
    NATIVE_BACKEND,
    NativeKernelUnavailableError,
    abi3_binary_name,
    find_native_binary,
    get_native_core,
    native_diagnostics,
    reset_native_cache,
)

def try_native_core() -> Any | None:
    """Return the cached ``unihome_core`` extension module, or ``None`` if unavailable."""
    try:
        return get_native_core()
    except Exception:
        return None


__all__ = [
    "NATIVE_BACKEND",
    "NativeKernelUnavailableError",
    "abi3_binary_name",
    "find_native_binary",
    "get_native_core",
    "native_diagnostics",
    "reset_native_cache",
    "try_native_core",
]
