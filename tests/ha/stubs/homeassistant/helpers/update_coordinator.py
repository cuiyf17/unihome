"""Stub for homeassistant.helpers.update_coordinator matching HA 2026.12."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, Generic, TypeVar

from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.entity import Entity

_T = TypeVar("_T")


class UpdateFailed(HomeAssistantError):
    """Raised when coordinator data update fails."""


class DataUpdateCoordinator(Generic[_T]):
    """Stub DataUpdateCoordinator with real HA update_interval & refresh scheduling semantics."""

    def __init__(
        self,
        hass: Any,
        logger: Any,
        *,
        config_entry: Any = None,
        name: str = "",
        update_interval: timedelta | None = None,
        update_method: Callable[[], Awaitable[_T]] | None = None,
        request_refresh_debouncer: Any = None,
        always_update: bool = True,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.config_entry = config_entry
        self.name = name
        self._update_interval = update_interval
        self._update_interval_seconds: float | None = (
            update_interval.total_seconds() if update_interval else None
        )
        self.update_method = update_method
        self.always_update = always_update
        self.data: _T | Any = None
        self.last_update_success = True
        self.last_exception: Exception | None = None
        self._unsub_refresh: Callable[[], None] | None = None
        self._listeners: dict[Callable[[], None], Any] = {}
        self._shutdown_requested = False

    @property
    def update_interval(self) -> timedelta | None:
        return self._update_interval

    @update_interval.setter
    def update_interval(self, value: timedelta | None) -> None:
        # Matches HA Core 2026.12: setting update_interval does NOT cancel _unsub_refresh.
        self._update_interval = value
        self._update_interval_seconds = value.total_seconds() if value else None

    def _async_unsub_refresh(self) -> None:
        if self._unsub_refresh is not None:
            self._unsub_refresh()
            self._unsub_refresh = None

    def _schedule_refresh(self) -> None:
        if self._update_interval_seconds is None:
            return
        if self.config_entry is not None and getattr(self.config_entry, "pref_disable_polling", False):
            return
        self._async_unsub_refresh()
        loop = getattr(self.hass, "loop", None)
        if loop is None:
            return
        handle = loop.call_later(self._update_interval_seconds, self._handle_refresh_interval)
        self._unsub_refresh = handle.cancel

    def _unschedule_refresh(self) -> None:
        self._async_unsub_refresh()

    def _handle_refresh_interval(self) -> None:
        self._unsub_refresh = None
        if self._shutdown_requested:
            return
        if hasattr(self.hass, "async_create_task"):
            self.hass.async_create_task(self.async_refresh())

    def async_add_listener(
        self, update_callback: Callable[[], None], context: Any = None
    ) -> Callable[[], None]:
        schedule = not self._listeners
        self._listeners[update_callback] = context
        if schedule:
            self._schedule_refresh()

        def remove_listener() -> None:
            self._listeners.pop(update_callback, None)
            if not self._listeners:
                self._unschedule_refresh()

        return remove_listener

    def async_update_listeners(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def _async_update_data(self) -> _T:
        if self.update_method is not None:
            return await self.update_method()
        raise NotImplementedError

    async def _async_refresh(self, *, raise_on_error: bool = False) -> None:
        self._unschedule_refresh()
        if self._shutdown_requested:
            return
        try:
            self.data = await self._async_update_data()
            self.last_update_success = True
            self.last_exception = None
        except UpdateFailed as err:
            self.last_update_success = False
            self.last_exception = err
            if raise_on_error:
                raise ConfigEntryNotReady(str(err)) from err
        except Exception as err:
            self.last_update_success = False
            self.last_exception = err
            if raise_on_error:
                raise
        finally:
            if not self._shutdown_requested and self._listeners:
                self._schedule_refresh()
        self.async_update_listeners()

    async def async_refresh(self) -> None:
        await self._async_refresh(raise_on_error=False)

    async def async_config_entry_first_refresh(self) -> None:
        await self._async_refresh(raise_on_error=True)

    async def async_shutdown(self) -> None:
        self._shutdown_requested = True
        self._async_unsub_refresh()


class CoordinatorEntity(Entity, Generic[_T]):
    """Stub CoordinatorEntity."""

    def __init__(self, coordinator: DataUpdateCoordinator[_T], context: Any = None) -> None:
        self.coordinator = coordinator
        self.coordinator_context = context

    @property
    def available(self) -> bool:
        return bool(getattr(self.coordinator, "last_update_success", True))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if hasattr(self.coordinator, "async_add_listener"):
            self.async_on_remove(
                self.coordinator.async_add_listener(self._handle_coordinator_update, self.coordinator_context)
            )

    def _handle_coordinator_update(self) -> None:
        if getattr(self, "hass", None) is not None:
            self.async_write_ha_state()
