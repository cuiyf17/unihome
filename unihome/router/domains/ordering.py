# ruff: noqa: E402, F401, F811, F821, F822
"""Candidate ordering, local-first priority, stall detection, push freshness, and hedging."""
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


import math
from collections.abc import Sequence
from typing import Any

from unihome.core.types import TransportKind
from unihome.transports.base import Transport

from ..breaker import BreakerState, CircuitBreaker
from ..config import is_cloud
from ..metrics import PathStats
from ..router import (
    _ALL_KINDS,
    _INF,
    _KIND_BY_VALUE,
    _LOG,
    _NO_CAP_HOLD,
    _OrderCheck,
    _OrderEntry,
)


_load_split_part('_ordering_routerorderingmixin_1_1', globals())
_load_split_part('_ordering_routerorderingmixin_2_2', globals())
class RouterOrderingMixin(_RouterOrderingMixinSplitMixin1, _RouterOrderingMixinSplitMixin2):
    """Route candidate ordering, push-freshness tracking, exploration, and adaptive timeouts."""
