"""SmartCore OmniSwitchboard manager unifying HAP, Matter, Gemini, Drivers, and HA."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
import json
import logging
import math
import time
from typing import Any
import uuid

from homeassistant.core import Context, HomeAssistant, callback

from .._util import (
    accepts_kw,
    enum_str,
    get_entity_entry,
    iter_area_entries,
    iter_device_entries,
    run_blocking,
    update_entry_options,
)

_LOG = logging.getLogger(__name__)
_DRAIN_INTERVAL_S = 0.05
_DRAIN_IDLE_MAX_S = 0.25
_MAX_SELF_CONTEXTS = 2048
_PRUNE_SELF_CONTEXTS_AT = 64


def _get_native() -> Any:
    from ..native import get_native_core

    return get_native_core()


class SmartCoreOmniManager:
    """Owns the shared Rust ``OmniSwitchboard`` & coordinates HAP, Matter, and Gemini."""

    __slots__ = (
        "_bg_tasks",
        "_bus_unsubs",
        "_drain_pending",
        "_drain_running",
        "_drain_task",
        "_entity_meta",
        "_gemini",
        "_ha_started_unsub",
        "_ha_unsub",
        "_hap",
        "_internal_opt_snapshot",
        "_matter",
        "_mdns",
        "_native",
        "_self_ctx",
        "_started",
        "_stopped",
        "_switchboard",
        "_wakeup_fd",
        "hass",
        "rt",
    )

    def __init__(self, hass: HomeAssistant, rt: Any) -> None:
        self.hass = hass
        self.rt = rt
        self._native: Any = None
        self._switchboard: Any = None
        self._mdns: Any = None
        self._hap: Any = None
        self._matter: Any = None
        self._gemini: Any = None
        self._drain_task: asyncio.Task[Any] | None = None
        self._drain_running = False
        self._drain_pending = False
        self._wakeup_fd: int | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._ha_started_unsub: Any = None
        self._ha_unsub: Any = None
        self._bus_unsubs: list[Any] = []
        self._self_ctx: dict[str, float] = {}
        self._entity_meta: dict[str, dict[str, Any]] = {}
        self._internal_opt_snapshot: str | None = None
        self._started = False
        self._stopped = False

    def _ensure_rust_core(self) -> Any:
        if self._switchboard is None:
            nat = _get_native()
            self._native = nat
            self._switchboard = nat.OmniSwitchboard(1500)
            self._mdns = nat.MdnsAdvertiser(self._switchboard)
        return self._switchboard

    @property
    def switchboard(self) -> Any:
        return self._ensure_rust_core()

    @property
    def mdns(self) -> Any:
        self._ensure_rust_core()
        return self._mdns

    @property
    def hap(self) -> Any:
        if self._hap is None:
            from .smartcore_hap import SmartCoreHapManager

            self._hap = SmartCoreHapManager(self.hass, self)
        return self._hap

    @property
    def matter(self) -> Any:
        if self._matter is None:
            from .smartcore_matter import SmartCoreMatterManager

            self._matter = SmartCoreMatterManager(self.hass, self)
        return self._matter

    @property
    def gemini(self) -> Any:
        if self._gemini is None:
            from ..ai.gemini_home import SmartCoreGeminiManager

            self._gemini = SmartCoreGeminiManager(self.hass, self)
        return self._gemini

    def is_runtime_running(self) -> bool:
        if self._switchboard is None:
            return False
        return bool(self._switchboard.is_runtime_running())

    # ------------------------------------------------------------------ HA sync

    def _load_registries(self) -> tuple[dict[str, str], dict[str, str], Any]:
        area_names: dict[str, str] = {}
        dev_areas: dict[str, str] = {}
        ent_reg: Any = None
        try:
            from homeassistant.helpers import (
                area_registry as ar,
                device_registry as dr,
                entity_registry as er,
            )

            for area in iter_area_entries(ar.async_get(self.hass)):
                aid = str(getattr(area, "id", "") or "").strip()
                name = str(getattr(area, "name", "") or "").strip()
                if aid and name:
                    area_names[aid] = name
            for dev in iter_device_entries(dr.async_get(self.hass)):
                did_reg = str(getattr(dev, "id", "") or "").strip()
                aid = str(getattr(dev, "area_id", "") or "").strip()
                if did_reg and aid:
                    dev_areas[did_reg] = aid
            ent_reg = er.async_get(self.hass)
        except Exception:
            pass
        return area_names, dev_areas, ent_reg

    @staticmethod
    def _is_entry_filtered(entry: Any) -> bool:
        if entry is None:
            return False
        return bool(
            getattr(entry, "disabled_by", None) is not None
            or getattr(entry, "hidden_by", None) is not None
            or enum_str(getattr(entry, "entity_category", None)) in ("config", "diagnostic")
        )

    @staticmethod
    def _meta_from_sources(
        eid: str,
        attrs: Mapping[str, Any],
        entry: Any,
        area_names: Mapping[str, str],
        dev_areas: Mapping[str, str],
        unihome_did: str,
    ) -> dict[str, Any]:
        aid = str(getattr(entry, "area_id", "") or "").strip() if entry is not None else ""
        if not aid and entry is not None:
            dev_id = str(getattr(entry, "device_id", "") or "").strip()
            aid = dev_areas.get(dev_id, "")
        area_name = area_names.get(aid, "") or str(attrs.get("area_name") or "")
        raw_aliases = list(getattr(entry, "aliases", None) or ()) if entry is not None else []
        aliases = list(dict.fromkeys(str(a).strip() for a in raw_aliases if str(a).strip()))
        labels = (
            [str(x).strip() for x in (getattr(entry, "labels", None) or ()) if str(x).strip()]
            if entry is not None
            else []
        )
        platform = str(getattr(entry, "platform", "") or "").strip() if entry is not None else ""
        name = str(
            (getattr(entry, "name", None) if entry is not None else None)
            or attrs.get("friendly_name")
            or (getattr(entry, "original_name", None) if entry is not None else None)
            or eid
        ).strip()
        return {
            "did": unihome_did,
            "name": name,
            "room": area_name,
            "area_id": aid,
            "area_name": area_name,
            "aliases": aliases,
            "labels": labels,
            "platform": platform,
        }

    def build_entity_snapshots(self) -> list[dict[str, Any]]:
        """Collect all HA states enriched with live Room, Labels, Aliases, and UniHome DID."""
        states_mgr = getattr(self.hass, "states", None)
        if states_mgr is None:
            return []
        try:
            all_states = states_mgr.async_all()
        except Exception:
            return []

        area_names, dev_areas, ent_reg = self._load_registries()
        did_by_eid = self._unihome_did_map()

        snapshots: list[dict[str, Any]] = []
        new_meta: dict[str, dict[str, Any]] = {}
        now_ms = int(time.time() * 1000)
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "").strip()
            if not eid or "." not in eid:
                continue
            domain = eid.split(".", 1)[0].lower()
            attrs = dict(getattr(st, "attributes", None) or {})
            entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
            if self._is_entry_filtered(entry):
                continue
            meta = self._meta_from_sources(
                eid, attrs, entry, area_names, dev_areas, did_by_eid.get(eid, "")
            )
            new_meta[eid] = meta
            attrs_safe = _json_safe_dict(attrs)
            snapshots.append({
                "entity_id": eid,
                "did": meta["did"],
                "name": meta["name"],
                "room": meta["room"],
                "area_id": meta["area_id"],
                "area_name": meta["area_name"],
                "domain": domain,
                "aliases": list(meta["aliases"]),
                "labels": list(meta["labels"]),
                "platform": meta["platform"],
                "state": str(getattr(st, "state", "unknown") or "unknown"),
                "attributes": attrs_safe,
                "ranges": {},
                "fast_path": bool(meta["did"]),
                "updated_at_ms": now_ms,
                "revision": 0,
            })
        self._entity_meta = new_meta
        return snapshots

    def _unihome_did_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return mapping
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            for ent in objs.values():
                eid = getattr(ent, "entity_id", None)
                did = getattr(ent, "did", None)
                if isinstance(eid, str) and eid and did:
                    mapping[eid] = str(did)
            if mapping:
                return mapping
        hub = getattr(self.rt, "hub", None)
        if hasattr(mgr, "entity_rows") and hub is not None:
            for did in list(getattr(hub, "devices", {}) or ()):
                with suppress(Exception):
                    for row in mgr.entity_rows(did):
                        eid = row.get("entity_id")
                        if isinstance(eid, str) and eid:
                            mapping[eid] = str(did)
        return mapping

    def _push_snapshots_to_switchboard(
        self,
        sb: Any,
        snaps: list[dict[str, Any]],
        origin: str,
    ) -> None:
        if not snaps:
            return
        batch_fn = getattr(sb, "update_states_batch_py", None)
        if callable(batch_fn):
            batch_fn(snaps, origin)
            return
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            for s in snaps:
                one_fn(s, origin)
            return
        for s in snaps:
            sb.update_state_json(json.dumps(s, allow_nan=False), origin)

    def _push_snapshot_to_switchboard(self, sb: Any, snap: dict[str, Any], origin: str) -> None:
        one_fn = getattr(sb, "update_state_py", None)
        if callable(one_fn):
            one_fn(snap, origin)
            return
        sb.update_state_json(json.dumps(snap, allow_nan=False), origin)

    def sync_all_to_switchboard(
        self,
        origin: str = "ha",
        *,
        snapshots: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        sb = self._ensure_rust_core()
        snaps = self.build_entity_snapshots() if snapshots is None else snapshots
        self._push_snapshots_to_switchboard(sb, snaps, origin)
        return snaps

    # ------------------------------------------------------------ Start / Stop

    def _ensure_listeners(self) -> None:
        if self._started or self._stopped:
            return
        self._started = True
        self._ensure_rust_core()

        ha_bus = getattr(self.hass, "bus", None)
        listen = getattr(ha_bus, "async_listen", None)
        if callable(listen) and self._ha_unsub is None:
            self._ha_unsub = listen("state_changed", self._on_ha_state_changed)

        rt_bus = getattr(self.rt, "bus", None)
        if rt_bus is not None and not self._bus_unsubs:
            with suppress(Exception):
                from ..core import stack_adapter as sa

                prop_topic, *_ = sa.bus_topics()
                self._bus_unsubs.append(rt_bus.subscribe(prop_topic, self._on_unihome_prop))

        if self._wakeup_fd is None and self._drain_task is None:
            sb = self._ensure_rust_core()
            fd_fn = getattr(sb, "wakeup_fd", None)
            loop = getattr(self.hass, "loop", None)
            add_reader = getattr(loop, "add_reader", None)
            if callable(fd_fn) and callable(add_reader):
                with suppress(Exception):
                    fd = fd_fn()
                    if isinstance(fd, int) and fd >= 0:
                        add_reader(fd, self._on_switchboard_wakeup)
                        self._wakeup_fd = fd
                        self._on_switchboard_wakeup()
        if self._wakeup_fd is None and self._drain_task is None:
            coro = self._drain_loop()
            create_bg = getattr(self.hass, "async_create_background_task", None)
            if callable(create_bg):
                self._drain_task = create_bg(coro, name="unihome_smartcore_omni_drain")
            else:
                self._drain_task = asyncio.create_task(coro)

    def ensure_active(self) -> None:
        """Reactivate listeners and switchboard after an earlier stop."""
        self._stopped = False
        self._ensure_listeners()

    def start_enabled(self) -> None:
        """Start only SmartCore modules explicitly enabled in ``entry.options['smartcore']``."""
        opts = self.smartcore_options()
        hap_en = bool((opts.get("hap") or {}).get("enabled"))
        mat_en = bool((opts.get("matter") or {}).get("enabled"))
        gem_en = bool((opts.get("gemini") or {}).get("enabled"))
        if not (hap_en or mat_en or gem_en):
            return
        self._stopped = False
        self._ensure_listeners()
        snaps = self.sync_all_to_switchboard("ha")
        if hap_en:
            self._spawn_bg(self.hap.async_ensure_started(snapshots=snaps))
        if mat_en:
            self._spawn_bg(self.matter.async_ensure_started(snapshots=snaps))
        if gem_en:
            self._spawn_bg(self.gemini.async_start(sync_snapshots=False))
        if not getattr(self.hass, "is_running", True) and self._ha_started_unsub is None:
            ha_bus = getattr(self.hass, "bus", None)
            listen_once = getattr(ha_bus, "async_listen_once", None)
            if callable(listen_once):
                self._ha_started_unsub = listen_once("homeassistant_started", self._on_ha_started)

    @callback
    def _on_ha_started(self, _event: Any = None) -> None:
        self._ha_started_unsub = None
        if self._stopped:
            return
        self._spawn_bg(self._async_post_ha_start_refresh())

    async def _async_post_ha_start_refresh(self) -> None:
        if self._stopped:
            return
        snaps = self.sync_all_to_switchboard("ha")
        if self._hap is not None and self._hap._running:
            await self._hap.async_refresh_devices(snapshots=snaps)
        if self._matter is not None and self._matter._running:
            await self._matter.async_refresh_devices(snapshots=snaps)

    def update_module_options(self, section: str, patch: Mapping[str, Any]) -> None:
        """Persist a SmartCore section into ``entry.options['smartcore']`` without triggering reload loops."""
        sc = dict(self.smartcore_options())
        sec = dict(sc.get(section) or {})
        sec.update(patch)
        sc[section] = sec
        self._internal_opt_snapshot = json.dumps(sc, sort_keys=True, default=str)
        with suppress(Exception):
            update_entry_options(self.hass, self.rt.entry, smartcore=sc)

    async def async_apply_options(self) -> None:
        """Apply live ``entry.options['smartcore']`` enable/disable and config transitions."""
        opts = self.smartcore_options()
        if self._internal_opt_snapshot is not None:
            prev_sig = self._internal_opt_snapshot
            self._internal_opt_snapshot = None
            cur_sig = json.dumps(opts, sort_keys=True, default=str)
            if cur_sig == prev_sig:
                return
        hap_opt = opts.get("hap") if isinstance(opts.get("hap"), Mapping) else {}
        mat_opt = opts.get("matter") if isinstance(opts.get("matter"), Mapping) else {}
        gem_opt = opts.get("gemini") if isinstance(opts.get("gemini"), Mapping) else {}
        hap_en = bool(hap_opt.get("enabled"))
        mat_en = bool(mat_opt.get("enabled"))
        gem_en = bool(gem_opt.get("enabled"))

        if not (hap_en or mat_en or gem_en):
            if self._hap is not None:
                await self._hap._async_load_store()
                self._hap._config["enabled"] = False
                await self._hap._async_save_store()
            if self._matter is not None:
                await self._matter._async_load_store()
                self._matter._config["enabled"] = False
                await self._matter._async_save_store()
            if self._gemini is not None:
                await self._gemini._async_load_store()
                self._gemini._config["enabled"] = False
                await self._gemini._store.async_save(self._gemini._config)
            await self.async_stop()
            return

        self._stopped = False
        self._ensure_listeners()
        self.sync_all_to_switchboard("ha")

        if hap_en:
            hap_mgr = self.hap
            await hap_mgr._async_load_store()
            hap_patch: dict[str, Any] = {}
            if hap_opt.get("bridge_name"):
                hap_patch["bridge_name"] = str(hap_opt["bridge_name"]).strip()
            if hap_opt.get("port") is not None:
                hap_patch["port"] = int(hap_opt["port"])
            if hap_patch and isinstance(hap_mgr._config.get("active"), Mapping):
                active = dict(hap_mgr._config["active"])
                changed = any(active.get(k) != v for k, v in hap_patch.items())
                if changed:
                    active.update(hap_patch)
                    hap_mgr._config["active"] = active
                    hap_mgr._config["enabled"] = True
                    await hap_mgr._async_save_store()
                    await hap_mgr.async_start(active)
                else:
                    await hap_mgr.async_ensure_started()
            else:
                await hap_mgr.async_ensure_started()
        elif self._hap is not None:
            await self._hap._async_load_store()
            self._hap._config["enabled"] = False
            await self._hap._async_save_store()
            await self._hap.async_stop()

        if mat_en:
            mat_mgr = self.matter
            await mat_mgr._async_load_store()
            mat_overrides: dict[str, Any] = {}
            for k in ("listen_port", "node_label", "strip_global_ipv6"):
                if k in mat_opt and mat_opt[k] is not None:
                    mat_overrides[k] = mat_opt[k]
            changed = any(mat_mgr._config.get(k) != v for k, v in mat_overrides.items())
            if not mat_mgr._running or changed:
                await mat_mgr.async_start(mat_overrides or None)
        elif self._matter is not None:
            await self._matter._async_load_store()
            self._matter._config["enabled"] = False
            await self._matter._async_save_store()
            await self._matter.async_stop()

        if gem_en:
            gem_mgr = self.gemini
            await gem_mgr._async_load_store()
            for k in ("protocol", "base_url", "model", "local_fast_intent"):
                if k in gem_opt and gem_opt[k] is not None:
                    gem_mgr._config[k] = gem_opt[k]
            gem_mgr._config["enabled"] = True
            await gem_mgr._async_save_store()
            if gem_mgr._engine is not None:
                gem_mgr._engine.update_config_json(json.dumps(gem_mgr._config))
            if not gem_mgr._running:
                await gem_mgr.async_start()
            else:
                await gem_mgr.async_sync_graph()
        elif self._gemini is not None:
            await self._gemini._async_load_store()
            self._gemini._config["enabled"] = False
            await self._gemini._async_save_store()
            await self._gemini.async_stop()

    def _spawn_bg(self, coro: Any) -> None:
        if self._stopped:
            coro.close()
            return
        create_bg = getattr(self.hass, "async_create_background_task", None)
        if callable(create_bg):
            task = create_bg(coro, name="unihome_smartcore_init")
        elif callable(create_t := getattr(self.hass, "async_create_task", None)):
            task = create_t(coro)
        else:
            task = asyncio.create_task(coro)
        if isinstance(task, asyncio.Task):
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)

    def smartcore_options(self) -> dict[str, Any]:
        opts = getattr(self.rt, "options", None)
        if callable(getattr(self.rt, "option", None)):
            raw = self.rt.option("smartcore")
        elif isinstance(opts, Mapping):
            raw = opts.get("smartcore")
        else:
            raw = None
        return dict(raw) if isinstance(raw, Mapping) else {}

    def _prune_self_ctx(self, now: float) -> None:
        if len(self._self_ctx) >= _PRUNE_SELF_CONTEXTS_AT:
            self._self_ctx = {k: v for k, v in self._self_ctx.items() if v >= now}

    @callback
    def _on_ha_state_changed(self, event: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        ctx = getattr(event, "context", None)
        ctx_id = str(getattr(ctx, "id", "") or "")
        now = time.monotonic()
        self._prune_self_ctx(now)
        if ctx_id and ctx_id in self._self_ctx:
            if self._self_ctx[ctx_id] >= now:
                return
            self._self_ctx.pop(ctx_id, None)
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid:
            return
        new_st = data.get("new_state")
        if new_st is None:
            self._entity_meta.pop(eid, None)
            with suppress(Exception):
                self._switchboard.remove_device(eid)
            return

        ent_reg: Any = None
        entry: Any = None
        with suppress(Exception):
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(self.hass)
            entry = get_entity_entry(ent_reg, eid)
        if self._is_entry_filtered(entry):
            if self._entity_meta.pop(eid, None) is not None:
                with suppress(Exception):
                    self._switchboard.remove_device(eid)
            return

        attrs = _json_safe_dict(dict(getattr(new_st, "attributes", None) or {}))
        meta = self._entity_meta.get(eid)
        if meta is None:
            area_names, dev_areas, _ = self._load_registries()
            unihome_did = self._unihome_did_map().get(eid, "")
            meta = self._meta_from_sources(eid, attrs, entry, area_names, dev_areas, unihome_did)
            self._entity_meta[eid] = meta

        snap = {
            "entity_id": eid,
            "did": meta["did"],
            "name": meta["name"] or str(attrs.get("friendly_name") or eid),
            "room": meta["room"] or str(attrs.get("area_name") or ""),
            "area_id": meta["area_id"],
            "area_name": meta["area_name"] or str(attrs.get("area_name") or ""),
            "domain": eid.split(".", 1)[0].lower(),
            "aliases": list(meta["aliases"]),
            "labels": list(meta["labels"]),
            "platform": meta["platform"],
            "state": str(getattr(new_st, "state", "unknown") or "unknown"),
            "attributes": attrs,
            "ranges": {},
            "fast_path": bool(meta["did"]),
            "updated_at_ms": int(time.time() * 1000),
            "revision": 0,
        }
        self._push_snapshot_to_switchboard(self._switchboard, snap, "ha")

    def _on_unihome_prop(self, msg: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        msg_key = getattr(msg, "key", None)
        did = str(
            getattr(msg_key, "did", None)
            or getattr(msg, "did", None)
            or (msg.get("did") if isinstance(msg, Mapping) else "")
            or ""
        )
        if not did:
            return
        mgr = getattr(self.rt, "manager", None)
        if mgr is None:
            return
        with suppress(Exception):
            eids: list[str] = []
            objs = getattr(mgr, "objects", None)
            if isinstance(objs, Mapping) and objs:
                for ent in objs.values():
                    if getattr(ent, "did", None) == did:
                        eid = getattr(ent, "entity_id", None)
                        if isinstance(eid, str) and eid:
                            eids.append(eid)
            if not eids and hasattr(mgr, "entity_rows"):
                for row in mgr.entity_rows(did):
                    eid = row.get("entity_id")
                    if isinstance(eid, str) and eid:
                        eids.append(eid)
            if not eids:
                return
            snaps: list[dict[str, Any]] = []
            now_ms = int(time.time() * 1000)
            for eid in eids:
                st = self.hass.states.get(eid)
                if st is not None:
                    attrs = _json_safe_dict(dict(getattr(st, "attributes", None) or {}))
                    meta = self._entity_meta.get(eid) or {}
                    snaps.append({
                        "entity_id": eid,
                        "did": did,
                        "name": meta.get("name") or str(getattr(st, "name", None) or attrs.get("friendly_name") or eid),
                        "room": meta.get("room") or str(attrs.get("area_name") or ""),
                        "area_id": meta.get("area_id", ""),
                        "area_name": meta.get("area_name") or str(attrs.get("area_name") or ""),
                        "domain": eid.split(".", 1)[0].lower(),
                        "aliases": list(meta.get("aliases") or ()),
                        "labels": list(meta.get("labels") or ()),
                        "platform": meta.get("platform", ""),
                        "state": str(getattr(st, "state", "unknown") or "unknown"),
                        "attributes": attrs,
                        "ranges": {},
                        "fast_path": True,
                        "updated_at_ms": now_ms,
                        "revision": 0,
                    })
            self._push_snapshots_to_switchboard(self._switchboard, snaps, "driver")

    @callback
    def _on_switchboard_wakeup(self) -> None:
        if self._stopped or self._switchboard is None:
            return
        drain_w = getattr(self._switchboard, "drain_wakeup", None)
        if callable(drain_w):
            with suppress(Exception):
                drain_w()
        if self._drain_running:
            self._drain_pending = True
            return
        self._spawn_bg(self._drain_until_empty())

    async def _drain_once(self) -> bool:
        sb = self._switchboard
        if self._stopped or sb is None:
            return False
        cmds: Any = None
        with suppress(Exception):
            drain_py = getattr(sb, "drain_driver_commands_py", None)
            if callable(drain_py):
                cmds = drain_py(128)
            else:
                raw = sb.drain_driver_commands_json(128)
                if raw and raw != "[]":
                    cmds = json.loads(raw)
        if not cmds:
            return False
        for cmd in cmds:
            await self._execute_outbound_command(cmd)
        return True

    async def _drain_until_empty(self) -> None:
        self._drain_running = True
        try:
            while not self._stopped and self._switchboard is not None:
                self._drain_pending = False
                if not await self._drain_once() and not self._drain_pending:
                    break
        finally:
            self._drain_running = False

    async def _drain_loop(self) -> None:
        idle_sleep = _DRAIN_INTERVAL_S
        while not self._stopped:
            if await self._drain_once():
                idle_sleep = _DRAIN_INTERVAL_S
            else:
                await asyncio.sleep(idle_sleep)
                idle_sleep = min(_DRAIN_IDLE_MAX_S, idle_sleep * 1.5)

    async def _try_hub_fast_path(
        self,
        did: str,
        eid: str,
        service: str,
        params: Mapping[str, Any],
    ) -> bool:
        """Dispatch directly through UniHome's in-memory Hub when verified in ``mgr.descs``."""
        if not did:
            return False
        hub = getattr(self.rt, "hub", None)
        mgr = getattr(self.rt, "manager", None)
        if hub is None or mgr is None or not callable(getattr(hub, "set_props", None)):
            return False
        desc: Any = None
        ent_obj: Any = None
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, Mapping) and objs:
            ent_obj = next(
                (
                    e
                    for e in objs.values()
                    if getattr(e, "did", None) == did and getattr(e, "entity_id", None) == eid
                ),
                None,
            )
            if ent_obj is not None:
                desc = getattr(ent_obj, "desc", None)
        if desc is None and hasattr(mgr, "entity_rows"):
            try:
                rows = mgr.entity_rows(did)
            except Exception:
                return False
            matched = next((r for r in rows if r.get("entity_id") == eid), None)
            if matched is None:
                return False
            descs = (getattr(mgr, "descs", None) or {}).get(did, ())
            desc = next((d for d in descs if getattr(d, "key", None) == matched.get("key")), None)
        if desc is None:
            return False
        if ent_obj is None and isinstance(objs, Mapping):
            ent_obj = objs.get(f"{did}_{getattr(desc, 'key', '')}")
        props = getattr(desc, "props", None) or {}
        svc = service.lower()
        ref: Any = None
        val: Any = None
        if svc in ("turn_on", "turn_off"):
            if params:
                return False
            ref = props.get("on")
            if ref is None:
                return False
            inverted = bool(getattr(ent_obj, "_invert", False)) or bool(
                (getattr(desc, "options", None) or {}).get("invert", False)
            )
            val = (svc == "turn_off") if inverted else (svc == "turn_on")
        elif svc == "set_temperature":
            if "temperature" not in params or len(params) != 1:
                return False
            raw_t = params["temperature"]
            if isinstance(raw_t, bool) or not isinstance(raw_t, (int, float)) or not math.isfinite(raw_t):
                return False
            ref = props.get("target_temperature") or props.get("temperature")
            if ref is None:
                return False
            val = raw_t
        else:
            return False

        siid = getattr(ref, "siid", None)
        piid = getattr(ref, "piid", None)
        if (
            isinstance(siid, bool)
            or isinstance(piid, bool)
            or not isinstance(siid, int)
            or not isinstance(piid, int)
            or siid <= 0
            or piid <= 0
        ):
            return False
        spec_fn = getattr(hub, "spec_for", None)
        spec = spec_fn(did) if callable(spec_fn) else None
        if spec is not None and callable(getattr(spec, "prop", None)):
            prop = spec.prop(siid, piid)
            if prop is not None:
                fmt = str(getattr(prop, "format", None) or getattr(prop, "fmt", "") or "").lower()
                if svc in ("turn_on", "turn_off") and fmt and fmt != "bool":
                    return False
                if svc == "set_temperature" and fmt in ("bool", "string"):
                    return False
        try:
            await hub.set_props(did, {(siid, piid): val})
            return True
        except Exception:
            return False

    async def _execute_outbound_command(self, cmd: Mapping[str, Any]) -> None:
        eid = str(cmd.get("entity_id") or "").strip()
        did = str(cmd.get("did") or "").strip()
        domain = str(cmd.get("domain") or (eid.split(".", 1)[0] if "." in eid else "")).strip().lower()
        service = str(cmd.get("service") or "").strip()
        params = dict(cmd.get("params") or {}) if isinstance(cmd.get("params"), Mapping) else {}
        if not eid or not domain or not service:
            return

        if await self._try_hub_fast_path(did, eid, service, params):
            return

        ctx_id = f"sc_{uuid.uuid4().hex[:20]}"
        now_m = time.monotonic()
        if len(self._self_ctx) >= _MAX_SELF_CONTEXTS:
            self._self_ctx = {k: v for k, v in self._self_ctx.items() if v >= now_m}
        self._self_ctx[ctx_id] = now_m + 2.5

        svc_data = {"entity_id": eid, **params}
        svcs = getattr(self.hass, "services", None)
        if svcs is not None and hasattr(svcs, "async_call"):
            with suppress(Exception):
                await svcs.async_call(
                    domain,
                    service,
                    svc_data,
                    blocking=False,
                    context=Context(id=ctx_id),
                )

    def dispatch_command(
        self,
        entity_id: str,
        service: str,
        params: Mapping[str, Any] | None = None,
        *,
        origin: str = "ha",
    ) -> dict[str, Any]:
        self._ensure_listeners()
        payload = {
            "id": 0,
            "entity_id": entity_id,
            "did": "",
            "domain": entity_id.split(".", 1)[0] if "." in entity_id else "",
            "service": service,
            "params": dict(params or {}),
            "origin": origin,
            "context_id": f"sc_{uuid.uuid4().hex[:12]}",
            "fast_path": False,
            "ts_ms": int(time.time() * 1000),
        }
        res_raw = self._switchboard.dispatch_command_json(json.dumps(payload, allow_nan=False))
        return dict(json.loads(res_raw))

    async def async_stop(self) -> None:
        if self._stopped and self._switchboard is None and not self._started:
            return
        self._stopped = True
        self._started = False
        if self._ha_started_unsub is not None:
            with suppress(Exception):
                self._ha_started_unsub()
            self._ha_started_unsub = None
        if self._ha_unsub is not None:
            with suppress(Exception):
                self._ha_unsub()
            self._ha_unsub = None
        for u in self._bus_unsubs:
            with suppress(Exception):
                u()
        self._bus_unsubs.clear()
        wfd, self._wakeup_fd = self._wakeup_fd, None
        if wfd is not None:
            rem_reader = getattr(getattr(self.hass, "loop", None), "remove_reader", None)
            if callable(rem_reader):
                with suppress(Exception):
                    rem_reader(wfd)
        task, self._drain_task = self._drain_task, None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        bg_tasks = list(self._bg_tasks)
        self._bg_tasks.clear()
        for bg in bg_tasks:
            if not bg.done():
                bg.cancel()
        for bg in bg_tasks:
            with suppress(asyncio.CancelledError, Exception):
                await bg
        if self._hap is not None:
            with suppress(Exception):
                await self._hap.async_stop()
        if self._matter is not None:
            with suppress(Exception):
                await self._matter.async_stop()
        if self._gemini is not None:
            with suppress(Exception):
                await self._gemini.async_stop()
        mdns, self._mdns = self._mdns, None
        if mdns is not None:
            with suppress(Exception):
                await run_blocking(self.hass, mdns.stop)
        sb, self._switchboard = self._switchboard, None
        self._native = None
        self._entity_meta.clear()
        if sb is not None:
            with suppress(Exception):
                await run_blocking(self.hass, sb.shutdown)

    @staticmethod
    def _module_status(mod: Any, *, include_qr: bool) -> dict[str, Any]:
        if mod is None:
            return {"enabled": False, "running": False}
        fn = mod.status
        if include_qr:
            return dict(fn())
        if accepts_kw(fn, "include_qr"):
            return dict(fn(include_qr=False))
        res = dict(fn())
        for key in ("setup_uri", "setup_qr_svg", "qr_code", "qr_svg"):
            res.pop(key, None)
        return res

    def status(self, *, include_qr: bool = True) -> dict[str, Any]:
        sb_metrics = (
            dict(self._switchboard.metrics())
            if self._switchboard is not None
            else {
                "total_devices": 0,
                "fast_path_devices": 0,
                "total_commands": 0,
                "fast_path_commands": 0,
                "ha_fallback_commands": 0,
                "echo_suppressed": 0,
                "runtime_running": False,
            }
        )
        return {
            "runtime_running": self.is_runtime_running(),
            "switchboard": sb_metrics,
            "hap": self._module_status(self._hap, include_qr=include_qr),
            "matter": self._module_status(self._matter, include_qr=include_qr),
            "gemini": (
                self._gemini.status()
                if self._gemini is not None
                else {"enabled": False, "running": False}
            ),
        }


def _is_json_safe_scalar(val: Any) -> bool:
    if isinstance(val, float):
        return math.isfinite(val)
    return isinstance(val, (str, int, bool)) or val is None


def _json_safe_dict(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if str(k) in ("entity_picture", "icon", "access_token"):
            continue
        if _is_json_safe_scalar(v):
            out[str(k)] = v
        elif isinstance(v, (list, tuple)):
            out[str(k)] = [x for x in v if _is_json_safe_scalar(x)][:16]
    return out


__all__ = ["SmartCoreOmniManager"]
