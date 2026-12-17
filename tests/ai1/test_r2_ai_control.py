"""Round 2 audit tests for AiManager._tick and steward scheduling (R2[60] part 1)."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.ai.control import TICK_S, AiManager  # noqa: E402


def _make_manager(hass: Any) -> AiManager:
    rt = SimpleNamespace(
        hass=hass,
        entry=SimpleNamespace(entry_id="e_ai", options={"ai": {"enabled": True, "steward": False}, "ai_rules": []}),
        hub=SimpleNamespace(devices={}, spec_for=lambda _d: None, subscribe=lambda *_a: (lambda: None)),
        language="en",
        _tasks=set(),
        _spawn=lambda coro, **_kw: hass.async_create_task(coro),
        panel_push=lambda *_a: None,
    )
    return AiManager(hass, rt)


async def test_r2_60_ai_manager_tick_skips_when_idle() -> None:
    loop = asyncio.get_running_loop()
    hass = SimpleNamespace(
        loop=loop,
        data={},
        async_create_task=lambda coro: loop.create_task(coro),
        config=SimpleNamespace(path=lambda *p: str(Path("/tmp").joinpath(*p))),
    )
    mgr = _make_manager(hass)
    mgr._cfg = {"enabled": False}
    mgr._tick_handle = MagicMock()
    mgr._tick()
    assert mgr._tick_handle is None


async def test_r2_60_ai_manager_tick_runs_engine_steward_and_isolates_errors() -> None:
    loop = asyncio.get_running_loop()
    scheduled: list[tuple[float, Any]] = []

    class _FakeLoop:
        def call_later(self, delay: float, cb: Any) -> Any:
            h = MagicMock()
            scheduled.append((delay, cb))
            return h

        def create_task(self, coro: Any) -> asyncio.Task[Any]:
            return loop.create_task(coro)

    fake_loop = _FakeLoop()
    hass = SimpleNamespace(
        loop=fake_loop,
        data={},
        async_create_task=lambda coro: loop.create_task(coro),
        config=SimpleNamespace(path=lambda *p: str(Path("/tmp").joinpath(*p))),
    )
    mgr = _make_manager(hass)
    mgr._cfg = {"enabled": True, "steward": True}

    mgr._engine = SimpleNamespace(
        has_timed_triggers=True,
        tick=MagicMock(side_effect=[RuntimeError("rule engine failure"), None]),
    )
    steward_runs: list[str] = []

    async def _fake_steward_run() -> None:
        steward_runs.append("ran")

    mgr._steward = SimpleNamespace(enabled=True, due=MagicMock(side_effect=[True, False]))
    mgr._steward_run = _fake_steward_run  # type: ignore[method-assign]

    # Tick 1: engine raises, exception is isolated, steward still triggers, tick rescheduled.
    mgr._tick()
    await asyncio.sleep(0)
    assert mgr._engine.tick.call_count == 1
    assert steward_runs == ["ran"]
    assert len(scheduled) == 1
    assert scheduled[0][0] == TICK_S

    # Tick 2: engine succeeds, steward not due, tick rescheduled again.
    mgr._tick()
    assert mgr._engine.tick.call_count == 2
    assert len(scheduled) == 2


async def test_r2_60_ai_manager_steward_run_isolates_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()
    hass = SimpleNamespace(
        loop=loop,
        data={},
        async_create_task=lambda coro: loop.create_task(coro),
        config=SimpleNamespace(path=lambda *p: str(Path("/tmp").joinpath(*p))),
    )
    mgr = _make_manager(hass)
    mgr.ensure_ready = AsyncMock(side_effect=RuntimeError("steward init failed"))  # type: ignore[method-assign]
    # Must not raise
    await mgr._steward_run()
