"""SpatialRadarManager: orchestrates Rust SpatialEngine, floorplan store, ingestion, and RMM bridge."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
import json
import logging
from pathlib import Path
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
import voluptuous as vol

from unihome.core.bus import EVENT, PROP
from unihome.spatial import SpatialFacade, auto_layout_rooms, generate_auto_floorplan_svg

from .. import _util
from ..const import DOMAIN
from .vacuum_map import discover_vacuum_sources
from .discovery import (
    discover_spatial_context,
    ensure_spatial_http_views,
    floorplan_storage_dir,
    save_floorplan_upload_sync,
)
from .entities import (
    UniHomeSpatialFallAlertSensor,
    UniHomeSpatialZoneCountSensor,
    UniHomeSpatialZoneOccupancySensor,
)

_LOG = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = "unihome.spatial"
_RMM_DOMAIN = "radar_map_manager"
_RMM_SIGNAL = "rmm_stream_update"


def is_lumi_magnet_model(model: str) -> bool:
    return ".magnet." in model or "sensor_magnet" in model


class _UdpRadarProtocol(asyncio.DatagramProtocol):
    def __init__(self, mgr: SpatialRadarManager) -> None:
        self._mgr = mgr

    def datagram_received(self, data: bytes, _addr: tuple[str | Any, int]) -> None:
        self._mgr.ingest_udp_bytes(data)


def get_spatial_manager(hass: HomeAssistant) -> SpatialRadarManager | None:
    bucket = getattr(hass, "data", {}).get(DOMAIN, {})
    return bucket.get("spatial_manager") if isinstance(bucket, dict) else None


class SpatialRadarManager:
    """High-frequency zero-Recorder spatial tracker & multi-floor floorplan manager."""

    def __init__(self, hass: HomeAssistant, entry_id: str, rt: Any | None = None) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.rt = rt
        self.facade = SpatialFacade()
        self._store = Store(hass, _STORE_VERSION, _STORE_KEY)
        self._bindings: dict[str, dict[str, Any]] = {}
        self._entity_to_radar: dict[str, tuple[str, str, int]] = {}
        self._door_entities: dict[str, str] = {}
        self._unsubs: list[Callable[[], Any]] = []
        self._tick_task: asyncio.Task[None] | None = None
        self._keepalive_task: asyncio.Task[None] | None = None
        self._wake_ev = asyncio.Event()
        self._udp_transport: asyncio.DatagramTransport | None = None
        self._udp_port = 18888
        self._udp_enabled = False
        self._stream_subs: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._next_sub_id = 1
        self._binary_adder: Callable[[list[Any]], None] | None = None
        self._sensor_adder: Callable[[list[Any]], None] | None = None
        self._occ_entities: dict[tuple[str, str], UniHomeSpatialZoneOccupancySensor] = {}
        self._cnt_entities: dict[tuple[str, str], UniHomeSpatialZoneCountSensor] = {}
        self._fall_entities: dict[str, UniHomeSpatialFallAlertSensor] = {}
        self._rmm_services_registered = False
        self._started = False

    async def async_start(self) -> None:
        if self._started:
            return
        self._started = True
        frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
        ensure_spatial_http_views(self.hass, frontend_dir)
        self._register_stream_ws_commands()

        saved = await self._store.async_load()
        if isinstance(saved, dict):
            snap = saved.get("snapshot_json")
            if isinstance(snap, str) and snap.strip():
                with contextlib.suppress(Exception):
                    self.facade.engine.load_snapshot_json(snap)
            if isinstance(saved.get("bindings"), dict):
                self._bindings = {str(k): dict(v) for k, v in saved["bindings"].items() if isinstance(v, dict)}
            self._udp_enabled = bool(saved.get("udp_enabled", False))
            self._udp_port = int(saved.get("udp_port", 18888) or 18888)

        self._seed_default_floorplan_if_empty()
        self._rebuild_entity_watch_index()
        self._sync_ha_entities()

        ha_bus = getattr(self.hass, "bus", None)
        if ha_bus is not None and callable(getattr(ha_bus, "async_listen", None)):
            self._unsubs.append(ha_bus.async_listen("state_changed", self._on_ha_state_changed))

        stack_bus = getattr(getattr(self.rt, "stack", None), "bus", None)
        if stack_bus is not None and callable(getattr(stack_bus, "subscribe", None)):
            self._unsubs.append(stack_bus.subscribe(PROP, self._on_unihome_prop))
            self._unsubs.append(stack_bus.subscribe(EVENT, self._on_unihome_event))

        has_active_radars = bool(self._bindings or (self.facade.engine.stream_payload().get("radars") or {}))
        if has_active_radars:
            self._ensure_rmm_services()
        if self._udp_enabled:
            await self._async_start_udp()
        if has_active_radars or self._udp_enabled:
            self._ensure_tick_task()

    def _ensure_tick_task(self) -> None:
        if not self._started:
            return
        if self._tick_task is None or self._tick_task.done():
            self._tick_task = asyncio.get_running_loop().create_task(self._tick_loop())

    async def async_stop(self) -> None:
        self._started = False
        self._wake_ev.set()
        for task in (self._tick_task, self._keepalive_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._tick_task = None
        self._keepalive_task = None
        if self._udp_transport is not None:
            with contextlib.suppress(Exception):
                self._udp_transport.close()
            self._udp_transport = None
        while self._unsubs:
            fn = self._unsubs.pop()
            with contextlib.suppress(Exception):
                fn()
        if self._rmm_services_registered and hasattr(self.hass, "services"):
            svcs = self.hass.services
            for name in (
                "add_radar",
                "remove_radar",
                "set_radar_pause",
                "update_radar_layout",
                "update_radar_zone",
                "update_map_config",
                "import_config",
                "reset_tracking_history",
            ):
                with contextlib.suppress(Exception):
                    svcs.async_remove(_RMM_DOMAIN, name)
            self._rmm_services_registered = False
        self._stream_subs.clear()

    async def async_save(self) -> None:
        snap = self.facade.engine.dump_snapshot_json()
        await self._store.async_save(
            {
                "snapshot_json": snap,
                "bindings": self._bindings,
                "udp_enabled": self._udp_enabled,
                "udp_port": self._udp_port,
            }
        )

    def register_binary_adder(self, async_add_entities: Callable[[list[Any]], None]) -> None:
        self._binary_adder = async_add_entities
        self._sync_ha_entities()

    def register_sensor_adder(self, async_add_entities: Callable[[list[Any]], None]) -> None:
        self._sensor_adder = async_add_entities
        self._sync_ha_entities()

    def _seed_default_floorplan_if_empty(self) -> None:
        ctx = discover_spatial_context(self.hass, self.rt)
        for d in ctx["doors"]:
            self._door_entities[d["entity_id"]] = d["area_id"]
        payload = self.facade.engine.stream_payload()
        maps = payload.get("maps") or {}
        def_map = maps.get("default")
        if isinstance(def_map, dict):
            zones = def_map.get("zones") or {}
            meta = def_map.get("meta") or {}
            existing_rooms = zones.get("room_zones") or []
            has_home_box = any(isinstance(r, dict) and str(r.get("name") or "").endswith("的家") for r in existing_rooms)
            if (not existing_rooms or has_home_box) and ctx["areas"]:
                auto_rooms = auto_layout_rooms(ctx["areas"])
                with contextlib.suppress(Exception):
                    self.facade.engine.update_zones("default", "room_zones", auto_rooms, None)
            cur_bg = str(meta.get("bg_image") or meta.get("image_url") or "")
            if not cur_bg or (cur_bg.startswith("data:image/svg+xml") and ("polygon" in cur_bg.lower())):
                cur_rooms = ((self.facade.engine.stream_payload().get("maps") or {}).get("default") or {}).get("zones", {}).get("room_zones") or []
                svg_uri = generate_auto_floorplan_svg(
                    cur_rooms,
                    floor_name=str(meta.get("title") or meta.get("floor_name") or "1F"),
                    width_m=float(meta.get("physical_width_m") or meta.get("width_m") or 12.0),
                    height_m=float(meta.get("physical_height_m") or meta.get("height_m") or 9.0),
                )
                self.facade.engine.upsert_map("default", {"bg_image": svg_uri, "image_url": svg_uri}, None)

    def _sync_ha_entities(self) -> None:
        payload = self.facade.engine.stream_payload()
        maps = payload.get("maps") or {}
        radars = payload.get("radars") or {}
        new_bin: list[Any] = []
        new_sen: list[Any] = []
        for mid, mdata in maps.items():
            if not isinstance(mdata, dict):
                continue
            meta_d = mdata.get("meta") or {}
            floor_name = str(meta_d.get("title") or meta_d.get("floor_name") or mid)
            map_radars = [
                r
                for r in radars.values()
                if isinstance(r, dict) and str(r.get("map_group") or "default") == mid
            ]
            zones = mdata.get("zones") or {}
            has_include = bool(zones.get("include_zones"))
            if map_radars and mid not in self._fall_entities and self._binary_adder is not None:
                fe = UniHomeSpatialFallAlertSensor(self.entry_id, mid, floor_name)
                self._fall_entities[mid] = fe
                new_bin.append(fe)
            ztypes = ("include_zones", "room_zones") if (map_radars or has_include) else ("include_zones",)
            for ztype in ztypes:
                for z in zones.get(ztype) or []:
                    if not isinstance(z, dict):
                        continue
                    zname = str(z.get("name") or z.get("id") or "").strip()
                    if not zname:
                        continue
                    zid = zname
                    aid = str(z.get("area_id") or "")
                    key = (mid, zid)
                    if key not in self._occ_entities and self._binary_adder is not None:
                        oe = UniHomeSpatialZoneOccupancySensor(self.entry_id, mid, floor_name, zid, zname, aid)
                        self._occ_entities[key] = oe
                        new_bin.append(oe)
                    if key not in self._cnt_entities and self._sensor_adder is not None:
                        ce = UniHomeSpatialZoneCountSensor(self.entry_id, mid, floor_name, zid, zname, aid)
                        self._cnt_entities[key] = ce
                        new_sen.append(ce)
        if new_bin and self._binary_adder is not None:
            self._binary_adder(new_bin)
        if new_sen and self._sensor_adder is not None:
            self._sensor_adder(new_sen)

    def _rebuild_entity_watch_index(self) -> None:
        idx: dict[str, tuple[str, str, int]] = {}
        doors: dict[str, str] = {}
        ctx = discover_spatial_context(self.hass, self.rt)
        for d in ctx["doors"]:
            doors[d["entity_id"]] = d["area_id"]
        payload = self.facade.engine.stream_payload()
        for mdata in (payload.get("maps") or {}).values():
            if not isinstance(mdata, dict):
                continue
            for rm in (mdata.get("zones") or {}).get("room_zones") or []:
                if isinstance(rm, dict):
                    aid = str(rm.get("area_id") or "")
                    for deid in (rm.get("door_ids") or rm.get("door_entities") or []):
                        doors[str(deid)] = aid
        self._door_entities = doors

        for rname, b in self._bindings.items():
            for i, eid in enumerate(b.get("xy_entities") or []):
                if eid:
                    idx[str(eid)] = (rname, "xy", i)
            for slot_cfg in b.get("split_slots") or []:
                if not isinstance(slot_cfg, dict):
                    continue
                snum = int(slot_cfg.get("slot", 1))
                for axis in ("x", "y", "z", "speed", "direction"):
                    if eid := slot_cfg.get(axis):
                        idx[str(eid)] = (rname, f"split_{axis}", snum)
            if tce := b.get("target_count_entity"):
                idx[str(tce)] = (rname, "target_count", 0)
            for deid in b.get("distance_entities") or ([b["distance_entity"]] if b.get("distance_entity") else []):
                if deid:
                    idx[str(deid)] = (rname, "dist_1d", 0)
        self._entity_to_radar = idx

    def _read_state_str(self, eid: str) -> str | None:
        states = getattr(self.hass, "states", None)
        st = states.get(eid) if states is not None and hasattr(states, "get") else None
        return None if st is None else str(getattr(st, "state", ""))

    def _read_axis_mm(self, eid: str) -> float | None:
        states = getattr(self.hass, "states", None)
        st = states.get(eid) if states is not None and hasattr(states, "get") else None
        if st is None:
            return None
        sval = str(getattr(st, "state", "")).strip()
        if not sval or sval.lower() in ("unknown", "unavailable", "na", "none"):
            return None
        try:
            num = float(sval)
        except ValueError:
            return None
        unit = str((getattr(st, "attributes", {}) or {}).get("unit_of_measurement") or "").strip().lower()
        if unit == "m":
            return num * 1000.0
        if unit == "cm":
            return num * 10.0
        return num

    @callback
    def _on_ha_state_changed(self, event: Any) -> None:
        data = getattr(event, "data", None) or (event if isinstance(event, dict) else {})
        eid = str(data.get("entity_id") or "")
        if not eid:
            return
        now = time.time()
        if eid in self._door_entities:
            new_st = data.get("new_state")
            sval = str(getattr(new_st, "state", "") if new_st is not None else "").lower()
            if sval in ("on", "off", "open", "closed"):
                self.facade.engine.notify_door_event(eid, self._door_entities[eid], sval in ("on", "open"), now)
                self._wake_ev.set()
            return

        hit = self._entity_to_radar.get(eid)
        if hit is None:
            return
        self._ensure_tick_task()
        rname, mode, _slot = hit
        b = self._bindings.get(rname, {})
        if mode == "xy":
            xy_eids = b.get("xy_entities") or []
            texts = [self._read_state_str(x) for x in xy_eids]
            self.facade.engine.ingest_xy_frame(rname, texts, now)
            self._wake_ev.set()
        elif mode.startswith("split_") or mode == "target_count":
            # Respect presence_target_count == 0 and direction == "NA" (fixes RMM Issue #4 stale ghost points)
            tce = str(b.get("target_count_entity") or "")
            if tce:
                tc_raw = self._read_state_str(tce)
                if tc_raw in ("unknown", "unavailable"):
                    self.facade.engine.set_radar_online(rname, False, now)
                    self._wake_ev.set()
                    return
                with contextlib.suppress(ValueError):
                    if tc_raw is not None and int(float(tc_raw)) <= 0:
                        self.facade.engine.ingest_points(rname, [], now)
                        self._wake_ev.set()
                        return
            pts: list[tuple[int, float, float, float, float, bool]] = []
            for sc in b.get("split_slots") or []:
                snum = int(sc.get("slot", 1))
                if dir_eid := sc.get("direction"):
                    dval = (self._read_state_str(str(dir_eid)) or "").strip().upper()
                    if dval == "NA":
                        continue
                xv = self._read_axis_mm(str(sc.get("x") or ""))
                yv = self._read_axis_mm(str(sc.get("y") or ""))
                if xv is None or yv is None or (abs(xv) < 1.0 and abs(yv) < 1.0):
                    continue
                zv = self._read_axis_mm(str(sc.get("z") or "")) or 0.0
                sp_str = self._read_state_str(str(sc.get("speed") or "")) if sc.get("speed") else None
                spd = 0.0
                if sp_str:
                    with contextlib.suppress(ValueError):
                        spd = float(sp_str)
                pts.append((snum, xv, yv, zv, spd, False))
            self.facade.engine.ingest_points(rname, pts, now)
            self._wake_ev.set()
        elif mode == "dist_1d":
            dist_mm = self._read_axis_mm(eid)
            if dist_mm is not None and dist_mm > 10.0:
                dist_m = dist_mm / 1000.0
                ring = min(7, max(0, int(dist_m / 0.75)))
                self.facade.engine.ingest_1d_sector(rname, 1 << ring, True, now, dist_m)
                self.facade.engine.ingest_points(rname, [(1, 0.0, dist_mm, 0.0, 0.0, True)], now)
            else:
                self.facade.engine.ingest_1d_sector(rname, 0, False, now, None)
                self.facade.engine.ingest_points(rname, [], now)
            self._wake_ev.set()

    def _on_unihome_prop(self, pv: Any) -> None:
        key = getattr(pv, "key", None)
        if key is None:
            return
        did = str(getattr(key, "did", ""))
        siid = int(getattr(key, "siid", 0))
        piid = int(getattr(key, "piid", 0))
        val = getattr(pv, "value", None)
        now = time.time()
        stack_devs = getattr(getattr(self.rt, "stack", None), "devices", {}) or {}
        info = stack_devs.get(did)
        model = str(getattr(info, "model", "") or "").lower()
        room = str(getattr(info, "room", "") or "")

        # Door contact sensors (BLE MiBeacon (4, 1) or Zigbee magnet (2, 1))
        if (siid == 4 and piid == 1) or (siid == 2 and piid == 1 and is_lumi_magnet_model(model)):
            is_open = bool(val) if isinstance(val, bool) else (int(val) == 0 if is_lumi_magnet_model(model) and isinstance(val, int) else bool(val))
            self.facade.engine.notify_door_event(f"uh:{did}", room, is_open, now)
            self._wake_ev.set()
            return

        # Bound UniHome 1D occupancy / MiBeacon 0x484E radar
        for rname, b in self._bindings.items():
            if str(b.get("did") or "") != did:
                continue
            if (siid == 2 and piid == 1) or (siid == 101 and piid in (0x23, 0x25)):
                occ = bool(val)
                self.facade.engine.ingest_1d_sector(rname, 1 if occ else 0, occ, now, None)
                self._wake_ev.set()
            elif siid == 100 and piid in (0x40, 0x41) and isinstance(val, (int, float)):
                dist_m = float(val) / 1000.0 if piid == 0x40 else float(val)
                ring = min(7, max(0, int(dist_m / 0.75)))
                self.facade.engine.ingest_1d_sector(rname, 1 << ring, dist_m > 0.05, now, dist_m)
                self._wake_ev.set()

    def _on_unihome_event(self, ev: Any) -> None:
        did = str(getattr(ev, "did", ""))
        siid = int(getattr(ev, "siid", 0))
        eiid = int(getattr(ev, "eiid", 0))
        if siid == 4 and eiid in (1, 2):
            stack_devs = getattr(getattr(self.rt, "stack", None), "devices", {}) or {}
            info = stack_devs.get(did)
            room = str(getattr(info, "room", "") or "")
            self.facade.engine.notify_door_event(f"uh:{did}", room, eiid == 1, time.time())
            self._wake_ev.set()

    def ingest_udp_bytes(self, data: bytes) -> None:
        now = time.time()
        with contextlib.suppress(Exception):
            if data[:4] == b"\xaa\xff\x03\x00":
                self.facade.engine.ingest_ld2450_raw("udp_ld2450", data, now)
            else:
                self.facade.engine.ingest_udp_datagram(data, now)
            self._wake_ev.set()
            self._ensure_tick_task()

    async def _async_start_udp(self) -> None:
        if self._udp_transport is not None:
            return
        loop = asyncio.get_running_loop()
        try:
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _UdpRadarProtocol(self),
                local_addr=("0.0.0.0", self._udp_port),
            )
            self._udp_transport = transport
        except OSError as exc:
            _LOG.debug("Spatial UDP listener on :%d skipped (%s)", self._udp_port, exc)

    def subscribe_stream(self, cb: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        sub_id = self._next_sub_id
        self._next_sub_id += 1
        was_empty = not self._stream_subs
        self._stream_subs[sub_id] = cb
        if was_empty and self._started:
            self._ensure_unfiltered_keepalive(True)
            self._ensure_tick_task()
            self._wake_ev.set()

        def _unsub() -> None:
            self._stream_subs.pop(sub_id, None)
            if not self._stream_subs:
                self._ensure_unfiltered_keepalive(False)

        return _unsub

    def _ensure_unfiltered_keepalive(self, active: bool) -> None:
        if not active:
            if self._keepalive_task is not None:
                self._keepalive_task.cancel()
                self._keepalive_task = None
            return
        if self._keepalive_task is None or self._keepalive_task.done():
            self._keepalive_task = asyncio.get_running_loop().create_task(self._unfiltered_keepalive_loop())

    async def _unfiltered_keepalive_loop(self) -> None:
        """Press ESPHome `xy_unfiltered` button every 3.0s ONLY while live UI subscribers > 0 (`esphome#22285`)."""
        try:
            while self._started and self._stream_subs:
                btns = [
                    str(b["unfiltered_button"])
                    for rname, b in self._bindings.items()
                    if b.get("unfiltered_button")
                    and not ((self.facade.engine.stream_payload().get("radars") or {}).get(rname) or {}).get("paused")
                ]
                if btns and hasattr(self.hass, "services"):
                    for btn_eid in btns:
                        with contextlib.suppress(Exception):
                            await self.hass.services.async_call(
                                "button",
                                "press",
                                {"entity_id": btn_eid},
                                blocking=False,
                            )
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            return

    def _run_single_tick(self, now: float | None = None) -> dict[str, Any]:
        ts = float(now if now is not None else time.time())
        rep = self.facade.engine.tick(ts)
        for zd in rep.get("zone_deltas") or []:
            zname = str(zd.get("zone_name") or zd.get("zone_id") or "")
            key = (str(zd["map_group"]), zname)
            cnt = int(zd.get("person_count", zd.get("target_count", 0)))
            if oe := self._occ_entities.get(key):
                oe.apply_delta(bool(zd["occupied"]), cnt, bool(zd.get("stationary_hold", False)), zname)
            if ce := self._cnt_entities.get(key):
                ce.apply_count(cnt, zname)
        for fd in rep.get("fall_deltas") or []:
            mid = str(fd["map_group"])
            if fe := self._fall_entities.get(mid):
                fe.apply_fall_delta(
                    bool(fd.get("available", True)),
                    bool(fd.get("is_fallen", False)),
                    str(fd.get("status", "normal")),
                    list(fd.get("fallen_targets") or []),
                )
        payload = self.facade.engine.stream_payload()
        self.facade.history.record_stream_payload(payload, ts)
        for sub_cb in list(self._stream_subs.values()):
            with contextlib.suppress(Exception):
                sub_cb(payload)
        with contextlib.suppress(Exception):
            async_dispatcher_send(self.hass, _RMM_SIGNAL, payload)
        return rep

    async def _tick_loop(self) -> None:
        try:
            while self._started:
                rep = self._run_single_tick()
                is_idle = bool(rep.get("is_idle", True))
                if is_idle and not self._stream_subs:
                    self._wake_ev.clear()
                    if not self._bindings and not (self.facade.engine.stream_payload().get("radars") or {}):
                        await self._wake_ev.wait()
                    else:
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(self._wake_ev.wait(), timeout=30.0)
                else:
                    await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            return

    async def async_upload_floorplan(self, map_id: str, filename: str, data_b64: str) -> dict[str, Any]:
        sdir = floorplan_storage_dir(self.hass)
        res = await _util.run_blocking(self.hass, save_floorplan_upload_sync, sdir, map_id, filename, data_b64)
        self.facade.engine.upsert_map(map_id, {"bg_image": res["image_url"], "image_url": res["image_url"]}, None)
        self._sync_ha_entities()
        await self.async_save()
        self._wake_ev.set()
        return res

    async def async_upsert_radar_with_binding(
        self,
        radar_name: str,
        node: dict[str, Any],
        binding: dict[str, Any] | None = None,
    ) -> None:
        self.facade.engine.upsert_radar(radar_name, node)
        if isinstance(binding, dict):
            self._bindings.setdefault(radar_name, {}).update(binding)
        self._rebuild_entity_watch_index()
        self._sync_ha_entities()
        self._ensure_rmm_services()
        self._ensure_tick_task()
        await self.async_save()
        self._wake_ev.set()

    async def async_sync_hardware_zones(self, radar_name: str) -> dict[str, Any]:
        comp = self.facade.engine.compile_hardware_zones(radar_name)
        if not isinstance(comp, dict):
            raise ValueError(f"Unknown radar: {radar_name}")
        b = self._bindings.get(radar_name, {})
        poly_eids = list(b.get("hw_poly_entities") or [])
        rect_eids = list(b.get("hw_rect_entities") or [])
        polys = list(comp.get("esphome_polygons") or [])
        rects = list(comp.get("detect_rects") or comp.get("block_rects") or [])
        pushed: list[str] = []

        if poly_eids and hasattr(self.hass, "services"):
            for idx, teid in enumerate(poly_eids[:3]):
                val = polys[idx] if idx < len(polys) else ""
                await self.hass.services.async_call(
                    "text",
                    "set_value",
                    {"entity_id": teid, "value": val},
                    blocking=False,
                )
                pushed.append(teid)
        elif rect_eids and hasattr(self.hass, "services"):
            for idx, rmap in enumerate(rect_eids[:3]):
                rc = rects[idx] if idx < len(rects) else {"x1_mm": 0, "y1_mm": 0, "x2_mm": 0, "y2_mm": 0}
                for axis, key in (("x1", "x1_mm"), ("y1", "y1_mm"), ("x2", "x2_mm"), ("y2", "y2_mm")):
                    if neid := rmap.get(axis):
                        await self.hass.services.async_call(
                            "number",
                            "set_value",
                            {"entity_id": neid, "value": float(rc[key])},
                            blocking=False,
                        )
                        pushed.append(str(neid))

        if hasattr(self.hass, "services") and self.hass.services.has_service("mqtt", "publish"):
            await self.hass.services.async_call(
                "mqtt",
                "publish",
                {
                    "topic": f"rmm_radar/{radar_name}/hw_zone/set",
                    "payload": json.dumps(comp, ensure_ascii=False),
                },
                blocking=False,
            )
            pushed.append(f"mqtt:rmm_radar/{radar_name}/hw_zone/set")

        return {**comp, "pushed_targets": pushed}

    def status_dict(self) -> dict[str, Any]:
        ctx = discover_spatial_context(self.hass, self.rt)
        ctx["vacuum_candidates"] = discover_vacuum_sources(self.hass, self.rt)
        return {
            "native_rust": self.facade.is_native,
            "udp_enabled": self._udp_enabled,
            "udp_port": self._udp_port,
            "subscriber_count": len(self._stream_subs),
            "bindings": self._bindings,
            "discovery": ctx,
            "stream": self.facade.engine.stream_payload(),
        }

    def _register_stream_ws_commands(self) -> None:
        bucket = self.hass.data.setdefault(DOMAIN, {})
        if bucket.get("spatial_stream_ws_registered"):
            return

        # RMM v1.3.13 + ha-rmm-replay WebSocket drop-in compatibility (when RMM is not installed)
        ws_map = self.hass.data.get("_ws", {})
        if _RMM_DOMAIN not in getattr(self.hass, "data", {}) and "rmm/stream" not in ws_map:
            @websocket_api.websocket_command({vol.Required("type"): "rmm/stream"})
            @callback
            def _ws_rmm_stream(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
                mgr = get_spatial_manager(hass)
                mid = msg["id"]
                connection.send_result(mid, {})
                if mgr is None:
                    return
                connection.send_message(websocket_api.event_message(mid, {"data": mgr.facade.engine.stream_payload()}))
                connection.subscriptions[mid] = mgr.subscribe_stream(
                    lambda payload: connection.send_message(websocket_api.event_message(mid, {"data": payload}))
                )

            @websocket_api.websocket_command(
                {
                    vol.Required("type"): "rmm/history",
                    vol.Optional("map_group", default="default"): str,
                    vol.Optional("start_ts"): vol.Any(int, float, None),
                    vol.Optional("end_ts"): vol.Any(int, float, None),
                    vol.Optional("max_points", default=1200): int,
                }
            )
            @callback
            def _ws_rmm_history(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
                mgr = get_spatial_manager(hass)
                if mgr is None:
                    connection.send_result(msg["id"], {"frames": [], "total_frames": 0})
                    return
                res = mgr.facade.history.query(
                    str(msg.get("map_group") or "default"),
                    msg.get("start_ts"),
                    msg.get("end_ts"),
                    int(msg.get("max_points") or 1200),
                )
                connection.send_result(msg["id"], res)

            websocket_api.async_register_command(self.hass, _ws_rmm_stream)
            websocket_api.async_register_command(self.hass, _ws_rmm_history)

        bucket["spatial_stream_ws_registered"] = True

    def _ensure_rmm_services(self) -> None:
        if self._rmm_services_registered or not hasattr(self.hass, "services"):
            return
        svcs = self.hass.services

        # Register radar_map_manager.* drop-in services (used by ha-rmm-calibrate & automations) if RMM isn't active
        if _RMM_DOMAIN not in getattr(self.hass, "data", {}) and not svcs.has_service(_RMM_DOMAIN, "update_radar_layout"):
            async def _rmm_add_radar(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr and (rn := str(call.data.get("radar_name") or "").strip()):
                    await mgr.async_upsert_radar_with_binding(
                        rn,
                        {"map_group": str(call.data.get("map_group") or "default")},
                        dict(call.data.get("binding") or {}),
                    )

            async def _rmm_remove_radar(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr and (rn := str(call.data.get("radar_name") or "").strip()):
                    mgr.facade.engine.remove_radar(rn)
                    mgr._bindings.pop(rn, None)
                    mgr._rebuild_entity_watch_index()
                    await mgr.async_save()

            async def _rmm_pause(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr and (rn := str(call.data.get("radar_name") or "").strip()):
                    mgr.facade.engine.set_radar_pause(rn, bool(call.data.get("paused", False)))
                    await mgr.async_save()

            async def _rmm_layout(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if not mgr or not (rn := str(call.data.get("radar_name") or "").strip()):
                    return
                layout = {
                    k: call.data[k]
                    for k in ("origin_x", "origin_y", "rotation", "scale_x", "scale_y", "mirror_x", "mount_height_m", "pitch_deg")
                    if k in call.data
                }
                if "scale" in call.data and "scale_x" not in layout:
                    layout["scale_x"] = float(call.data["scale"])
                    layout["scale_y"] = float(call.data["scale"])
                node: dict[str, Any] = {"layout": layout}
                if "map_group" in call.data:
                    node["map_group"] = str(call.data["map_group"])
                if isinstance(call.data.get("zones"), dict):
                    node.update(call.data["zones"])
                await mgr.async_upsert_radar_with_binding(rn, node)

            async def _rmm_zone(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if not mgr:
                    return
                mid = str(call.data.get("map_group") or "default")
                ztype = str(call.data.get("zone_type") or "include_zones")
                zones = list(call.data.get("zones") or [])
                rn = str(call.data.get("radar_name") or "").strip() or None
                mgr.facade.engine.update_zones(mid, ztype, zones, rn)
                mgr._sync_ha_entities()
                await mgr.async_save()

            async def _rmm_map_cfg(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr:
                    mid = str(call.data.get("map_group") or "default")
                    cfg = {k: v for k, v in call.data.items() if k != "map_group"}
                    mgr.facade.engine.upsert_map(mid, None, cfg)
                    await mgr.async_save()

            async def _rmm_import(call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr and (raw := call.data.get("config_json")):
                    txt = raw if isinstance(raw, str) else json.dumps(raw)
                    mgr.facade.engine.import_rmm_json(txt, call.data.get("map_group"))
                    mgr._sync_ha_entities()
                    await mgr.async_save()

            async def _rmm_reset(_call: Any) -> None:
                mgr = get_spatial_manager(self.hass)
                if mgr:
                    mgr.facade.engine.reset_history()
                    mgr.facade.history.clear()

            svcs.async_register(_RMM_DOMAIN, "add_radar", _rmm_add_radar)
            svcs.async_register(_RMM_DOMAIN, "remove_radar", _rmm_remove_radar)
            svcs.async_register(_RMM_DOMAIN, "set_radar_pause", _rmm_pause)
            svcs.async_register(_RMM_DOMAIN, "update_radar_layout", _rmm_layout)
            svcs.async_register(_RMM_DOMAIN, "update_radar_zone", _rmm_zone)
            svcs.async_register(_RMM_DOMAIN, "update_map_config", _rmm_map_cfg)
            svcs.async_register(_RMM_DOMAIN, "import_config", _rmm_import)
            svcs.async_register(_RMM_DOMAIN, "reset_tracking_history", _rmm_reset)
            self._rmm_services_registered = True
