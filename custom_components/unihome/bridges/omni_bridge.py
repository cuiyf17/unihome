"""SmartCore OmniSwitchboard manager unifying HAP, Matter, Gemini, Drivers, and HA."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from contextlib import suppress
import json
import logging
import socket
import time
from typing import Any
import uuid

from homeassistant.core import Context, HomeAssistant, callback

from .._util import enum_str, get_entity_entry, iter_area_entries, iter_device_entries
from .hap_storage import extract_ha_assistant_metadata

_LOG = logging.getLogger(__name__)
_DRAIN_INTERVAL_S = 0.05
_MAX_SELF_CONTEXTS = 2048


def _get_native() -> Any:
    from ..native import get_native_core

    return get_native_core()


def _detect_local_ips() -> tuple[list[str], list[str]]:
    ipv4s: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            ipv4s.append(ip)
    except OSError:
        pass
    if not ipv4s:
        ipv4s.append("127.0.0.1")
    return ipv4s, []


class SmartCoreOmniManager:
    """Owns the shared Rust ``OmniSwitchboard`` & coordinates HAP, Matter, and Gemini."""

    __slots__ = (
        "_bus_unsubs",
        "_drain_task",
        "_gemini",
        "_ha_unsub",
        "_hap",
        "_lock",
        "_matter",
        "_mdns",
        "_native",
        "_self_ctx",
        "_stagger",
        "_started",
        "_stopped",
        "_switchboard",
        "_wake_ev",
        "hass",
        "rt",
    )

    def __init__(self, hass: HomeAssistant, rt: Any) -> None:
        self.hass = hass
        self.rt = rt
        self._native: Any = None
        self._switchboard: Any = None
        self._stagger: Any = None
        self._mdns: Any = None
        self._hap: Any = None
        self._matter: Any = None
        self._gemini: Any = None
        self._drain_task: asyncio.Task[Any] | None = None
        self._ha_unsub: Any = None
        self._bus_unsubs: list[Any] = []
        self._self_ctx: dict[str, float] = {}
        self._lock: asyncio.Lock | None = None
        self._wake_ev: asyncio.Event | None = None
        self._started = False
        self._stopped = False

    def _ensure_rust_core(self) -> Any:
        if self._switchboard is None:
            nat = _get_native()
            self._native = nat
            self._switchboard = nat.OmniSwitchboard(1500)
            self._stagger = nat.BatchStaggerQueue()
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

    def build_entity_snapshots(self) -> list[dict[str, Any]]:
        """Collect all HA states enriched with Room, Aliases, and UniHome Fast-Path DID."""
        states_mgr = getattr(self.hass, "states", None)
        if states_mgr is None:
            return []
        try:
            all_states = states_mgr.async_all()
        except Exception:
            return []

        area_names: dict[str, str] = {}
        dev_areas: dict[str, str] = {}
        ent_reg: Any = None
        dev_reg: Any = None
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
            dev_reg = dr.async_get(self.hass)
            for dev in iter_device_entries(dev_reg):
                did_reg = str(getattr(dev, "id", "") or "").strip()
                aid = str(getattr(dev, "area_id", "") or "").strip()
                if did_reg and aid:
                    dev_areas[did_reg] = aid
            ent_reg = er.async_get(self.hass)
        except Exception:
            pass

        disk_meta = extract_ha_assistant_metadata(self.hass)
        disk_entities = disk_meta.get("entities") or {}
        disk_areas = disk_meta.get("areas") or {}
        for k, v in disk_areas.items():
            area_names.setdefault(k, v)

        did_by_eid = self._unihome_did_map()

        snapshots: list[dict[str, Any]] = []
        now_ms = int(time.time() * 1000)
        for st in all_states:
            eid = str(getattr(st, "entity_id", "") or "").strip()
            if not eid or "." not in eid:
                continue
            domain = eid.split(".", 1)[0].lower()
            attrs = dict(getattr(st, "attributes", None) or {})
            entry = get_entity_entry(ent_reg, eid) if ent_reg is not None else None
            if entry is not None:
                if (
                    getattr(entry, "disabled_by", None) is not None
                    or getattr(entry, "hidden_by", None) is not None
                    or enum_str(getattr(entry, "entity_category", None)) in ("config", "diagnostic")
                ):
                    continue
            aid = str(getattr(entry, "area_id", "") or "").strip() if entry is not None else ""
            if not aid and entry is not None:
                dev_id = str(getattr(entry, "device_id", "") or "").strip()
                aid = dev_areas.get(dev_id, "")
            disk_row = disk_entities.get(eid) or {}
            room = area_names.get(aid, "") or str(attrs.get("area_name") or disk_row.get("area_name") or "")
            raw_aliases = (
                list(getattr(entry, "aliases", None) or ()) if entry is not None else []
            ) + list(disk_row.get("aliases") or ())
            aliases = list(dict.fromkeys(str(a).strip() for a in raw_aliases if str(a).strip()))
            unihome_did = did_by_eid.get(eid, "")
            name = str(
                (getattr(entry, "name", None) if entry is not None else None)
                or attrs.get("friendly_name")
                or disk_row.get("name")
                or eid
            ).strip()
            attrs_safe = _json_safe_dict(attrs)
            snapshots.append({
                "entity_id": eid,
                "did": unihome_did,
                "name": name,
                "room": room,
                "domain": domain,
                "aliases": aliases,
                "state": str(getattr(st, "state", "unknown") or "unknown"),
                "attributes": attrs_safe,
                "ranges": {},
                "fast_path": bool(unihome_did),
                "updated_at_ms": now_ms,
                "revision": 0,
            })
        return snapshots

    def _unihome_did_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        mgr = getattr(self.rt, "manager", None)
        hub = getattr(self.rt, "hub", None)
        if mgr is not None and hasattr(mgr, "entity_rows") and hub is not None:
            for did in list(getattr(hub, "devices", {}) or ()):
                with suppress(Exception):
                    for row in mgr.entity_rows(did):
                        eid = row.get("entity_id")
                        if isinstance(eid, str) and eid:
                            mapping[eid] = str(did)
        return mapping

    def sync_all_to_switchboard(self, origin: str = "ha") -> list[dict[str, Any]]:
        sb = self._ensure_rust_core()
        snaps = self.build_entity_snapshots()
        for s in snaps:
            sb.update_state_json(json.dumps(s), origin)
        return snaps

    # ------------------------------------------------------------ Start / Stop

    def _ensure_listeners(self) -> None:
        if self._started or self._stopped:
            return
        self._started = True
        self._ensure_rust_core()
        if self._wake_ev is None:
            self._wake_ev = asyncio.Event()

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

        if self._drain_task is None:
            coro = self._drain_loop()
            create_bg = getattr(self.hass, "async_create_background_task", None)
            if callable(create_bg):
                self._drain_task = create_bg(coro, name="unihome_smartcore_omni_drain")
            else:
                self._drain_task = asyncio.create_task(coro)

    def start_enabled(self) -> None:
        """Start only SmartCore modules explicitly enabled in ``entry.options['smartcore']``."""
        if self._stopped:
            return
        opts = self.smartcore_options()
        hap_en = bool((opts.get("hap") or {}).get("enabled"))
        mat_en = bool((opts.get("matter") or {}).get("enabled"))
        gem_en = bool((opts.get("gemini") or {}).get("enabled"))
        if not (hap_en or mat_en or gem_en):
            return
        self._ensure_listeners()
        self.sync_all_to_switchboard("ha")
        if hap_en:
            self._spawn_bg(self.hap.async_ensure_started())
        if mat_en:
            self._spawn_bg(self.matter.async_ensure_started())
        if gem_en:
            self._spawn_bg(self.gemini.async_start())

    def _spawn_bg(self, coro: Any) -> None:
        if self._stopped:
            coro.close()
            return
        create_bg = getattr(self.hass, "async_create_background_task", None)
        if callable(create_bg):
            create_bg(coro, name="unihome_smartcore_init")
        elif callable(create_t := getattr(self.hass, "async_create_task", None)):
            create_t(coro)
        else:
            asyncio.create_task(coro)

    def smartcore_options(self) -> dict[str, Any]:
        opts = getattr(self.rt, "options", None)
        if callable(getattr(self.rt, "option", None)):
            raw = self.rt.option("smartcore")
        elif isinstance(opts, Mapping):
            raw = opts.get("smartcore")
        else:
            raw = None
        return dict(raw) if isinstance(raw, Mapping) else {}

    @callback
    def _on_ha_state_changed(self, event: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        ctx = getattr(event, "context", None)
        ctx_id = str(getattr(ctx, "id", "") or "")
        now = time.monotonic()
        if ctx_id and ctx_id in self._self_ctx:
            if self._self_ctx[ctx_id] >= now:
                return
            self._self_ctx.pop(ctx_id, None)
        data = getattr(event, "data", None) or {}
        eid = str(data.get("entity_id") or "").strip()
        new_st = data.get("new_state")
        if not eid or new_st is None:
            return
        attrs = _json_safe_dict(dict(getattr(new_st, "attributes", None) or {}))
        existing_raw = self._switchboard.get_device_json(eid)
        if existing_raw:
            try:
                snap = json.loads(existing_raw)
                snap["state"] = str(getattr(new_st, "state", "unknown") or "unknown")
                snap["attributes"] = attrs
                snap["updated_at_ms"] = int(time.time() * 1000)
                self._switchboard.update_state_json(json.dumps(snap), "ha")
                return
            except Exception:
                pass
        snap = {
            "entity_id": eid,
            "did": "",
            "name": str(attrs.get("friendly_name") or eid),
            "room": str(attrs.get("area_name") or ""),
            "domain": eid.split(".", 1)[0].lower(),
            "aliases": [],
            "state": str(getattr(new_st, "state", "unknown") or "unknown"),
            "attributes": attrs,
            "ranges": {},
            "fast_path": False,
            "updated_at_ms": int(time.time() * 1000),
            "revision": 0,
        }
        self._switchboard.update_state_json(json.dumps(snap), "ha")

    def _on_unihome_prop(self, msg: Any) -> None:
        if self._stopped or self._switchboard is None:
            return
        did = str(getattr(msg, "did", None) or (msg.get("did") if isinstance(msg, Mapping) else "") or "")
        if not did:
            return
        mgr = getattr(self.rt, "manager", None)
        if mgr is None or not hasattr(mgr, "entity_rows"):
            return
        with suppress(Exception):
            for row in mgr.entity_rows(did):
                eid = row.get("entity_id")
                if not isinstance(eid, str) or not eid:
                    continue
                st = self.hass.states.get(eid)
                if st is not None:
                    snap = {
                        "entity_id": eid,
                        "did": did,
                        "name": str(getattr(st, "name", None) or eid),
                        "room": "",
                        "domain": eid.split(".", 1)[0].lower(),
                        "aliases": [],
                        "state": str(getattr(st, "state", "unknown") or "unknown"),
                        "attributes": _json_safe_dict(dict(getattr(st, "attributes", None) or {})),
                        "ranges": {},
                        "fast_path": True,
                        "updated_at_ms": int(time.time() * 1000),
                        "revision": 0,
                    }
                    self._switchboard.update_state_json(json.dumps(snap), "driver")

    async def _drain_loop(self) -> None:
        while not self._stopped:
            if self._switchboard is not None:
                with suppress(Exception):
                    raw = self._switchboard.drain_driver_commands_json(128)
                    cmds = json.loads(raw) if raw else []
                    for cmd in cmds:
                        await self._execute_outbound_command(cmd)
            await asyncio.sleep(_DRAIN_INTERVAL_S)

    async def _try_hub_fast_path(
        self,
        did: str,
        eid: str,
        domain: str,
        service: str,
        params: Mapping[str, Any],
    ) -> bool:
        """Dispatch directly through UniHome's in-memory Hub when entity maps to a local DID."""
        if not did:
            return False
        hub = getattr(self.rt, "hub", None)
        mgr = getattr(self.rt, "manager", None)
        if hub is None or mgr is None or not callable(getattr(hub, "set_props", None)):
            return False
        try:
            rows = mgr.entity_rows(did)
        except Exception:
            return False
        matched = next((r for r in rows if r.get("entity_id") == eid), None)
        if matched is None:
            return False
        siid = matched.get("siid")
        piid = matched.get("piid")
        if not isinstance(siid, int) or not isinstance(piid, int) or siid <= 0 or piid <= 0:
            return False
        svc = service.lower()
        val: Any = None
        if svc == "turn_on":
            val = True
        elif svc == "turn_off":
            val = False
        elif svc == "set_temperature" and "temperature" in params:
            val = params["temperature"]
        else:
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

        if await self._try_hub_fast_path(did, eid, domain, service, params):
            return

        ctx_id = f"sc_{uuid.uuid4().hex[:20]}"
        if len(self._self_ctx) > _MAX_SELF_CONTEXTS:
            now_m = time.monotonic()
            self._self_ctx = {k: v for k, v in self._self_ctx.items() if v >= now_m}
        self._self_ctx[ctx_id] = time.monotonic() + 2.5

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
        res_raw = self._switchboard.dispatch_command_json(json.dumps(payload))
        return dict(json.loads(res_raw))

    async def async_lan_discover(
        self,
        *,
        protocols: Iterable[str] | None = None,
        timeout_ms: int = 1200,
    ) -> list[dict[str, Any]]:
        self._ensure_rust_core()
        eng = self._native.LanDiscoveryEngine(self._switchboard)
        cfg: dict[str, Any] = {"broadcast_ip": "255.255.255.255", "timeout_ms": int(timeout_ms)}
        if protocols is not None:
            cfg["protocols"] = list(protocols)

        def _run() -> list[dict[str, Any]]:
            raw = eng.scan_json(json.dumps(cfg))
            out = json.loads(raw)
            return out if isinstance(out, list) else []

        exec_fn = getattr(self.hass, "async_add_executor_job", None)
        if callable(exec_fn):
            return await exec_fn(_run)
        return _run()

    async def async_stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._ha_unsub is not None:
            with suppress(Exception):
                self._ha_unsub()
            self._ha_unsub = None
        for u in self._bus_unsubs:
            with suppress(Exception):
                u()
        self._bus_unsubs.clear()
        task, self._drain_task = self._drain_task, None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        if self._hap is not None:
            with suppress(Exception):
                await self._hap.async_stop()
        if self._matter is not None:
            with suppress(Exception):
                await self._matter.async_stop()
        if self._gemini is not None:
            with suppress(Exception):
                await self._gemini.async_stop()
        if self._mdns is not None:
            with suppress(Exception):
                self._mdns.stop()
        if self._switchboard is not None:
            with suppress(Exception):
                self._switchboard.shutdown()

    def status(self) -> dict[str, Any]:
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
            "hap": self._hap.status() if self._hap is not None else {"enabled": False, "running": False},
            "matter": self._matter.status() if self._matter is not None else {"enabled": False, "running": False},
            "gemini": self._gemini.status() if self._gemini is not None else {"enabled": False, "running": False},
        }


def _json_safe_dict(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if str(k) in ("entity_picture", "icon", "access_token"):
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[str(k)] = v
        elif isinstance(v, (list, tuple)):
            out[str(k)] = [x for x in v if isinstance(x, (str, int, float, bool)) or x is None][:16]
    return out


__all__ = ["SmartCoreOmniManager"]
