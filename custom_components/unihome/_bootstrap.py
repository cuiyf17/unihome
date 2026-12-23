"""Ensure the bundled ``unihome`` package is importable via a scoped PEP 451 ``MetaPathFinder``."""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any


class _VendoredUnihomeFinder(importlib.abc.MetaPathFinder):
    """Scoped finder mapping ``unihome`` / ``unihome.*`` to a specific root without polluting ``sys.path``."""

    __slots__ = ("root_dir", "is_vendored")

    def __init__(self, root_dir: Path, *, is_vendored: bool) -> None:
        self.root_dir = root_dir.resolve()
        self.is_vendored = is_vendored

    def find_spec(
        self,
        fullname: str,
        path: Any = None,
        target: Any = None,
    ) -> importlib.machinery.ModuleSpec | None:
        if fullname != "unihome" and not fullname.startswith("unihome."):
            return None
        pkg_root = self.root_dir / "unihome"
        if not (pkg_root / "__init__.py").is_file():
            return None
        parts = fullname.split(".")
        target_dir = self.root_dir.joinpath(*parts)
        init_py = target_dir / "__init__.py"
        if init_py.is_file():
            return importlib.util.spec_from_file_location(
                fullname,
                init_py,
                submodule_search_locations=[str(target_dir)],
            )
        mod_py = target_dir.with_suffix(".py")
        if mod_py.is_file():
            return importlib.util.spec_from_file_location(fullname, mod_py)
        return None


def _purge_stale_modules(expected_root: Path) -> None:
    loaded = sys.modules.get("unihome")
    if loaded is None:
        importlib.invalidate_caches()
        return
    resolved_root = expected_root.resolve()
    prefix = str(resolved_root) + os.sep
    target_pkg = str(resolved_root / "unihome")
    mfile = getattr(loaded, "__file__", None)
    mpaths = [str(Path(p).resolve()) for p in getattr(loaded, "__path__", ()) if p]
    in_root = (
        bool(mfile and str(Path(mfile).resolve()).startswith(prefix))
        or bool(mpaths and all(p == target_pkg or p.startswith(prefix) for p in mpaths))
    )
    if not in_root:
        for mod_name in [k for k in list(sys.modules) if k == "unihome" or k.startswith("unihome.")]:
            sys.modules.pop(mod_name, None)
        importlib.invalidate_caches()


def _install_finder(root_dir: Path, *, prepend: bool, is_vendored: bool) -> None:
    resolved = root_dir.resolve()
    sys.meta_path[:] = [
        f
        for f in sys.meta_path
        if not (type(f).__name__ == "_VendoredUnihomeFinder" and getattr(f, "is_vendored", None) == is_vendored)
    ]
    finder = _VendoredUnihomeFinder(resolved, is_vendored=is_vendored)
    if prepend:
        sys.meta_path.insert(0, finder)
    else:
        sys.meta_path.append(finder)


_VERIFIED_MOD: Any = None
_VERIFIED_ROOT: Path | None = None


def ensure_core_importable() -> bool:
    """Prefer bundled ``custom_components/unihome/_lib`` via scoped ``MetaPathFinder`` without ``sys.path`` pollution."""
    global _VERIFIED_MOD, _VERIFIED_ROOT
    here = Path(__file__).resolve().parent
    vendor = here / "_lib"
    if (vendor / "unihome" / "__init__.py").is_file():
        _install_finder(vendor, prepend=True, is_vendored=True)
        _purge_stale_modules(vendor)
        _VERIFIED_ROOT = vendor.resolve()
        _VERIFIED_MOD = sys.modules.get("unihome")
        return True

    if _VERIFIED_MOD is not None and sys.modules.get("unihome") is _VERIFIED_MOD:
        return True

    if importlib.util.find_spec("unihome") is not None:
        _VERIFIED_MOD = sys.modules.get("unihome")
        return True

    repo_root = here.parents[1]
    if (repo_root / "unihome" / "__init__.py").is_file():
        _install_finder(repo_root, prepend=False, is_vendored=False)
        importlib.invalidate_caches()
        if importlib.util.find_spec("unihome") is not None:
            _VERIFIED_ROOT = repo_root.resolve()
            _VERIFIED_MOD = sys.modules.get("unihome")
            return True
    return False


ensure_core_importable()
