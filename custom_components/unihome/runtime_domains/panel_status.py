# ruff: noqa: E402, F401, F811, F821, F822
"""Panel WebSocket push, latency/health sampling, status/device payloads, and route pins."""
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


import collections
import contextlib
from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.core import callback

from ..const import DEFAULT_FEATURES, PUSH_COALESCE_S, hidden_tabs_from_options
from ..core import badge as bdg
from ..core import display as disp
from ..core import stack_adapter as sa
from . import _base


_load_split_part('_panel_status_panelstatusmixin_1_1', globals())
_load_split_part('_panel_status_panelstatusmixin_2_2', globals())
_load_split_part('_panel_status_panelstatusmixin_3_3', globals())
class PanelStatusMixin(_PanelStatusMixinSplitMixin1, _PanelStatusMixinSplitMixin2, _PanelStatusMixinSplitMixin3):
    pass
