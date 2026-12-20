"""Offline persistence tests with synthetic states only."""

import asyncio
import copy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.ecosystems.sgcc_hub import SgccHub
from custom_components.unihome.remote import IrCodeStore
from unihome.platforms.sgcc import store


async def test_mesh_change_while_saving_survives_close():
    first = asyncio.Event()
    release = asyncio.Event()
    records = []

    async def write(data):
        records.append(copy.deepcopy(data))
        first.set()
        await release.wait()

    rt = NS(_stopped=False)
    m = MeshResetSelfHealer(rt, store=NS(async_save=write))
    m._history.append(dict(stage="A"))
    m._spawn_save()
    await asyncio.wait_for(first.wait(), 1)
    m._history.append(dict(stage="B"))
    m._schedule_save(delay_s=30)
    rt._stopped = True
    shutdown = asyncio.create_task(m.async_close())
    await asyncio.sleep(0)
    release.set()
    await shutdown
    print(
        "mesh shutdown, saved histories",
        [len(x["history"]) for x in records],
        "current",
        len(m._history),
        "dirty",
        m._save_dirty,
    )
    assert records[-1]["history"] == list(m._history)


def test_sgcc_retry_after_failure(tmp_path, monkeypatch):
    h = SgccHub(None, None, data_dir=tmp_path)

    api = NS(
        connect=lambda: None,
        accounts=lambda: [{"consNo_dst": "demo"}],
        month_bills=lambda account, year: {},
        daily=lambda account, start, end: [],
        cooldown_until=0,
    )
    monkeypatch.setattr(h, "_make_api", lambda cfg: api)

    def update(n):
        api.balance = lambda account: {"prepayBal": n}
        assert h._sync_blocking({}, save=False) == ["demo"]

    update(1)
    h._persist_sync_meta_sync(101)
    update(2)
    with monkeypatch.context() as ctx:

        def fail(*args, **kwargs):
            raise OSError("simulated temporary store failure")

        ctx.setattr(store, "_atomic_write_bytes", fail)
        with pytest.raises(OSError):
            h._persist_sync_meta_sync(102)
    update(2)
    h._persist_sync_meta_sync(103)
    reopened = SgccHub(None, None, data_dir=tmp_path)
    in_memory = h._store.account_snapshot("demo")["balance"]["prepay_balance"]
    disk = reopened._store.account_snapshot("demo")["balance"]["prepay_balance"]
    print("sgcc same data retry memory", in_memory, "disk", disk)
    assert disk == in_memory


@pytest.mark.parametrize("delete", [False, True])
async def test_ir_cancel_then_retry(delete):
    state = {}

    async def save(data):
        state.update(copy.deepcopy(data))

    db = NS(async_load=AsyncMock(return_value={}), async_save=save)
    s = IrCodeStore(db)

    async def put():
        await s.async_put("demo", "tv", "power", "sample")

    async def remove():
        await s.async_delete("demo", "tv", ["power"])

    if delete:
        await put()
    action = remove if delete else put
    started = asyncio.Event()

    async def pause(data):
        started.set()
        await asyncio.Event().wait()

    db.async_save = pause
    job = asyncio.create_task(action())
    await asyncio.wait_for(started.wait(), 1)
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)
    db.async_save = save
    await action()
    memory = bool(s.get("demo", "tv", "power"))
    disk = bool(state.get("demo", {}).get("tv", {}).get("power"))
    print("IR delete", delete, "memory", memory, "saved", disk)
    assert memory == disk
