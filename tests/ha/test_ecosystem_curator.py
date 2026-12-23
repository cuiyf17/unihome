# ruff: noqa: E402, F401, F811, F821, F822
"""Comprehensive tests for Multi-Ecosystem Smart Curator & Room Mapping."""

from __future__ import annotations

from unihome._split_loader import load_split_part as _load_split_part


import copy
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.bridges.esphome import UniHomeEspLight, UniHomeEspSwitch  # noqa: E402
from custom_components.unihome.const import DOMAIN  # noqa: E402
from custom_components.unihome.ecosystems.bridges import async_bridge_overview  # noqa: E402
from custom_components.unihome.ecosystems.curator import (  # noqa: E402
    async_curate_apply,
    async_curate_plan,
    async_curate_rollback,
    async_get_room_mapping,
    async_set_room_mapping,
    detect_three_way_overlaps,
)
from custom_components.unihome.switch import UniHomeG2hIrSwitch  # noqa: E402
from homeassistant.components import switch as ha_switch  # noqa: E402
from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.const import EntityCategory  # noqa: E402
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er  # noqa: E402
from unihome.core.entities import Platform, build_entities  # noqa: E402
from unihome.core.spec import parse_spec  # noqa: E402
from unihome.platforms.haier.profiles import LHPA200_PROFILE, profile_spec_doc  # noqa: E402
from unihome.platforms.matter_bridge import EntitySnapshot, map_entity_to_matter  # noqa: E402
_load_split_part('_test_ecosystem_curator_part_1', globals())
_load_split_part('_test_ecosystem_curator_part_2', globals())
_load_split_part('_test_ecosystem_curator_part_3', globals())
