from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AreaEntry:
    id: str
    name: str
    floor_id: str | None = None
    aliases: set[str] = field(default_factory=set)
    icon: str | None = None


@dataclass
class AreaRegistry:
    areas: dict = field(default_factory=dict)

    def async_get_area(self, area_id: str) -> AreaEntry | None:
        return self.areas.get(area_id)

    def async_get_area_by_name(self, name: str) -> AreaEntry | None:
        low = str(name or "").strip().lower()
        for a in self.areas.values():
            if str(getattr(a, "name", "") or "").strip().lower() == low:
                return a
        return None

    def async_get_or_create(self, name: str) -> AreaEntry:
        existing = self.async_get_area_by_name(name)
        if existing is not None:
            return existing
        base = name.lower().replace(" ", "_")
        aid = base
        idx = 2
        while aid in self.areas:
            aid = f"{base}_{idx}"
            idx += 1
        a = AreaEntry(id=aid, name=name)
        self.areas[a.id] = a
        return a

    def async_create(
        self,
        name: str,
        *,
        aliases: set[str] | None = None,
        floor_id: str | None = None,
        icon: str | None = None,
        **_kw: Any,
    ) -> AreaEntry:
        if self.async_get_area_by_name(name) is not None:
            raise ValueError(f"Area {name!r} already exists")
        entry = self.async_get_or_create(name)
        if aliases is not None:
            entry.aliases = set(aliases)
        if floor_id is not None:
            entry.floor_id = floor_id
        if icon is not None:
            entry.icon = icon
        return entry

    def async_update(
        self,
        area_id: str,
        *,
        name: str | None = None,
        aliases: set[str] | None = None,
        floor_id: str | None = None,
        icon: str | None = None,
        **_kw: Any,
    ) -> AreaEntry:
        entry = self.areas[area_id]
        if name is not None:
            other = self.async_get_area_by_name(name)
            if other is not None and other.id != area_id:
                raise ValueError(f"Area {name!r} already exists")
            entry.name = name
        if aliases is not None:
            entry.aliases = set(aliases)
        if floor_id is not None:
            entry.floor_id = floor_id
        if icon is not None:
            entry.icon = icon
        return entry

    def async_delete(self, area_id: str) -> None:
        del self.areas[area_id]


def async_get(hass: Any) -> AreaRegistry:
    return hass.data.setdefault("_area_registry", AreaRegistry())
