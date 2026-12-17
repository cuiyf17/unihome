"""Regression tests for round4 audit fixes ([4], [17], [30])."""
from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.unihome.core.light_groups import LightGroupManager
from custom_components.unihome.remote import UniHomeRemote
from custom_components.unihome.ws import common as ws_common, ecosystems as ws_ecosystems


async def test_light_group_hidden_store_backoff_and_stop_cancellation() -> None:
    """[4] Store.async_save OSError does not spin infinitely; uses bounded backoff and resets on success."""
    loop = asyncio.get_running_loop()
    scheduled: list[tuple[float, Any, list[bool]]] = []

    class _Handle:
        def __init__(self, flag: list[bool]) -> None:
            self._flag = flag

        def cancel(self) -> None:
            self._flag[0] = True

    class _FakeLoop:
        def call_later(self, delay: float, cb: Any) -> _Handle:
            cancelled = [False]
            scheduled.append((delay, cb, cancelled))
            return _Handle(cancelled)

    class _FakeHass:
        def __init__(self) -> None:
            self.loop = _FakeLoop()

        def async_create_task(self, coro: Any) -> asyncio.Task[Any]:
            return loop.create_task(coro)

    class _FailStore:
        def __init__(self) -> None:
            self.loads = 0
            self.saves = 0
            self.fail = True

        async def async_load(self) -> dict[str, Any]:
            self.loads += 1
            return {"hidden": []}

        async def async_save(self, data: dict[str, Any]) -> None:
            self.saves += 1
            if self.fail:
                raise OSError("disk full")

    hass = _FakeHass()
    rt = SimpleNamespace(_stopped=False, option=lambda _k: {})
    mgr = LightGroupManager(hass, SimpleNamespace(entry_id="e1"), rt)
    store = _FailStore()
    mgr._hidden_store = store

    # Trigger initial failing save: must NOT spin in a tight task loop.
    mgr._schedule_hidden_store_sync(entry_id="e1", wanted_hidden={"light.a"}, changed=True)
    await asyncio.sleep(0.02)
    assert store.saves == 1
    assert len(scheduled) == 1
    assert scheduled[0][0] == 2.0
    assert mgr._hidden_store_retry_attempts == 1

    # Calling again with changed=False while retry handle is pending must not bypass backoff.
    mgr._schedule_hidden_store_sync(entry_id="e1", wanted_hidden={"light.a"}, changed=False)
    await asyncio.sleep(0.01)
    assert store.saves == 1

    # Fire retries 1..5 -> bounded at max 5 retries with exponential backoff (2, 4, 8, 16, 32).
    for idx in range(5):
        _delay, cb, cancelled = scheduled[idx]
        assert not cancelled[0]
        cb()
        await asyncio.sleep(0.01)
    assert store.saves == 6
    assert [d for d, _, _ in scheduled] == [2.0, 4.0, 8.0, 16.0, 32.0]
    assert len(scheduled) == 5  # 6th failure stops scheduling

    # A new change resets attempts, schedules again on failure, and cancels handle on async_stop().
    mgr._schedule_hidden_store_sync(entry_id="e1", wanted_hidden={"light.b"}, changed=True)
    await asyncio.sleep(0.01)
    assert store.saves == 7
    assert len(scheduled) == 6
    assert mgr._hidden_store_retry_attempts == 1
    await mgr.async_stop()
    assert scheduled[-1][2][0] is True

    # Reset for success-counter-reset check.
    mgr._stopped = False
    mgr._schedule_hidden_store_sync(entry_id="e1", wanted_hidden={"light.c"}, changed=True)
    await asyncio.sleep(0.01)
    assert mgr._hidden_store_retry_attempts == 1
    store.fail = False
    scheduled[-1][1]()
    await asyncio.sleep(0.01)
    assert mgr._hidden_store_retry_attempts == 0


async def test_remote_async_delete_command_matches_ha_2026_12_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    """[17] UniHomeRemote.async_delete_command accepts **kwargs matching RemoteEntity."""
    from homeassistant.components.remote import RemoteEntity

    assert list(inspect.signature(UniHomeRemote.async_delete_command).parameters) == list(
        inspect.signature(RemoteEntity.async_delete_command).parameters
    )

    deleted: list[tuple[str, str, list[str]]] = []

    class _FakeStore:
        async def async_delete(self, did: str, device: str, cmds: list[str]) -> int:
            deleted.append((did, device, list(cmds)))
            return len(cmds)

    ent = UniHomeRemote.__new__(UniHomeRemote)
    ent.did = "rem1"
    ent._store = _FakeStore()
    wrote: list[bool] = []
    monkeypatch.setattr(ent, "async_write_ha_state", lambda: wrote.append(True))

    # Calling with **kwargs containing no command must not raise TypeError.
    await ent.async_delete_command()
    assert deleted == [("rem1", "default", [])]
    assert wrote == []

    await ent.async_delete_command(command=["power", "mute"], device="tv")
    assert deleted[-1] == ("rem1", "tv", ["power", "mute"])
    assert wrote == [True]


async def test_ws_answer_and_esphome_upgrade_scrub_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """[30] ws_common._answer and ws_ecosystems upgrade_core scrub sensitive substrings."""
    sent_errors: list[tuple[Any, str, str]] = []
    conn = SimpleNamespace(
        send_error=lambda mid, code, msg: sent_errors.append((mid, code, msg)),
        send_result=lambda *_a, **_k: None,
    )

    class _CodedErr(Exception):
        code = "boom"

    async def _fail_work() -> None:
        raise _CodedErr("failed with token=secret_tok_123456 and password=hunter2 " + "x" * 300)

    await ws_common._answer(conn, {"id": 7}, _fail_work, errors=((_CodedErr, None),))
    assert len(sent_errors) == 1
    assert sent_errors[0][0] == 7
    assert sent_errors[0][1] == "boom"
    assert "secret_tok_123456" not in sent_errors[0][2]
    assert "hunter2" not in sent_errors[0][2]
    assert len(sent_errors[0][2]) <= 200

    # Test ws/ecosystems.py upgrade_core path
    rt = SimpleNamespace(
        options={"esphome": {"enabled": True}},
        option=lambda k: {"enabled": True} if k == "esphome" else {},
        esphome_bridge=SimpleNamespace(async_refresh_versions=lambda **_kw: asyncio.sleep(0)),
    )

    async def _fake_upgrade() -> dict[str, Any]:
        return {"ok": False, "error": "pip failed authorization: Bearer tok_super_secret " + "y" * 250}

    import unihome.platforms.esphome as _esp_mod

    monkeypatch.setattr(_esp_mod, "upgrade_esphome_core", _fake_upgrade)

    hass = SimpleNamespace(
        data={},
        config_entries=SimpleNamespace(async_entries=lambda _d: [SimpleNamespace(runtime_data=rt)]),
    )
    sent_errors.clear()
    await ws_ecosystems.ws_esphome_action.__wrapped__.__wrapped__(
        hass,
        conn,
        {"id": 9, "type": "unihome/esphome_action", "action": "upgrade_core"},
    )
    assert len(sent_errors) == 1
    assert sent_errors[0][0] == 9
    assert sent_errors[0][1] == "upgrade_failed"
    assert "tok_super_secret" not in sent_errors[0][2]
    assert len(sent_errors[0][2]) <= 200
