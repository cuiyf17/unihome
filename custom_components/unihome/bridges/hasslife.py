"""HassLife cloud relay bridge powered by Rust ``unihome_core`` and HA 2026.9+ native APIs."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable, Mapping
import contextlib
import json
import logging
import time
from typing import Any

from homeassistant.components import conversation
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    llm,
)
import probatio

from ..native import get_native_core

_LOG = logging.getLogger(__name__)

DEFAULT_HASSLIFE_HOST = "server.blear.cn"
DEFAULT_HASSLIFE_PORT = 4448
DEFAULT_HASSLIFE_VERSION = "3.8.7"
_DEFAULT_DEBOUNCE_MS = 100
_DEFAULT_BATCH_INTERVAL_S = 0.5
_MAX_BATCH_SIZE = 50
_CONV_CONCURRENCY_LIMIT = 16
_CONV_LRU_MAX = 256
_LOCAL_INTENT_TIMEOUT_S = 4.0
_AGENT_TIMEOUT_S = 60.0
_MAX_CONVERSATION_BYTES = 16_000


def _public_tool_name(name: str) -> str:
    if name == "homeassistant__GetLiveContext":
        return "GetLiveContext"
    if name.startswith("intent__Hass"):
        return name.removeprefix("intent__")
    return name


def _serialize_tool_schema(schema: Any, custom_serializer: Any = None) -> dict[str, Any]:
    if isinstance(schema, dict):
        parameters = dict(schema)
    else:
        parameters = probatio.to_openapi(schema, custom_serializer=custom_serializer)
    if parameters.get("type") != "object" or not isinstance(parameters.get("properties", {}), dict):
        raise ValueError("Tool schema is not an object")
    return {"properties": {}, **parameters}


async def async_check_hasslife_login(
    hass: HomeAssistant,
    username: str,
    password: str,
    *,
    base_url: str | None = None,
    timeout_ms: int = 5000,
) -> bool:
    """Verify HassLife account credentials off the HA event loop."""
    core = get_native_core()
    return bool(
        await hass.async_add_executor_job(
            core.hasslife_login_check,
            username,
            password,
            base_url,
            timeout_ms,
        )
    )


class UniHomeHassLifeBridge:
    """Native-accelerated HassLife TCP relay bridge for remote control, MCP tools, and Assist."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        username: str = "",
        password: str = "",
        host: str = DEFAULT_HASSLIFE_HOST,
        port: int = DEFAULT_HASSLIFE_PORT,
        version: str = DEFAULT_HASSLIFE_VERSION,
        local_intent: bool = True,
        enabled: bool = True,
        switchboard: Any = None,
        debounce_ms: int = _DEFAULT_DEBOUNCE_MS,
        batch_interval_s: float = _DEFAULT_BATCH_INTERVAL_S,
    ) -> None:
        self._hass = hass
        self._username = str(username or "").strip()
        self._password = str(password or "")
        self._host = str(host or DEFAULT_HASSLIFE_HOST).strip() or DEFAULT_HASSLIFE_HOST
        self._port = int(port or DEFAULT_HASSLIFE_PORT)
        self._version = str(version or DEFAULT_HASSLIFE_VERSION).strip() or DEFAULT_HASSLIFE_VERSION
        self._local_intent = bool(local_intent)
        self.enabled = bool(enabled)
        self._switchboard = switchboard
        self._debounce_ms = max(0, int(debounce_ms))
        self._batch_interval_s = max(0.05, float(batch_interval_s))

        self._password_sha1 = ""
        self._client: Any = None
        self._state_filter: Any = None
        self._wakeup_fd: int = -1
        self._loop: asyncio.AbstractEventLoop | None = None
        self._state_unsub: Callable[[], None] | None = None
        self._batch_task: asyncio.Task[None] | None = None
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        self._started = False

        self._tracked_entities: list[str] = []
        self._mcp_api: llm.APIInstance | None = None
        self._mcp_tools_cache: list[dict[str, Any]] = []
        self._ha_tool_names: dict[str, str] = {}

        self._conv_sem = asyncio.Semaphore(_CONV_CONCURRENCY_LIMIT)
        self._conv_lock = asyncio.Lock()
        self._conv_sessions: OrderedDict[tuple[str, str, str], str] = OrderedDict()

    @classmethod
    def from_options(
        cls,
        hass: HomeAssistant,
        options: Mapping[str, Any] | None,
        *,
        switchboard: Any = None,
    ) -> UniHomeHassLifeBridge:
        """Create a bridge instance from HA entry options (disabled by default)."""
        opts = options or {}
        raw = opts.get("hasslife")
        if not isinstance(raw, Mapping):
            eco = opts.get("ecosystems")
            raw = eco.get("hasslife") if isinstance(eco, Mapping) else None
        cfg = raw if isinstance(raw, Mapping) else {}
        return cls(
            hass,
            username=str(cfg.get("username") or ""),
            password=str(cfg.get("password") or ""),
            host=str(cfg.get("host") or DEFAULT_HASSLIFE_HOST),
            port=int(cfg.get("port") or DEFAULT_HASSLIFE_PORT),
            version=str(cfg.get("version") or DEFAULT_HASSLIFE_VERSION),
            local_intent=bool(cfg.get("local_intent", True)),
            enabled=bool(cfg.get("enabled", False)),
            switchboard=switchboard,
        )

    @property
    def running(self) -> bool:
        """Return True while the bridge is started and the native client is active."""
        return self._started and self._client is not None and not self._client.is_stopped()

    def _login_payload(self) -> dict[str, Any]:
        if not self._password_sha1 and self._password:
            self._password_sha1 = str(get_native_core().hasslife_password_sha1(self._password))
        return {
            "Username": self._username,
            "Password": self._password_sha1,
            "Version": self._version,
            "LocalIntent": self._local_intent,
        }

    def _send_json(self, message: Mapping[str, Any]) -> bool:
        client = self._client
        if client is None:
            return False
        raw = json.dumps(message, default=str)
        try:
            client.try_send_json(raw)
            return True
        except Exception as err:
            _LOG.warning("HassLife outbound send failed for %s: %s", message.get("Type"), err)
            return False

    def _spawn_task(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def async_start(self) -> None:
        """Start the Rust HassLife relay client, event-loop wakeup reader, and 500ms state flush."""
        if not self.enabled or not self._username or not self._password:
            return
        if self._started:
            return

        core = get_native_core()
        self._password_sha1 = str(core.hasslife_password_sha1(self._password))
        self._state_filter = core.HassLifeStateFilter(self._debounce_ms)
        self._client = core.HassLifeNativeClient(
            self._username,
            self._password,
            host=self._host,
            port=self._port,
            version=self._version,
            local_intent=self._local_intent,
            switchboard=self._switchboard,
        )

        loop = asyncio.get_running_loop()
        fd = int(self._client.wakeup_fd())
        self._loop = loop
        self._wakeup_fd = fd
        if fd >= 0:
            loop.add_reader(fd, self._on_wakeup)

        self._state_unsub = self._hass.bus.async_listen(
            EVENT_STATE_CHANGED, self._on_state_changed
        )
        self._batch_task = asyncio.create_task(self._batch_flush_loop())
        self._client.start()
        self._started = True

    async def async_stop(self) -> None:
        """Stop listeners, timers, wakeup reader, and Rust client in strict teardown order."""
        self._started = False

        unsub, self._state_unsub = self._state_unsub, None
        if callable(unsub):
            with contextlib.suppress(Exception):
                unsub()

        tasks_to_cancel: list[asyncio.Task[Any]] = []
        batch_task, self._batch_task = self._batch_task, None
        if batch_task is not None:
            if not batch_task.done():
                batch_task.cancel()
            tasks_to_cancel.append(batch_task)
        for task in list(self._pending_tasks):
            if not task.done():
                task.cancel()
            tasks_to_cancel.append(task)
        self._pending_tasks.clear()
        if tasks_to_cancel:
            await asyncio.gather(*tasks_to_cancel, return_exceptions=True)

        # Remove the wakeup pipe FD from the event loop BEFORE Rust closes it in client.stop().
        fd = self._wakeup_fd
        self._wakeup_fd = -1
        loop = self._loop
        self._loop = None
        if fd >= 0 and loop is not None:
            with contextlib.suppress(Exception):
                loop.remove_reader(fd)

        client, self._client = self._client, None
        if client is not None:
            with contextlib.suppress(Exception):
                client.stop()
        self._state_filter = None

    @callback
    def _on_wakeup(self) -> None:
        client = self._client
        if client is None:
            return
        try:
            raw_msgs = client.drain_inbound()
        except Exception as err:
            _LOG.debug("HassLife drain_inbound failed: %s", err)
            return
        for raw in raw_msgs:
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if isinstance(msg, dict):
                self._spawn_task(self._handle_inbound(msg))

    @callback
    def _on_state_changed(self, event: Event) -> None:
        state_filter = self._state_filter
        if state_filter is None:
            return
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        attrs_json = json.dumps(dict(getattr(new_state, "attributes", None) or {}), default=str)
        now_ms = int(time.monotonic() * 1000)
        state_filter.record_state(new_state.entity_id, str(new_state.state), attrs_json, now_ms)

    async def _batch_flush_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._batch_interval_s)
                await self.async_flush_state_changes()
        except asyncio.CancelledError:
            return

    async def async_flush_state_changes(self, now_ms: int | None = None) -> int:
        """Drain debounced state changes from Rust and send ``SyncState`` messages."""
        state_filter = self._state_filter
        if state_filter is None or self._client is None:
            return 0
        ts_ms = int(time.monotonic() * 1000) if now_ms is None else int(now_ms)
        sent_count = 0
        login = self._login_payload()
        while True:
            ready = state_filter.drain_ready(ts_ms, _MAX_BATCH_SIZE)
            if not ready:
                break
            for entity_id, state_val, attrs_json, _updated_ms in ready:
                try:
                    attrs = json.loads(attrs_json)
                except (ValueError, TypeError):
                    attrs = {}
                state_obj = {
                    "attributes": attrs,
                    "entity_id": entity_id,
                    "state": state_val,
                }
                ok = self._send_json({
                    "Type": "SyncState",
                    "Payload": {
                        **login,
                        "State": json.dumps(state_obj, default=str),
                    },
                })
                if ok:
                    sent_count += 1
            if len(ready) < _MAX_BATCH_SIZE:
                break
        return sent_count

    async def _handle_inbound(self, msg: Mapping[str, Any]) -> None:
        msg_type = msg.get("Type")
        if msg_type == "UpdateEntitys":
            await self._on_update_entitys(msg)
        elif msg_type == "SyncDevice":
            await self._on_sync_device(msg)
        elif msg_type == "DeviceControl":
            await self._on_device_control(msg)
        elif msg_type == "ExecuteMcpTool":
            await self._on_execute_mcp_tool(msg)
        elif msg_type == "ProcessConversation":
            await self._on_process_conversation(msg)
        elif msg_type == "Error":
            _LOG.error("HassLife server error: %s", msg)

    async def _on_update_entitys(self, msg: Mapping[str, Any]) -> None:
        payload = msg.get("Payload") if isinstance(msg.get("Payload"), Mapping) else {}
        entity_ids = [str(eid) for eid in (payload.get("entity_ids") or ()) if eid]
        self._tracked_entities = entity_ids
        if self._state_filter is not None:
            self._state_filter.set_tracked(entity_ids)
        await self._async_register_mcp_tools()

    async def _on_sync_device(self, msg: Mapping[str, Any]) -> None:
        payload = msg.get("Payload") if isinstance(msg.get("Payload"), Mapping) else {}
        request_id = str(msg.get("RequestID") or "")
        page = max(1, int(payload.get("page") or 1))
        page_size = max(1, int(payload.get("page_size") or 30))
        keyword = payload.get("search_keyword")
        domain_filter = payload.get("domain")

        entities: list[dict[str, Any]] = []
        for st in self._hass.states.async_all():
            attrs = getattr(st, "attributes", None) or {}
            friendly = str(attrs.get("friendly_name") or "")
            entities.append({
                "entity_id": st.entity_id,
                "name": friendly or st.entity_id,
                "state": str(st.state),
                "attributes": {"friendly_name": friendly},
            })
        entities.sort(key=lambda item: item["entity_id"])

        core = get_native_core()
        res = core.hasslife_paginate_sync_devices(
            json.dumps(entities, default=str),
            domain_filter=domain_filter,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
        eff_page = int(res["page"])
        total_pages = int(res["total_pages"])
        body: dict[str, Any] = {
            "Type": "SyncDevice",
            "Payload": {
                **self._login_payload(),
                "List": res["items_json"],
                "TotalCount": int(res["total"]),
                "Domain": domain_filter,
                "Page": eff_page,
                "PageSize": int(res["page_size"]),
                "HasMore": eff_page < total_pages,
            },
        }
        if request_id:
            body["RequestID"] = request_id
        self._send_json(body)

    async def _on_device_control(self, msg: Mapping[str, Any]) -> None:
        payload = msg.get("Payload") if isinstance(msg.get("Payload"), Mapping) else {}
        rows = payload.get("Rows")
        if not isinstance(rows, list) or not rows:
            return
        calls = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            domain = row.get("domain")
            service = row.get("service")
            if not isinstance(domain, str) or not isinstance(service, str) or not domain or not service:
                continue
            calls.append(
                self._hass.services.async_call(
                    domain,
                    service,
                    row.get("data"),
                    blocking=False,
                )
            )
        if calls:
            await asyncio.gather(*calls, return_exceptions=True)

    async def _get_assist_api(self) -> llm.APIInstance:
        if self._mcp_api is None:
            llm_ctx = llm.LLMContext(
                platform="hasslife",
                context=Context(),
                language="*",
                assistant=conversation.DOMAIN,
                device_id=None,
            )
            self._mcp_api = await llm.async_get_api(self._hass, llm.LLM_API_ASSIST, llm_ctx)
        return self._mcp_api

    async def _get_mcp_tools(self) -> list[dict[str, Any]]:
        if self._mcp_tools_cache:
            return self._mcp_tools_cache
        try:
            api = await self._get_assist_api()
        except Exception as err:
            _LOG.error("Failed to load HA Assist LLM API: %s", err)
            return []

        tools: list[dict[str, Any]] = []
        ha_tool_names: dict[str, str] = {}
        custom_serializer = getattr(api, "custom_serializer", None)
        for tool in getattr(api, "tools", ()) or ():
            name = _public_tool_name(tool.name)
            if name in ha_tool_names:
                continue
            try:
                parameters = _serialize_tool_schema(tool.parameters, custom_serializer)
            except Exception as err:
                _LOG.warning("Skipping unserializable MCP tool %s: %s", tool.name, type(err).__name__)
                continue
            tools.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.description or "",
                    "parameters": parameters,
                },
            })
            ha_tool_names[name] = tool.name

        if "GetLiveContext" not in ha_tool_names:
            tools.append({
                "type": "function",
                "function": {
                    "name": "GetLiveContext",
                    "description": (
                        "Provides real-time information about the CURRENT state, value, or mode of devices, "
                        "sensors, entities, or areas."
                    ),
                    "parameters": {"type": "object", "properties": {}},
                },
            })

        self._ha_tool_names = ha_tool_names
        self._mcp_tools_cache = tools
        return tools

    async def _async_register_mcp_tools(self) -> bool:
        tools = await self._get_mcp_tools()
        if not tools:
            return False
        return self._send_json({
            "Type": "RegisterMcpTools",
            "Payload": {"tools": tools},
        })

    async def _execute_get_live_context(self) -> dict[str, Any]:
        ent_reg = er.async_get(self._hass)
        area_reg = ar.async_get(self._hass)
        dev_reg = dr.async_get(self._hass)
        states = self._hass.states.async_all()

        by_area: dict[str, list[dict[str, Any]]] = {}
        unassigned: list[dict[str, Any]] = []
        for state in states:
            entity_entry = ent_reg.async_get(state.entity_id)
            area_names: list[str] = []
            area_id = None
            if entity_entry and getattr(entity_entry, "device_id", None):
                dev_entry = dev_reg.async_get(entity_entry.device_id)
                if dev_entry:
                    area_id = getattr(dev_entry, "area_id", None)
            if not area_id and entity_entry:
                area_id = getattr(entity_entry, "area_id", None)
            if area_id:
                area_entry = area_reg.async_get_area(area_id)
                if area_entry:
                    area_names.append(area_entry.name)
                    if getattr(area_entry, "aliases", None):
                        area_names.extend(area_entry.aliases)
            info = {
                "entity_id": state.entity_id,
                "name": getattr(state, "name", state.entity_id),
                "state": state.state,
                "area": ", ".join(area_names) if area_names else None,
            }
            if area_names:
                by_area.setdefault(area_names[0], []).append(info)
            else:
                unassigned.append(info)

        lines = [f"Live Context: 共 {len(states)} 个实体\n"]
        for area_name, items in sorted(by_area.items()):
            lines.append(f"【{area_name}】({len(items)} 个设备)")
            for item in items[:15]:
                area_str = f" [{item['area']}]" if item["area"] else ""
                lines.append(f"  - {item['name']}{area_str}: {item['state']}")
            if len(items) > 15:
                lines.append(f"  ... 还有 {len(items) - 15} 个")
            lines.append("")
        if unassigned:
            lines.append(f"【其他区域/未分类】({len(unassigned)} 个)")
            for item in unassigned[:10]:
                lines.append(f"  - {item['name']}: {item['state']}")
            if len(unassigned) > 10:
                lines.append(f"  ... 还有 {len(unassigned) - 10} 个")
        return {"success": True, "result": "\n".join(lines)}

    async def _on_execute_mcp_tool(self, msg: Mapping[str, Any]) -> None:
        payload = msg.get("Payload") if isinstance(msg.get("Payload"), Mapping) else {}
        tool_name = payload.get("tool_name")
        request_id = str(msg.get("RequestID") or "")
        arguments = dict(payload.get("arguments") or {}) if isinstance(payload.get("arguments"), Mapping) else {}

        try:
            await self._get_mcp_tools()
            ha_name = self._ha_tool_names.get(str(tool_name or ""))
            if tool_name == "GetLiveContext" and ha_name is None:
                result: Any = await self._execute_get_live_context()
            elif ha_name is None:
                result = {"error": f"未注册的工具: {tool_name}"}
            else:
                api = await self._get_assist_api()
                raw_res = await api.async_call_tool(
                    llm.ToolInput(tool_name=ha_name, tool_args=arguments)
                )
                tool_result_type = getattr(llm, "ToolResult", None)
                if tool_result_type is not None and isinstance(raw_res, tool_result_type):
                    result = {"data": raw_res.data, "error": raw_res.error}
                else:
                    result = raw_res
        except Exception as err:
            _LOG.error("HassLife ExecuteMcpTool %s failed: %s", tool_name, err)
            result = {"error": str(err)}

        self._send_json({
            "Type": "ExecuteMcpTool",
            "RequestID": request_id,
            "Payload": {
                "tool_name": tool_name,
                "result": result,
            },
        })

    async def _on_process_conversation(self, msg: Mapping[str, Any]) -> None:
        request_id = msg.get("RequestID")
        if not isinstance(request_id, str) or not request_id:
            return
        async with self._conv_sem:
            try:
                result = await self._converse(msg.get("Payload"))
            except TimeoutError:
                result = {"error": "HA Agent 响应超时"}
            except Exception as err:
                _LOG.warning("HA Conversation failed (%s)", type(err).__name__)
                result = {"error": "HA 对话执行失败，请检查 Agent 配置"}
        self._send_json({
            "Type": "ProcessConversation",
            "RequestID": request_id,
            "Payload": result,
        })

    async def _converse(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            return {"error": "HA 对话参数无效"}
        if payload.get("local_intent") is True:
            return await self._local_intent_converse(payload.get("text"))

        agent_id = payload.get("agent_id")
        text = payload.get("text")
        bot = payload.get("bot")
        sender = payload.get("sender")
        if not all(isinstance(v, str) and v.strip() for v in (agent_id, text, bot, sender)):
            return {"error": "HA 对话参数无效"}
        assert isinstance(agent_id, str) and isinstance(text, str) and isinstance(bot, str) and isinstance(sender, str)
        if not agent_id.startswith("conversation.") or len(text.encode()) > _MAX_CONVERSATION_BYTES:
            return {"error": "HA 对话参数无效"}
        if not self._hass.states.get(agent_id):
            return {"error": "所选 HA Agent 不存在，请重新选择"}

        session_key = (bot, sender, agent_id)
        async with asyncio.timeout(_AGENT_TIMEOUT_S), self._conv_lock:
            data: dict[str, Any] = {"text": text, "agent_id": agent_id}
            if conv_id := self._conv_sessions.get(session_key):
                data["conversation_id"] = conv_id
            result = await self._hass.services.async_call(
                "conversation",
                "process",
                data,
                blocking=True,
                return_response=True,
            )
            res_map = result if isinstance(result, Mapping) else {}
            response = res_map.get("response") or {}
            speech = ((response.get("speech") or {}).get("plain") or {}).get("speech", "")
            if response.get("response_type") == "error":
                return {"error": speech or "HA Agent 无法处理这条消息"}
            new_conv_id = res_map.get("conversation_id")
            if new_conv_id:
                self._conv_sessions[session_key] = str(new_conv_id)
                self._conv_sessions.move_to_end(session_key)
                if len(self._conv_sessions) > _CONV_LRU_MAX:
                    self._conv_sessions.popitem(last=False)
            else:
                self._conv_sessions.pop(session_key, None)
            return {"text": speech, "conversation_id": new_conv_id}

    async def _local_intent_converse(self, text: Any) -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > _MAX_CONVERSATION_BYTES:
            return {"error": "HA 对话参数无效"}
        async with asyncio.timeout(_LOCAL_INTENT_TIMEOUT_S):
            result = await self._hass.services.async_call(
                "conversation",
                "process",
                {"text": text, "agent_id": "conversation.home_assistant"},
                blocking=True,
                return_response=True,
            )
        res_map = result if isinstance(result, Mapping) else {}
        response = res_map.get("response") or {}
        speech = ((response.get("speech") or {}).get("plain") or {}).get("speech", "")
        response_type = response.get("response_type")
        if response_type == "error":
            return {
                "error": speech or "HA 未能处理此指令",
                "error_code": (response.get("data") or {}).get("code", ""),
            }
        if response_type not in ("action_done", "query_answer") or not str(speech).strip():
            return {"error": "HA 本地意图未返回有效回复"}
        return {"text": speech}
