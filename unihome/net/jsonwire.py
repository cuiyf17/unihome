"""JSON as it travels on the wire: compact encoding and forgiving object decoding.

``dumps_compact`` writes no spaces (what devices, hubs and the cloud expect).
``loads_object`` turns bytes, text or an already decoded dict into a dict, and
returns ``default`` for anything that is not a JSON object.
``loads`` is ``json.loads`` that reports pathologically nested input as a
``ValueError`` (the stdlib raises ``RecursionError`` for it).
"""
from __future__ import annotations

import json
import math
from typing import Any, TypeVar

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - optional speedup
    _orjson = None  # type: ignore[assignment]

_D = TypeVar("_D")
_SEP = (",", ":")
_COMPACT_ENC = json.JSONEncoder(separators=_SEP)
_COMPACT_ENC_NO_NAN = json.JSONEncoder(separators=_SEP, allow_nan=False)


def _check_finite(obj: Any) -> None:
    """Raise ``ValueError`` when *obj* contains NaN or infinite floats (matching ``allow_nan=False``)."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        t = type(cur)
        if t is float or isinstance(cur, float):
            if not math.isfinite(cur):
                raise ValueError("Out of range float values are not JSON compliant")
        elif t is dict or isinstance(cur, dict):
            for k, v in cur.items():
                if (type(k) is float or isinstance(k, float)) and not math.isfinite(k):
                    raise ValueError("Out of range float values are not JSON compliant")
                vt = type(v)
                if vt is float or isinstance(v, float):
                    if not math.isfinite(v):
                        raise ValueError("Out of range float values are not JSON compliant")
                elif vt is dict or vt is list or vt is tuple or isinstance(v, (dict, list, tuple)):
                    stack.append(v)
        elif t is list or t is tuple or isinstance(cur, (list, tuple)):
            for item in cur:
                it = type(item)
                if it is float or isinstance(item, float):
                    if not math.isfinite(item):
                        raise ValueError("Out of range float values are not JSON compliant")
                elif it is dict or it is list or it is tuple or isinstance(item, (dict, list, tuple)):
                    stack.append(item)


def dumps_compact(obj: Any, **kw: Any) -> str:
    if not kw:
        if _orjson is not None:
            try:
                return _orjson.dumps(obj).decode("utf-8")
            except TypeError:
                pass
        return _COMPACT_ENC.encode(obj)
    if kw.get("ensure_ascii") is True:
        return json.dumps(obj, separators=_SEP, **kw)
    if len(kw) == 1 and kw.get("allow_nan") is False:
        if _orjson is not None:
            _check_finite(obj)
            try:
                return _orjson.dumps(obj).decode("utf-8")
            except TypeError:
                pass
        return _COMPACT_ENC_NO_NAN.encode(obj)
    if _orjson is not None and len(kw) == 1 and kw.get("sort_keys") is True:
        try:
            return _orjson.dumps(obj, option=_orjson.OPT_SORT_KEYS).decode("utf-8")
        except TypeError:
            pass
    return json.dumps(obj, separators=_SEP, **kw)


def dumps_bytes(obj: Any, **kw: Any) -> bytes:
    if not kw:
        if _orjson is not None:
            try:
                return _orjson.dumps(obj)
            except TypeError:
                pass
        return _COMPACT_ENC.encode(obj).encode("utf-8")
    if kw.get("ensure_ascii") is True:
        return json.dumps(obj, separators=_SEP, **kw).encode("utf-8")
    if len(kw) == 1 and kw.get("allow_nan") is False:
        if _orjson is not None:
            _check_finite(obj)
            try:
                return _orjson.dumps(obj)
            except TypeError:
                pass
        return _COMPACT_ENC_NO_NAN.encode(obj).encode("utf-8")
    if _orjson is not None and len(kw) == 1 and kw.get("sort_keys") is True:
        try:
            return _orjson.dumps(obj, option=_orjson.OPT_SORT_KEYS)
        except TypeError:
            pass
    return json.dumps(obj, separators=_SEP, **kw).encode("utf-8")


def _stdlib_loads(text: str) -> Any:
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError("JSON nested too deep") from None


def loads(text: str | bytes | bytearray) -> Any:
    """``json.loads`` whose only failure for bad text is ``ValueError``."""
    if _orjson is not None and isinstance(text, (str, bytes, bytearray)):
        try:
            return _orjson.loads(text)
        except ValueError:
            if isinstance(text, (bytes, bytearray)):
                if b"NaN" not in text and b"Infinity" not in text:
                    raise
            elif "NaN" not in text and "Infinity" not in text:
                raise
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8")
    return _stdlib_loads(text)


def loads_object(payload: Any, default: _D = None, *, lossy: bool = True) -> dict[str, Any] | _D:
    """Decode a JSON object.

    ``lossy`` decodes bytes with replacement characters (a broken byte still
    parses); without it, invalid UTF-8 gives ``default``. A dict is returned as is.
    """
    if type(payload) is dict or isinstance(payload, dict):
        return payload
    try:
        if isinstance(payload, (bytes, bytearray)):
            if _orjson is not None:
                try:
                    obj = _orjson.loads(payload)
                    return obj if isinstance(obj, dict) else default
                except ValueError:
                    if not lossy and b"NaN" not in payload and b"Infinity" not in payload:
                        return default
            obj = _stdlib_loads(payload.decode("utf-8", "replace" if lossy else "strict"))
        elif not lossy and isinstance(payload, str) and _orjson is not None:
            try:
                obj = _orjson.loads(payload)
                return obj if isinstance(obj, dict) else default
            except ValueError:
                if "NaN" not in payload and "Infinity" not in payload:
                    return default
                obj = _stdlib_loads(payload)
        else:
            obj = loads(payload)
    except (TypeError, ValueError):   # JSONDecodeError and UnicodeDecodeError are ValueErrors
        return default
    return obj if isinstance(obj, dict) else default
