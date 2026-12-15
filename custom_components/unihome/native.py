"""Component-level re-export of the fail-fast ``unihome_core`` native bridge."""

from __future__ import annotations

from unihome.core.native import (
    NATIVE_BACKEND,
    NativeKernelUnavailableError,
    abi3_binary_name,
    find_native_binary,
    get_native_core,
    native_diagnostics,
    reset_native_cache,
)

__all__ = [
    "NATIVE_BACKEND",
    "NativeKernelUnavailableError",
    "abi3_binary_name",
    "find_native_binary",
    "get_native_core",
    "native_diagnostics",
    "reset_native_cache",
]
