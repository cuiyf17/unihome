# ruff: noqa: E402, F401, F811, F821, F822
"""Safe in-place migration from HA ``switch_as_x`` light wrappers to native UniHome lights."""
from __future__ import annotations

from .._split_loader import load_split_part as _load_split_part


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
