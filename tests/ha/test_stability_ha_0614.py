"""Regression tests for UniHome 0.6.14 HA runtime and lifecycle stability fixes."""
from __future__ import annotations

import asyncio
import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import custom_components.unihome as integ
from custom_components.unihome.ai.pipeline import AiPipeline, HaPipelines, PipelineError
from custom_components.unihome.const import CONF_MODE, DOMAIN
from custom_components.unihome.runtime import UniHomeRuntime


# ------------------------------------------------------------------ Item 7


async def test_ensure_seeds_propagates_cancel_without_cancelling_shared_task() -> None:
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._seeds_loaded = False
    started = asyncio.Event()
    release = asyncio.Event()

    async def _shared() -> int:
        started.set()
        await release.wait()
        return 3

    shared_task = asyncio.create_task(_shared())
    rt._seed_load_task = shared_task

    waiter = asyncio.create_task(rt._async_ensure_seeds())
    await started.wait()
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    assert not shared_task.cancelled()
    assert not shared_task.done()
    release.set()
    assert await shared_task == 3


async def test_ensure_seeds_still_returns_zero_on_regular_exception() -> None:
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._seeds_loaded = False

    async def _boom() -> int:
        raise RuntimeError("seed read failed")

    rt._seed_load_task = asyncio.create_task(_boom())
    assert await rt._async_ensure_seeds() == 0


# ------------------------------------------------------------------ Item 8


async def test_apply_live_options_skips_stale_or_stopped_runtime(hass) -> None:
    applied_filters = AsyncMock()
    rt = SimpleNamespace(
        applied_options={"filters": {}, "display": {}},
        async_apply_filters=applied_filters,
        async_apply_display=AsyncMock(),
        _stopped=False,
    )
    entry = SimpleNamespace(
        entry_id="e1",
        data={CONF_MODE: "hybrid"},
        options={"filters": {"exclude": ["1"]}, "display": {"a": 1}},
        runtime_data=None,
    )

    # Missing runtime_data
    await integ._apply_live_options(hass, entry)
    assert applied_filters.await_count == 0

    # Stopped runtime
    entry.runtime_data = rt
    rt._stopped = True
    await integ._apply_live_options(hass, entry)
    assert applied_filters.await_count == 0

    # Runtime replaced/stopped during await
    rt._stopped = False
    display_mock = AsyncMock()
    rt.async_apply_display = display_mock

    async def _stop_mid_apply() -> None:
        rt._stopped = True

    rt.async_apply_filters = AsyncMock(side_effect=_stop_mid_apply)
    await integ._apply_live_options(hass, entry)
    assert rt.async_apply_filters.await_count == 1
    assert display_mock.await_count == 0

    # Runtime swapped mid-await
    rt._stopped = False
    rt.applied_options = {"filters": {}, "display": {}}

    async def _swap_mid_apply() -> None:
        entry.runtime_data = object()

    rt.async_apply_filters = AsyncMock(side_effect=_swap_mid_apply)
    await integ._apply_live_options(hass, entry)
    assert rt.async_apply_filters.await_count == 1
    assert display_mock.await_count == 0


async def test_unload_entry_shares_reload_lock_and_allows_nested_reload(hass, monkeypatch) -> None:
    unloaded: list[str] = []
    entered_unload = asyncio.Event()
    entry = SimpleNamespace(
        entry_id="e-lock",
        domain=DOMAIN,
        data={CONF_MODE: "local"},
        options={},
        runtime_data=None,
    )
    hass.config_entries.entries["e-lock"] = entry
    monkeypatch.setattr(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=True))

    # Concurrent unload must wait while another task holds _reload_lock.
    lock = integ._reload_lock_for(hass, "e-lock")
    await lock.acquire()
    task = asyncio.create_task(integ.async_unload_entry(hass, entry))
    try:
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        lock.release()
    assert await task is True

    # Nested unload invoked from async_reload inside _async_options_updated must not deadlock.
    async def _fake_reload(entry_id: str) -> bool:
        unloaded.append(entry_id)
        ok = await integ.async_unload_entry(hass, entry)
        entered_unload.set()
        return ok

    monkeypatch.setattr(hass.config_entries, "async_reload", _fake_reload)
    monkeypatch.setattr(integ, "_can_apply_options_live", lambda _e: False)
    await asyncio.wait_for(integ._async_options_updated(hass, entry), timeout=2.0)
    assert entered_unload.is_set()
    assert unloaded == ["e-lock"]


# ------------------------------------------------------------------ Item 9


async def test_setup_failure_after_build_stops_stack_when_rt_is_none(hass, monkeypatch) -> None:
    calls: list[str] = []

    class _Part:
        def __init__(self, name: str) -> None:
            self.name = name

        async def stop(self) -> None:
            calls.append(f"{self.name}.stop")

    class _FakeStack:
        def __init__(self) -> None:
            self.started = False
            self.ble_source = _Part("ble_source")
            self.router = _Part("router")
            self.hub = _Part("hub")

        async def stop(self) -> None:
            calls.append("stack.stop")

        async def close(self) -> None:
            calls.append("stack.close")

    fake_stack = _FakeStack()

    class _FakeAccount:
        client_id = "cid-1"

        async def async_load(self, **_kw) -> None:
            return None

        async def async_close(self) -> None:
            calls.append("account.close")

    async def _fake_build(*_a, **_kw):
        return fake_stack

    def _boom_rt(*_a, **_kw):
        raise RuntimeError("runtime boom")

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][integ.INJECT_STACK_FACTORY] = object()
    hass.data[DOMAIN][integ.INJECT_ACCOUNT] = lambda _h, _e: _FakeAccount()
    hass.data[DOMAIN][integ.INJECT_SPEC_LOADER] = object()
    monkeypatch.setattr(integ.sa, "build", _fake_build)
    monkeypatch.setattr(integ.sa, "new_bus", lambda: object())
    monkeypatch.setattr(integ.sa, "make_providers", lambda **_kw: object())
    monkeypatch.setattr(
        "custom_components.unihome.runtime.UniHomeRuntime",
        _boom_rt,
    )

    entry = SimpleNamespace(
        entry_id="e-fail",
        data={CONF_MODE: "local"},
        options={"central_client_id": "cid-1"},
        runtime_data=None,
    )
    with pytest.raises(RuntimeError, match="runtime boom"):
        await integ.async_setup_entry(hass, entry)

    assert "stack.stop" in calls
    assert "ble_source.stop" in calls
    assert "router.stop" in calls
    assert "hub.stop" in calls
    assert "stack.close" in calls
    assert "account.close" in calls


# ------------------------------------------------------------------ Item 10


async def test_assist_pipeline_preload_and_no_sync_import(hass, monkeypatch) -> None:
    imported: list[str] = []
    fake_importlib = types.ModuleType("homeassistant.helpers.importlib")

    async def _async_import_module(_hass, name: str):
        imported.append(name)
        return types.ModuleType(name)

    fake_importlib.async_import_module = _async_import_module
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.importlib", fake_importlib)
    hass.config.components = {"assist_pipeline"}
    await integ._preload_assist_pipeline(hass)
    assert imported == [
        "homeassistant.components.assist_pipeline",
        "homeassistant.components.assist_pipeline.pipeline",
    ]

    # When absent from sys.modules, HaPipelines must not trigger any sync import,
    # and AiPipeline.status() must never raise.
    monkeypatch.delitem(sys.modules, "homeassistant.components.assist_pipeline", raising=False)
    monkeypatch.delitem(
        sys.modules, "homeassistant.components.assist_pipeline.pipeline", raising=False
    )
    real_import = __import__

    def _deny_assist(name, *args, **kwargs):
        if name.startswith("homeassistant.components.assist_pipeline"):
            raise AssertionError(f"sync import attempted for {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", _deny_assist)
    with pytest.raises(PipelineError) as exc_info:
        HaPipelines(hass).pipelines()
    assert exc_info.value.code == "ai_assist_unavailable"

    pipe = AiPipeline(hass, SimpleNamespace(rt=SimpleNamespace(entry=SimpleNamespace(entry_id="e"))))
    st = pipe.status()
    assert st["available"] is False


# ------------------------------------------------------------------ Item 17


async def test_runtime_subscribes_to_hub_on_spec_and_unsubscribes_on_stop(harness) -> None:
    entry = await harness.setup()
    rt = entry.runtime_data
    added: list[str] = []
    orig_add = rt.async_add_device

    async def _track_add(did: str, **kw) -> int:
        added.append(did)
        return 0

    rt.async_add_device = _track_add
    try:
        rt._initial_sync_done = True
        rt.hub._emit_spec("did.spec.test", object())
        await asyncio.sleep(0)
        assert added == ["did.spec.test"]

        await rt.async_stop()
        rt.hub._emit_spec("did.spec.after_stop", object())
        await asyncio.sleep(0)
        assert added == ["did.spec.test"]
    finally:
        rt.async_add_device = orig_add
        entry.runtime_data = None


# ------------------------------------------------------------------ Item 18


async def test_sleepy_initial_refresh_does_not_mark_refreshed_when_cloud_http_down(
    monkeypatch,
) -> None:
    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt._refreshed = set()
    rt._refreshing = {"sleepy.1"}
    rt._notify = lambda *_a, **_kw: None
    rt.hub = SimpleNamespace(
        device=lambda _did: SimpleNamespace(did="sleepy.1", protocol="wifi", model="m"),
        sources_view=lambda _did: ("cloud_http",),
        spec_for=lambda _did: object(),
    )
    rt._sleepy_cloud_http_available = lambda _did: False
    rt._has_active_verified_push = lambda _did, _srcs: False
    monkeypatch.setattr(
        "custom_components.unihome.runtime._is_sleepy_or_passive_device",
        lambda *_a, **_kw: True,
    )
    monkeypatch.setattr(
        "custom_components.unihome.runtime._sleepy_wifi_cloud_pollable",
        lambda *_a, **_kw: True,
    )

    await rt._initial_refresh("sleepy.1")
    assert "sleepy.1" not in rt._refreshed
    assert "sleepy.1" not in rt._refreshing

    # Non-pollable sleepy device still marks _refreshed.
    rt._refreshing.add("sleepy.2")
    monkeypatch.setattr(
        "custom_components.unihome.runtime._sleepy_wifi_cloud_pollable",
        lambda *_a, **_kw: False,
    )
    await rt._initial_refresh("sleepy.2")
    assert "sleepy.2" in rt._refreshed
    assert "sleepy.2" not in rt._refreshing
