"""Tests for SmartCore Gemini Home semantic graph, fast intent, lock safety, and ConversationEntity."""
from __future__ import annotations

import json

from tests.ha.conftest import harness, hass, light_info, plug_info  # noqa: F401
from unihome.core.types import TransportKind


def test_rust_gemini_compression_fast_intent_and_lock_safety() -> None:
    from unihome.core.native import get_native_core

    nat = get_native_core()
    sb = nat.OmniSwitchboard(1500)
    for i in range(150):
        dom = "light" if i < 120 else ("climate" if i < 140 else "lock")
        room = "客厅" if i < 3 else ("主卧" if i < 6 else f"房间{i % 10}")
        sb.update_state_json(
            json.dumps({
                "entity_id": f"{dom}.dev_{i}",
                "did": f"{i}",
                "name": f"{'客厅灯' if i < 3 else '设备'}_{i}",
                "room": room,
                "domain": dom,
                "aliases": [f"别名{i}"],
                "state": "on" if dom != "lock" else "locked",
                "attributes": {
                    "brightness": 200,
                    "entity_picture": "/api/camera_proxy/ignore_me_huge_string_padding_for_baseline",
                    "supported_features": 63,
                    "temperature": 24,
                },
                "ranges": {"min_temp": 16, "max_temp": 30},
                "fast_path": True,
                "updated_at_ms": 1000,
                "revision": 0,
            }),
            "ha",
        )
    eng = nat.GeminiEngine(
        json.dumps({"enabled": True, "local_fast_intent": True}), sb
    )
    assert eng.sync_graph() == 150
    rep = eng.compile_compact_context(24000, None)
    assert rep["compression_pct"] >= 75.0

    # Batch fast-intent: close all living room lights
    out = json.loads(eng.process_command_json("关闭客厅所有灯", "zh", True))
    assert out["used_fast_intent"] is True
    assert out["latency_us"] < 2000
    assert len(out["executed_actions"]) == 3

    # Hard lock safety guard: unlock never auto-executes
    out_lock = json.loads(eng.process_command_json("打开锁 dev_145", "zh", True))
    assert len(out_lock["executed_actions"]) == 0
    eng.stop()
    sb.shutdown()


class _FakeState:
    def __init__(self, entity_id: str, state: str, attributes: dict) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes


class _FakeStates:
    def __init__(self) -> None:
        self._items: dict[str, _FakeState] = {}

    def async_set(self, entity_id: str, state: str, attributes: dict | None = None) -> None:
        self._items[entity_id] = _FakeState(entity_id, state, dict(attributes or {}))

    def async_all(self) -> list[_FakeState]:
        return list(self._items.values())

    def get(self, entity_id: str) -> _FakeState | None:
        return self._items.get(entity_id)


async def test_smartcore_gemini_conversation_agent_registered_when_enabled(hass, harness) -> None:
    if getattr(harness.hass, "states", None) is None:
        harness.hass.states = _FakeStates()
    harness.hass.states.async_set("light.living_main", "off", {"friendly_name": "客厅主灯"})
    harness.add(TransportKind.XIAOMIHUB, [light_info(), plug_info()])
    harness.probe_open.add(("127.0.0.1", 1883))
    entry = await harness.setup(
        options={
            "smartcore": {
                "gemini": {
                    "enabled": True,
                    "protocol": "auto",
                    "model": "gemini-2.5-flash",
                    "local_fast_intent": True,
                }
            }
        }
    )
    rt = entry.runtime_data
    agents = [
        e
        for e in harness.hass.config_entries.entities[entry.entry_id]
        if type(e).__name__ == "SmartCoreGeminiConversationAgent"
    ]
    assert len(agents) == 1
    agent = agents[0]
    assert agent._attr_has_entity_name is True
    assert agent._attr_translation_key == "smartcore_gemini"

    rt.smartcore.sync_all_to_switchboard("ha")
    sync_rep = await rt.smartcore.gemini.async_sync_graph()
    assert sync_rep["synced_devices"] >= 1
    assert sync_rep["compression_pct"] > 0.0
    assert sync_rep["token_estimate_compact"] > 0
    gem_st = rt.smartcore.gemini.status()
    assert gem_st["metrics"]["last_compression_pct"] > 0.0
    assert gem_st["metrics"]["graph_devices"] >= 1

    from homeassistant.components.conversation import ConversationInput
    from homeassistant.core import Context

    res = await agent.async_process(
        ConversationInput(
            text="打开客厅主灯",
            context=Context(),
            conversation_id="g1",
            device_id=None,
            satellite_id=None,
            language="zh",
            agent_id="conversation.smartcore_gemini",
        )
    )
    speech = res.response.speech["plain"]["speech"]
    assert "客厅主灯" in speech or "打开" in speech
    await rt.smartcore.async_stop()
