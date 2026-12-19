from __future__ import annotations

from typing import Any


class LabelRegistry:
    def __init__(self) -> None:
        self.labels: dict[str, Any] = {}


def async_get(hass: Any) -> LabelRegistry:
    return hass.data.setdefault("_label_registry", LabelRegistry())
