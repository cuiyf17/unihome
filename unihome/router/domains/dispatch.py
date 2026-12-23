# ruff: noqa: E402, F401, F811, F821, F822
"""Read/write/action execution, in-flight coalescing, hedged reads, and write ordering guard."""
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


import asyncio
import inspect
from collections.abc import Awaitable, Callable, Iterable, Sequence
from typing import Any, TypeVar

from unihome.core.types import (
    CLIENT_FILLED_ORIGIN,
    SUPERSEDED_WRITE_ORIGIN,
    ActionCall,
    PropKey,
    PropValue,
    TransportKind,
    is_write_ok,
)
from unihome.transports.base import (
    DEVICE_OFFLINE_CODES,
    AmbiguousTransportError,
    DeviceOffline,
    NotSupported,
    Transport,
    TransportError,
)

from ..breaker import BreakerState
from ..config import is_cloud
from ..router import (
    NoRoute,
    ROUTER_ERROR,
    _ACTION_UNSUPPORTED_CODES,
    _ACTIVE_MESH_KW_CACHE,
    _AMBIGUOUS_ACTION_CODES,
    _AttemptTimeout,
    _INF,
    _LOG,
    _NO_CAP_HOLD,
    _OP_OF,
    _UNSUPPORTED_CODES,
    _WriteBatch,
    _WriteGuard,
    _action_error_code,
    _align,
    _clone_pv,
    _is_ambiguous,
    _is_timeout,
    _same_val,
)
from ._base import _UNSET

T = TypeVar("T")


_load_split_part('_dispatch_routerdispatchmixin_1_1', globals())
_load_split_part('_dispatch_routerdispatchmixin_2_2', globals())
_load_split_part('_dispatch_routerdispatchmixin_3_3', globals())
class RouterDispatchMixin(_RouterDispatchMixinSplitMixin1, _RouterDispatchMixinSplitMixin2, _RouterDispatchMixinSplitMixin3):
    """Transport attempt execution, read hedging, leading-edge write coalescing, and write guards."""
