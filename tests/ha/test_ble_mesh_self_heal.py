# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for BLE Mesh factory-reset detection and automatic gateway self-healing."""
from __future__ import annotations

from unihome._split_loader import load_split_part as _load_split_part


import asyncio
import struct
from types import SimpleNamespace
from typing import Any

from custom_components.unihome.const import DEFAULT_OPTIONS, LIVE_KEYS
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from unihome.ble.adapter import Advertisement, BleAdapter, BleKeyInfo, KeyProvider, MeshNode
from unihome.ble.mesh import OP_ONOFF_STATUS, MeshDecoder, build_unsegmented_access_pdu
from unihome.core.bus import EventBus
from unihome.core.types import DeviceInfo, PropKey, PropValue
_load_split_part('_test_ble_mesh_self_heal_part_1', globals())
_load_split_part('_test_ble_mesh_self_heal_part_2', globals())
_load_split_part('_test_ble_mesh_self_heal_part_3', globals())
