from __future__ import annotations

from collections.abc import Callable
from typing import Any


def async_track_state_change_event(
    _hass: Any,
    _entity_ids: Any,
    _action: Callable[..., Any],
) -> Callable[[], None]:
    return lambda: None
