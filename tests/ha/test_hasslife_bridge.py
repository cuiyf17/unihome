"""Tests for P1-6 UniHomeHassLifeBridge powered by Rust unihome_core + HA 2026.9+ APIs."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
import sys
import types
from types import SimpleNamespace
from typing import Any

import probatio
import pytest


def _ensure_hasslife_ha_stubs() -> None:
    """Provide minimal homeassistant stubs only when tests/ha/stubs is active."""
    import homeassistant.components.conversation as ha_conv
    import homeassistant.const as ha_const
    import homeassistant.core as ha_core
    import homeassistant.helpers as ha_helpers

    if not hasattr(ha_const, "EVENT_STATE_CHANGED"):
        ha_const.EVENT_STATE_CHANGED = "state_changed"  # type: ignore[attr-defined]
    if not hasattr(ha_conv, "DOMAIN"):
        ha_conv.DOMAIN = "conversation"  # type: ignore[attr-defined]
    if not hasattr(ha_core, "Event"):
        @dataclass
        class Event:
            event_type: str
            data: dict[str, Any]

        ha_core.Event = Event  # type: ignore[attr-defined]

    if "homeassistant.helpers.llm" in sys.modules:
        return
    try:
        from homeassistant.helpers import llm as _llm  # noqa: F401
        return
    except ImportError:
        pass

    llm_mod = types.ModuleType("homeassistant.helpers.llm")
    llm_mod.LLM_API_ASSIST = "assist"  # type: ignore[attr-defined]

    @dataclass
    class LLMContext:
        platform: str
        context: Any
        language: str | None
        assistant: str
        device_id: str | None
        agent_id: str | None = None

    @dataclass
    class ToolInput:
        tool_name: str
        tool_args: dict[str, Any]

    @dataclass
    class ToolResult:
        data: Any
        error: Any = None

    class APIInstance:
        api: Any = SimpleNamespace(name="Assist")
        tools: list[Any] = []
        custom_serializer: Any = None

        async def async_call_tool(self, _tool_input: ToolInput) -> Any:
            return {"ok": True}

    async def async_get_api(_hass: Any, _api_id: str, _llm_context: LLMContext) -> APIInstance:
        return APIInstance()

    llm_mod.LLMContext = LLMContext  # type: ignore[attr-defined]
    llm_mod.ToolInput = ToolInput  # type: ignore[attr-defined]
    llm_mod.ToolResult = ToolResult  # type: ignore[attr-defined]
    llm_mod.APIInstance = APIInstance  # type: ignore[attr-defined]
    llm_mod.async_get_api = async_get_api  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.llm"] = llm_mod
    ha_helpers.llm = llm_mod  # type: ignore[attr-defined]


_ensure_hasslife_ha_stubs()

from homeassistant.const import EVENT_STATE_CHANGED  # noqa: E402
from homeassistant.helpers import llm  # noqa: E402

from custom_components.unihome.bridges.hasslife import (  # noqa: E402
    UniHomeHassLifeBridge,
    async_check_hasslife_login,
)
from unihome.core.native import get_native_core  # noqa: E402


class _FakeBus:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Any]] = {}

    def async_listen(self, event_type: str, cb: Any) -> Any:
        bucket = self._listeners.setdefault(event_type, [])
        bucket.append(cb)

        def _unsub() -> None:
            if cb in bucket:
                bucket.remove(cb)

        return _unsub

    def async_fire(self, event_type: str, data: dict[str, Any]) -> None:
        ev = SimpleNamespace(event_type=event_type, data=data)
        for cb in list(self._listeners.get(event_type, ())):
            cb(ev)


class _FakeStates:
    def __init__(self, bus: _FakeBus) -> None:
        self._bus = bus
        self._states: dict[str, Any] = {}

    def get(self, entity_id: str) -> Any:
        return self._states.get(entity_id)

    def async_all(self) -> list[Any]:
        return list(self._states.values())

    def async_set(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
        attrs = dict(attributes or {})
        st = SimpleNamespace(
            entity_id=entity_id,
            state=state,
            attributes=attrs,
            name=attrs.get("friendly_name", entity_id),
        )
        self._states[entity_id] = st
        self._bus.async_fire(EVENT_STATE_CHANGED, {"entity_id": entity_id, "new_state": st})


def _attach_stub_hass_runtime(hass: Any) -> None:
    if not hasattr(hass, "bus") or hass.bus is None:
        hass.bus = _FakeBus()
    if not hasattr(hass, "states") or hass.states is None:
        hass.states = _FakeStates(hass.bus)
    if not hasattr(hass, "async_add_executor_job"):
        hass.async_add_executor_job = asyncio.to_thread


async def test_hasslife_bridge_never_autostarts_and_respects_enabled_false(hass: Any) -> None:
    bridge = UniHomeHassLifeBridge.from_options(
        hass,
        {"hasslife": {"enabled": False, "username": "u", "password": "p"}},
    )
    assert bridge.enabled is False
    assert bridge.running is False
    await bridge.async_start()
    assert bridge.running is False
    assert bridge._client is None
    await bridge.async_stop()


async def test_hasslife_bridge_start_stop_order_removes_reader_before_stop(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    r_fd, w_fd = os.pipe()

    class _FakeNativeClient:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self.stopped = False
            self.sent: list[str] = []
            self.inbound: list[str] = []

        def wakeup_fd(self) -> int:
            return r_fd

        def start(self) -> None:
            events.append("client.start")

        def stop(self) -> None:
            events.append("client.stop")
            self.stopped = True

        def is_stopped(self) -> bool:
            return self.stopped

        def try_send_json(self, raw: str) -> None:
            self.sent.append(raw)

        def drain_inbound(self) -> list[str]:
            items = list(self.inbound)
            self.inbound.clear()
            return items

    real_core = get_native_core()
    fake_core = SimpleNamespace(
        HassLifeStateFilter=real_core.HassLifeStateFilter,
        HassLifeNativeClient=_FakeNativeClient,
        hasslife_password_sha1=real_core.hasslife_password_sha1,
        hasslife_paginate_sync_devices=real_core.hasslife_paginate_sync_devices,
        hasslife_login_check=real_core.hasslife_login_check,
    )
    monkeypatch.setattr(
        "custom_components.unihome.bridges.hasslife.get_native_core",
        lambda: fake_core,
    )

    loop = asyncio.get_running_loop()
    orig_add = loop.add_reader
    orig_rem = loop.remove_reader

    def _spy_add(fd: int, cb: Any, *args: Any) -> None:
        events.append(f"loop.add_reader:{fd}")
        orig_add(fd, cb, *args)

    def _spy_rem(fd: int) -> Any:
        events.append(f"loop.remove_reader:{fd}")
        return orig_rem(fd)

    monkeypatch.setattr(loop, "add_reader", _spy_add)
    monkeypatch.setattr(loop, "remove_reader", _spy_rem)

    try:
        _attach_stub_hass_runtime(hass)
        bridge = UniHomeHassLifeBridge(
            hass,
            username="alice",
            password="secret",
            enabled=True,
        )
        await bridge.async_start()
        assert bridge.running is True
        assert f"loop.add_reader:{r_fd}" in events
        assert "client.start" in events

        await bridge.async_stop()
        assert bridge.running is False
        rem_idx = events.index(f"loop.remove_reader:{r_fd}")
        stop_idx = events.index("client.stop")
        assert rem_idx < stop_idx
    finally:
        os.close(r_fd)
        os.close(w_fd)


async def test_hasslife_bridge_inbound_handlers_and_state_sync(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_frames: list[dict[str, Any]] = []

    class _FakeNativeClient:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self._stopped = False

        def wakeup_fd(self) -> int:
            return -1

        def start(self) -> None:
            pass

        def stop(self) -> None:
            self._stopped = True

        def is_stopped(self) -> bool:
            return self._stopped

        def try_send_json(self, raw: str) -> None:
            sent_frames.append(json.loads(raw))

        def drain_inbound(self) -> list[str]:
            return []

    real_core = get_native_core()
    fake_core = SimpleNamespace(
        HassLifeStateFilter=real_core.HassLifeStateFilter,
        HassLifeNativeClient=_FakeNativeClient,
        hasslife_password_sha1=real_core.hasslife_password_sha1,
        hasslife_paginate_sync_devices=real_core.hasslife_paginate_sync_devices,
        hasslife_login_check=real_core.hasslife_login_check,
    )
    monkeypatch.setattr(
        "custom_components.unihome.bridges.hasslife.get_native_core",
        lambda: fake_core,
    )

    _attach_stub_hass_runtime(hass)
    # Seed HA states.
    hass.states.async_set("light.living_room", "off", {"friendly_name": "客厅灯"})
    hass.states.async_set("switch.kettle", "on", {"friendly_name": "烧水壶"})
    hass.states.async_set("conversation.custom_agent", "idle", {"friendly_name": "Custom Agent"})

    # Stub Assist LLM API with a real probatio.Schema tool.
    called_tools: list[tuple[str, dict[str, Any]]] = []

    class _FakeAssistApi:
        api = SimpleNamespace(name="Assist")
        custom_serializer = None
        tools = [
            SimpleNamespace(
                name="intent__HassTurnOn",
                description="Turn on a device",
                parameters=probatio.Schema({"name": str}),
            )
        ]

        async def async_call_tool(self, tool_input: llm.ToolInput) -> Any:
            called_tools.append((tool_input.tool_name, tool_input.tool_args))
            return llm.ToolResult(data={"turned_on": True}, error=None)

    monkeypatch.setattr(
        llm,
        "async_get_api",
        lambda *_a, **_kw: asyncio.sleep(0, result=_FakeAssistApi()),
    )

    # Stub HA services.
    service_calls: list[tuple[str, str, dict[str, Any], bool, bool]] = []

    async def _fake_service_call(
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        return_response: bool = False,
    ) -> Any:
        data = dict(service_data or {})
        service_calls.append((domain, service, data, blocking, return_response))
        if domain == "conversation" and service == "process":
            if data.get("agent_id") == "conversation.home_assistant":
                return {
                    "response": {
                        "response_type": "action_done",
                        "speech": {"plain": {"speech": "已打开客厅灯"}},
                    }
                }
            return {
                "conversation_id": f"conv_{len(service_calls)}",
                "response": {
                    "response_type": "query_answer",
                    "speech": {"plain": {"speech": "好的，已处理"}},
                },
            }
        return None

    hass.services = SimpleNamespace(async_call=_fake_service_call)

    bridge = UniHomeHassLifeBridge(
        hass,
        username="alice",
        password="secret",
        enabled=True,
        debounce_ms=100,
    )
    await bridge.async_start()
    try:
        # 1. UpdateEntitys sets tracked allowlist in Rust filter and registers MCP tools.
        await bridge._handle_inbound({
            "Type": "UpdateEntitys",
            "Payload": {"entity_ids": ["light.living_room"]},
        })
        assert bridge._state_filter.tracked_len() == 1
        reg_msgs = [m for m in sent_frames if m["Type"] == "RegisterMcpTools"]
        assert len(reg_msgs) == 1
        tool_names = [t["function"]["name"] for t in reg_msgs[0]["Payload"]["tools"]]
        assert "HassTurnOn" in tool_names
        assert "GetLiveContext" in tool_names

        # 2. SyncDevice uses Rust pagination and sends SyncDevice page back.
        sent_frames.clear()
        await bridge._handle_inbound({
            "Type": "SyncDevice",
            "RequestID": "req_sync_1",
            "Payload": {"page": 1, "page_size": 1, "domain": "light"},
        })
        assert len(sent_frames) == 1
        sync_msg = sent_frames[0]
        assert sync_msg["Type"] == "SyncDevice"
        assert sync_msg["RequestID"] == "req_sync_1"
        assert sync_msg["Payload"]["TotalCount"] == 1
        assert sync_msg["Payload"]["HasMore"] is False
        assert json.loads(sync_msg["Payload"]["List"])[0]["entity_id"] == "light.living_room"

        # 3. DeviceControl fans out hass.services.async_call(blocking=False).
        await bridge._handle_inbound({
            "Type": "DeviceControl",
            "Payload": {
                "Rows": [
                    {"domain": "light", "service": "turn_on", "data": {"entity_id": "light.living_room"}},
                    {"domain": "switch", "service": "turn_off", "data": {"entity_id": "switch.kettle"}},
                ]
            },
        })
        assert ("light", "turn_on", {"entity_id": "light.living_room"}, False, False) in service_calls
        assert ("switch", "turn_off", {"entity_id": "switch.kettle"}, False, False) in service_calls

        # 4. ExecuteMcpTool runs Assist tool and fallback GetLiveContext.
        sent_frames.clear()
        await bridge._handle_inbound({
            "Type": "ExecuteMcpTool",
            "RequestID": "mcp_1",
            "Payload": {"tool_name": "HassTurnOn", "arguments": {"name": "客厅灯"}},
        })
        assert called_tools == [("intent__HassTurnOn", {"name": "客厅灯"})]
        assert sent_frames[0]["Type"] == "ExecuteMcpTool"
        assert sent_frames[0]["Payload"]["result"] == {"data": {"turned_on": True}, "error": None}

        sent_frames.clear()
        await bridge._handle_inbound({
            "Type": "ExecuteMcpTool",
            "RequestID": "mcp_2",
            "Payload": {"tool_name": "GetLiveContext", "arguments": {}},
        })
        assert sent_frames[0]["Payload"]["result"]["success"] is True
        assert "客厅灯" in sent_frames[0]["Payload"]["result"]["result"]

        # 5. ProcessConversation: local_intent & external agent with LRU conversation_id reuse.
        sent_frames.clear()
        await bridge._handle_inbound({
            "Type": "ProcessConversation",
            "RequestID": "conv_local",
            "Payload": {"local_intent": True, "text": "打开客厅灯"},
        })
        assert sent_frames[0]["Payload"] == {"text": "已打开客厅灯"}

        sent_frames.clear()
        await bridge._handle_inbound({
            "Type": "ProcessConversation",
            "RequestID": "conv_ext_1",
            "Payload": {
                "agent_id": "conversation.custom_agent",
                "text": "你好",
                "bot": "wx",
                "sender": "user1",
            },
        })
        cid1 = sent_frames[0]["Payload"]["conversation_id"]
        assert cid1
        assert ("wx", "user1", "conversation.custom_agent") in bridge._conv_sessions

        await bridge._handle_inbound({
            "Type": "ProcessConversation",
            "RequestID": "conv_ext_2",
            "Payload": {
                "agent_id": "conversation.custom_agent",
                "text": "再说一次",
                "bot": "wx",
                "sender": "user1",
            },
        })
        last_conv_call = [c for c in service_calls if c[0] == "conversation"][-1]
        assert last_conv_call[2]["conversation_id"] == cid1

        # 6. State changes: untracked skipped, tracked debounced and flushed as SyncState.
        sent_frames.clear()
        hass.bus.async_fire(
            EVENT_STATE_CHANGED,
            {"entity_id": "switch.kettle", "new_state": SimpleNamespace(entity_id="switch.kettle", state="off", attributes={})},
        )
        assert bridge._state_filter.pending_len() == 0

        hass.states.async_set("light.living_room", "on", {"friendly_name": "客厅灯"})
        await hass.async_block_till_done()
        assert bridge._state_filter.pending_len() == 1
        flushed = await bridge.async_flush_state_changes(now_ms=10_000_000_000)
        assert flushed == 1
        assert sent_frames[0]["Type"] == "SyncState"
        st_payload = json.loads(sent_frames[0]["Payload"]["State"])
        assert st_payload["entity_id"] == "light.living_room"
        assert st_payload["state"] == "on"
    finally:
        await bridge.async_stop()


async def test_hasslife_login_check_uses_executor(
    hass: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exec_seen: list[str] = []

    async def _spy_exec(fn: Any, *args: Any) -> Any:
        exec_seen.append(getattr(fn, "__name__", str(fn)))
        return fn(*args)

    hass.async_add_executor_job = _spy_exec
    monkeypatch.setattr(
        "custom_components.unihome.bridges.hasslife.get_native_core",
        lambda: SimpleNamespace(hasslife_login_check=lambda u, p, _b, _t: u == "alice" and p == "ok"),
    )
    assert await async_check_hasslife_login(hass, "alice", "ok") is True
    assert await async_check_hasslife_login(hass, "alice", "bad") is False
    assert len(exec_seen) == 2
