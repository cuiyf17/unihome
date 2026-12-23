# ruff: noqa: E402, F401, F811, F821, F822
"""Safe in-place migration from HA ``switch_as_x`` light wrappers to native UniHome lights."""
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
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
import logging
import os
from pathlib import Path
import shutil
from typing import Any
import uuid

from .._util import (
    enum_str,
    get_entity_entry,
    ha_config_dir,
    iter_entity_entries,
    iter_pairs,
    maybe_await,
    run_blocking,
    update_entry_options,
)
from ..bridges._common import atomic_write_json
from ..const import DOMAIN
from ..core import display as disp
from ..core.light_groups import normalize_light_groups
_load_split_part('_switch_as_x_part_1', globals())
_load_split_part('_switch_as_x_part_2', globals())


__all__ = ["async_migrate_switch_as_x", "async_scan_switch_as_x"]
