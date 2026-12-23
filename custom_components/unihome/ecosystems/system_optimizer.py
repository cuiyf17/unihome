# ruff: noqa: E402, F401, F811, F821, F822
"""Lazy-loaded System Optimizer & HAOS/Container memory/registry diagnostics.

This module is imported on demand only when the user opens the System Optimizer
tab, invokes its WebSocket commands, or calls ``unihome.optimize_memory``.
It has zero startup import cost.
"""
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
import ctypes
from datetime import UTC, datetime
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterable, Mapping, MutableMapping
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .._util import (
    ha_config_dir,
    iter_device_entries,
    iter_entity_entries,
    maybe_await,
    run_blocking,
)
from ..const import DEFAULT_OPTIONS, DOMAIN
_load_split_part('_system_optimizer_part_1', globals())
_load_split_part('_system_optimizer_part_2', globals())
_load_split_part('_system_optimizer_part_3', globals())
_load_split_part('_system_optimizer_part_4', globals())
