# ruff: noqa: E402, F401, F811, F821, F822
"""Cloud auth callbacks, scene sync, adaptive polling, and pilot VRF read/confirm."""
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
import inspect
import sys
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from homeassistant.core import callback

from .. import _util

from ..core import stack_adapter as sa
from ..core import vrf_poll as _vrf_poll
from ..core.supervisor import ISSUE_LOGIN
from . import _base


_load_split_part('_polling_pollingvrfmixin_1_1', globals())
_load_split_part('_polling_pollingvrfmixin_2_2', globals())
_load_split_part('_polling_pollingvrfmixin_3_3', globals())
_load_split_part('_polling_pollingvrfmixin_4_4', globals())
class PollingVrfMixin(_PollingVrfMixinSplitMixin1, _PollingVrfMixinSplitMixin2, _PollingVrfMixinSplitMixin3, _PollingVrfMixinSplitMixin4):
    pass
