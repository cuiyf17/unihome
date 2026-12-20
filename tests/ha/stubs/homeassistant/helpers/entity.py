"""Stub for homeassistant.helpers.entity matching HA 2026.12 contracts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, final


@dataclass(frozen=True)
class EntityDescription:
    """Base EntityDescription matching HA 2026.12."""

    key: str
    device_class: str | None = None
    entity_category: Any = None
    entity_registry_enabled_default: bool = True
    entity_registry_visible_default: bool = True
    force_update: bool = False
    unit_of_measurement: str | None = None
    icon: str | None = None
    has_entity_name: bool = False
    name: str | None = None
    translation_key: str | None = None
    translation_placeholders: dict[str, str] | None = None


def _desc_or_default(ent: Entity, attr_name: str, default: Any = None) -> Any:
    priv = f"_attr_{attr_name}"
    if hasattr(ent, priv):
        return getattr(ent, priv)
    desc = getattr(ent, "entity_description", None)
    if desc is not None and hasattr(desc, attr_name):
        return getattr(desc, attr_name)
    return default


class Entity:
    """Stand-in for HA 2026.12 Entity without silent __getattr__ fallback."""

    hass: Any = None
    entity_id: str | None = None
    registry_entry: Any = None
    writes: int = 0
    _unrecorded_attributes: frozenset[str] = frozenset()

    _attr_assumed_state: bool = False
    _attr_attribution: str | None = None
    _attr_available: bool = True
    _attr_device_info: dict[str, Any] | None = None
    _attr_entity_picture: str | None = None
    _attr_extra_state_attributes: dict[str, Any] | None = None
    _attr_should_poll: bool = True
    _attr_state: Any = None
    _attr_suggested_object_id: str | None = None
    _attr_supported_features: int | None = None
    _attr_unique_id: str | None = None

    @property
    def assumed_state(self) -> bool:
        return bool(self._attr_assumed_state)

    @property
    def attribution(self) -> str | None:
        return self._attr_attribution

    @property
    def available(self) -> bool:
        return bool(self._attr_available)

    @property
    def device_class(self) -> Any:
        return _desc_or_default(self, "device_class", None)

    @property
    def device_info(self) -> dict[str, Any] | None:
        return self._attr_device_info

    @property
    def enabled(self) -> bool:
        if self.registry_entry is not None:
            return self.registry_entry.disabled_by is None
        return True

    @property
    def entity_category(self) -> Any:
        return _desc_or_default(self, "entity_category", None)

    @property
    def entity_picture(self) -> str | None:
        return self._attr_entity_picture

    @property
    def entity_registry_enabled_default(self) -> bool:
        return bool(_desc_or_default(self, "entity_registry_enabled_default", True))

    @property
    def entity_registry_visible_default(self) -> bool:
        return bool(_desc_or_default(self, "entity_registry_visible_default", True))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attr_extra_state_attributes

    @property
    def force_update(self) -> bool:
        return bool(_desc_or_default(self, "force_update", False))

    @property
    def has_entity_name(self) -> bool:
        return bool(_desc_or_default(self, "has_entity_name", False))

    @property
    def icon(self) -> str | None:
        return _desc_or_default(self, "icon", None)

    @property
    def name(self) -> str | None:
        return _desc_or_default(self, "name", None)

    @property
    def should_poll(self) -> bool:
        return bool(self._attr_should_poll)

    @property
    def state(self) -> Any:
        return self._attr_state

    @property
    def suggested_object_id(self) -> str | None:
        return self._attr_suggested_object_id

    @property
    def supported_features(self) -> int | None:
        return self._attr_supported_features

    @property
    def translation_key(self) -> str | None:
        return _desc_or_default(self, "translation_key", None)

    @property
    def translation_placeholders(self) -> dict[str, str] | None:
        return _desc_or_default(self, "translation_placeholders", None)

    @property
    def unique_id(self) -> str | None:
        return self._attr_unique_id

    @property
    def unit_of_measurement(self) -> str | None:
        return _desc_or_default(self, "unit_of_measurement", None)

    def async_on_remove(self, func) -> None:
        self.__dict__.setdefault("_on_remove", []).append(func)

    async def async_added_to_hass(self) -> None:
        pass

    async def async_will_remove_from_hass(self) -> None:
        pass

    async def async_device_update(self, warning: bool = True) -> None:
        upd = getattr(self, "async_update", None)
        if callable(upd):
            await upd()

    @final
    def async_write_ha_state(self) -> None:
        self._async_write_ha_state()

    def _async_write_ha_state(self) -> None:
        self.__dict__["writes"] = self.__dict__.get("writes", 0) + 1

    async def async_update_ha_state(self, force_refresh: bool = False) -> None:
        if force_refresh:
            await self.async_device_update()
        self._async_write_ha_state()

    @final
    async def async_remove(self, *, force_remove: bool = False) -> None:
        self.__dict__["removed"] = True
        await self._test_remove()

    # test helper
    async def _test_remove(self) -> None:
        for f in self.__dict__.pop("_on_remove", []):
            f()
