"""Ensure the bundled pure-Python ``unihome`` package is importable when installed via zip."""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any


def _purge_stale_modules(expected_root: Path) -> None:
    loaded = sys.modules.get("unihome")
    if loaded is None:
        importlib.invalidate_caches()
        return
    prefix = str(expected_root) + os.sep
    target_pkg = str(expected_root / "unihome")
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


_VERIFIED_MOD: Any = None
_VERIFIED_PATH: str | None = None


def ensure_core_importable() -> bool:
    """Prefer bundled ``custom_components/unihome/_lib`` over any stale global ``unihome``."""
    global _VERIFIED_MOD, _VERIFIED_PATH
    loaded = sys.modules.get("unihome")
    if _VERIFIED_MOD is not None and loaded is _VERIFIED_MOD:
        return True
    if _VERIFIED_PATH is not None:
        if _VERIFIED_PATH == "":
            if loaded is not None:
                _VERIFIED_MOD = loaded
            return True
        if loaded is None:
            if sys.path[:1] == [_VERIFIED_PATH] or _VERIFIED_PATH in sys.path:
                return True
        else:
            if _VERIFIED_PATH.endswith(f"{os.sep}_lib"):
                _purge_stale_modules(Path(_VERIFIED_PATH))
                if sys.modules.get("unihome") is loaded:
                    _VERIFIED_MOD = loaded
                    return True
            else:
                _VERIFIED_MOD = loaded
                return True
    here = Path(__file__).resolve().parent
    vendor = here / "_lib"
    if (vendor / "unihome" / "__init__.py").is_file():
        s = str(vendor)
        if sys.path[:1] != [s]:
            sys.path[:] = [s, *(p for p in sys.path if p != s)]
        _purge_stale_modules(vendor)
        _VERIFIED_PATH = s
        _VERIFIED_MOD = sys.modules.get("unihome")
        return True
    if importlib.util.find_spec("unihome") is not None:
        _VERIFIED_PATH = ""
        _VERIFIED_MOD = sys.modules.get("unihome")
        return True
    repo_root = here.parents[1]
    if (repo_root / "unihome" / "__init__.py").is_file():
        s = str(repo_root)
        if s not in sys.path:
            sys.path.insert(0, s)
        importlib.invalidate_caches()
        _VERIFIED_PATH = s
        _VERIFIED_MOD = sys.modules.get("unihome")
        return True
    return False


ensure_core_importable()
