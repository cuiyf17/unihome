"""Shared file-I/O helpers for SmartCore bridge storage and migration."""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
from typing import Any
import uuid


def read_json_file(
    path: Path,
    *,
    max_bytes: int = 4 * 1024 * 1024,
    dict_only: bool = True,
) -> Any:
    """Safely read and decode a JSON file with size guard.

    Returns ``{}`` (when ``dict_only=True``) or ``None`` (when ``dict_only=False``)
    if the file is missing, oversized, unreadable, or invalid JSON.
    """
    fallback: Any = {} if dict_only else None
    try:
        if not path.is_file():
            return fallback
        if max_bytes > 0 and path.stat().st_size > max_bytes:
            return fallback
        raw = json.loads(path.read_text(encoding="utf-8"))
        if dict_only:
            return raw if isinstance(raw, dict) else {}
        return raw
    except Exception:
        return fallback


def atomic_write_json(
    path: Path,
    data: Any,
    *,
    mode: int = 0o600,
    unique_tmp: bool = True,
) -> None:
    """Atomically serialize ``data`` as JSON to ``path`` with restrictive permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if unique_tmp:
        tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    else:
        tmp = path.with_suffix(f"{path.suffix}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
        except BaseException:
            raise
        if hasattr(os, "chmod"):
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


async def async_get_ha_zeroconf(hass: Any) -> Any:
    """Return Home Assistant's shared ``HaAsyncZeroconf`` across sync/async HA APIs."""
    from homeassistant.components import zeroconf as ha_zc

    async_inst = getattr(ha_zc, "async_get_async_instance", None)
    if callable(async_inst):
        return await async_inst(hass)
    sync_or_async = getattr(ha_zc, "async_get_async_zeroconf", None)
    if callable(sync_or_async):
        res = sync_or_async(hass)
        return (await res) if inspect.isawaitable(res) else res
    return None


__all__ = ["async_get_ha_zeroconf", "atomic_write_json", "read_json_file"]
