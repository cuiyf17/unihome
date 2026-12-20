"""Stub for homeassistant.config_entries matching HA 2026.12."""
from __future__ import annotations

import asyncio
import enum
import itertools
import types
from typing import Any

from homeassistant.data_entry_flow import AbortFlow

_ids = itertools.count(1)
SOURCE_USER = "user"
SOURCE_ZEROCONF = "zeroconf"
SOURCE_REAUTH = "reauth"
SIGNAL_CONFIG_ENTRY_CHANGED = "config_entry_changed"


class ConfigEntryDisabler(enum.StrEnum):
    USER = "user"


class ConfigEntryState(enum.StrEnum):
    LOADED = "loaded"
    SETUP_ERROR = "setup_error"
    MIGRATION_ERROR = "migration_error"
    SETUP_RETRY = "setup_retry"
    NOT_LOADED = "not_loaded"
    FAILED_UNLOAD = "failed_unload"
    SETUP_IN_PROGRESS = "setup_in_progress"
    UNLOAD_IN_PROGRESS = "unload_in_progress"


class ConfigEntry:
    __class_getitem__ = classmethod(types.GenericAlias)

    def __init__(
        self,
        domain: str = "",
        data: dict | None = None,
        options: dict | None = None,
        title: str = "",
        unique_id: str | None = None,
        *,
        entry_id: str | None = None,
        state: ConfigEntryState = ConfigEntryState.NOT_LOADED,
        version: int = 1,
        minor_version: int = 1,
        source: str = SOURCE_USER,
        disabled_by: ConfigEntryDisabler | str | None = None,
        pref_disable_polling: bool | None = None,
    ) -> None:
        self.entry_id = entry_id or f"e{next(_ids)}"
        self.domain = domain
        self.data = dict(data or {})
        self.options = dict(options or {})
        self.title = title
        self.unique_id = unique_id
        self.state = state
        self.version = version
        self.minor_version = minor_version
        self.source = source
        self.disabled_by: ConfigEntryDisabler | str | None = disabled_by
        self.pref_disable_polling = pref_disable_polling
        self.runtime_data: Any = None
        self._on_unload: list = []
        self._update_listeners: list = []

    def async_on_unload(self, func) -> None:
        self._on_unload.append(func)

    def add_update_listener(self, listener):
        self._update_listeners.append(listener)
        return lambda: self._update_listeners.remove(listener)

    def async_start_reauth(self, hass, context: dict | None = None, data: dict | None = None) -> None:
        hass.data.setdefault("_reauth", []).append({"entry_id": self.entry_id, **(context or {})})

    def async_create_background_task(
        self, hass: Any, target: Any, name: str, eager_start: bool = True
    ) -> asyncio.Task[Any]:
        if hasattr(hass, "async_create_task"):
            try:
                return hass.async_create_task(target, name=name, eager_start=eager_start)
            except TypeError:
                return hass.async_create_task(target)
        return asyncio.get_running_loop().create_task(target)


class ConfigFlow:
    VERSION = 1
    domain: str = ""

    def __init_subclass__(cls, domain: str | None = None, **kw: Any) -> None:
        super().__init_subclass__(**kw)
        if domain:
            cls.domain = domain

    # set by tests
    hass: Any = None
    context: dict

    def _async_current_entries(self) -> list[ConfigEntry]:
        return self.hass.config_entries.async_entries(self.domain)

    async def async_set_unique_id(self, uid: str) -> None:
        self.unique_id = uid

    def _abort_if_unique_id_configured(self) -> None:
        for e in self._async_current_entries():
            if e.unique_id == getattr(self, "unique_id", None):
                raise AbortFlow("already_configured")

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict | None = None,
        description_placeholders: dict | None = None,
    ) -> dict:
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }

    def async_create_entry(self, *, title: str, data: dict, options: dict | None = None) -> dict:
        return {
            "type": "create_entry",
            "title": title,
            "data": data,
            "options": options or {},
            "unique_id": getattr(self, "unique_id", None),
        }

    def async_abort(self, *, reason: str) -> dict:
        return {"type": "abort", "reason": reason}

    def async_remove(self) -> None:
        """Notification that the flow has been removed (synchronous in HA FlowHandler)."""
        return None


ConfigFlowResult = dict


class OptionsFlow:
    hass: Any = None
    handler: str | None = None

    @property
    def _config_entry_id(self) -> str:
        if self.handler is None:
            raise ValueError("The config entry id is not available during initialisation")
        return self.handler

    @property
    def config_entry(self) -> ConfigEntry:
        if self.hass is None:
            raise ValueError("The config entry is not available during initialisation")
        return self.hass.config_entries.async_get_known_entry(self._config_entry_id)

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict | None = None,
        description_placeholders: dict | None = None,
    ) -> dict:
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders,
        }

    def async_create_entry(self, *, title: str = "", data: dict) -> dict:
        return {"type": "create_entry", "title": title, "data": data}
