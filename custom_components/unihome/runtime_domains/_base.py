"""Runtime module binding for domain mixins (preserves monkeypatch targets on runtime.py)."""
from __future__ import annotations

from typing import Any

rt: Any = None


def bind_runtime_module(mod: Any) -> None:
    """Bind the live ``custom_components.unihome.runtime`` module object."""
    global rt
    rt = mod
