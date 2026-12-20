"""Stub for homeassistant.helpers.restore_state supporting history injection."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.core import State
from homeassistant.helpers.entity import Entity

DATA_RESTORE_STATE = "restore_state"


class ExtraStoredData:
    """Base class for entity-specific extra restored data."""

    def as_dict(self) -> dict[str, Any]:
        return {}


@dataclass
class StoredState:
    """Stored state + extra data for a restorable entity."""

    state: State
    extra_data: ExtraStoredData | None = None
    last_seen: Any = None


class RestoreStateData:
    """In-memory restore state cache matching HA RestoreStateData."""

    def __init__(self, hass: Any) -> None:
        self.hass = hass
        self.last_states_by_entity_id: dict[str, StoredState] = {}
        self.last_states_by_entity_registry_id: dict[str, StoredState] = {}
        self.entities: dict[str, RestoreEntity] = {}

    def async_restore_entity_added(self, entity: RestoreEntity) -> None:
        if entity.entity_id:
            self.entities[entity.entity_id] = entity

    def async_restore_entity_removed(self, entity_id: str, *args: Any) -> None:
        self.entities.pop(entity_id, None)

    def async_get_stored_state(self, entity_id: str) -> StoredState | None:
        return self.last_states_by_entity_id.get(entity_id)

    def async_set_stored_state(
        self,
        entity_id: str,
        state: State | str,
        attributes: dict[str, Any] | None = None,
        extra_data: ExtraStoredData | None = None,
    ) -> StoredState:
        """Test helper to inject historical State or state string."""
        st_obj = state if isinstance(state, State) else State(entity_id, state, attributes)
        stored = StoredState(state=st_obj, extra_data=extra_data)
        self.last_states_by_entity_id[entity_id] = stored
        return stored


def async_get(hass: Any) -> RestoreStateData:
    data = hass.data.get(DATA_RESTORE_STATE)
    if data is None:
        data = RestoreStateData(hass)
        hass.data[DATA_RESTORE_STATE] = data
    return data


def mock_restore_cache(hass: Any, states: list[State]) -> None:
    """Populate restore state cache from a list of State objects (HA test helper style)."""
    rs = async_get(hass)
    for st in states:
        rs.last_states_by_entity_id[st.entity_id] = StoredState(state=st)


def mock_restore_cache_with_extra_data(
    hass: Any,
    states: list[tuple[State, ExtraStoredData | dict[str, Any] | None]],
) -> None:
    rs = async_get(hass)
    for st, extra in states:
        if isinstance(extra, dict):
            class _DictExtra(ExtraStoredData):
                def __init__(self, d: dict[str, Any]) -> None:
                    self._d = d

                def as_dict(self) -> dict[str, Any]:
                    return dict(self._d)

            extra_obj: ExtraStoredData | None = _DictExtra(extra)
        else:
            extra_obj = extra
        rs.last_states_by_entity_id[st.entity_id] = StoredState(state=st, extra_data=extra_obj)


class RestoreEntity(Entity):
    """Test stub for HA RestoreEntity supporting RestoreStateData history injection."""

    async def async_added_to_hass(self) -> None:
        if self.hass is not None:
            async_get(self.hass).async_restore_entity_added(self)

    def _async_get_restored_data(self) -> StoredState | None:
        if self.hass is None or self.entity_id is None:
            return None
        return async_get(self.hass).async_get_stored_state(self.entity_id)

    async def async_get_last_state(self) -> State | None:
        if (stored := self._async_get_restored_data()) is not None:
            return stored.state
        return getattr(self, "_test_last_state", None)

    async def async_get_last_extra_data(self) -> ExtraStoredData | None:
        if (stored := self._async_get_restored_data()) is not None:
            return stored.extra_data
        return getattr(self, "_test_last_extra_data", None)

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        return None
