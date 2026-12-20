"""ES/HA lifecycle probes. All account and transport inputs are local fakes."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock
import pytest
from custom_components.unihome.core.cloud import CloudAccountManager
from tests.ha.test_codex_e6403f0_audit import _MemStore, _make_snap
from tests.ha.test_light_groups import _mk_sync_group


@pytest.mark.parametrize("newer", ["renew", "incremental"])
async def test_older_renew_must_not_remove_new_device(newer):
    stores = {}
    m = CloudAccountManager(None, store_factory=lambda k: stores.setdefault(k, _MemStore(k)))
    m.api = object()
    m._allow_session = True
    m.data = dict(
        region="cn",
        user_id="u1",
        auth_style="oauth",
        devices=[dict(did="original", model="fake.plug.v1")],
    )
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def snapshot(api, region, **kw):
        if not waiting.is_set():
            waiting.set()
            await release.wait()
            return _make_snap(["original"])
        return _make_snap(["original", "added"])

    m._sync = snapshot
    m.async_sync_ble_mesh_keys = AsyncMock(return_value={"count": 0})
    first = asyncio.create_task(m.async_renew())
    await asyncio.wait_for(waiting.wait(), 1)
    try:
        if newer == "renew":
            await m.async_renew()
        else:
            assert (await m.async_refresh_devices_incremental())["ok"]
        assert "added" in {d["did"] for d in m.data["devices"]}
    finally:
        release.set()
    result = (await asyncio.gather(first, return_exceptions=True))[0]
    ids = [d["did"] for d in m.data["devices"]]
    persisted = [d["did"] for d in m._snap_store.data["devices"]]
    print(
        newer,
        "before late=2 after=",
        len(ids),
        "persisted=",
        len(persisted),
        "old result",
        type(result).__name__,
    )
    assert "added" in ids and "added" in persisted


@pytest.mark.parametrize("method", ["async_turn_on", "async_turn_off"])
async def test_group_partial_failure_does_not_leave_sibling_running(hass, method):
    group, _ = _mk_sync_group(hass, ["light.a", "switch.b"])
    slow_started = asyncio.Event()
    slow_release = asyncio.Event()
    slow_done = asyncio.Event()

    async def svc(domain, service, data, **kw):
        if domain == "light":
            await slow_started.wait()
            raise RuntimeError("simulated reject")
        slow_started.set()
        try:
            await slow_release.wait()
        finally:
            slow_done.set()

    hass.services = NS(async_call=svc)
    group._schedule_sync_check = Mock()
    task = asyncio.create_task(getattr(group, method)())
    try:
        await asyncio.wait_for(slow_started.wait(), 1)
        await asyncio.wait({task}, timeout=0.03)
        lost_guard = not slow_done.is_set() and not group._group_cmd_inflight
        print(
            method,
            "returned",
            task.done(),
            "sibling busy",
            not slow_done.is_set(),
            "guard",
            group._group_cmd_inflight,
        )
    finally:
        slow_release.set()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(slow_done.wait(), 1)
    assert not lost_guard
