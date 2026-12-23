# ruff: noqa: E402, F401, F811, F821, F822
"""BLE/Mesh room assignment, discovery, router SSH BLE proxies, and reset self-healing."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import contextlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .. import _util

from ..core import stack_adapter as sa
from . import _base


_load_split_part('_ble_mesh_blemeshopsmixin_1_1', globals())
_load_split_part('_ble_mesh_blemeshopsmixin_2_2', globals())
class BleMeshOpsMixin(_BleMeshOpsMixinSplitMixin1, _BleMeshOpsMixinSplitMixin2):
    pass
