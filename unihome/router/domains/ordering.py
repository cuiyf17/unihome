# ruff: noqa: E402, F401, F811, F821, F822
"""Candidate ordering, local-first priority, stall detection, push freshness, and hedging."""
from __future__ import annotations

from unihome._split_loader import load_split_part as _load_split_part


import math
from collections.abc import Sequence
from typing import Any

from unihome.core.types import TransportKind
from unihome.transports.base import Transport

from ..breaker import BreakerState, CircuitBreaker
from ..config import is_cloud
from ..metrics import PathStats
from ..router import (
    _ALL_KINDS,
    _INF,
    _KIND_BY_VALUE,
    _LOG,
    _NO_CAP_HOLD,
    _OrderCheck,
    _OrderEntry,
)


_load_split_part('_ordering_routerorderingmixin_1_1', globals())
_load_split_part('_ordering_routerorderingmixin_2_2', globals())
class RouterOrderingMixin(_RouterOrderingMixinSplitMixin1, _RouterOrderingMixinSplitMixin2):
    """Route candidate ordering, push-freshness tracking, exploration, and adaptive timeouts."""
