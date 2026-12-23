# ruff: noqa: E402, F401, F811, F821, F822
"""Regression & coverage tests for Lane 4 (r15-ha-entities)."""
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
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "tests" / "ha" / "stubs"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from homeassistant.components import number as ha_number  # noqa: E402
from homeassistant.components.light import ColorMode  # noqa: E402
from homeassistant.components.notify import NotifyEntityFeature  # noqa: E402
from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError  # noqa: E402

import custom_components.unihome as integ  # noqa: E402
from custom_components.unihome import device_trigger, runtime as rt_mod  # noqa: E402
from custom_components.unihome.bridges import xiaoai as xiaoai_bridge  # noqa: E402
from custom_components.unihome.alarm_control_panel import UniHomeAlarm  # noqa: E402
from custom_components.unihome.binary_sensor import UniHomeBinarySensor, _motion_timeout_for  # noqa: E402
from custom_components.unihome.button import UniHomeButton  # noqa: E402
from custom_components.unihome.climate import UniHomeClimate  # noqa: E402
from custom_components.unihome.cover import UniHomeCover  # noqa: E402
from custom_components.unihome.core.device_notices import DeviceNotices  # noqa: E402
from custom_components.unihome.entity import UniHomeEntity  # noqa: E402
from custom_components.unihome.fan import UniHomeFan, pct_from_speed, speed_from_pct  # noqa: E402
from custom_components.unihome.light import UniHomeLight, int_to_rgb  # noqa: E402
from custom_components.unihome.lock import UniHomeLock  # noqa: E402
from custom_components.unihome.migration import _runtime_hints  # noqa: E402
from custom_components.unihome.notify import UniHomeNotify  # noqa: E402
from custom_components.unihome.number import UniHomeNumber  # noqa: E402
from custom_components.unihome.sensor import UniHomeBinaryText, UniHomeLinkStat, UniHomeSensor  # noqa: E402
from custom_components.unihome.water_heater import UniHomeWaterHeater  # noqa: E402
from tests.ha.conftest import (  # noqa: E402
    DOMAIN,
    LIGHT_URN,
    harness,  # noqa: F401
    hass,  # noqa: F401
    light_info,
    plug_info,
    spec_loader,  # noqa: F401
)
from tests.tha2.conftest import FakeRt, FakeSpec, INFO, desc, make  # noqa: E402
from unihome.core import bus as topics  # noqa: E402
from unihome.core.customizes import miio2miot, store as customizes_store  # noqa: E402
from unihome.core.entities import EntityDesc, Platform, PropRef  # noqa: E402
from unihome.core.types import DeviceInfo, Event, PropValue, TransportKind  # noqa: E402
_load_split_part('_test_r15_ha_entities_part_1', globals())
_load_split_part('_test_r15_ha_entities_part_2', globals())


def test_new_safety_and_platform_metadata_fixes():
    # Every entity class must tolerate __new__ without raising AttributeError on class defaults
    for cls in (
        UniHomeEntity,
        UniHomeBinarySensor,
        UniHomeSensor,
        UniHomeBinaryText,
        UniHomeLight,
        UniHomeClimate,
        UniHomeFan,
        UniHomeCover,
        UniHomeNumber,
        UniHomeAlarm,
        UniHomeLinkStat,
    ):
        obj = cls.__new__(cls)
        assert hasattr(obj, "_refs")
        assert hasattr(obj, "_sorted_refs")
        assert hasattr(obj, "_last_snap")
        # hass is None -> async_write_ha_state is a safe no-op
        obj.async_write_ha_state()

    assert UniHomeClimate.__new__(UniHomeClimate)._attr_hvac_modes == []

    # UniHomeNotify sets TITLE feature when >1 input
    n_ent, _ = make(UniHomeNotify, {}, actions={"notify": (2, 1)}, platform=Platform.NOTIFY, inputs=[1, 2])
    assert n_ent.supported_features == NotifyEntityFeature.TITLE

    # UniHomeNumber NumberDeviceClass
    orig_ndc = getattr(ha_number, "NumberDeviceClass", None)
    try:
        from enum import StrEnum

        class _NDC(StrEnum):
            TEMPERATURE = "temperature"

        ha_number.NumberDeviceClass = _NDC  # type: ignore[attr-defined]
        import custom_components.unihome.number as num_mod

        num_mod.NumberDeviceClass = _NDC
        num_ent = UniHomeNumber(
            FakeRt(),
            INFO,
            EntityDesc(
                platform=Platform.NUMBER,
                key="n1",
                name="Temp",
                siid=2,
                device_class="temperature",
                props={"value": PropRef(2, 1)},
                options={"min": 0, "max": 50, "step": 1},
            ),
        )
        assert num_ent.device_class == _NDC.TEMPERATURE
    finally:
        if orig_ndc is None:
            delattr(ha_number, "NumberDeviceClass")
        else:
            ha_number.NumberDeviceClass = orig_ndc
        import custom_components.unihome.number as num_mod

        num_mod.NumberDeviceClass = orig_ndc

    # UniHomeSensor clears state_class for date / timestamp / enum
    for dc in ("date", "timestamp", "enum"):
        s_ent = UniHomeSensor(
            FakeRt(),
            INFO,
            EntityDesc(
                platform=Platform.SENSOR,
                key=f"s_{dc}",
                name=dc,
                siid=2,
                device_class=dc,
                props={"value": PropRef(2, 1)},
                options={"state_class": "measurement"},
            ),
        )
        assert s_ent.state_class is None

    # Climate vlist("swing")
    rt_c = FakeRt()
    rt_c.lists[(2, 7)] = [(0, "Stop"), (1, "Vertical"), (2, "Horizontal")]
    rt_c.lists[(2, 2)] = [(0, "Auto"), (1, "Cool")]
    clim, _ = make(
        UniHomeClimate,
        {"on": (2, 1), "mode": (2, 2), "swing": (2, 7)},
        rt=rt_c,
        platform=Platform.CLIMATE,
    )
    assert clim.swing_modes == ["Stop", "Vertical", "Horizontal"]
    rt_c.values[(2, 7)] = 1
    assert clim.swing_mode == "Vertical"


async def test_binary_sensor_motion_event_gate_and_no_fake_prop(hass, harness):
    # _motion_timeout_for uses load_customizes().model_options(model) without AttributeError
    tmo = _motion_timeout_for(SimpleNamespace(model="lumi.sensor_motion.v2"), "motion")
    assert tmo == 90.0

    harness.add(
        TransportKind.XIAOMIHUB,
        [DeviceInfo(did="lumi.158d000111", model="lumi.sensor_motion.v2", name="Motion", urn=LIGHT_URN)],
    )
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup()
    rt = entry.runtime_data

    # Publish a motion event through rt.bus (passes through EventGate -> _notify -> _handle_event)
    seen_props: list[PropValue] = []
    rt.bus.subscribe(topics.PROP, seen_props.append)

    desc_m = EntityDesc(
        platform=Platform.BINARY_SENSOR,
        key="motion_2_1",
        name="Motion",
        siid=2,
        device_class="motion",
        props={"value": PropRef(2, 1)},
    )
    ent = UniHomeBinarySensor(rt, rt.hub.device("lumi.158d000111"), desc_m)
    ent.hass = hass
    ent._motion_timeout = 0.04
    await ent.async_added_to_hass()

    import time

    ev = Event(
        did="lumi.158d000111",
        siid=2,
        eiid=1,
        ts=time.monotonic() + 1.0,
        source=TransportKind.XIAOMIHUB,
    )
    rt.bus.publish(topics.EVENT, ev)
    assert ent.is_on is True
    # Duplicate replayed event dropped by EventGate
    rt.bus.publish(topics.EVENT, ev)
    assert rt.supervisor.events.dropped["duplicate"] >= 1

    await asyncio.sleep(0.06)
    assert ent.is_on is False
    # Neither motion activation nor expiry published fake PROP packets onto rt.bus
    assert [p for p in seen_props if p.key.did == "lumi.158d000111"] == []


async def test_link_stat_no_churn_and_display_refresh(hass, harness):
    harness.add(TransportKind.XIAOMIHUB, [plug_info()], state={("1002", 3, 2): 10.0})
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(options={"link_stats": True})
    rt = entry.runtime_data
    ents = harness.entities(entry)

    path_stat = ents["1002_link_path"]
    w_before = path_stat.__dict__.get("writes", 0)
    for _ in range(20):
        path_stat._on_push("prop", (3, 2))
    assert path_stat.__dict__.get("writes", 0) == w_before

    # kind == "display" forces refresh even when prop values are unchanged
    power = ents["1002_sensor_3_2"]
    pw_before = power.writes
    rt._notify("1002", "prop", None)
    assert power.writes == pw_before
    rt._notify("1002", "display", None)
    assert power.writes == pw_before + 1


def test_migration_runtime_hints_uses_devices_values_and_manager_objects():
    ent = SimpleNamespace(unique_id="1001_light_2")
    info = light_info(did="1001")
    rt = SimpleNamespace(
        hub=SimpleNamespace(devices={"1001": info}),
        manager=SimpleNamespace(objects={"1001_light_2": ent}),
    )
    entry = ConfigEntry(DOMAIN)
    entry.runtime_data = rt
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_entries=lambda dom=None: [entry] if dom in (None, DOMAIN) else []
        )
    )
    devs, ents = _runtime_hints(hass)
    assert devs == {"1001": info}
    assert ents == {"1001_light_2": ent}
