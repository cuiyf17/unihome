from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "**REDACTED**"


def async_redact_data(data: Any, to_redact: Iterable[Any]) -> Any:
    redact_set = {str(k).lower() for k in to_redact}
    if isinstance(data, Mapping):
        return {
            k: (REDACTED if str(k).lower() in redact_set else async_redact_data(v, redact_set))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [async_redact_data(item, redact_set) for item in data]
    return data
