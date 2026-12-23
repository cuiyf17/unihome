# ruff: noqa: E402, F401, F811, F821, F822
"""Home Connect LAN <-> MIoT-shaped properties, actions, and SPEC_DOC."""
from __future__ import annotations

from unihome._split_loader import load_split_part as _load_split_part


from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from unihome.core.types import ActionCall, DeviceInfo, Event, PropKey, PropValue, TransportKind
from unihome.platforms._lan_common import (
    RO,
    RW,
    norm_mac_colon,
    norm_mac_compact,
    spec_prop,
)

from .protocol import normalize_features_map
_load_split_part('_converter_part_1', globals())
_load_split_part('_converter_part_2', globals())
