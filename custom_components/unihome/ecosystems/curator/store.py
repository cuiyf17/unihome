"""Persistent storage for multi-ecosystem room mapping, preferences, and rollback snapshots."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import copy
import json
import logging
import time
from typing import Any
import uuid

from homeassistant.helpers.storage import Store

from ...const import DOMAIN

_LOG = logging.getLogger(__name__)

STORE_VERSION = 1
STORE_KEY = f"{DOMAIN}.ecosystem_curator"
DATA_KEY = f"{DOMAIN}.ecosystem_curator_store"
MAX_SNAPSHOTS = 20

_VALID_PREFIX_POLICIES = frozenset({"strip_for_hk_keep_for_voice", "keep", "strip"})


def _default_data() -> dict[str, Any]:
    return {
        "room_mapping": {},
        "prefs": {},
        "snapshots": [],
    }


def _normalize_room_entry(raw: Mapping[str, Any], area_id: str) -> dict[str, str]:
    ha_name = str(raw.get("ha_name") or area_id).strip()
    policy = str(raw.get("name_prefix_policy") or "strip_for_hk_keep_for_voice").strip()
    if policy not in _VALID_PREFIX_POLICIES:
        policy = "strip_for_hk_keep_for_voice"
    return {
        "ha_name": ha_name,
        "google_room": str(raw.get("google_room") or ha_name).strip() or ha_name,
        "homekit_room": str(raw.get("homekit_room") or ha_name).strip() or ha_name,
        "matter_room": str(raw.get("matter_room") or ha_name).strip() or ha_name,
        "name_prefix_policy": policy,
    }


def _normalize_store_data(raw: Any) -> dict[str, Any]:
    data = _default_data()
    if not isinstance(raw, Mapping):
        return data
    raw_rm = raw.get("room_mapping")
    if isinstance(raw_rm, Mapping):
        clean_rm: dict[str, dict[str, str]] = {}
        for aid, row in raw_rm.items():
            key = str(aid or "").strip()
            if key and isinstance(row, Mapping):
                clean_rm[key] = _normalize_room_entry(row, key)
        data["room_mapping"] = clean_rm
    raw_prefs = raw.get("prefs")
    if isinstance(raw_prefs, Mapping):
        data["prefs"] = copy.deepcopy(dict(raw_prefs))
    raw_snaps = raw.get("snapshots")
    if isinstance(raw_snaps, list):
        snaps: list[dict[str, Any]] = []
        for item in raw_snaps[-MAX_SNAPSHOTS:]:
            if isinstance(item, Mapping) and item.get("snapshot_id"):
                snaps.append(copy.deepcopy(dict(item)))
        data["snapshots"] = snaps
    return data


class CuratorStore:
    """Manage persistent room mapping, strategy preferences, and pre-apply snapshots."""

    def __init__(self, hass: Any) -> None:
        self._hass = hass
        self._store = Store(hass, STORE_VERSION, STORE_KEY, private=True)
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None
        self._last_saved_json: str | None = None

    @staticmethod
    def _serialize(data: Mapping[str, Any]) -> str:
        return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    async def _async_ensure_loaded_locked(self) -> dict[str, Any]:
        if self._data is None:
            raw = await self._store.async_load()
            self._data = _normalize_store_data(raw)
            if raw is not None:
                self._last_saved_json = self._serialize(self._data)
        return self._data

    async def async_load(self) -> dict[str, Any]:
        async with self._lock:
            return copy.deepcopy(await self._async_ensure_loaded_locked())

    async def _async_save_locked(self) -> None:
        if self._data is None:
            return
        serialized = self._serialize(self._data)
        if serialized == self._last_saved_json:
            return
        await self._store.async_save(self._data)
        self._last_saved_json = serialized

    async def async_get_room_mapping(self) -> dict[str, dict[str, str]]:
        data = await self.async_load()
        return data["room_mapping"]

    async def async_set_room_mapping(
        self,
        mapping: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, dict[str, str]]:
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            clean: dict[str, dict[str, str]] = {}
            for aid, row in mapping.items():
                key = str(aid or "").strip()
                if key and isinstance(row, Mapping):
                    clean[key] = _normalize_room_entry(row, key)
            self._data["room_mapping"] = clean
            await self._async_save_locked()
            return copy.deepcopy(clean)

    async def async_merge_room_mapping(
        self,
        mapping: Mapping[str, Mapping[str, Any]],
        *,
        scope: str = "all",
    ) -> dict[str, dict[str, str]]:
        """Update only the requested ecosystem room field(s) while preserving other ecosystems."""
        sc = str(scope or "all").strip().lower()
        if sc not in ("homekit", "google_assistant", "matter_bridge"):
            return await self.async_set_room_mapping(mapping)
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            rm = dict(self._data.get("room_mapping") or {})
            for aid, row in mapping.items():
                key = str(aid or "").strip()
                if not key or not isinstance(row, Mapping):
                    continue
                prev = dict(rm.get(key) or {})
                merged = dict(prev)
                if row.get("ha_name") or not merged.get("ha_name"):
                    merged["ha_name"] = row.get("ha_name") or prev.get("ha_name") or key
                if sc == "homekit":
                    if row.get("homekit_room"):
                        merged["homekit_room"] = row.get("homekit_room")
                    if row.get("name_prefix_policy"):
                        merged["name_prefix_policy"] = row.get("name_prefix_policy")
                    merged.setdefault("google_room", row.get("google_room") or merged["ha_name"])
                    merged.setdefault("matter_room", row.get("matter_room") or merged["ha_name"])
                elif sc == "google_assistant":
                    if row.get("google_room"):
                        merged["google_room"] = row.get("google_room")
                    merged.setdefault("homekit_room", row.get("homekit_room") or merged["ha_name"])
                    merged.setdefault("matter_room", row.get("matter_room") or merged["ha_name"])
                elif sc == "matter_bridge":
                    if row.get("matter_room"):
                        merged["matter_room"] = row.get("matter_room")
                    merged.setdefault("homekit_room", row.get("homekit_room") or merged["ha_name"])
                    merged.setdefault("google_room", row.get("google_room") or merged["ha_name"])
                rm[key] = _normalize_room_entry(merged, key)
            self._data["room_mapping"] = rm
            await self._async_save_locked()
            return copy.deepcopy(rm)

    async def async_upsert_room_entry(self, area_id: str, row: Mapping[str, Any]) -> dict[str, str]:
        """Insert or update a single *area_id* entry in persistent ``room_mapping``."""
        key = str(area_id or "").strip()
        if not key:
            raise ValueError("area_id is required")
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            rm = dict(self._data.get("room_mapping") or {})
            merged = dict(rm.get(key) or {})
            merged.update({k: v for k, v in row.items() if v is not None})
            entry = _normalize_room_entry(merged, key)
            rm[key] = entry
            self._data["room_mapping"] = rm
            await self._async_save_locked()
            return copy.deepcopy(entry)

    async def async_remove_room_entry(self, area_id: str) -> None:
        """Delete a single *area_id* entry from persistent ``room_mapping`` if present."""
        key = str(area_id or "").strip()
        if not key:
            return
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            rm = dict(self._data.get("room_mapping") or {})
            if key in rm:
                del rm[key]
                self._data["room_mapping"] = rm
                await self._async_save_locked()

    async def async_get_prefs(self) -> dict[str, Any]:
        data = await self.async_load()
        return data["prefs"]

    async def async_set_pref(self, key: str, value: Any) -> None:
        pkey = str(key or "").strip()
        if not pkey:
            return
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            cur = dict(self._data.get("prefs") or {})
            cur[pkey] = copy.deepcopy(value)
            self._data["prefs"] = cur
            await self._async_save_locked()

    async def async_set_target_prefs(self, target: str, prefs: Mapping[str, Any]) -> None:
        tkey = str(target or "").strip().lower()
        if not tkey:
            return
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            cur = dict(self._data.get("prefs") or {})
            cur[tkey] = copy.deepcopy(dict(prefs))
            self._data["prefs"] = cur
            await self._async_save_locked()

    async def async_save_snapshot(
        self,
        target: str,
        *,
        entry_id: str = "",
        mode: str = "",
        previous_data: Any = None,
        summary: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        snap = {
            "snapshot_id": f"{target}_{int(time.time())}_{uuid.uuid4().hex[:8]}",
            "created_at": int(time.time()),
            "target": str(target),
            "entry_id": str(entry_id or ""),
            "mode": str(mode or ""),
            "previous_data": copy.deepcopy(previous_data),
            "summary": copy.deepcopy(dict(summary)) if isinstance(summary, Mapping) else {},
        }
        async with self._lock:
            if self._data is None:
                self._data = _normalize_store_data(await self._store.async_load())
            snaps = list(self._data.get("snapshots") or [])
            snaps.append(snap)
            if len(snaps) > MAX_SNAPSHOTS:
                snaps = snaps[-MAX_SNAPSHOTS:]
            self._data["snapshots"] = snaps
            await self._async_save_locked()
        return copy.deepcopy(snap)

    async def async_list_snapshots(self, target: str | None = None) -> list[dict[str, Any]]:
        data = await self.async_load()
        snaps = list(data.get("snapshots") or [])
        tkey = str(target or "").strip().lower()
        out = [
            {k: v for k, v in item.items() if k != "previous_data"}
            for item in reversed(snaps)
            if not tkey or str(item.get("target") or "").lower() == tkey
        ]
        return out

    async def async_get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        sid = str(snapshot_id or "").strip()
        if not sid:
            return None
        data = await self.async_load()
        for item in reversed(data.get("snapshots") or ()):
            if item.get("snapshot_id") == sid:
                return copy.deepcopy(item)
        return None


def get_curator_store(hass: Any) -> CuratorStore:
    """Return shared :class:`CuratorStore` instance bound to *hass*."""
    if hass is None:
        return CuratorStore(None)
    data = getattr(hass, "data", None)
    if isinstance(data, dict):
        store = data.get(DATA_KEY)
        if isinstance(store, CuratorStore):
            return store
        store = CuratorStore(hass)
        data[DATA_KEY] = store
        return store
    return CuratorStore(hass)
