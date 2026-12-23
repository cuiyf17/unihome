# ruff: noqa: E402, F401, F811, F821, F822
"""Layer 2 shared device clustering, primary election, and safety curation engine."""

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


from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from typing import Any

from ..._util import enum_str, iter_area_entries, iter_device_entries, iter_entity_entries, iter_pairs, norm_mac_colon
from .mapping_rules import (
    CLIMATE_SENSOR_CLASSES_BY_TARGET,
    PLUG_HINT_RE,
    SAFETY_BINARY_CLASSES_BY_TARGET,
    resolve_ecosystem_mapping,
)
from .room_mapping import (
    _EN_ALIAS_TO_CN,
    bilingual_en_for_cn,
    build_switch_as_x_maps,
    resolve_target_room,
)
_load_split_part('_engine_part_1', globals())
_load_split_part('_engine_part_2', globals())
_load_split_part('_engine_part_3', globals())
