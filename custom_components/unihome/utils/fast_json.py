"""Fast JSON wrapper built on ``orjson`` with automatic stdlib fallback."""

from __future__ import annotations

import json as _stdlib_json
from typing import Any

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - stdlib fallback
    _orjson = None  # type: ignore[assignment]

HAS_ORJSON: bool = _orjson is not None


def dumps_bytes(obj: Any, *, sort_keys: bool = False) -> bytes:
    """Serialize ``obj`` to UTF-8 JSON ``bytes``."""
    if _orjson is not None:
        option = _orjson.OPT_SORT_KEYS if sort_keys else 0
        return _orjson.dumps(obj, option=option)
    return _stdlib_json.dumps(
        obj,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=sort_keys,
    ).encode("utf-8")


def dumps_str(obj: Any, *, sort_keys: bool = False) -> str:
    """Serialize ``obj`` to compact JSON ``str``."""
    if _orjson is not None:
        option = _orjson.OPT_SORT_KEYS if sort_keys else 0
        return _orjson.dumps(obj, option=option).decode("utf-8")
    return _stdlib_json.dumps(
        obj,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=sort_keys,
    )


def loads(data: bytes | bytearray | memoryview | str) -> Any:
    """Deserialize UTF-8 JSON ``bytes`` or ``str``."""
    if _orjson is not None:
        if isinstance(data, memoryview):
            return _orjson.loads(bytes(data))
        return _orjson.loads(data)
    if isinstance(data, memoryview):
        data = bytes(data)
    if isinstance(data, (bytes, bytearray)):
        data = data.decode("utf-8")
    return _stdlib_json.loads(data)


__all__ = ["HAS_ORJSON", "dumps_bytes", "dumps_str", "loads"]
