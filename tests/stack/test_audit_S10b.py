"""Audit regression tests for S10b stack & account_providers fixes (R1[113], R1[167])."""
from __future__ import annotations

import asyncio
import logging

import pytest

from unihome.account_providers import PinningCertProvider
from unihome.core.bus import EventBus
from unihome.core.types import TransportKind
from unihome.stack import Providers, Stack, StackParts


# ---------------------------------------------------------------------------
# R1[113]: PinningCertProvider.retrust tracks tasks & handles generic Awaitables
# ---------------------------------------------------------------------------


async def test_retrust_handles_future_and_failing_coroutine(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    persisted: list[str] = []

    def persist_future(key: str, _val: dict) -> asyncio.Future[None]:
        persisted.append(key)
        return fut

    p1 = PinningCertProvider(None, pins={"h1": {"hub_key": "h1", "ca_pem": "x"}}, persist=persist_future)
    assert p1.retrust("h1") is True
    assert persisted == ["central_pins"]
    assert len(p1._bg_tasks) == 1
    fut.set_result(None)
    await asyncio.gather(*list(p1._bg_tasks))
    assert len(p1._bg_tasks) == 0

    async def failing_persist(_key: str, _val: dict) -> None:
        await asyncio.sleep(0)
        raise OSError("disk full")

    p2 = PinningCertProvider(None, pins={"h2": {"hub_key": "h2", "ca_pem": "y"}}, persist=failing_persist)
    assert p2.retrust("h2") is True
    assert len(p2._bg_tasks) == 1
    await asyncio.gather(*list(p2._bg_tasks), return_exceptions=True)
    assert len(p2._bg_tasks) == 0
    assert "persisting central_pins failed" in caplog.text


def test_retrust_closes_coroutine_when_no_loop() -> None:
    closed = False

    class _CoroLike:
        def __await__(self):
            yield None

        def close(self) -> None:
            nonlocal closed
            closed = True

    p = PinningCertProvider(
        None,
        pins={"h1": {"hub_key": "h1", "ca_pem": "x"}},
        persist=lambda _k, _v: _CoroLike(),
    )
    assert p.retrust("h1") is True
    assert closed is True


# ---------------------------------------------------------------------------
# R1[167]: Stack.apply_account holds _lock & Stack.start rolls back on failure
# ---------------------------------------------------------------------------


async def test_stack_start_rolls_back_on_router_failure() -> None:
    events: list[str] = []
    unsub_called = False

    def unsub() -> None:
        nonlocal unsub_called
        unsub_called = True

    class _Hub:
        async def start(self) -> None:
            events.append("hub.start")

        async def stop(self) -> None:
            events.append("hub.stop")

        def on_spec(self, _cb):
            return unsub

    class _Router:
        async def start(self) -> None:
            events.append("router.start")
            raise RuntimeError("router start failed")

        async def stop(self) -> None:
            events.append("router.stop")

    st = Stack(
        options={},
        bus=EventBus(),
        providers=Providers(),
        parts=StackParts(),
    )
    st.router = _Router()
    st.hub = _Hub()
    with pytest.raises(RuntimeError, match="router start failed"):
        await st.start()

    assert st.started is False
    assert unsub_called is True
    assert st._spec_unsub is None
    assert events == ["hub.start", "router.start", "router.stop", "hub.stop"]


async def test_stack_apply_account_runs_under_lock_without_deadlock() -> None:
    entered_rescan_locked = False

    class _Hub:
        def merge_devices(self, _src, _devs) -> None:
            return None

    class _Tokens:
        def update(self, _snap, _sess) -> None:
            return None

        def cloud(self) -> dict:
            return {}

        def devices(self) -> list:
            return []

    st = Stack(
        options={},
        bus=EventBus(),
        providers=Providers(tokens=_Tokens()),
        parts=StackParts(),
    )
    st.hub = _Hub()

    async def fake_rescan_locked() -> list[TransportKind]:
        nonlocal entered_rescan_locked
        assert st._lock.locked() is True
        entered_rescan_locked = True
        return []

    st._rescan_locked = fake_rescan_locked  # type: ignore[method-assign]
    added = await st.apply_account(object())
    assert added == []
    assert entered_rescan_locked is True
    assert st._lock.locked() is False
