# ruff: noqa: E402, F401, F811, F821, F822
"""Panel WebSocket push, latency/health sampling, status/device payloads, and route pins."""
from __future__ import annotations

from .._split_loader import load_split_part as _load_split_part


import collections
import contextlib
from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.core import callback

from ..const import DEFAULT_FEATURES, PUSH_COALESCE_S, hidden_tabs_from_options
from ..core import badge as bdg
from ..core import display as disp
from ..core import stack_adapter as sa
from . import _base


_load_split_part('_panel_status_panelstatusmixin_1_1', globals())
_load_split_part('_panel_status_panelstatusmixin_2_2', globals())
_load_split_part('_panel_status_panelstatusmixin_3_3', globals())
class PanelStatusMixin(_PanelStatusMixinSplitMixin1, _PanelStatusMixinSplitMixin2, _PanelStatusMixinSplitMixin3):
    pass
