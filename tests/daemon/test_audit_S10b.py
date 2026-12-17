"""Audit regression tests for S10b daemon fixes (R1[25], R1[55], R1[123], R1[124])."""
from __future__ import annotations

import asyncio
import math

import aiohttp
import pytest

from unihome.core.bus import EventBus
from unihome.core.types import ActionCall, DeviceInfo, PropKey, PropValue, TransportKind
from unihome.core.values import SpecValueError
from unihome.daemon.bridge import MqttBridge, _build_rich_entity
from unihome.daemon.config import HttpConfig, parse_config
from unihome.daemon.entities import EntityError, EntitySpec, decode_int
from unihome.daemon.http_api import HttpApi
from unihome.daemon.integration import (
    TRANSPORT_MODULES,
    StackUnavailable,
    _HubAdapter,
    default_stack_factory,
)
from unihome.daemon.metrics import Metrics


# ---------------------------------------------------------------------------
# R1[25]: TRANSPORT_MODULES & default_stack_factory
# ---------------------------------------------------------------------------


def test_transport_modules_includes_esphome_mesh() -> None:
    assert TRANSPORT_MODULES[TransportKind.ESPHOME_MESH] == "unihome.transports.esphome_mesh"


async def test_default_stack_factory_ble_raises_stack_unavailable() -> None:
    cfg = parse_config({"transports": {"ble": {"enabled": True}}}, env={})
    with pytest.raises(StackUnavailable, match="ble"):
        await default_stack_factory(cfg)


# ---------------------------------------------------------------------------
# R1[55]: MQTT discovery uses default_entity_id, drops removed keys
# ---------------------------------------------------------------------------


def test_discovery_payload_uses_default_entity_id_and_omits_removed_keys() -> None:
    bus = EventBus()

    class _FakeHub:
        devices: dict[str, DeviceInfo] = {}

        def cached(self, _key: PropKey) -> None:
            return None

    bridge = MqttBridge(
        parse_config({"node_id": "n1", "mqtt": {"enabled": False}}, env={}),
        bus,
        _FakeHub(),  # type: ignore[arg-type]
    )
    dev = DeviceInfo(did="dev1", model="m.light.a", name="Desk Lamp")
    bridge._tdid[dev.did] = "dev1"
    spec = EntitySpec(
        component="light",
        object_id="main_light",
        name="Main Light",
        siid=2,
        piid=1,
        bright_siid=2,
        bright_piid=2,
        ct_siid=2,
        ct_piid=3,
    )
    pl = bridge.discovery_payload(dev, spec)
    assert pl["default_entity_id"] == "light.dev1_main_light"
    assert "object_id" not in pl
    assert "has_entity_name" not in pl
    assert "supported_color_modes" not in pl
    assert pl["brightness_command_topic"].endswith("/main_light/brightness/set")
    assert pl["color_temp_command_topic"].endswith("/main_light/color_temp/set")


# ---------------------------------------------------------------------------
# R1[123]: decode_int & MqttBridge numeric scaling guards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["inf", "-inf", "nan", "1e400", "-1e400"])
def test_decode_int_rejects_non_finite(bad: str) -> None:
    with pytest.raises(EntityError):
        decode_int(bad, 0, 100)


def test_coerce_rich_entity_rejects_non_positive_speed_step() -> None:
    with pytest.raises(EntityError, match="step"):
        _build_rich_entity(
            component="fan",
            object_id="f",
            name="Fan",
            props={"on": (2, 1), "speed": (2, 2)},
            actions={},
            options={"speed_range": [1, 10, 0]},
        )
    with pytest.raises(EntityError, match="step"):
        _build_rich_entity(
            component="fan",
            object_id="f",
            name="Fan",
            props={"on": (2, 1), "speed": (2, 2)},
            actions={},
            options={"speed_step": 0},
        )


def test_fan_and_cover_state_ignore_non_finite_values() -> None:
    bus = EventBus()
    vals: dict[PropKey, object] = {}

    class _FakeHub:
        devices: dict[str, DeviceInfo] = {}

        def cached(self, key: PropKey) -> PropValue | None:
            if key in vals:
                return PropValue(key=key, value=vals[key])
            return None

    bridge = MqttBridge(
        parse_config({"mqtt": {"enabled": False}}, env={}),
        bus,
        _FakeHub(),  # type: ignore[arg-type]
    )
    fan = _build_rich_entity(
        component="fan",
        object_id="f",
        name="Fan",
        props={"on": (2, 1), "speed": (2, 2)},
        actions={},
        options={"speed_range": [1, 4, 1]},
    )
    cover = _build_rich_entity(
        component="cover",
        object_id="c",
        name="Cover",
        props={"position": (2, 1)},
        actions={},
        options={"position_range": [0, 100]},
    )
    for bad in (math.inf, -math.inf, math.nan, "inf", "not-a-num"):
        vals[PropKey("d1", 2, 2)] = bad
        assert bridge._fan_pct_state("d1", fan) is None
        vals[PropKey("d2", 2, 1)] = bad
        assert bridge._cover_position("d2", cover) is None


async def test_fan_percentage_command_rejects_zero_step() -> None:
    bus = EventBus()

    class _FakeHub:
        devices: dict[str, DeviceInfo] = {}

        def cached(self, _key: PropKey) -> None:
            return None

    bridge = MqttBridge(
        parse_config({"mqtt": {"enabled": False}}, env={}),
        bus,
        _FakeHub(),  # type: ignore[arg-type]
    )
    fan = _build_rich_entity(
        component="fan",
        object_id="f",
        name="Fan",
        props={"on": (2, 1), "speed": (2, 2)},
        actions={},
        options={"speed_range": [1, 4, 1]},
    )
    fan.speed_range = (1.0, 4.0, 0.0)
    with pytest.raises(EntityError, match="step"):
        await bridge._exec_fan("d1", fan, "percentage", "50")


# ---------------------------------------------------------------------------
# R1[124]: HttpApi returns 400 on SpecValueError & _HubAdapter.stop try/finally
# ---------------------------------------------------------------------------


async def test_http_api_returns_400_on_value_error() -> None:
    class _FailingHub:
        devices: list[DeviceInfo] = []

        async def list_devices(self) -> list[DeviceInfo]:
            return []

        async def set_props(self, _values: list[PropValue]) -> list[PropValue]:
            raise SpecValueError("d1: no property 9.9 in spec")

        async def call_action(self, _call: ActionCall) -> dict:
            raise SpecValueError("d1: no action 9.9 in spec")

    api = HttpApi(HttpConfig(port=0, token="tok"), _FailingHub(), Metrics(), lambda: {"ok": True})  # type: ignore[arg-type]
    await api.start()
    try:
        async with aiohttp.ClientSession(headers={"Authorization": "Bearer tok"}) as s:
            async with s.post(
                f"http://127.0.0.1:{api.port}/api/props",
                json={"props": [{"did": "d1", "siid": 9, "piid": 9, "value": 1}]},
            ) as r1:
                assert r1.status == 400
                body1 = await r1.json()
                assert "9.9" in body1["error"]
            async with s.post(
                f"http://127.0.0.1:{api.port}/api/action",
                json={"did": "d1", "siid": 9, "aiid": 9, "params": []},
            ) as r2:
                assert r2.status == 400
                body2 = await r2.json()
                assert "9.9" in body2["error"]
    finally:
        await api.stop()


async def test_hub_adapter_stop_still_stops_hub_when_router_stop_fails() -> None:
    calls: list[str] = []

    class _Router:
        async def stop(self) -> None:
            calls.append("router.stop")
            raise RuntimeError("router boom")

    class _Hub:
        specs = None
        devices: dict[str, DeviceInfo] = {}

        async def stop(self) -> None:
            await asyncio.sleep(0)
            calls.append("hub.stop")

    adapter = _HubAdapter(EventBus(), _Router(), _Hub())
    adapter.started = True
    with pytest.raises(RuntimeError, match="router boom"):
        await adapter.stop()
    assert calls == ["router.stop", "hub.stop"]
