"""Offline stand-in for the parts of homeassistant.core the integration uses."""
from __future__ import annotations

import asyncio
import datetime as dt
import enum
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.exceptions import ServiceNotFound, ServiceValidationError


def callback(func):
    func._hass_callback = True
    return func


class SupportsResponse(enum.StrEnum):
    NONE = "none"
    OPTIONAL = "optional"
    ONLY = "only"


@dataclass
class Context:
    user_id: str | None = None
    parent_id: str | None = None
    id: str = field(default_factory=lambda: os.urandom(16).hex())

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "parent_id": self.parent_id, "user_id": self.user_id}


class State:
    """Minimal HA State matching core.State attributes."""

    def __init__(
        self,
        entity_id: str,
        state: str,
        attributes: Mapping[str, Any] | None = None,
        last_changed: dt.datetime | None = None,
        last_reported: dt.datetime | None = None,
        last_updated: dt.datetime | None = None,
        context: Context | None = None,
    ) -> None:
        self.entity_id = entity_id
        self.state = state if type(state) is str else str(state)
        self.attributes = dict(attributes or {})
        now = dt.datetime.now(dt.UTC)
        self.last_reported = last_reported or now
        self.last_updated = last_updated or self.last_reported
        self.last_changed = last_changed or self.last_updated
        self.context = context or Context()
        self.domain, _, self.object_id = entity_id.partition(".")


@dataclass
class ServiceCall:
    domain: str
    service: str
    data: dict[str, Any] = field(default_factory=dict)
    context: Context = field(default_factory=Context)
    return_response: bool = False


class ServiceRegistry:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.services: dict[tuple[str, str], dict[str, Any]] = {}

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self.services

    def async_register(
        self,
        domain: str,
        service: str,
        func,
        schema=None,
        supports_response: SupportsResponse = SupportsResponse.NONE,
    ) -> None:
        self.services[(domain, service)] = {
            "func": func,
            "schema": schema,
            "supports_response": supports_response,
        }

    def async_remove(self, domain: str, service: str) -> None:
        self.services.pop((domain, service), None)

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict | None = None,
        blocking: bool = True,
        context: Context | None = None,
        target: dict | None = None,
        return_response: bool = False,
    ) -> Any:
        key = (domain, service)
        if key not in self.services:
            key = (domain.lower(), service.lower())
        if key not in self.services:
            raise ServiceNotFound(domain, service)
        svc = self.services[key]
        supports = svc["supports_response"]

        if return_response:
            if not blocking:
                raise ServiceValidationError(
                    "Service call with return_response=True requires blocking=True"
                )
            if supports == SupportsResponse.NONE:
                raise ServiceValidationError("service does not return a response")
        elif supports == SupportsResponse.ONLY:
            raise ServiceValidationError(
                "Service requires return_response=True"
            )

        raw_data = dict(service_data or {})
        if target:
            raw_data.update(target)

        if svc["schema"] is not None:
            processed_data = svc["schema"](raw_data)
        else:
            processed_data = raw_data

        call = ServiceCall(
            key[0], key[1], processed_data, context or Context(), return_response
        )
        res = await svc["func"](call)
        if not return_response:
            return None
        return res


@dataclass
class HassJob:
    target: Callable[..., Any]
    name: str | None = None


@dataclass
class User:
    id: str
    is_admin: bool = False


class Auth:
    def __init__(self) -> None:
        self.users: dict[str, User] = {}

    async def async_get_user(self, user_id: str) -> User | None:
        return self.users.get(user_id)


class Config:
    def __init__(self, config_dir: str) -> None:
        self.config_dir = config_dir

    def path(self, *parts: str) -> str:
        return os.path.join(self.config_dir, *parts)


class HomeAssistant:
    """Created by tests; see tests/ha/conftest.py."""

    def __init__(self, config_dir: str = "/nonexistent-ha-config") -> None:
        self.data: dict[str, Any] = {}
        self.loop = asyncio.get_running_loop()
        self.services = ServiceRegistry(self)
        self.auth = Auth()
        self.config = Config(config_dir)
        self.config_entries: Any = None
        self.http: Any = None
        self._tasks: set[asyncio.Task] = set()

    def async_create_task(self, coro, name: str | None = None, eager_start: bool = True):
        t = self.loop.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def async_block_till_done(self) -> None:
        me = asyncio.current_task()

        def pending() -> list[asyncio.Task]:
            return [t for t in self._tasks if not t.done() and t is not me]

        for _ in range(50):
            await asyncio.sleep(0)
            todo = pending()
            if not todo:
                await asyncio.sleep(0)
                if not pending():
                    return
                continue
            await asyncio.wait(todo, timeout=2)
