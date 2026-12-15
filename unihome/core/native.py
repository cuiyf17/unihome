"""Fail-fast loader for the compiled Rust ``unihome_core`` abi3 native kernel."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import platform
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any, Final

__all__ = [
    "NATIVE_BACKEND",
    "NativeKernelUnavailableError",
    "abi3_binary_name",
    "find_native_binary",
    "get_native_core",
    "native_diagnostics",
    "reset_native_cache",
]

NATIVE_BACKEND: Final[str] = "rust-native-abi3"
_INIT_LOCK = threading.Lock()
_MODULE_CACHE: ModuleType | None = None
_LOADED_PATH: Path | None = None


class NativeKernelUnavailableError(RuntimeError):
    """Raised when the required Rust ``unihome_core`` binary cannot be loaded."""


def _detect_linux_libc() -> str:
    """Return ``'musl'`` or ``'gnu'`` on Linux hosts."""
    libc_ver = platform.libc_ver()
    libc_name = (libc_ver[0] or "").lower()
    if "glibc" in libc_name:
        return "gnu"
    if "musl" in libc_name:
        return "musl"
    try:
        if os.confstr("CS_GNU_LIBC_VERSION"):
            return "gnu"
    except (ValueError, OSError, AttributeError):
        pass
    if any(Path("/lib").glob("ld-musl-*.so*")) or any(Path("/lib64").glob("ld-musl-*.so*")):
        return "musl"
    return "musl"


def abi3_binary_name() -> str:
    """Return the canonical ``_native`` filename for the current OS/arch/libc."""
    sys_name = sys.platform
    machine = platform.machine().lower()
    arch_map = {
        "amd64": "x86_64",
        "x64": "x86_64",
        "x86_64": "x86_64",
        "arm64": "arm64" if sys_name == "darwin" else "aarch64",
        "aarch64": "arm64" if sys_name == "darwin" else "aarch64",
        "armhf": "armv7l",
    }
    if machine.startswith("armv7"):
        arch = "armv7l"
    else:
        arch = arch_map.get(machine, machine)
    if sys_name == "darwin":
        return f"darwin_{arch}.abi3.so"
    if sys_name.startswith("linux"):
        return f"linux_{arch}_{_detect_linux_libc()}.abi3.so"
    if sys_name in ("win32", "cygwin"):
        return f"win_{arch}.abi3.pyd"
    return f"{sys_name}_{arch}.abi3.so"


def _candidate_dirs() -> tuple[Path, ...]:
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    # Explicit override directory for packaged / test layouts.
    env_dir = os.environ.get("UNIHOME_NATIVE_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    for parent in here.parents[:5]:
        cc_native = parent / "custom_components" / "unihome" / "_native"
        if cc_native not in candidates:
            candidates.append(cc_native)
        pkg_native = parent / "_native"
        if pkg_native not in candidates:
            candidates.append(pkg_native)
        if parent.name == "custom_components":
            break
    return tuple(candidates)


def find_native_binary() -> Path | None:
    """Locate the compiled ``unihome_core`` binary for this host."""
    filename = abi3_binary_name()
    for base in _candidate_dirs():
        path = base / filename
        if path.is_file():
            return path
    return None


def _load_extension_file(path: Path) -> ModuleType:
    loader = importlib.machinery.ExtensionFileLoader("unihome_core", str(path))
    spec = importlib.util.spec_from_file_location("unihome_core", str(path), loader=loader)
    if spec is None or spec.loader is None:
        raise NativeKernelUnavailableError(
            f"Unable to build module spec for native kernel {path}"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules["unihome_core"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop("unihome_core", None)
        raise
    return module


def get_native_core() -> ModuleType:
    """Return the loaded ``unihome_core`` Rust extension module, failing fast if absent."""
    global _MODULE_CACHE, _LOADED_PATH
    cached = _MODULE_CACHE
    if cached is not None:
        return cached

    with _INIT_LOCK:
        if _MODULE_CACHE is not None:
            return _MODULE_CACHE

        existing = sys.modules.get("unihome_core")
        if existing is not None:
            _MODULE_CACHE = existing
            return existing

        expected = abi3_binary_name()
        bin_path = find_native_binary()
        if bin_path is not None:
            try:
                _MODULE_CACHE = _load_extension_file(bin_path)
                _LOADED_PATH = bin_path
                return _MODULE_CACHE
            except Exception as err:
                raise NativeKernelUnavailableError(
                    f"Failed to load UniHome native Rust kernel '{bin_path}': {err}"
                ) from err

        if not os.environ.get("UNIHOME_DISABLE_INSTALLED_NATIVE"):
            try:
                import unihome_core as installed  # type: ignore[import-not-found]
            except ImportError:
                installed = None
            if installed is not None:
                _MODULE_CACHE = installed
                mod_file = getattr(installed, "__file__", None)
                _LOADED_PATH = Path(mod_file) if mod_file else None
                return _MODULE_CACHE

        dirs_text = ", ".join(str(p) for p in _candidate_dirs())
        raise NativeKernelUnavailableError(
            f"UniHome requires the compiled Rust native kernel '{expected}'. "
            f"Searched: [{dirs_text}]. No Python fallback is provided."
        )


def reset_native_cache() -> None:
    """Clear the cached module reference (primarily for tests)."""
    global _MODULE_CACHE, _LOADED_PATH
    with _INIT_LOCK:
        _MODULE_CACHE = None
        _LOADED_PATH = None


def native_diagnostics() -> dict[str, Any]:
    """Return non-sensitive metadata describing the active native kernel."""
    core = get_native_core()
    build_info = getattr(core, "CORE_BUILD_INFO", None)
    return {
        "backend": getattr(core, "BACKEND", NATIVE_BACKEND),
        "abi3_binary": abi3_binary_name(),
        "loaded_path": str(_LOADED_PATH) if _LOADED_PATH is not None else getattr(core, "__file__", None),
        "core_version": getattr(core, "CORE_VERSION", None),
        "smarthome_core_version": getattr(core, "SMARTHOME_CORE_VERSION", None),
        "core_rev": getattr(core, "SMARTHOME_CORE_REV", getattr(core, "SMARTHOME_CORE_VERSION", None)),
        "build_info": dict(build_info) if build_info else {},
    }
