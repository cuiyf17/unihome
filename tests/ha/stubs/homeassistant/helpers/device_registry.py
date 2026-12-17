"""Stub for homeassistant.helpers.device_registry matching HA 2026.12."""
from __future__ import annotations

from collections import UserDict
from dataclasses import dataclass, field
from typing import Any

CONNECTION_NETWORK_MAC = "mac"
_UNDEFINED = object()


def DeviceInfo(**kw: Any) -> dict[str, Any]:  # TypedDict in HA
    return dict(kw)


class DeletedDeviceRegistryItems(UserDict):
    """UserDict subclass matching HA DeletedDeviceRegistryItems (not a plain dict)."""


@dataclass
class DeviceEntry:
    id: str
    identifiers: set[tuple[str, str]]
    area_id: str | None = None
    config_entry_id: str | None = None
    _config_entries: set[str] = field(default_factory=set)
    connections: set[tuple[str, str]] = field(default_factory=set)
    name: str | None = None
    name_by_user: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    via_device_id: str | None = None
    labels: set[str] = field(default_factory=set)
    disabled_by: Any = None
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def config_entries(self) -> set[str]:
        return self._config_entries


@dataclass
class DeviceRegistry:
    devices: dict[str, DeviceEntry] = field(default_factory=dict)
    _deleted_devices: DeletedDeviceRegistryItems = field(default_factory=DeletedDeviceRegistryItems)

    @property
    def deleted_devices(self) -> DeletedDeviceRegistryItems:
        return self._deleted_devices

    def async_schedule_save(self) -> None:
        return None

    def async_get(self, device_id: str) -> DeviceEntry | None:
        return self.devices.get(device_id)

    def async_get_device(
        self,
        identifiers: set | None = None,
        connections: set | None = None,
    ) -> DeviceEntry | None:
        id_set = set(identifiers) if identifiers else set()
        conn_set = set(connections) if connections else set()
        for d in self.devices.values():
            if id_set and (d.identifiers & id_set):
                return d
            if conn_set:
                d_conns = set(getattr(d, "connections", ()) or ()) | set(d.attrs.get("connections") or ())
                if d_conns & conn_set:
                    return d
        return None

    def async_get_or_create(
        self,
        *,
        identifiers: set | None = None,
        config_entry_id: str | None = None,
        connections: set | None = None,
        via_device_id: str | None = None,
        via_device: tuple | None = None,
        **kw: Any,
    ) -> DeviceEntry:
        d = self.async_get_device(identifiers=identifiers, connections=connections)
        if d is None:
            d = DeviceEntry(
                id=f"dev{len(self.devices) + 1}",
                identifiers=set(identifiers or ()),
                connections=set(connections or ()),
                config_entry_id=config_entry_id,
            )
            self.devices[d.id] = d
        if config_entry_id:
            d._config_entries.add(config_entry_id)
            if d.config_entry_id is None:
                d.config_entry_id = config_entry_id
        if connections:
            d.connections.update(connections)
        for k in ("name", "name_by_user", "model", "manufacturer", "disabled_by"):
            if kw.get(k) is not None:
                setattr(d, k, kw[k])
        if kw.get("labels") is not None:
            d.labels = set(kw["labels"])
        if via_device_id is not None:
            d.via_device_id = via_device_id
        elif via_device is not None:
            parent = self.async_get_device({via_device})
            d.via_device_id = parent.id if parent else None
        d.attrs.update(kw)
        return d

    def async_update_device(
        self,
        device_id: str,
        *,
        add_config_entry_id: Any = _UNDEFINED,
        add_config_subentry_id: Any = _UNDEFINED,
        area_id: Any = _UNDEFINED,
        configuration_url: Any = _UNDEFINED,
        disabled_by: Any = _UNDEFINED,
        entry_type: Any = _UNDEFINED,
        hw_version: Any = _UNDEFINED,
        labels: Any = _UNDEFINED,
        manufacturer: Any = _UNDEFINED,
        merge_connections: Any = _UNDEFINED,
        merge_identifiers: Any = _UNDEFINED,
        model: Any = _UNDEFINED,
        model_id: Any = _UNDEFINED,
        name_by_user: Any = _UNDEFINED,
        name: Any = _UNDEFINED,
        new_config_entry_id: Any = _UNDEFINED,
        new_config_subentry_id: Any = _UNDEFINED,
        new_connections: Any = _UNDEFINED,
        new_identifiers: Any = _UNDEFINED,
        remove_config_entry_id: Any = _UNDEFINED,
        remove_config_subentry_id: Any = _UNDEFINED,
        serial_number: Any = _UNDEFINED,
        sw_version: Any = _UNDEFINED,
        via_device_id: Any = _UNDEFINED,
    ) -> DeviceEntry | None:
        d = self.devices.get(device_id)
        if d is None:
            return None
        if area_id is not _UNDEFINED:
            d.area_id = area_id
        if disabled_by is not _UNDEFINED:
            d.disabled_by = disabled_by
        if labels is not _UNDEFINED:
            d.labels = set(labels)
        if manufacturer is not _UNDEFINED:
            d.manufacturer = manufacturer
        if model is not _UNDEFINED:
            d.model = model
        if name is not _UNDEFINED:
            d.name = name
        if name_by_user is not _UNDEFINED:
            d.name_by_user = name_by_user
        if via_device_id is not _UNDEFINED:
            d.via_device_id = via_device_id
        if new_connections is not _UNDEFINED:
            d.connections = set(new_connections)
        if merge_connections is not _UNDEFINED:
            d.connections.update(merge_connections)
        if new_identifiers is not _UNDEFINED:
            d.identifiers = set(new_identifiers)
        if merge_identifiers is not _UNDEFINED:
            d.identifiers.update(merge_identifiers)
        if add_config_entry_id is not _UNDEFINED:
            d._config_entries.add(add_config_entry_id)
            if d.config_entry_id is None:
                d.config_entry_id = add_config_entry_id
        if new_config_entry_id is not _UNDEFINED:
            d._config_entries.clear()
            d._config_entries.add(new_config_entry_id)
            d.config_entry_id = new_config_entry_id
        if remove_config_entry_id is not _UNDEFINED:
            d._config_entries.discard(remove_config_entry_id)
        for extra_k, extra_v in (
            ("configuration_url", configuration_url),
            ("entry_type", entry_type),
            ("hw_version", hw_version),
            ("model_id", model_id),
            ("serial_number", serial_number),
            ("sw_version", sw_version),
        ):
            if extra_v is not _UNDEFINED:
                d.attrs[extra_k] = extra_v
        return d

    def async_remove_device(self, device_id: str) -> None:
        d = self.devices.pop(device_id, None)
        if d is not None:
            self._deleted_devices[device_id] = d


def async_get(hass: Any) -> DeviceRegistry:
    return hass.data.setdefault("_device_registry", DeviceRegistry())
