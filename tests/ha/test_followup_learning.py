"""Test entity path through IrCodeStore rather than only direct puts."""

import asyncio
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from custom_components.unihome.remote import IrCodeStore
from tests.tests4.test_remote_cov import _remote


@pytest.mark.parametrize("interruption", ["cancel", "error", "none"])
async def test_learning_same_code_after_save_interrupt(monkeypatch, interruption):
    persisted = {}
    reached = asyncio.Event()

    async def write(data):
        persisted.update(copy.deepcopy(data))

    async def paused(data):
        reached.set()
        if interruption == "error":
            raise OSError("simulated store interruption")
        await asyncio.Event().wait()

    db = SimpleNamespace(
        async_save=write if interruption == "none" else paused,
        async_load=AsyncMock(return_value={}),
    )
    ent = _remote(monkeypatch, transports=[], store=IrCodeStore(db))

    async def rpc(method, params):
        return "miio_lan", {"code": "demo_pulse"} if method == "miIO.ir_read" else ["ok"]

    ent._miio_rpc = rpc

    def learn():
        return ent.async_learn_command(command="power", device="tv", timeout=2)

    if interruption == "cancel":
        first = asyncio.create_task(learn())
        await asyncio.wait_for(reached.wait(), 1)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
    elif interruption == "error":
        with pytest.raises(OSError):
            await learn()
    else:
        await learn()
    db.async_save = write
    await learn()
    live = ent._store.get(ent.did, "tv", "power")
    saved = persisted.get(ent.did, {}).get("tv", {}).get("power")
    print("learn retry", interruption, "live", bool(live), "saved", bool(saved))
    assert live and saved == live
