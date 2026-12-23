# ruff: noqa: E402, F401, F811, F821, F822
"""Regression tests for 0.6.14 core cloud/BLE/router/hub stability fixes."""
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
from typing import Any

import pytest

from unihome.ble.adapter import BleAdapter, BleKeyInfo, CachedKeyProvider
from unihome.core import bus as topics
from unihome.core.bus import EventBus
from unihome.core.hub import Hub
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind
from unihome.router.router import TransportRouter
from unihome.transports.base import DEVICE_OFFLINE_CODES, Transport, TransportError
from unihome.transports.cloud.api import AuthError, CloudError, device_rows
from unihome.transports.cloud.http_transport import CloudHttpTransport
from unihome.transports.cloud.mqtt_transport import CloudMqttTransport
from unihome.transports.cloud.oauth import OAuthApi, OAuthClient
from unihome.transports.cloud.regions import CloudEndpoints
from unihome.transports.cloud.tokens import MemoryTokenStore
_load_split_part('_test_stability_core_0614_part_1', globals())
_load_split_part('_test_stability_core_0614_part_2', globals())


def test_central_mips_stale_devlist_does_not_override_cloud_offline() -> None:
    import time

    from unihome.transports.central_mips.transport import (
        _CONFIRMED_ONLINE_TTL_S,
        CentralMipsConfig,
        CentralMipsTransport,
    )

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    try:
        did = "1089505014"
        cloud_origin = object()
        tr = CentralMipsTransport(bus, CentralMipsConfig())

        # Cloud reports device offline.
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="giot.plug.v6shsm", name="Plug", online=False)],
                origin=cloud_origin,
            ),
        )
        assert hub.device(did).online is False

        # Stale router proxy/getDevList snapshot says online=True without live traffic.
        snap = DeviceInfo(did=did, model="giot.plug.v6shsm", name="Plug", online=True)
        tr._devices = {did: snap}
        tr._publish_devices({}, {did: snap})
        assert tr.is_device_confirmed_online(did) is False
        assert hub.device(did).online is False

        # Real live traffic confirms online and overrides cloud offline.
        assert tr._mark_confirmed_online(did) is True
        assert tr.is_device_confirmed_online(did) is True
        assert hub.device(did).online is True

        # After 30-min TTL expires, cloud offline cleanly flips it back offline.
        tr._confirmed_online_dids[did] = time.monotonic() - _CONFIRMED_ONLINE_TTL_S - 1.0
        assert tr.is_device_confirmed_online(did) is False
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent(did, False, TransportKind.CLOUD_HTTP, origin=cloud_origin),
        )
        assert hub.device(did).online is False
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_gateway_cached_get_props_does_not_confirm_online() -> None:
    from unihome.transports.xiaomihub.link.transport import LinkedXiaomiHubTransport

    class _FakeLinkClient:
        is_open = True

        async def request(self, _ftype: int, _payload: Any, _timeout: float) -> Any:
            return [[27.5, 0]]

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    try:
        did = "blt.3.1fl56tf4sk800"
        cloud_origin = object()
        tr = LinkedXiaomiHubTransport(bus)
        tr._active = "link"
        tr._client = _FakeLinkClient()  # type: ignore[assignment]
        tr._devs = {
            did: DeviceInfo(did=did, model="miaomiaoce.sensor_ht.t2", name="TH", online=True)
        }
        tr._ref_by_did = {did: 1}
        tr._did_by_ref = {1: did}

        # Cloud reports device offline; stale xiaomihub snapshot says online=True.
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="miaomiaoce.sensor_ht.t2", name="TH", online=False)],
                origin=cloud_origin,
            ),
        )
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.XIAOMIHUB,
                [DeviceInfo(did=did, model="miaomiaoce.sensor_ht.t2", name="TH", online=True)],
                origin=tr,
            ),
        )
        assert hub.device(did).online is False

        # Cached get_props returning code=0 must NOT mark the device confirmed-online.
        res = await tr.get_props([PropKey(did, 2, 1)])
        assert len(res) == 1 and res[0].code == 0 and res[0].value == 27.5
        assert tr.is_device_confirmed_online(did) is False
        assert hub.device(did).online is False
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_write_timeout_revokes_confirmed_online_so_cloud_offline_takes_effect() -> None:
    from unihome.transports.central_mips.transport import CentralMipsConfig, CentralMipsTransport

    bus = EventBus()
    router = TransportRouter([], bus)
    hub = Hub(bus, router)
    hub.start()
    try:
        did = "1089505014"
        cloud_origin = object()
        tr = CentralMipsTransport(bus, CentralMipsConfig())
        tr.state = "connected"
        from types import SimpleNamespace

        tr._mqtt = SimpleNamespace(connected=True)  # type: ignore[assignment]
        tr._devices = {did: DeviceInfo(did=did, model="giot.plug.v6shsm", name="Plug", online=True)}
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CENTRAL_MIPS,
                [tr._devices[did]],
                origin=tr,
            ),
        )
        tr._mark_confirmed_online(did)
        assert tr.is_device_confirmed_online(did) is True
        assert hub.device(did).online is True

        async def _timeout_req(*_a: Any, **_kw: Any) -> Any:
            raise TransportError("timed out")

        tr._request = _timeout_req  # type: ignore[method-assign]
        with pytest.raises(TransportError):
            await tr.set_props([PropValue(PropKey(did, 2, 1), True)])
        assert tr.is_device_confirmed_online(did) is False

        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent(did, False, TransportKind.CLOUD_HTTP, origin=cloud_origin),
        )
        assert hub.device(did).online is False
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_hub_set_props_marks_offline_on_device_offline_or_two_write_failures() -> None:
    from unihome.transports.base import DeviceOffline

    class _FailRouter:
        def __init__(self) -> None:
            self.exc: Exception | None = None

        async def get_props(self, keys: Any) -> list[PropValue]:
            return []

        async def set_props(self, values: Any) -> list[PropValue]:
            assert self.exc is not None
            raise self.exc

        async def call_action(self, call: Any) -> dict[str, Any]:
            return {}

    bus = EventBus()
    router = _FailRouter()
    hub = Hub(bus, router, validate=False)
    hub.start()
    avail: list[Any] = []
    bus.subscribe(topics.AVAILABILITY, avail.append)
    try:
        did = "1089369508"
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [DeviceInfo(did=did, model="lemesh.light.wy0c15", name="Spot 2", online=True)],
            ),
        )
        assert hub.device(did).online is True

        # DeviceOffline immediately marks device offline and emits AvailEvent(False).
        router.exc = DeviceOffline("offline", code=-704083036)
        with pytest.raises(DeviceOffline):
            await hub.set_props(did, {(2, 1): True})
        assert hub.device(did).online is False
        assert avail[-1][:2] == (did, False)

        # Restore online, then 1st TransportError keeps online; 2nd marks offline.
        bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, True, TransportKind.CLOUD_HTTP))
        assert hub.device(did).online is True
        router.exc = TransportError("timeout")
        with pytest.raises(TransportError):
            await hub.set_props(did, {(2, 1): False})
        assert hub.device(did).online is True
        with pytest.raises(TransportError):
            await hub.set_props(did, {(2, 1): False})
        assert hub.device(did).online is False

        # Live PROP push clears failure count and online=True restores device.
        bus.publish(
            topics.PROP,
            PropValue(PropKey(did, 2, 1), True, code=0, source=TransportKind.ESPHOME_MESH),
        )
        assert did not in hub._write_fail_count
        bus.publish(topics.AVAILABILITY, topics.AvailEvent(did, True, TransportKind.CLOUD_HTTP))
        assert hub.device(did).online is True
    finally:
        hub.stop()


@pytest.mark.asyncio
async def test_esphome_mesh_two_rapid_unacked_clicks_mark_unreachable_and_ttl_expires() -> None:
    from types import SimpleNamespace

    from unihome.ble import mesh
    from unihome.transports.base import DeviceOffline
    from unihome.transports.esphome_mesh import state as mesh_state
    from unihome.transports.esphome_mesh import transport as mesh_transport

    now = [1000.0]

    bus = EventBus()
    state = mesh_state.MeshStateStore(
        net_key=bytes.fromhex("00112233445566778899aabbccddeeff"),
        app_key=bytes.fromhex("ffeeddccbbaa99887766554433221100"),
        devices={
            "m_spot2": mesh_state.MeshDeviceSpec(
                did="m_spot2",
                mac="AA:BB:CC:DD:EE:02",
                pri_address=0x0022,
                category="light",
            )
        },
    )
    tr = mesh_transport.EspHomeMeshTransport(
        bus,
        state,
        ack_timeout_s=0.05,
        command_verify=True,
        command_retries=2,
        verify_wait_s=0.5,
        verify_get_wait_s=0.5,
        clock=lambda: now[0],
        health_monitor=False,
    )

    async def _noop_close() -> None:
        return None

    tr.pool._clients = {
        "px1": SimpleNamespace(connected=True, connections_free=1, supports_adv_tx=True, close=_noop_close)
    }

    async def _fake_send(_pdus: Any, **_kw: Any) -> tuple[bool, str, str]:
        return True, "adv_0x2a", "ok"

    tr.pool.send_mesh_pdus_detailed = _fake_send  # type: ignore[method-assign]
    avails: list[Any] = []
    bus.subscribe(topics.AVAILABILITY, avails.append)
    await tr.start()
    try:
        # Mark heard first, then verify TTL expiry.
        assert tr._mark_device_heard("m_spot2") is True
        assert tr.is_device_confirmed_online("m_spot2") is True
        now[0] += mesh_transport._CONFIRMED_ONLINE_TTL_S - 1.0
        assert tr.is_device_confirmed_online("m_spot2") is True
        now[0] += 1.0
        assert tr.is_device_confirmed_online("m_spot2") is False

        # Re-hear device (fresh), then send two rapid un-ACKed set_props calls.
        tr._mark_device_heard("m_spot2")
        assert tr.is_device_confirmed_online("m_spot2") is True
        avails.clear()

        res1 = await tr.set_props([PropValue(PropKey("m_spot2", 2, 1), False)])
        assert len(res1) == 1 and res1[0].code == 1
        assert tr._unacked_streak.get("m_spot2") == 1
        assert tr.is_device_confirmed_online("m_spot2") is True

        # Second rapid click cancels previous verify task but still hits streak >= 2 -> DeviceOffline + emit!
        with pytest.raises(DeviceOffline) as exc_info:
            await tr.set_props([PropValue(PropKey("m_spot2", 2, 1), False)])
        assert exc_info.value.code == -704083036
        assert "m_spot2" in tr._unreachable_dids
        assert tr.is_device_confirmed_online("m_spot2") is False
        assert any(a[0] == "m_spot2" and a[1] is False for a in avails)

        # A real decrypted reply clears unreachable and resets streak.
        tr._learn_from_message(mesh.MeshMessage(0x0022, 0x0001, "onoff", {"on": False}), "px1")
        assert tr.is_device_confirmed_online("m_spot2") is True
        assert "m_spot2" not in tr._unacked_streak
        res_after = await tr.set_props([PropValue(PropKey("m_spot2", 2, 1), True)])
        assert res_after[0].code == 1
        assert tr._unacked_streak.get("m_spot2") == 1
    finally:
        await tr.stop()


@pytest.mark.asyncio
async def test_cloud_http_confirmed_online_ttl_and_stale_cloud_does_not_override_local_offline() -> None:
    from unihome.transports.cloud.http_transport import (
        _CONFIRMED_ONLINE_TTL_S,
        CloudHttpTransport,
    )

    now = [100.0]

    class _FakeCloudApi:
        def __init__(self) -> None:
            self.set_code = 1

        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

        async def device_list(self) -> list[DeviceInfo]:
            return [DeviceInfo(did="1089369508", model="lemesh.light.wy0c15", name="Spot 2", online=True)]

        async def prop_get(self, keys: Any, source: Any) -> list[PropValue]:
            return [PropValue(k, False, code=0, source=source) for k in keys]

        async def prop_set(self, values: Any, source: Any) -> list[PropValue]:
            return [PropValue(v.key, v.value, code=self.set_code, source=source) for v in values]

        async def action(self, call: Any) -> dict[str, Any]:
            return {"code": 0}

    bus = EventBus()
    api = _FakeCloudApi()
    cloud = CloudHttpTransport(bus, api, list_on_start=False, clock=lambda: now[0])  # type: ignore[arg-type]
    assert cloud._refresh_interval_s == 300.0

    class _DummyRouter:
        def __init__(self, transports: list[Any]) -> None:
            self._transports = transports

        async def get_props(self, keys: Any) -> list[PropValue]:
            return []

        async def set_props(self, values: Any) -> list[PropValue]:
            return []

        async def call_action(self, call: Any) -> dict[str, Any]:
            return {}

    local_origin = object()
    router = _DummyRouter([cloud])
    hub = Hub(bus, router, validate=False)
    hub.start()
    try:
        did = "1089369508"
        await cloud.list_devices()
        assert cloud.is_device_confirmed_online(did) is False
        assert hub.device(did).online is True

        # Cached get_props(code=0) does NOT confirm online.
        await cloud.get_props([PropKey(did, 2, 1)])
        assert cloud.is_device_confirmed_online(did) is False

        # set_props(code=1) (async accepted) does NOT confirm online.
        api.set_code = 1
        await cloud.set_props([PropValue(PropKey(did, 2, 1), True)])
        assert cloud.is_device_confirmed_online(did) is False

        # Stale cloud_http: True must NOT override live local gateway offline.
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent(did, False, TransportKind.ESPHOME_MESH, origin=local_origin),
        )
        assert hub.device(did).online is False

        # set_props(code=0) confirms online with TTL and restores device.
        api.set_code = 0
        await cloud.set_props([PropValue(PropKey(did, 2, 1), True)])
        assert cloud.is_device_confirmed_online(did) is True
        assert hub.device(did).online is True

        # After TTL expires, local offline wins again.
        now[0] += _CONFIRMED_ONLINE_TTL_S
        assert cloud.is_device_confirmed_online(did) is False
        bus.publish(
            topics.AVAILABILITY,
            topics.AvailEvent(did, False, TransportKind.CENTRAL_MIPS, origin=local_origin),
        )
        assert hub.device(did).online is False
    finally:
        await cloud.stop()
        hub.stop()


@pytest.mark.asyncio
async def test_hub_set_props_unacked_local_or_fallback_code1_marks_offline() -> None:
    class _ScriptRouter:
        def __init__(self) -> None:
            self.source: TransportKind = TransportKind.ESPHOME_MESH
            self.code: int = 1

        async def get_props(self, keys: Any) -> list[PropValue]:
            return []

        async def set_props(self, values: Any) -> list[PropValue]:
            return [PropValue(v.key, v.value, code=self.code, source=self.source) for v in values]

        async def call_action(self, call: Any) -> dict[str, Any]:
            return {}

    bus = EventBus()
    router = _ScriptRouter()
    hub = Hub(bus, router, validate=False)
    hub.start()
    try:
        multi = "1089369508"
        cloud_only = "cloud_only_1"
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.CLOUD_HTTP,
                [
                    DeviceInfo(did=multi, model="lemesh.light.wy0c15", name="Spot 2", online=True),
                    DeviceInfo(did=cloud_only, model="foo.light.bar", name="Cloud Light", online=True),
                ],
            ),
        )
        bus.publish(
            topics.DEVICES,
            topics.DevicesEvent(
                TransportKind.ESPHOME_MESH,
                [DeviceInfo(did=multi, model="lemesh.light.wy0c15", name="Spot 2", online=True)],
            ),
        )
        assert hub.device(multi).online is True
        assert hub.device(cloud_only).online is True

        # Click 1: esphome_mesh code=1 (async accepted) does NOT count as write failure.
        router.source = TransportKind.ESPHOME_MESH
        router.code = 1
        await hub.set_props(multi, {(2, 1): False})
        assert hub.device(multi).online is True
        assert multi not in hub._write_fail_count

        # Consecutive un-ACKed code=1 writes (mesh then cloud fallback) also stay online.
        router.source = TransportKind.CLOUD_HTTP
        await hub.set_props(multi, {(2, 1): False})
        assert hub.device(multi).online is True
        assert multi not in hub._write_fail_count

        # Cloud-only device returning code=1 stays online even after repeated clicks.
        router.source = TransportKind.CLOUD_HTTP
        router.code = 1
        await hub.set_props(cloud_only, {(2, 1): False})
        await hub.set_props(cloud_only, {(2, 1): False})
        await hub.set_props(cloud_only, {(2, 1): False})
        assert hub.device(cloud_only).online is True
    finally:
        hub.stop()
