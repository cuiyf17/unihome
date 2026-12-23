"""Shared module-part loader for <=800-line split parent modules in the HA integration."""
from __future__ import annotations

import pathlib
from typing import Any


def load_split_part(part: str, g: dict[str, Any]) -> None:
    """Execute ``<parent_dir>/<part>.py`` in parent globals ``g`` with split-active guard."""
    base = pathlib.Path(g.get("__xiaomi_mesh_dir__") or g["__file__"]).resolve()
    if base.is_file() or base.suffix == ".py":
        base = base.parent
    part_path = base / f"{part}.py"
    prev = g.get("__load_split_active__")
    g["__load_split_active__"] = True
    try:
        exec(compile(part_path.read_bytes(), str(part_path), "exec"), g)
    finally:
        if prev is None:
            g.pop("__load_split_active__", None)
        else:
            g["__load_split_active__"] = prev
