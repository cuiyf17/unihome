"""Regression tests for v0.6.21 audit optimizations & bug fixes."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

from custom_components.unihome import _can_apply_options_live
from custom_components.unihome.ai.control import AiManager
from custom_components.unihome.bridges.esphome import UniHomeEspSensor
from custom_components.unihome.sensor import UniHomeSensor
from custom_components.unihome.switch import UniHomeG2hIrSwitch


class _DummyInfo:
    key = 1
    name = "Temperature"
    object_id = "temperature"
    unit_of_measurement = "°C"
    accuracy_decimals = 1
    force_update = False
    device_class = "temperature"
    state_class = 1
    disabled_by_default = False
    entity_category = 0
    device_id = 0


def test_unihome_sensor_jitter_deadband_respects_60s_window() -> None:
    cur_val = [18.1]
    avail = [True]

    class _Sub(UniHomeSensor):
        @property
        def available(self) -> bool:
            return avail[0]

        @property
        def native_value(self):
            return cur_val[0]

    s = _Sub.__new__(_Sub)
    s._enum = False
    s._prec = 1
    s._dc_name = "temperature"
    s._attr_device_class = SensorDeviceClass.TEMPERATURE
    s._attr_state_class = SensorStateClass.MEASUREMENT
    s._last_emitted = (True, 18.0)
    s._last_emit_ts = time.monotonic()

    # 0.1°C jitter within 60s window is suppressed
    cur_val[0] = 18.1
    assert s._is_same_emitted() is True

    # >= 0.15°C jump emits immediately
    cur_val[0] = 18.2
    assert s._is_same_emitted() is False

    # Availability change always emits immediately
    cur_val[0] = 18.0
    avail[0] = False
    assert s._is_same_emitted() is False

    # After 60s window expires, even 0.1°C sustained drift emits
    avail[0] = True
    cur_val[0] = 18.1
    s._last_emit_ts = time.monotonic() - 61.0
    assert s._is_same_emitted() is False


def test_unihome_esp_sensor_jitter_deadband_and_coalesce() -> None:
    writes: list[float] = []
    state_box = [SimpleNamespace(state=22.0, missing_state=False)]
    mgr = SimpleNamespace(
        _nodes={"n1": SimpleNamespace(raw_states={1: state_box[0]})},
    )
    bridge = SimpleNamespace(
        manager=mgr,
        is_node_connected=lambda _nid: True,
    )
    ent = UniHomeEspSensor(bridge, "n1", "AA:BB:CC:DD:EE:FF", _DummyInfo(), "sensor")
    ent.hass = SimpleNamespace(loop=None)
    ent._can_write_state = lambda: True  # type: ignore[method-assign]
    ent.async_write_ha_state = lambda: writes.append(ent.native_value)  # type: ignore[method-assign]

    ent.notify_state()
    assert writes == [22.0]

    # Small jitter within 60s window is dropped without writing or scheduling
    state_box[0] = SimpleNamespace(state=22.1, missing_state=False)
    mgr._nodes["n1"].raw_states[1] = state_box[0]
    ent.notify_state()
    assert writes == [22.0]

    # Larger delta (>= 0.15°C) schedules/flushes immediately when loop is absent
    state_box[0] = SimpleNamespace(state=22.3, missing_state=False)
    mgr._nodes["n1"].raw_states[1] = state_box[0]
    ent.notify_state()
    assert writes == [22.0, 22.3]

    # After 60s window expires, 0.1°C change writes cleanly
    ent._last_emit_ts = time.monotonic() - 61.0
    state_box[0] = SimpleNamespace(state=22.4, missing_state=False)
    mgr._nodes["n1"].raw_states[1] = state_box[0]
    ent.notify_state()
    assert writes == [22.0, 22.3, 22.4]


@pytest.mark.asyncio
async def test_video_ir_led_switch_swallows_timeout() -> None:
    video = SimpleNamespace(
        async_get_source_ir_led=AsyncMock(side_effect=TimeoutError("telnet timeout"))
    )
    sw = UniHomeG2hIrSwitch.__new__(UniHomeG2hIrSwitch)
    sw.rt = SimpleNamespace(video=video)
    sw.source_id = "g2h-cam"
    sw._is_on = None
    sw.hass = None
    await sw.async_sync_state()
    assert sw._is_on is None


def test_can_apply_options_live_reloads_on_first_esphome_enable() -> None:
    rt = SimpleNamespace(
        applied_mode="local",
        applied_options={"esphome": {"enabled": False}},
        attached_router_wan=None,
        _esphome_bridge=SimpleNamespace(_adders={}),
    )
    entry = SimpleNamespace(
        runtime_data=rt,
        data={"mode": "local"},
        options={"esphome": {"enabled": True}},
    )
    assert _can_apply_options_live(entry) is False

    # Once adders exist, live apply is permitted again
    rt._esphome_bridge._adders = {"sensor": lambda _e: None}
    assert _can_apply_options_live(entry) is True


def test_ai_control_tts_defaults_to_realtime_for_openai() -> None:
    ctrl = AiManager.__new__(AiManager)
    ctrl.cfg = {"enabled": True, "api_key": "sk-test", "base_url": "https://api.openai.com/v1"}
    ctrl.hass = SimpleNamespace()
    ctrl._tts_cfg = SimpleNamespace(
        enabled=True,
        base_url="https://api.openai.com/v1",
        api_key="sk-test",
        model="",
        voice="alloy",
        response_format="mp3",
        speed=1.0,
        strip_emoji=False,
    )
    ctrl._session = MagicMock()
    client = ctrl.tts_client()
    assert client is not None
    assert client.model == "gpt-realtime-2.1-mini"

    # Third-party compatible REST endpoints retain tts-1 fallback
    ctrl._tts_cfg = SimpleNamespace(
        enabled=True,
        base_url="https://api.siliconflow.cn/v1",
        api_key="sk-sf",
        model="",
        voice="alloy",
        response_format="mp3",
        speed=1.0,
        strip_emoji=False,
    )
    client_sf = ctrl.tts_client()
    assert client_sf is not None
    assert client_sf.model == "tts-1"
