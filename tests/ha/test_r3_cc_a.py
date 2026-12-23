# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for Round 3 slice R3_uh_cc_a and GitHub issue #117."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import inspect
import sys
import threading
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.unihome import _util, device_trigger
from custom_components.unihome.config_flow import UniHomeConfigFlow
from custom_components.unihome.core import light_groups as lg
from custom_components.unihome.core import stack_adapter as sa
from custom_components.unihome.core.mesh_self_heal import MeshResetSelfHealer
from custom_components.unihome.core.supervisor import is_sleepy_or_passive_device
from custom_components.unihome.migration import (
    _UNSET,
    _can_set_own_area,
    async_apply_migration,
    async_restore_backup,
)
from custom_components.unihome.runtime import (
    _SLEEPY_CLOUD_POLL_INTERVAL_S,
    UniHomeRuntime,
    _sleepy_wifi_cloud_pollable,
)
from unihome.core.customizes.spec_patch import load_patches
from unihome.core.spec import SpecLoader
from unihome.core.types import DeviceInfo, PropKey, PropValue, TransportKind
from unihome.core.bus import EventBus
from unihome.router.router import TransportRouter
from unihome.transports.cloud import CloudEndpoints, CloudMqttTransport
_load_split_part('_test_r3_cc_a_part_1', globals())
_load_split_part('_test_r3_cc_a_part_2', globals())


async def test_issue120_sleepy_blt_cloud_only_sensor_polled_on_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #120: cloud_http-only blt.* sensors poll at sleepy 600s cadence; actuators/mesh skip."""
    blt_did = "blt.3.1d8qn723ce000"
    blt_info = DeviceInfo(
        did=blt_did,
        model="miaomiaoce.sensor_ht.t9",
        name="TempHumid",
        urn="urn:miot-spec-v2:device:temperature-humidity-sensor:0000A01E:miaomiaoce-t9:1",
        protocol="ble",
        online=True,
    )
    blt_spec = SimpleNamespace(
        type=blt_info.urn,
        services={
            "1": SimpleNamespace(siid=1, name="device-information"),
            "2": SimpleNamespace(siid=2, name="battery"),
            "3": SimpleNamespace(siid=3, name="temperature-humidity-sensor"),
        },
        iter_props=lambda: [
            SimpleNamespace(siid=1, piid=1, readable=True, urn=SimpleNamespace(name="manufacturer")),
            SimpleNamespace(siid=3, piid=1001, readable=True, urn=SimpleNamespace(name="temperature")),
        ],
    )

    flood_did = "blt.3.flood001"
    flood_info = DeviceInfo(
        did=flood_did,
        model="lumi.flood.bmcn01",
        name="FloodSensor",
        urn="urn:miot-spec-v2:device:water-leak-sensor:0000A026:lumi-bmcn01:1",
        protocol="ble",
        online=True,
    )
    flood_spec = SimpleNamespace(
        type=flood_info.urn,
        services={"2": SimpleNamespace(siid=2, name="submersion-sensor")},
        iter_props=lambda: [
            SimpleNamespace(siid=2, piid=1, readable=True, urn=SimpleNamespace(name="submersion-state")),
        ],
    )

    light_did = "blt.3.nightlight"
    light_info = DeviceInfo(
        did=light_did,
        model="yeelink.light.nl1",
        name="NightLight",
        urn="urn:miot-spec-v2:device:light:0000A001:yeelink-nl1:1",
        protocol="ble",
        online=True,
    )
    light_spec = SimpleNamespace(
        type=light_info.urn,
        services={"2": SimpleNamespace(siid=2, name="light")},
        iter_props=lambda: [
            SimpleNamespace(siid=2, piid=1, readable=True, urn=SimpleNamespace(name="on")),
        ],
    )

    devinfo_only_spec = SimpleNamespace(
        type=blt_info.urn,
        services={"1": SimpleNamespace(name="device-information")},
        iter_props=lambda: [
            SimpleNamespace(siid=1, piid=1, readable=True, urn=SimpleNamespace(name="manufacturer")),
        ],
    )

    assert _sleepy_wifi_cloud_pollable(blt_info, [TransportKind.CLOUD_HTTP], blt_spec) is True
    assert _sleepy_wifi_cloud_pollable(flood_info, [TransportKind.CLOUD_HTTP], flood_spec) is True
    # Preserves 2-arg (spec=None) False contract, and excludes actuators / devinfo-only / extra local sources
    assert _sleepy_wifi_cloud_pollable(blt_info, [TransportKind.CLOUD_HTTP]) is False
    assert _sleepy_wifi_cloud_pollable(light_info, [TransportKind.CLOUD_HTTP], light_spec) is False
    assert _sleepy_wifi_cloud_pollable(blt_info, [TransportKind.CLOUD_HTTP], devinfo_only_spec) is False
    for extra_src in (TransportKind.ESPHOME_MESH, TransportKind.XIAOMIHUB, TransportKind.CENTRAL_MIPS):
        assert _sleepy_wifi_cloud_pollable(
            blt_info,
            [TransportKind.CLOUD_HTTP, extra_src],
            blt_spec,
        ) is False

    with monkeypatch.context() as mp:
        mp.setattr(
            "unihome.core.customizes.hints.device_hints",
            lambda _spec, _model: SimpleNamespace(unreadable=True),
        )
        assert _sleepy_wifi_cloud_pollable(blt_info, [TransportKind.CLOUD_HTTP], blt_spec) is False

    mesh_did = "blt.3.mesh001"
    mesh_info = DeviceInfo(
        did=mesh_did,
        model="miaomiaoce.sensor_ht.t9",
        name="MeshTemp",
        urn=blt_info.urn,
        protocol="ble",
        online=True,
    )

    cloud_http = SimpleNamespace(
        kind=TransportKind.CLOUD_HTTP,
        supports_push=False,
        health=SimpleNamespace(connected=True),
        can_reach=lambda _d: True,
    )
    cm_connected = False
    cm_pushed = False
    cloud_mqtt = SimpleNamespace(
        kind=TransportKind.CLOUD_MQTT,
        supports_push=True,
        health=SimpleNamespace(connected=False),
        has_push=lambda _d: cm_pushed,
        has_verified_push=lambda _d: cm_pushed,
    )

    refreshes: list[str] = []
    get_props_calls: list[list[Any]] = []

    async def _refresh(d: str) -> list[PropValue]:
        refreshes.append(d)
        return [PropValue(key=PropKey(d, 3, 1001), value=12.3, code=0, source=TransportKind.CLOUD_HTTP)]

    async def _get_props(keys: list[Any]) -> list[PropValue]:
        get_props_calls.append(list(keys))
        return [PropValue(key=k, value=12.4, code=0, source=TransportKind.CLOUD_HTTP) for k in keys]

    t_mono = [2000.0]
    monkeypatch.setattr("custom_components.unihome.runtime.time.monotonic", lambda: t_mono[0])

    specs = {blt_did: blt_spec, light_did: light_spec, mesh_did: blt_spec}
    sources_map = {
        blt_did: [TransportKind.CLOUD_HTTP],
        light_did: [TransportKind.CLOUD_HTTP],
        mesh_did: [TransportKind.CLOUD_HTTP, TransportKind.ESPHOME_MESH],
    }

    rt = UniHomeRuntime.__new__(UniHomeRuntime)
    rt.excluded = set()
    rt._stopped = False
    rt._poll_interval = 30
    rt._poll_backoff = {}
    rt._sleepy_cloud_poll_at = {}
    rt._refreshed = set()
    rt._refreshing = {blt_did, light_did, mesh_did}
    rt._refresh_failed_at = {}
    rt._init_sem = asyncio.Semaphore(4)
    rt.last_seen = {}
    rt.option = lambda _k, default=False: default
    rt._async_ensure_seeds = AsyncMock()
    rt._await_local_boot_ready = AsyncMock()
    rt._notify = lambda *_a: None
    rt._notify_props_batch = lambda *_a: None
    rt.supervisor = SimpleNamespace(reads=SimpleNamespace(mark_read=lambda _d: None))
    rt.stack = SimpleNamespace(
        transports=[cloud_http, cloud_mqtt],
        router=SimpleNamespace(
            has_recent_push=lambda _d: False,
            is_push_active_for=lambda _t, _d: cm_connected,
        ),
    )
    rt.hub = SimpleNamespace(
        devices={blt_did: blt_info, light_did: light_info, mesh_did: mesh_info},
        device=lambda d: {blt_did: blt_info, light_did: light_info, mesh_did: mesh_info}.get(d),
        sources=lambda d: sources_map.get(d, []),
        spec_for=lambda d: specs.get(d),
        refresh=_refresh,
        get_props=_get_props,
    )

    await rt._initial_refresh(blt_did)
    await rt._initial_refresh(light_did)
    await rt._initial_refresh(mesh_did)
    assert refreshes == [blt_did]
    assert rt._sleepy_cloud_poll_at[blt_did] == 2000.0

    t_mono[0] = 2599.0
    assert await rt.async_poll_once() == 0
    assert get_props_calls == []

    t_mono[0] = 2000.0 + _SLEEPY_CLOUD_POLL_INTERVAL_S
    assert await rt.async_poll_once() == 1
    assert len(get_props_calls) == 1
    assert {k.did for k in get_props_calls[0]} == {blt_did}

    # Active verified cloud_mqtt push skips polling
    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    cloud_mqtt.health.connected = True
    cm_connected = True
    cm_pushed = True
    assert await rt.async_poll_once() == 0
    assert len(get_props_calls) == 1

    # blt.* with [CLOUD_HTTP, CLOUD_MQTT] polls when cloud_mqtt is not verified
    cm_pushed = False
    sources_map[blt_did] = [TransportKind.CLOUD_HTTP, TransportKind.CLOUD_MQTT]
    assert _sleepy_wifi_cloud_pollable(blt_info, sources_map[blt_did], blt_spec) is True
    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    assert await rt.async_poll_once() == 1
    assert len(get_props_calls) == 2

    # blt.* with [CLOUD_HTTP, XIAOMIHUB]: offline/unverified xiaomihub falls back to cloud_http,
    # while verified push skips polling; disconnected xiaomihub also falls back to cloud_http.
    xh_did = "blt.3.xh001"
    xh_info = DeviceInfo(
        did=xh_did,
        model="miaomiaoce.sensor_ht.t2",
        name="XhTemp",
        urn=blt_info.urn,
        protocol="ble",
        online=True,
    )
    specs[xh_did] = blt_spec
    rt.hub.devices[xh_did] = xh_info
    rt.hub.device = lambda d: rt.hub.devices.get(d)
    sources_map[xh_did] = [TransportKind.CLOUD_HTTP, TransportKind.XIAOMIHUB]
    xh_state = {"connected": True, "verified": False}
    xiaomihub_tr = SimpleNamespace(
        kind=TransportKind.XIAOMIHUB,
        supports_push=True,
        health=SimpleNamespace(connected=True),
        can_reach=lambda d: d == xh_did,
        is_push_only_read=lambda d: d == xh_did,
        has_push=lambda d: d == xh_did and xh_state["verified"],
        has_verified_push=lambda d: d == xh_did and xh_state["verified"],
    )
    rt.stack.transports.append(xiaomihub_tr)
    rt.stack.router = SimpleNamespace(
        has_recent_push=lambda _d: False,
        is_push_active_for=lambda _t, _d: (cm_connected if _t is cloud_mqtt else xh_state["connected"]),
    )

    refreshes.clear()
    rt._refreshed.discard(xh_did)
    rt._refreshing.add(xh_did)
    await rt._initial_refresh(xh_did)
    assert refreshes == [xh_did]

    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    get_props_calls.clear()
    assert await rt.async_poll_once() == 2
    assert {k.did for ks in get_props_calls for k in ks} == {blt_did, xh_did}

    # Verified xiaomihub push skips xh_did while unverified blt_did keeps polling
    xh_state["verified"] = True
    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    get_props_calls.clear()
    assert await rt.async_poll_once() == 1
    assert {k.did for ks in get_props_calls for k in ks} == {blt_did}

    # Disconnected xiaomihub falls back to cloud_http even if previously verified
    xiaomihub_tr.health.connected = False
    xh_state["connected"] = False
    t_mono[0] += _SLEEPY_CLOUD_POLL_INTERVAL_S
    get_props_calls.clear()
    assert await rt.async_poll_once() == 2
    assert {k.did for ks in get_props_calls for k in ks} == {blt_did, xh_did}
    # mesh_did (with ESPHOME_MESH absent from stack.transports) remains skipped throughout
    assert mesh_did not in refreshes
    assert all(k.did != mesh_did for ks in get_props_calls for k in ks)

