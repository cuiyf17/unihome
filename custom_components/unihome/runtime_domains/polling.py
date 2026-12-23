# ruff: noqa: E402, F401, F811, F821, F822
"""Cloud auth callbacks, scene sync, adaptive polling, and pilot VRF read/confirm."""
from __future__ import annotations

from .._split_loader import load_split_part as _load_split_part


import contextlib
import inspect
import sys
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from homeassistant.core import callback

from .. import _util

from ..core import stack_adapter as sa
from ..core import vrf_poll as _vrf_poll
from ..core.supervisor import ISSUE_LOGIN
from . import _base


_load_split_part('_polling_pollingvrfmixin_1_1', globals())
_load_split_part('_polling_pollingvrfmixin_2_2', globals())
_load_split_part('_polling_pollingvrfmixin_3_3', globals())
_load_split_part('_polling_pollingvrfmixin_4_4', globals())
class PollingVrfMixin(_PollingVrfMixinSplitMixin1, _PollingVrfMixinSplitMixin2, _PollingVrfMixinSplitMixin3, _PollingVrfMixinSplitMixin4):
    pass
