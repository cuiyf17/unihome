# ruff: noqa: E402, F401, F811, F821, F822
"""Tests for UniHome R20: Daemon HA MQTT Discovery + state + commands for climate, fan, cover, vacuum."""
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
import json
from collections.abc import Iterable
from typing import Any

import pytest

from tests.daemon.conftest import make_config, until
from tests.daemon.fake_broker import FakeBroker
from unihome.core import bus as busmod
from unihome.core.bus import EventBus
from unihome.core.entities import ActionRef, EntityDesc, Platform, PropRef
from unihome.core.hub import Hub
from unihome.core.spec import SpecLoader, parse_spec
from unihome.core.types import (
    ActionCall,
    DeviceInfo,
    PropKey,
    PropValue,
    TransportKind,
)
from unihome.daemon.app import Daemon
from unihome.daemon.config import Config
_load_split_part('_test_r20_daemon_discovery_part_1', globals())
_load_split_part('_test_r20_daemon_discovery_part_2', globals())


async def test_vacuum_discovery_state_and_commands_with_and_without_extras(broker) -> None:
    hub_box: list[_RichFakeHub] = []

    async def factory(_cfg: Config) -> tuple[EventBus, _RichFakeHub]:
        bus = EventBus()
        hub = _RichFakeHub(bus)
        did_full = "vac.full"
        did_min = "vac.min"
        hub.devices = [
            DeviceInfo(did_full, "test.vac.v1", "RoboVac", protocol="wifi", online=True),
            DeviceInfo(did_min, "test.vac.v2", "SimpleVac", protocol="wifi", online=True),
        ]
        hub.specs_map[did_full] = _make_vacuum_spec()
        hub.entities_map[did_full] = [
            EntityDesc(
                platform=Platform.VACUUM,
                key="vacuum_2",
                name="RoboVac",
                siid=2,
                props={
                    "status": PropRef(2, 1),
                    "fan_level": PropRef(2, 2),
                    "battery": PropRef(3, 1),
                },
                actions={
                    "start": ActionRef(2, 1),
                    "stop": ActionRef(2, 2),
                    "pause": ActionRef(2, 3),
                    "dock": ActionRef(3, 1),
                    "locate": ActionRef(4, 1),
                },
                options={"fan_speeds": ["Silent", "Standard", "Strong", "Turbo"]},
                primary=True,
            )
        ]
        hub.entities_map[did_min] = [
            {
                "component": "vacuum",
                "object_id": "vacuum_2",
                "name": "SimpleVac",
                "status_siid": 2,
                "status_piid": 1,
                "status_options": {1: "Idle", 2: "Sweeping"},
                "start_siid": 2,
                "start_aiid": 1,
            }
        ]
        hub.props = {
            PropKey(did_full, 2, 1): 4,   # Charging -> "docked"
            PropKey(did_full, 2, 2): 1,   # Standard
            PropKey(did_full, 3, 1): 92,
            PropKey(did_min, 2, 1): 1,    # Idle -> "idle"
        }
        hub_box.append(hub)
        return bus, hub

    d = Daemon(make_config(broker), stack_factory=factory)
    await d.start()
    try:
        full_cfg = "homeassistant/vacuum/t_vac_full/vacuum_2/config"
        min_cfg = "homeassistant/vacuum/t_vac_min/vacuum_2/config"
        await until(lambda: full_cfg in broker.retained and min_cfg in broker.retained)

        pf = _disc(broker, full_cfg)
        assert pf["state_topic"] == f"{BASE}/vac_full/vacuum_2/state"
        assert pf["command_topic"] == f"{BASE}/vac_full/vacuum_2/set"
        assert pf["fan_speed_list"] == ["Silent", "Standard", "Strong", "Turbo"]
        assert pf["set_fan_speed_topic"] == f"{BASE}/vac_full/vacuum_2/fan_speed/set"
        assert pf["payload_start"] == "start"
        assert pf["payload_pause"] == "pause"
        assert pf["payload_stop"] == "stop"
        assert pf["payload_return_to_base"] == "return_to_base"
        assert pf["payload_locate"] == "locate"
        assert set(pf["supported_features"]) == {
            "start", "pause", "stop", "return_home", "locate", "status", "battery", "fan_speed"
        }

        pm = _disc(broker, min_cfg)
        assert "fan_speed_list" not in pm and "set_fan_speed_topic" not in pm
        assert "battery" not in pm["supported_features"]
        assert "locate" not in pm["supported_features"]
        assert set(pm["supported_features"]) == {"start", "status"}

        # Initial JSON state payload
        await until(lambda: f"{BASE}/vac_full/vacuum_2/state" in broker.retained)
        st = json.loads(broker.retained[f"{BASE}/vac_full/vacuum_2/state"])
        assert st == {"battery_level": 92, "fan_speed": "Standard", "state": "docked"}

        await until(lambda: f"{BASE}/vac_min/vacuum_2/state" in broker.retained)
        st_min = json.loads(broker.retained[f"{BASE}/vac_min/vacuum_2/state"])
        assert st_min == {"state": "idle"}

        hub = hub_box[0]
        # Push status -> cleaning & battery -> 85
        hub.push(PropKey("vac.full", 2, 1), 2)
        hub.push(PropKey("vac.full", 3, 1), 85)
        await until(
            lambda: json.loads(broker.retained[f"{BASE}/vac_full/vacuum_2/state"])
            == {"battery_level": 85, "fan_speed": "Standard", "state": "cleaning"}
        )

        # Commands: start / pause / stop / return_to_base / locate
        for cmd, expected in (
            ("start", (2, 1)),
            ("pause", (2, 3)),
            ("stop", (2, 2)),
            ("return_to_base", (3, 1)),
            ("locate", (4, 1)),
        ):
            before = len(hub.action_calls)
            broker.inject(f"{BASE}/vac_full/vacuum_2/set", cmd)
            await until(lambda b=before: len(hub.action_calls) == b + 1)
            last_call = hub.action_calls[-1]
            assert (last_call.did, last_call.siid, last_call.aiid) == ("vac.full", *expected)

        # Fan speed command echoes updated JSON state
        broker.inject(f"{BASE}/vac_full/vacuum_2/fan_speed/set", "Turbo")
        await until(lambda: hub.props[PropKey("vac.full", 2, 2)] == 3)
        await until(
            lambda: json.loads(broker.retained[f"{BASE}/vac_full/vacuum_2/state"])["fan_speed"] == "Turbo"
        )

        # Unsupported locate on minimal vacuum -> invalid
        inv0 = d.metrics.counter_value("unihome_commands_total", {"result": "invalid"})
        broker.inject(f"{BASE}/vac_min/vacuum_2/set", "locate")
        await until(lambda: d.metrics.counter_value("unihome_commands_total", {"result": "invalid"}) == inv0 + 1)
    finally:
        await d.stop()


async def test_config_dict_overrides_and_write_accepted_semantics(broker) -> None:
    """Dict-configured climate/fan/cover entities, reverse cover, and code==1 non-echo."""
    hub_box: list[_RichFakeHub] = []

    async def factory(_cfg: Config) -> tuple[EventBus, _RichFakeHub]:
        bus = EventBus()
        hub = _RichFakeHub(bus)
        hub.devices = [
            DeviceInfo("d.fan", "dict.fan.v1", "Level Fan", online=True),
            DeviceInfo("d.cov", "dict.cov.v1", "Target Cover", online=True),
        ]
        hub.props = {
            PropKey("d.fan", 2, 1): True,
            PropKey("d.fan", 2, 2): 2,
            PropKey("d.cov", 2, 2): 20,
        }
        hub_box.append(hub)
        return bus, hub

    cfg = make_config(
        broker,
        devices=[
            {
                "did": "d.fan",
                "entities": [
                    {
                        "component": "fan",
                        "object_id": "main_fan",
                        "name": "Main Fan",
                        "siid": 2,
                        "piid": 1,
                        "fan_level_siid": 2,
                        "fan_level_piid": 2,
                        "fan_levels": {1: "Low", 2: "Medium", 3: "High"},
                    }
                ],
            },
            {
                "did": "d.cov",
                "entities": [
                    {
                        "component": "cover",
                        "object_id": "shade",
                        "name": "Shade",
                        "target_position_siid": 2,
                        "target_position_piid": 2,
                        "position_reverse": True,
                    }
                ],
            },
        ],
    )
    d = Daemon(cfg, stack_factory=factory)
    await d.start()
    try:
        await until(lambda: f"{BASE}/d_fan/main_fan/percentage" in broker.retained)
        # Level 2 of 3 -> round(2 * 100 / 3) = 67
        assert broker.retained[f"{BASE}/d_fan/main_fan/percentage"] == b"67"
        assert broker.retained[f"{BASE}/d_fan/main_fan/preset_mode"] == b"Medium"
        # Position 20 reversed -> 80 ("open")
        await until(lambda: f"{BASE}/d_cov/shade/position" in broker.retained)
        assert broker.retained[f"{BASE}/d_cov/shade/position"] == b"80"
        assert broker.retained[f"{BASE}/d_cov/shade/state"] == b"open"

        hub = hub_box[0]
        # Command cover position 25 -> reversed writes raw 75
        broker.inject(f"{BASE}/d_cov/shade/position/set", "25")
        await until(lambda: hub.props[PropKey("d.cov", 2, 2)] == 75)
        await until(lambda: broker.retained[f"{BASE}/d_cov/shade/position"] == b"25")

        # code == 1 (WRITE_ACCEPTED) must NOT echo prematurely
        hub.force_write_code = 1
        ok0 = d.metrics.counter_value("unihome_commands_total", {"result": "ok"})
        broker.inject(f"{BASE}/d_fan/main_fan/percentage/set", "100")
        await until(lambda: d.metrics.counter_value("unihome_commands_total", {"result": "ok"}) == ok0 + 1)
        await asyncio.sleep(0.05)
        assert broker.retained[f"{BASE}/d_fan/main_fan/percentage"] == b"67"
    finally:
        await d.stop()


async def test_real_hub_entities_and_spec_resolution_end_to_end(broker) -> None:
    """Real unihome.core.hub.Hub with DeviceSpec + build_entities drives MqttBridge."""
    ac_spec = _make_ac_spec()
    cov_spec = _make_cover_spec()
    vac_spec = _make_vacuum_spec()
    fan_spec = _make_fan_spec()

    class _FakeRouter:
        def __init__(self) -> None:
            self.props: dict[PropKey, Any] = {
                PropKey("ac1", 2, 1): True,
                PropKey("ac1", 2, 2): 1,
                PropKey("ac1", 2, 3): 24.0,
                PropKey("ac1", 3, 1): 1,
                PropKey("ac1", 3, 2): False,
                PropKey("ac1", 4, 1): 26.5,
                PropKey("ac1", 4, 2): 50,
                PropKey("fan1", 2, 1): True,
                PropKey("fan1", 2, 2): 60,
                PropKey("fan1", 2, 3): True,
                PropKey("fan1", 2, 4): 2,
                PropKey("cov1", 2, 2): 100,
                PropKey("cov1", 2, 3): 100,
                PropKey("cov1", 2, 4): 0,
                PropKey("vac1", 2, 1): 1,
                PropKey("vac1", 2, 2): 2,
                PropKey("vac1", 3, 1): 77,
            }
            self.calls: list[ActionCall] = []

        async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
            return [PropValue(k, self.props.get(k), 0 if k in self.props else -4001) for k in keys]

        async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
            out = []
            for pv in values:
                self.props[pv.key] = pv.value
                out.append(PropValue(pv.key, pv.value, 0))
            return out

        async def call_action(self, call: ActionCall) -> dict[str, Any]:
            self.calls.append(call)
            return {"code": 0, "out": []}

    router = _FakeRouter()

    async def factory(_cfg: Config) -> tuple[EventBus, Any]:
        bus = EventBus()
        hub = Hub(bus, router, spec_loader=SpecLoader(None), validate=True)
        hub.merge_devices(
            TransportKind.MIIO_LAN,
            [
                DeviceInfo("ac1", "test.ac.v1", "AC", urn=ac_spec.type, online=True),
                DeviceInfo("fan1", "test.fan.v1", "Fan", urn=fan_spec.type, online=True),
                DeviceInfo("cov1", "test.curtain.v1", "Curtain", urn=cov_spec.type, online=True),
                DeviceInfo("vac1", "test.vac.v1", "Vacuum", urn=vac_spec.type, online=True),
            ],
        )
        hub.set_spec("ac1", ac_spec)
        hub.set_spec("fan1", fan_spec)
        hub.set_spec("cov1", cov_spec)
        hub.set_spec("vac1", vac_spec)

        # Minimal adapter matching _HubAdapter's shape
        class _Adapter:
            def __init__(self) -> None:
                self.hub = hub

            async def start(self) -> None:
                hub.start()

            async def stop(self) -> None:
                hub.stop()

            async def list_devices(self) -> list[DeviceInfo]:
                return list(hub.devices.values())

            async def get_props(self, keys: Iterable[PropKey]) -> list[PropValue]:
                return await hub.get_props(keys)

            async def set_props(self, values: Iterable[PropValue]) -> list[PropValue]:
                vals = list(values)
                by_did: dict[str, dict[tuple[int, int], Any]] = {}
                for pv in vals:
                    by_did.setdefault(pv.key.did, {})[(pv.key.siid, pv.key.piid)] = pv.value
                res_map = {}
                for did, mapping in by_did.items():
                    for r in await hub.set_props(did, mapping):
                        res_map[r.key] = r
                return [res_map[pv.key] for pv in vals]

            async def call_action(self, call: ActionCall) -> dict[str, Any]:
                return await hub.action(call.did, call.siid, call.aiid, call.params)

        return bus, _Adapter()

    d = Daemon(make_config(broker), stack_factory=factory)
    await d.start()
    try:
        for t in (
            "homeassistant/climate/t_ac1/climate_2/config",
            "homeassistant/fan/t_fan1/fan_2/config",
            "homeassistant/cover/t_cov1/cover_2/config",
            "homeassistant/vacuum/t_vac1/vacuum_2/config",
        ):
            await until(lambda topic=t: topic in broker.retained)

        # Initial refresh did not fail on write-only motor-control (cov1 has readable props)
        await until(lambda: broker.retained.get(f"{BASE}/cov1/cover_2/position") == b"100")
        assert broker.retained[f"{BASE}/cov1/cover_2/state"] == b"open"
        assert broker.retained[f"{BASE}/ac1/climate_2/mode"] == b"cool"
        assert broker.retained[f"{BASE}/fan1/fan_2/percentage"] == b"60"
        assert json.loads(broker.retained[f"{BASE}/vac1/vacuum_2/state"]) == {
            "battery_level": 77,
            "fan_speed": "Strong",
            "state": "idle",
        }

        # Round-trip command through real Hub.set_props / Hub.action
        broker.inject(f"{BASE}/ac1/climate_2/temperature/set", "23.5")
        await until(lambda: router.props[PropKey("ac1", 2, 3)] == 23.5)

        broker.inject(f"{BASE}/vac1/vacuum_2/set", "return_to_base")
        await until(lambda: len(router.calls) == 1)
        assert (router.calls[0].did, router.calls[0].siid, router.calls[0].aiid) == ("vac1", 3, 1)
    finally:
        await d.stop()
