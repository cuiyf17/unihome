"""Stand-in for homeassistant.components.websocket_api matching HA 2026.12."""
from __future__ import annotations

import asyncio
import functools
from typing import Any

import voluptuous as vol
from homeassistant.exceptions import Unauthorized

BASE_COMMAND_MESSAGE_SCHEMA = vol.Schema(
    {
        vol.Required("id"): int,
        vol.Required("type"): str,
    }
)


def websocket_command(schema: dict):
    def deco(func):
        for k, v in schema.items():
            if getattr(k, "key", k) == "type":
                func._ws_command = v
        func._ws_schema = schema
        func._ws_compiled_schema = BASE_COMMAND_MESSAGE_SCHEMA.extend(schema)
        return func

    return deco


def require_admin(func):
    @functools.wraps(func)
    def wrapper(hass, connection, msg):
        if not connection.user.is_admin:
            raise Unauthorized()
        return func(hass, connection, msg)

    return wrapper


def async_response(func):
    @functools.wraps(func)
    def wrapper(hass, connection, msg):
        connection.tasks.append(asyncio.get_running_loop().create_task(func(hass, connection, msg)))

    return wrapper


def async_register_command(
    hass: Any,
    command_or_handler: str | Any,
    handler: Any = None,
    schema: Any = None,
) -> None:
    ws_map = hass.data.setdefault("_ws", {})
    if handler is None:
        cmd_handler = command_or_handler
        cmd_name = cmd_handler._ws_command
        ws_map[cmd_name] = cmd_handler
    else:
        cmd_name = str(command_or_handler)
        if schema is not None:
            compiled = schema if isinstance(schema, vol.Schema) else BASE_COMMAND_MESSAGE_SCHEMA.extend(schema)
            handler._ws_compiled_schema = compiled
            handler._ws_schema = getattr(compiled, "schema", schema)
        handler._ws_command = cmd_name
        ws_map[cmd_name] = handler


def event_message(iden: int, event: Any) -> dict:
    return {"id": iden, "type": "event", "event": event}


class ActiveConnection:
    pass
