"""Module-global binding helper for TransportRouter domain mixins."""
from __future__ import annotations

import types
from typing import Any

_UNSET = object()


def _seed_missing_globals(src_globs: dict[str, Any], dst_globs: dict[str, Any]) -> None:
    for key, val in src_globs.items():
        if not (key.startswith("__") and key.endswith("__")) and key not in dst_globs:
            dst_globs[key] = val


def _rebind_fn(fn: types.FunctionType, globs: dict[str, Any]) -> types.FunctionType:
    _seed_missing_globals(fn.__globals__, globs)
    rebound = types.FunctionType(
        fn.__code__,
        globs,
        fn.__name__,
        fn.__defaults__,
        fn.__closure__,
    )
    rebound.__kwdefaults__ = fn.__kwdefaults__
    rebound.__annotations__ = dict(fn.__annotations__)
    rebound.__doc__ = fn.__doc__
    rebound.__qualname__ = fn.__qualname__
    rebound.__module__ = globs.get("__name__", fn.__module__)
    return rebound


def bind_router_module(mod: Any, *mixins: type) -> None:
    """Rebind every mixin method's ``__globals__`` to ``unihome.router.router``."""
    globs = mod.__dict__
    for mixin in mixins:
        for name, raw in list(mixin.__dict__.items()):
            if name.startswith("__") and name.endswith("__"):
                continue
            if isinstance(raw, types.FunctionType):
                setattr(mixin, name, _rebind_fn(raw, globs))
            elif isinstance(raw, staticmethod) and isinstance(raw.__func__, types.FunctionType):
                setattr(mixin, name, staticmethod(_rebind_fn(raw.__func__, globs)))
            elif isinstance(raw, classmethod) and isinstance(raw.__func__, types.FunctionType):
                setattr(mixin, name, classmethod(_rebind_fn(raw.__func__, globs)))
            elif isinstance(raw, property):
                fget = _rebind_fn(raw.fget, globs) if isinstance(raw.fget, types.FunctionType) else raw.fget
                fset = _rebind_fn(raw.fset, globs) if isinstance(raw.fset, types.FunctionType) else raw.fset
                fdel = _rebind_fn(raw.fdel, globs) if isinstance(raw.fdel, types.FunctionType) else raw.fdel
                setattr(mixin, name, property(fget, fset, fdel, raw.__doc__))
