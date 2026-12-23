# ruff: noqa: E402, F401, F811, F821, F822
"""Localization, cloud stats, display options, spec refresh, filters, and bus dispatch."""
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
import copy
import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from homeassistant.core import callback

from ..const import DOMAIN, PUSH_COALESCE_S
from ..core import display as disp
from ..core import filters as flt
from ..core import stack_adapter as sa
from ..core import vrf_poll as _vrf_poll
from ..entity import effective_platform
from . import _base


_load_split_part('_catalog_filters_catalogfiltersbusmixin_1_1', globals())
_load_split_part('_catalog_filters_catalogfiltersbusmixin_2_2', globals())
_load_split_part('_catalog_filters_catalogfiltersbusmixin_3_3', globals())
class CatalogFiltersBusMixin(_CatalogFiltersBusMixinSplitMixin1, _CatalogFiltersBusMixinSplitMixin2, _CatalogFiltersBusMixinSplitMixin3):
    _LOCAL_BOOT_WAIT_WINDOW_S = 10.0
    _NON_XIAOMI_LOCAL_PREFIXES = (
        "haier:", "gree:", "midea:", "daikin:", "broadlink:", "tuya:", "homeconnect:",
        "tplink:", "shelly:", "yeelight:", "wiz:", "hue:", "sgcc:", "csg:", "esphome:",
    )
