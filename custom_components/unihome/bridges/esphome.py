# ruff: noqa: E402, F401, F811, F821, F822
"""HA entity & device bridge for persistent UniHome ESPHome nodes."""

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


import asyncio
import contextlib
import logging
import math
import re
import time
from collections.abc import Callable, Mapping
from functools import partial
from types import SimpleNamespace
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.components.lock import LockEntity, LockEntityFeature
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.components.text import TextEntity, TextMode
from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.components.water_heater import WaterHeaterEntity, WaterHeaterEntityFeature
from homeassistant.const import ATTR_TEMPERATURE, EntityCategory, STATE_OFF, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from unihome.platforms.esphome import (
    EspHomeManager,
    is_fake_ip,
    merge_esphome_specs,
)
from unihome.platforms.esphome.updater import (
    get_esphome_versions,
    ota_update_node,
)

from .. import _util
from .._platform_helpers import alias_legacy_temperature_props, set_temperature_unit
from ..const import DOMAIN
_load_split_part('_esphome_part_4', globals())

__all__ = [
    "EspHomeHaBridge",
    "UniHomeEspBinarySensor",
    "UniHomeEspButton",
    "UniHomeEspClimate",
    "UniHomeEspCover",
    "UniHomeEspFan",
    "UniHomeEspLight",
    "UniHomeEspLock",
    "UniHomeEspNumber",
    "UniHomeEspSelect",
    "UniHomeEspSensor",
    "UniHomeEspSwitch",
    "UniHomeEspText",
    "UniHomeEspUpdate",
    "UniHomeEspWaterHeater",
    "async_setup_esphome_entities",
    "esphome_kind_for_info",
    "esphome_unique_id",
    "merge_esphome_specs",
]
_load_split_part('_esphome_part_5', globals())


try:
    from unihome.core.native import get_native_core as _esp_get_nc
    _esp_nc = _esp_get_nc()
    _ESP_NATIVE_DEADBAND = getattr(_esp_nc, "deadband_threshold_for_class", None)
    _ESP_NATIVE_SUPPRESS = getattr(_esp_nc, "should_suppress_jitter", None)
except Exception:
    _ESP_NATIVE_DEADBAND = None
    _ESP_NATIVE_SUPPRESS = None
_load_split_part('_esphome_part_6', globals())
_load_split_part('_esphome_part_7', globals())


alias_legacy_temperature_props(UniHomeEspClimate, ClimateEntity)
_load_split_part('_esphome_part_8', globals())


alias_legacy_temperature_props(UniHomeEspWaterHeater, WaterHeaterEntity)
_load_split_part('_esphome_part_9', globals())
_load_split_part('_esphome_part_10', globals())


from .base import ManagedBridge


_load_split_part('_esphome_esphomehabridge_1_1', globals())
_load_split_part('_esphome_esphomehabridge_2_2', globals())
_load_split_part('_esphome_esphomehabridge_3_3', globals())
class EspHomeHaBridge(_EspHomeHaBridgeSplitMixin1, _EspHomeHaBridgeSplitMixin2, _EspHomeHaBridgeSplitMixin3, ManagedBridge):
    """Connect `EspHomeManager` state streams to dynamic Home Assistant entities."""
    __slots__ = (
        "_rt",
        "_manager",
        "_adders",
        "_added_uids",
        "_entities_by_key",
        "_entities_by_node",
        "_update_entities",
        "_cleaned_dup_nodes",
        "_latest_cli_version",
        "_reclaim_task",
        "_reclaim_dirty",
        "_handover_tasks",
        "_bg_tasks",
        "_device_info_cache",
        "_unsub_state",
        "_unsub_node",
        "_unsub_entry_changed",
        "__dict__",
        "_startup_reclaimed",
    )
    def __init__(self, runtime: Any) -> None:
        self._rt = runtime
        self._manager: EspHomeManager = runtime.esphome
        self._adders: dict[str, Callable[[list[Entity]], None]] = {}
        self._added_uids: set[str] = set()
        self._entities_by_key: dict[tuple[str, int], _UniHomeEspEntity] = {}
        self._entities_by_node: dict[str, list[Entity]] = {}
        self._update_entities: dict[str, UniHomeEspUpdate] = {}
        self._cleaned_dup_nodes: set[str] = set()
        self._latest_cli_version: str = ""
        self._reclaim_task: Any = None
        self._reclaim_dirty: bool = False
        self._startup_reclaimed: bool = False
        self._handover_tasks: dict[str, Any] = {}
        self._bg_tasks: set[Any] = set()
        self._device_info_cache: dict[tuple[str, str], DeviceInfo] = {}
        self._unsub_state = self._manager.add_state_listener(self._on_state_frame)
        self._unsub_node = self._manager.add_node_listener(self._on_node_state)
        self._unsub_entry_changed = self._subscribe_entry_changed()


async def async_setup_esphome_entities(
    hass: Any,
    entry: Any,
    async_add_entities: Callable[[list[Entity]], None],
    domain: str,
) -> None:
    """Hook called by each HA platform's `async_setup_entry` to bridge ESPHome."""
    entry_id = getattr(entry, "entry_id", None)
    if hass is None or not entry_id:
        return
    rt = getattr(entry, "runtime_data", None) or (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(entry_id)
    if hasattr(rt, "is_esphome_enabled") and not rt.is_esphome_enabled():
        return
    bridge = getattr(rt, "esphome_bridge", None)
    if bridge is not None:
        bridge.register_platform(domain, async_add_entities)
