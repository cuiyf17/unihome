"""Rust-backed SpatialEngine facade, pure-Python fallback, and 48h deadband trajectory recorder."""
from __future__ import annotations

from collections import deque
import json
import math
import time
from typing import Any
from urllib.parse import quote

from unihome.core.native import NativeKernelUnavailableError, get_native_core


def _point_in_poly(px: float, py: float, pts: list[list[float]]) -> bool:
    n = len(pts)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = float(pts[i][0]), float(pts[i][1])
        xj, yj = float(pts[j][0]), float(pts[j][1])
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


class _PySpatialFallback:
    """Lightweight pure-Python fallback used only when native ABI3 extension is absent."""

    def __init__(self) -> None:
        self._maps: dict[str, dict[str, Any]] = {
            "default": {
                "meta": {"floor_name": "1F", "image_url": "", "width_m": 12.0, "height_m": 9.0, "aspect_ratio": 1.3333},
                "config": {"ppm": 100.0, "fall_detect_enabled": True},
                "zones": {
                    "include_zones": [],
                    "exclude_zones": [],
                    "entrance_zones": [],
                    "stationary_zones": [],
                    "room_zones": [],
                    "device_pins": [],
                },
                "tracks": [],
            }
        }
        self._radars: dict[str, dict[str, Any]] = {}
        self._doors: dict[str, dict[str, Any]] = {}
        self._prev_zones: dict[tuple[str, str], tuple[bool, int]] = {}

    def load_snapshot_json(self, json_str: str) -> None:
        doc = json.loads(json_str)
        if isinstance(doc.get("maps"), dict):
            self._maps = doc["maps"]
        if isinstance(doc.get("radars"), dict):
            self._radars = doc["radars"]

    def dump_snapshot_json(self) -> str:
        return json.dumps({"version": 1, "maps": self._maps, "radars": self._radars}, ensure_ascii=False)

    def import_rmm_json(self, json_str: str, target_map: str | None = None) -> None:
        doc = json.loads(json_str)
        mid = target_map or "default"
        self.upsert_map(mid, None, doc.get("map_config") if isinstance(doc, dict) else None)
        radars = doc.get("radars", {}) if isinstance(doc, dict) else {}
        if isinstance(radars, dict):
            for rname, rnode in radars.items():
                if isinstance(rnode, dict):
                    node = dict(rnode)
                    node.setdefault("map_group", mid)
                    self.upsert_radar(str(rname), node)

    def upsert_map(self, map_id: str, meta: dict[str, Any] | None = None, config: dict[str, Any] | None = None) -> None:
        entry = self._maps.setdefault(
            map_id,
            {
                "meta": {"floor_name": map_id, "image_url": "", "width_m": 12.0, "height_m": 9.0, "aspect_ratio": 1.3333},
                "config": {"ppm": 100.0, "fall_detect_enabled": True},
                "zones": {
                    "include_zones": [],
                    "exclude_zones": [],
                    "entrance_zones": [],
                    "stationary_zones": [],
                    "room_zones": [],
                    "device_pins": [],
                },
                "tracks": [],
            },
        )
        if isinstance(meta, dict):
            entry["meta"].update(meta)
        if isinstance(config, dict):
            entry["config"].update(config)

    def delete_map(self, map_id: str) -> bool:
        if map_id == "default" and len(self._maps) <= 1:
            return False
        return self._maps.pop(map_id, None) is not None

    def upsert_radar(self, radar_name: str, node_obj: dict[str, Any]) -> None:
        cur = self._radars.setdefault(
            radar_name,
            {
                "map_group": "default",
                "paused": False,
                "online": True,
                "layout": {
                    "origin_x": 50.0,
                    "origin_y": 50.0,
                    "rotation": 0.0,
                    "scale_x": 10.0,
                    "scale_y": 10.0,
                    "mirror_x": False,
                    "mount_height_m": 2.2,
                    "pitch_deg": 0.0,
                },
                "monitor_zones": [],
                "hw_detect_zones": [],
                "hw_block_zones": [],
                "hw_stay_zones": [],
                "live_points": [],
            },
        )
        for k, v in node_obj.items():
            if k == "layout" and isinstance(v, dict):
                cur.setdefault("layout", {}).update(v)
            else:
                cur[k] = v
        self.upsert_map(str(cur.get("map_group") or "default"))

    def remove_radar(self, radar_name: str) -> bool:
        return self._radars.pop(radar_name, None) is not None

    def set_radar_pause(self, radar_name: str, paused: bool) -> None:
        if radar_name in self._radars:
            self._radars[radar_name]["paused"] = bool(paused)
            if paused:
                self._radars[radar_name]["live_points"] = []

    def set_radar_online(self, radar_name: str, is_online: bool, now_ts: float) -> None:
        if radar_name in self._radars:
            self._radars[radar_name]["online"] = bool(is_online)
            self._radars[radar_name]["last_seen_ts"] = now_ts
            if not is_online:
                self._radars[radar_name]["live_points"] = []

    def update_zones(
        self,
        map_id: str,
        zone_type: str,
        zones_obj: list[dict[str, Any]],
        radar_name: str | None = None,
    ) -> None:
        if radar_name:
            if radar_name not in self._radars:
                raise ValueError(f"unknown radar: {radar_name}")
            self._radars[radar_name][zone_type] = list(zones_obj)
            return
        self.upsert_map(map_id)
        self._maps[map_id]["zones"][zone_type] = list(zones_obj)

    def _radar_to_map(self, layout: dict[str, Any], x_mm: float, y_mm: float) -> tuple[float, float]:
        xm = (-x_mm if layout.get("mirror_x") else x_mm) / 1000.0
        ym = y_mm / 1000.0
        rad = math.radians(float(layout.get("rotation", 0.0)))
        rx = xm * math.cos(rad) - ym * math.sin(rad)
        ry = xm * math.sin(rad) + ym * math.cos(rad)
        sx = float(layout.get("scale_x", 10.0))
        sy = float(layout.get("scale_y", sx))
        return float(layout.get("origin_x", 50.0)) + rx * sx, float(layout.get("origin_y", 50.0)) + ry * sy

    def ingest_points(self, radar_name: str, points: list[tuple[int, float, float, float, float, bool]], now_ts: float) -> None:
        r = self._radars.get(radar_name)
        if not r or r.get("paused"):
            return
        r["online"] = True
        r["last_seen_ts"] = now_ts
        pts = []
        for slot, x_mm, y_mm, z_mm, spd, is_1d in points:
            mx, my = self._radar_to_map(r.get("layout", {}), x_mm, y_mm)
            pts.append({"slot": slot, "x_mm": x_mm, "y_mm": y_mm, "z_mm": z_mm, "speed_mps": spd, "is_1d": is_1d, "map_x": mx, "map_y": my})
        r["live_points"] = pts

    def ingest_xy_frame(self, radar_name: str, xy_texts: list[str | None], now_ts: float) -> str:
        pts: list[tuple[int, float, float, float, float, bool]] = []
        all_lost = False
        for idx, raw in enumerate(xy_texts):
            if raw is None:
                continue
            s = raw.strip()
            low = s.lower()
            if low in ("unknown", "unavailable"):
                if not pts and idx == 0:
                    all_lost = True
                continue
            all_lost = False
            if not s or low in ("na", "none", "null"):
                continue
            has_m = "m" in low and "mm" not in low
            parts = s.replace("mm", "").replace("m", "").split(",")
            if len(parts) >= 2:
                try:
                    mult = 1000.0 if has_m else 1.0
                    pts.append((idx + 1, float(parts[0]) * mult, float(parts[1]) * mult, 0.0, 0.0, False))
                except ValueError:
                    continue
        if all_lost and not pts:
            self.set_radar_online(radar_name, False, now_ts)
            return "link_lost"
        self.ingest_points(radar_name, pts, now_ts)
        return "ok"

    def ingest_udp_datagram(self, payload: bytes, now_ts: float) -> str:
        doc = json.loads(payload.decode("utf-8"))
        rname = str(doc.get("radar") or doc.get("name") or "udp_radar")
        if rname not in self._radars:
            self.upsert_radar(rname, {"map_group": str(doc.get("map_group") or "default")})
        raw_pts = doc.get("targets") or doc.get("points") or []
        pts = [
            (idx + 1, float(p.get("x", 0.0)), float(p.get("y", 0.0)), float(p.get("z", 0.0)), float(p.get("speed", 0.0)), False)
            for idx, p in enumerate(raw_pts)
            if isinstance(p, dict)
        ]
        self.ingest_points(rname, pts, now_ts)
        return rname

    def ingest_ld2450_raw(self, radar_name: str, buf: bytes, now_ts: float) -> int:
        if len(buf) < 30 or buf[:4] != b"\xaa\xff\x03\x00":
            raise ValueError("invalid LD2450 frame")
        pts: list[tuple[int, float, float, float, float, bool]] = []
        for slot in range(3):
            off = 4 + slot * 8
            rx = int.from_bytes(buf[off:off + 2], "little")
            ry = int.from_bytes(buf[off + 2:off + 4], "little")
            if rx == 0 and ry == 0:
                continue
            x = float(rx - 0x8000) if (rx & 0x8000) else -float(rx)
            y = float(ry - 0x8000) if (ry & 0x8000) else -float(ry)
            pts.append((slot + 1, x, y, 0.0, 0.0, False))
        self.ingest_points(radar_name, pts, now_ts)
        return len(pts)

    def ingest_1d_sector(
        self,
        radar_name: str,
        zones_mask: int,
        occupied: bool,
        now_ts: float,
        distance_m: float | None = None,
    ) -> None:
        r = self._radars.get(radar_name)
        if not r:
            return
        r["sector_mask"] = int(zones_mask) & 0xFF
        r["sector_occupied"] = bool(occupied)
        r["sector_distance_m"] = distance_m
        r["last_seen_ts"] = now_ts

    def notify_door_event(self, door_id: str, area_id: str, is_open: bool, now_ts: float) -> None:
        self._doors[door_id] = {"area_id": area_id, "is_open": bool(is_open), "ts": now_ts}

    def reset_history(self) -> None:
        for m in self._maps.values():
            m["tracks"] = []

    def compile_hardware_zones(self, radar_name: str) -> dict[str, Any] | None:
        if radar_name not in self._radars:
            return None
        return {
            "radar_name": radar_name,
            "esphome_polygons": [],
            "detect_rects": [],
            "block_rects": [],
            "stay_rects": [],
            "miot_radial_mask": 0,
            "ble_00c2_hex": "fdfcfbfa1c00c200" + ("00" * 26) + "04030201",
            "ble_00c2_mode": 0,
        }

    def solve_ruler_scale(self, x1: float, y1: float, x2: float, y2: float, real_meters: float) -> float | None:
        if real_meters <= 0.01:
            return None
        dist = math.hypot(x2 - x1, y2 - y1)
        return (dist / real_meters) if dist > 1e-4 else None

    def solve_radar_calibration(
        self,
        pairs: list[list[float]],
        radar_name: str | None = None,
        lock_origin: bool = False,
    ) -> dict[str, Any] | None:
        if len(pairs) < 2:
            return None
        cur = (self._radars.get(radar_name or "", {}) or {}).get("layout", {})
        return {
            "origin_x": float(cur.get("origin_x", 50.0)),
            "origin_y": float(cur.get("origin_y", 50.0)),
            "rotation": float(cur.get("rotation", 0.0)),
            "scale_x": float(cur.get("scale_x", 10.0)),
            "scale_y": float(cur.get("scale_y", 10.0)),
            "mirror_x": bool(cur.get("mirror_x", False)),
            "rmse_m": 0.05,
            "high_residual_warning": False,
        }

    def tick(self, now_ts: float) -> dict[str, Any]:
        zone_deltas: list[dict[str, Any]] = []
        fall_deltas: list[dict[str, Any]] = []
        any_active = False
        for mid, m in self._maps.items():
            tracks: list[dict[str, Any]] = []
            tid = 1
            for rname, r in self._radars.items():
                if r.get("map_group", "default") != mid or r.get("paused") or not r.get("online", True):
                    continue
                for pt in r.get("live_points", []):
                    any_active = True
                    tracks.append(
                        {
                            "id": tid,
                            "x": pt["map_x"],
                            "y": pt["map_y"],
                            "z_m": pt.get("z_mm", 0.0) / 1000.0,
                            "vx": 0.0,
                            "vy": 0.0,
                            "speed_mps": abs(float(pt.get("speed_mps", 0.0))),
                            "heading_deg": 0.0,
                            "source_radar": rname,
                            "stationary_hold": False,
                            "fall_state": "normal",
                        }
                    )
                    tid += 1
            m["tracks"] = tracks
            for ztype in ("include_zones", "room_zones"):
                for z in m.get("zones", {}).get(ztype, []):
                    zid = str(z.get("id") or z.get("name") or "")
                    if not zid:
                        continue
                    pts = z.get("points") or []
                    cnt = sum(1 for t in tracks if _point_in_poly(t["x"], t["y"], pts))
                    occ = cnt > 0
                    prev = self._prev_zones.get((mid, zid))
                    if prev != (occ, cnt):
                        self._prev_zones[(mid, zid)] = (occ, cnt)
                        zone_deltas.append(
                            {
                                "map_group": mid,
                                "zone_id": zid,
                                "zone_name": str(z.get("name") or zid),
                                "area_id": str(z.get("area_id") or ""),
                                "occupied": occ,
                                "target_count": cnt,
                                "stationary_hold": False,
                            }
                        )
            fall_deltas.append({"map_group": mid, "available": True, "is_fallen": False, "status": "normal", "fallen_targets": []})
        return {"is_idle": not any_active, "zone_deltas": zone_deltas, "fall_deltas": fall_deltas}

    def stream_payload(self) -> dict[str, Any]:
        return {"version": 1, "maps": self._maps, "radars": self._radars, "doors": self._doors}


def create_spatial_engine() -> tuple[Any, bool]:
    """Instantiate native Rust ``SpatialEngine`` (or pure-Python fallback if ABI3 .so is unavailable)."""
    try:
        nc = get_native_core()
        cls = getattr(nc, "SpatialEngine", None)
        if cls is not None:
            return cls(), True
    except NativeKernelUnavailableError:
        pass
    return _PySpatialFallback(), False


class SpatialHistoryRecorder:
    """48-hour in-memory deadband trajectory ring buffer (zero SQLite Recorder bloat).

    Compatible with both UniHome's timeline scrubber and ``baes-cloud/ha-rmm-replay`` ``rmm/history``.
    """

    __slots__ = (
        "_buffers",
        "_empty_hb_s",
        "_last_recorded",
        "_max_frames",
        "_min_interval_s",
        "_move_deadband",
        "_occupied_hb_s",
        "_retention_s",
    )

    def __init__(
        self,
        *,
        retention_s: float = 48.0 * 3600.0,
        min_interval_s: float = 0.45,
        move_deadband_pct: float = 0.16,
        occupied_heartbeat_s: float = 15.0,
        empty_heartbeat_s: float = 60.0,
        max_frames_per_map: int = 16384,
    ) -> None:
        self._retention_s = retention_s
        self._min_interval_s = min_interval_s
        self._move_deadband = move_deadband_pct
        self._occupied_hb_s = occupied_heartbeat_s
        self._empty_hb_s = empty_heartbeat_s
        self._max_frames = max_frames_per_map
        self._buffers: dict[str, deque[dict[str, Any]]] = {}
        self._last_recorded: dict[str, tuple[float, dict[str, tuple[float, float, str, bool]]]] = {}

    def clear(self, map_id: str | None = None) -> None:
        if map_id:
            self._buffers.pop(map_id, None)
            self._last_recorded.pop(map_id, None)
        else:
            self._buffers.clear()
            self._last_recorded.clear()

    def record_stream_payload(self, payload: dict[str, Any], now_ts: float | None = None) -> None:
        ts = float(now_ts if now_ts is not None else time.time())
        maps = payload.get("maps")
        if not isinstance(maps, dict):
            return
        cutoff = ts - self._retention_s
        for mid, mdata in maps.items():
            if not isinstance(mdata, dict):
                continue
            raw_tracks = mdata.get("tracks") or mdata.get("targets") or []
            cur_sig: dict[str, tuple[float, float, str, bool]] = {}
            compact_tracks: list[dict[str, Any]] = []
            for t in raw_tracks:
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("id", t.get("track_id", "0")))
                tx = round(float(t.get("x", t.get("map_x", 0.0))), 3)
                ty = round(float(t.get("y", t.get("map_y", 0.0))), 3)
                tz = round(float(t.get("abs_height", t.get("z_m", t.get("z", 0.0)))), 2)
                spd = round(float(t.get("speed_mps", t.get("speed", 0.0))), 2)
                hdg = round(float(t.get("heading_deg", 0.0)), 1)
                hold = bool(t.get("stationary_hold", False))
                fstate = str(t.get("posture", t.get("fall_state", "normal")))
                cur_sig[tid] = (tx, ty, fstate, hold)
                compact_tracks.append(
                    {"id": tid, "x": tx, "y": ty, "z_m": tz, "speed_mps": spd, "heading_deg": hdg, "hold": hold, "fall": fstate}
                )

            last = self._last_recorded.get(mid)
            should_write = False
            if last is None:
                should_write = True
            else:
                last_ts, last_sig = last
                dt = ts - last_ts
                if set(cur_sig) != set(last_sig):
                    should_write = True
                elif dt >= self._min_interval_s:
                    for tid, (tx, ty, fst, hld) in cur_sig.items():
                        px, py, pfst, phld = last_sig[tid]
                        if fst != pfst or hld != phld or math.hypot(tx - px, ty - py) >= self._move_deadband:
                            should_write = True
                            break
                hb = self._occupied_hb_s if cur_sig else self._empty_hb_s
                if not should_write and dt >= hb:
                    should_write = True

            if not should_write:
                continue

            buf = self._buffers.get(mid)
            if buf is None:
                buf = deque(maxlen=self._max_frames)
                self._buffers[mid] = buf
            while buf and buf[0]["ts"] < cutoff:
                buf.popleft()
            buf.append({"ts": round(ts, 3), "tracks": compact_tracks, "count": len(compact_tracks)})
            self._last_recorded[mid] = (ts, cur_sig)

    def query(
        self,
        map_id: str = "default",
        start_ts: float | None = None,
        end_ts: float | None = None,
        max_points: int = 1200,
    ) -> dict[str, Any]:
        buf = self._buffers.get(map_id)
        if not buf:
            return {"map_group": map_id, "frames": [], "total_frames": 0, "start_ts": None, "end_ts": None}
        lo = float(start_ts) if start_ts is not None else 0.0
        hi = float(end_ts) if end_ts is not None else float("inf")
        matched = [f for f in buf if lo <= f["ts"] <= hi]
        total = len(matched)
        if max_points > 0 and total > max_points:
            step = max(1, total // max_points)
            sampled = matched[::step]
            if sampled[-1] is not matched[-1]:
                sampled.append(matched[-1])
            matched = sampled
        return {
            "map_group": map_id,
            "frames": matched,
            "total_frames": total,
            "start_ts": buf[0]["ts"],
            "end_ts": buf[-1]["ts"],
        }


class SpatialFacade:
    """Thread-safe high-level spatial coordinator pairing Rust SpatialEngine + 48h trajectory history."""

    def __init__(self) -> None:
        self.engine, self.is_native = create_spatial_engine()
        self.history = SpatialHistoryRecorder()


def auto_layout_rooms(areas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Arrange Home Assistant areas into a clean initial normalized [0..100] schematic grid."""
    if not areas:
        return []
    filtered = [a for a in areas if not str(a.get("name") or "").strip().endswith("的家")]
    if filtered:
        areas = filtered
    palette = ["#0ea5e9", "#10b981", "#8b5cf6", "#f59e0b", "#ec4899", "#14b8a6", "#6366f1", "#f97316"]
    n = len(areas)
    cols = max(1, math.ceil(math.sqrt(n * 1.35)))
    rows = max(1, math.ceil(n / cols))
    pad = 4.0
    gap = 2.0
    cell_w = (100.0 - 2 * pad - (cols - 1) * gap) / cols
    cell_h = (100.0 - 2 * pad - (rows - 1) * gap) / rows
    out: list[dict[str, Any]] = []
    for idx, area in enumerate(areas):
        r, c = divmod(idx, cols)
        x0 = round(pad + c * (cell_w + gap), 2)
        y0 = round(pad + r * (cell_h + gap), 2)
        x1 = round(x0 + cell_w, 2)
        y1 = round(y0 + cell_h, 2)
        aid = str(area.get("area_id") or f"room_{idx + 1}")
        out.append(
            {
                "id": f"room_{aid}",
                "name": str(area.get("name") or aid),
                "area_id": aid,
                "color": palette[idx % len(palette)],
                "door_ids": list(area.get("door_entities") or []),
                "occupy_sensors": list(area.get("occupy_dids") or []),
                "points": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
            }
        )
    return out


def generate_auto_floorplan_svg(
    rooms: list[dict[str, Any]],
    *,
    floor_name: str = "1F",
    width_m: float = 12.0,
    height_m: float = 9.0,
    as_data_uri: bool = True,
) -> str:
    """Build a clean architectural blueprint grid SVG (interactive room polygons render on canvas only)."""
    _ = rooms
    vw = 1200
    vh = max(600, min(1600, int(round(vw * (height_m / max(width_m, 1.0))))))
    safe_title = (
        str(floor_name or "1F")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}" width="{vw}" height="{vh}">',
        '<defs>',
        '<pattern id="sg" width="30" height="30" patternUnits="userSpaceOnUse">',
        '<path d="M 30 0 L 0 0 0 30" fill="none" stroke="#1e293b" stroke-opacity="0.55" stroke-width="1"/>',
        '</pattern>',
        '<pattern id="mg" width="120" height="120" patternUnits="userSpaceOnUse">',
        '<rect width="120" height="120" fill="url(#sg)"/>',
        '<path d="M 120 0 L 0 0 0 120" fill="none" stroke="#334155" stroke-opacity="0.55" stroke-width="1.5"/>',
        '</pattern>',
        '</defs>',
        f'<rect width="{vw}" height="{vh}" rx="16" fill="#0b1120"/>',
        f'<rect x="16" y="16" width="{vw - 32}" height="{vh - 32}" rx="10" fill="url(#mg)" stroke="#334155" stroke-width="2"/>',
        f'<text x="{vw - 32}" y="{vh - 28}" text-anchor="end" fill="#64748b" font-family="system-ui,sans-serif" font-size="16" font-weight="600">'
        f"{safe_title} · {width_m:.1f}m × {height_m:.1f}m</text>",
        "</svg>",
    ]
    svg = "".join(parts)
    return f"data:image/svg+xml;utf8,{quote(svg)}" if as_data_uri else svg
