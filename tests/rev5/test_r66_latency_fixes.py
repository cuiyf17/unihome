"""Regression tests for v0.6.3 latency & concurrency fixes (ESPHome Mesh & Cloud HTTP)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from custom_components.unihome.core.stack_adapter import health_rows  # noqa: E402
from unihome.ble import mesh  # noqa: E402
from unihome.core.bus import EventBus  # noqa: E402
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind  # noqa: E402
from unihome.transports.cloud.api import CloudApi, CloudDeviceOffline  # noqa: E402
from unihome.transports.cloud.http_transport import CloudHttpTransport  # noqa: E402
from unihome.transports.esphome_mesh.pool import SharedProxyAdapter  # noqa: E402
from unihome.transports.esphome_mesh.state import MeshDeviceSpec, MeshStateStore  # noqa: E402
from unihome.transports.esphome_mesh.transport import EspHomeMeshTransport  # noqa: E402

NET = bytes.fromhex("11" * 16)
APP = bytes.fromhex("22" * 16)
MAC1 = "AA:BB:CC:DD:EE:01"


@pytest.mark.asyncio
async def test_esphome_mesh_timeout_does_not_pollute_rtt_and_proxy_rtt_surfaces() -> None:
    bus = EventBus()
    state = MeshStateStore(
        net_key=NET,
        app_key=APP,
        unicast_address=0x0001,
        seq=100,
        devices={
            "mesh_sw": MeshDeviceSpec(
                did="mesh_sw", mac=MAC1, pri_address=0x0010, category="switch"
            )
        },
    )
    tr = EspHomeMeshTransport(bus, state, ack_timeout_s=0.05)

    class _FakeSlowMeshProxy:
        name = "px_living"
        connected = True
        connections_free = 1
        supports_adv_tx = True
        rtt_ms = 4.2

        async def send_adv_mesh_pdu(self, _net_pdu: bytes) -> bool:
            return True

        async def close(self) -> None:
            pass

    tr.pool._clients["px_living"] = _FakeSlowMeshProxy()
    await tr.start()

    res_set = await tr.set_props([PropValue(PropKey("mesh_sw", 2, 1), True)])
    assert res_set[0].code == 1
    assert tr.health.rtt_ms_ewma is None

    act_res = await tr.call_action(ActionCall("mesh_sw", 4, 1, ()))
    assert act_res["code"] == 1
    assert tr.health.rtt_ms_ewma is None

    assert tr.pool.best_proxy_rtt_ms() == 4.2
    fake_stack = SimpleNamespace(transports=[tr], status_rows=lambda: [])
    rows = health_rows(fake_stack)
    assert len(rows) == 1 and rows[0]["rtt_ms"] == 4.2

    await tr.stop()


def test_shared_proxy_adapter_rtt_delegates_to_live_client() -> None:
    live = SimpleNamespace(rtt_ms=6.5)
    mgr = SimpleNamespace(get_client=lambda _nid: live)
    adapter = SharedProxyAdapter(mgr, "proxy1", lambda *_a: None)
    assert adapter.rtt_ms == 6.5
    live.rtt_ms = 9.0
    assert adapter.rtt_ms == 9.0
    adapter.rtt_ms = 3.5
    live.rtt_ms = None
    assert adapter.rtt_ms == 3.5


class _StubCloudApi(CloudApi):
    path_devices = "/home/device_list"
    path_prop_get = "/miotspec/prop/get"
    path_prop_set = "/miotspec/prop/set"
    path_action = "/miotspec/action"
    max_batch = 2

    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0

    async def device_list(self) -> list[DeviceInfo]:
        return [DeviceInfo(did="d1", model="xiaomi.light.c1", online=True)]

    async def _post(self, tok: str, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
        del tok
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.02)
            if path == self.path_prop_get:
                params = payload["params"]
                return 200, {
                    "code": 0,
                    "result": [
                        {"did": p["did"], "siid": p["siid"], "piid": p["piid"], "code": 0, "value": p["piid"]}
                        for p in params
                    ],
                }
            return 200, {"code": 0, "result": []}
        finally:
            self.active -= 1

    async def _call(self, path: str, payload: dict[str, Any]) -> Any:
        async def _tok() -> str:
            return "tok"

        return await self._call_with_refresh(
            path,
            lambda t: self._post(t, path, payload),
            _tok,
            _tok,
            rejected_msg="auth failed",
        )


@pytest.mark.asyncio
async def test_cloud_http_concurrent_prop_get_and_per_request_rtt() -> None:
    api = _StubCloudApi()
    bus = EventBus()
    tr = CloudHttpTransport(bus, api, list_on_start=False)

    keys = [PropKey("d1", 2, i) for i in range(1, 7)]  # 3 chunks of max_batch=2
    vals = await tr.get_props(keys)
    assert [v.value for v in vals] == [1, 2, 3, 4, 5, 6]
    assert api.max_active >= 2
    assert tr._http_rtt_samples == 3
    assert tr.health.rtt_ms_ewma is not None and tr.health.rtt_ms_ewma < 50.0
    assert all(v.source is TransportKind.CLOUD_HTTP for v in vals)
    assert len(mesh.OP_MIOT_STATUS) > 0


@pytest.mark.asyncio
async def test_cloud_http_ignores_per_device_offline_and_statistics_rtt() -> None:
    class _PollutingStubCloudApi(_StubCloudApi):
        def __init__(self) -> None:
            super().__init__()
            self.prop_code = 0

        async def _post(self, tok: str, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
            del tok
            if path == self.path_prop_get:
                params = payload["params"]
                return 200, {
                    "code": 0,
                    "result": [
                        {
                            "did": p["did"],
                            "siid": p["siid"],
                            "piid": p["piid"],
                            "code": self.prop_code,
                            "value": 1 if self.prop_code == 0 else None,
                        }
                        for p in params
                    ],
                }
            if path == self.path_statistics:
                return 200, {"code": 0, "result": [{"value": "[12]", "time": 1700000000}]}
            return 200, {"code": 0, "result": []}

    api = _PollutingStubCloudApi()
    t = 100.0
    bus = EventBus()
    tr = CloudHttpTransport(bus, api, list_on_start=False, clock=lambda: t)
    tr.health.rtt_ms_ewma = 60.0
    tr.health.connected = False
    tr.health.state = "idle"

    for offline_code in (-704083036, -704042011):
        api.prop_code = offline_code
        vals = await tr.get_props([PropKey("sleepy", 2, 1)])
        assert vals[0].code == offline_code
        assert tr._http_rtt_samples == 0
        assert tr.health.rtt_ms_ewma == 60.0
        assert tr.health.connected is True
        assert tr.health.state == "connected"

    res = await api.get_statistics("plug1", "power", time_start=100, time_end=200)
    assert len(res) == 1
    assert tr._http_rtt_samples == 0
    assert tr.health.rtt_ms_ewma == 60.0


@pytest.mark.asyncio
async def test_cloud_http_ignores_device_offline_exception_rtt() -> None:
    class _OfflineApi(_StubCloudApi):
        async def _post(self, tok: str, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
            del tok, path, payload
            return 200, {"code": -704042011, "message": "offline"}

    t = 500.0
    tr = CloudHttpTransport(EventBus(), _OfflineApi(), list_on_start=False, clock=lambda: t)
    tr.health.rtt_ms_ewma = 65.0
    tr.health.connected = False
    tr.health.state = "idle"

    with pytest.raises(CloudDeviceOffline):
        await tr.call_action(ActionCall("1001", 2, 1, ()))

    assert tr._http_rtt_samples == 0
    assert tr.health.rtt_ms_ewma == 65.0
    assert tr.health.connected is True
    assert tr.health.state == "connected"
    assert tr.health.last_ok == 500.0


def test_cloud_http_dampens_isolated_spike_and_tracks_sustained_shift() -> None:
    t = 10.0
    tr = CloudHttpTransport(EventBus(), _StubCloudApi(), list_on_start=False, clock=lambda: t)
    tr._on_http_rtt(60.0)
    assert tr.health.rtt_ms_ewma == 60.0
    assert tr._rtt_spike_pending is False

    # Single isolated 5000 ms spike is capped on entry (EWMA alpha=0.2 -> 0.8*60 + 0.2*150 = 78.0)
    tr._on_http_rtt(5000.0)
    assert tr._rtt_spike_pending is True
    assert tr.health.rtt_ms_ewma is not None and tr.health.rtt_ms_ewma < 100.0

    # Normal sample clears pending spike flag
    tr._on_http_rtt(60.0)
    assert tr._rtt_spike_pending is False
    assert tr.health.rtt_ms_ewma is not None and tr.health.rtt_ms_ewma < 100.0

    # Sustained high latency tracks upward on the second consecutive high sample
    tr._on_http_rtt(5000.0)
    assert tr._rtt_spike_pending is True
    tr._on_http_rtt(5000.0)
    assert tr._rtt_spike_pending is False
    assert tr.health.rtt_ms_ewma is not None and tr.health.rtt_ms_ewma > 1000.0
