# ruff: noqa: E402, F401, F811, F821, F822
"""HA device/area/entity registry synchronization, home resolution, and prop read/write."""
from __future__ import annotations

from .._split_loader import load_split_part as _load_split_part


import contextlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError

from .. import _util
from ..const import DOMAIN, PUSH_COALESCE_S
from ..core import stack_adapter as sa
from . import _base


_load_split_part('_registry_deviceregistrymixin_1_1', globals())
_load_split_part('_registry_deviceregistrymixin_2_2', globals())
class DeviceRegistryMixin(_DeviceRegistryMixinSplitMixin1, _DeviceRegistryMixinSplitMixin2):
    pass
