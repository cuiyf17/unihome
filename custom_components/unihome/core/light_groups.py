"""Local Light Group entities and manager for UniHome."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
import contextlib
import hashlib
import logging
import re
from typing import Any

from homeassistant.components import light as ha_light
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo

from .._util import iter_device_entries, iter_entity_entries
from ..const import DOMAIN

_LOG = logging.getLogger(__name__)

_ENTITY_ID_RE = re.compile(r"^(light|switch)\.[a-z0-9_]+$")
_SLUG_RE = re.compile(r"[^a-z0-9_]+")
_MAX_GROUPS = 128
_MAX_MEMBERS = 64
_COLOR_CAPABLE_MODES = frozenset({"rgb", "hs", "xy", "rgbw", "rgbww"})
_BRIGHT_CAPABLE_MODES = _COLOR_CAPABLE_MODES | frozenset({"brightness", "color_temp", "white"})


def _slug_gid(raw: str, fallback_seed: str = "") -> str:
    slug = _SLUG_RE.sub("_", str(raw or "").strip().lower()).strip("_")[:48]
    if slug:
        return slug
    seed = fallback_seed or str(raw or "group")
    return f"lg_{hashlib.blake2b(seed.encode('utf-8'), digest_size=4).hexdigest()}"


def _norm_entity_list(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        eid = str(item or "").strip().lower()
        if not eid or eid in seen or not _ENTITY_ID_RE.match(eid):
            continue
        seen.add(eid)
        out.append(eid)
        if len(out) >= _MAX_MEMBERS:
            break
    return out


def validate_light_group_entities(raw: Any) -> tuple[list[str], str | None]:
    """Validate and normalize light-group member entity IDs without silently truncating."""
    if not isinstance(raw, (list, tuple, set)):
        return [], "entities 必须是列表"
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        eid = str(item or "").strip().lower()
        if not eid or not _ENTITY_ID_RE.match(eid):
            return [], f"无效的实体 ID: {eid or item}"
        if eid in seen:
            continue
        seen.add(eid)
        out.append(eid)
    if len(out) < 2:
        return [], "请至少选择 2 个灯或开关实体组成灯组"
    if len(out) > _MAX_MEMBERS:
        return [], f"灯组成员不能超过 {_MAX_MEMBERS} 个实体"
    return out, None


def detect_light_group_cycle(
    gid: str,
    entities: Sequence[str],
    groups: Mapping[str, Mapping[str, Any]],
    *,
    hass: Any = None,
    lg_mgr: Any = None,
) -> bool:
    """Return True if ``gid`` references itself directly or transitively through other groups."""
    eid_to_gid: dict[str, str] = {}
    all_gids = {str(g) for g in groups if str(g)}
    if gid:
        all_gids.add(gid)
    for g in all_gids:
        for alias in (f"group.uh_{g}", f"light.unihome_lg_{g}", f"light.uh_{g}", f"light.{g}"):
            eid_to_gid[alias.lower()] = g
        if lg_mgr is not None:
            ent = (getattr(lg_mgr, "_entities", None) or {}).get(g)
            ent_eid = str(getattr(ent, "entity_id", "") or "").strip().lower()
            if ent_eid:
                eid_to_gid[ent_eid] = g
    if hass is not None:
        with contextlib.suppress(Exception):
            from homeassistant.helpers import entity_registry as er

            ereg = er.async_get(hass)
            for reg_e in iter_entity_entries(ereg):
                uid = str(getattr(reg_e, "unique_id", "") or "")
                if uid.startswith("unihome_lg_"):
                    g = uid.removeprefix("unihome_lg_")
                    reid = str(getattr(reg_e, "entity_id", "") or "").strip().lower()
                    if reid:
                        eid_to_gid[reid] = g
            for g in all_gids:
                reg_eid = ereg.async_get_entity_id("light", DOMAIN, f"unihome_lg_{g}")
                if reg_eid:
                    eid_to_gid[str(reg_eid).strip().lower()] = g

    adj: dict[str, set[str]] = {}
    for g in all_gids:
        raw_eids = entities if g == gid else ((groups.get(g) or {}).get("entities") or ())
        targets: set[str] = set()
        for e in raw_eids:
            e_low = str(e or "").strip().lower()
            if not e_low:
                continue
            target_g = eid_to_gid.get(e_low)
            if target_g is not None:
                targets.add(target_g)
            elif e_low == gid.lower():
                targets.add(gid)
        adj[g] = targets

    visited: set[str] = set()
    stack = list(adj.get(gid, ()))
    while stack:
        cur = stack.pop()
        if cur == gid:
            return True
        if cur in visited:
            continue
        visited.add(cur)
        stack.extend(adj.get(cur, ()))
    return False


def _norm_did_list(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        did = str(item or "").strip()[:128]
        if did and did not in seen:
            seen.add(did)
            out.append(did)
            if len(out) >= _MAX_MEMBERS:
                break
    return out


def normalize_light_groups(raw: Any) -> dict[str, dict[str, Any]]:
    """Return normalized ``options['light_groups']`` mapping."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for raw_k, row in raw.items():
        if not isinstance(row, Mapping):
            continue
        gid = _slug_gid(str(row.get("id") or raw_k or ""))
        if not gid or gid in out:
            continue
        entities = _norm_entity_list(row.get("entities"))
        if not entities:
            continue
        name = str(row.get("name") or gid).strip()[:120]
        if not name:
            continue
        out[gid] = {
            "id": gid,
            "name": name,
            "room": str(row.get("room") or "").strip()[:64],
            "home": str(row.get("home") or "").strip()[:128],
            "entities": entities,
            "member_dids": _norm_did_list(row.get("member_dids")),
            "all_mode": bool(row.get("all_mode", False)),
        }
        if len(out) >= _MAX_GROUPS:
            break
    return out


def _member_mode_strs(attrs: Mapping[str, Any]) -> set[str]:
    raw = attrs.get("supported_color_modes")
    if not isinstance(raw, (list, tuple, set, frozenset)):
        return set()
    return {str(m).strip().lower() for m in raw if m}


def _filter_color_modes(modes: set[ColorMode]) -> set[ColorMode]:
    if not modes:
        return {ColorMode.ONOFF}
    ha_filter = getattr(ha_light, "filter_supported_color_modes", None)
    if callable(ha_filter):
        with contextlib.suppress(Exception):
            filtered = ha_filter(modes)
            if filtered:
                return set(filtered)
    non_basic = {m for m in modes if m not in (ColorMode.ONOFF, ColorMode.BRIGHTNESS)}
    if non_basic:
        return non_basic
    if ColorMode.BRIGHTNESS in modes:
        return {ColorMode.BRIGHTNESS}
    return {ColorMode.ONOFF}


def _safe_int_attr(attrs: Mapping[str, Any], key: str) -> int | None:
    val = attrs.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        return round(float(val))
    except (TypeError, ValueError):
        return None


def _safe_rgb_attr(attrs: Mapping[str, Any]) -> tuple[int, int, int] | None:
    rgb = attrs.get("rgb_color")
    if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
        with contextlib.suppress(TypeError, ValueError):
            return (
                max(0, min(255, round(float(rgb[0])))),
                max(0, min(255, round(float(rgb[1])))),
                max(0, min(255, round(float(rgb[2])))),
            )
    return None


class UniHomeLightGroupEntity(LightEntity):
    """Unified Home Assistant ``light`` group entity supporting mixed lights & light switches."""

    __slots__ = (
        "_all_mode",
        "_cached_mstates",
        "_cached_raw_states",
        "_cfg",
        "_coalesce_handle",
        "_disabled",
        "_entity_ids",
        "_last_written_edge",
        "_member_dids",
        "_unsub_track",
        "group_id",
        "rt",
    )

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _unrecorded_attributes = getattr(LightEntity, "_unrecorded_attributes", frozenset()) | frozenset(
        {"entity_id", "member_dids", "all_mode", "group_id"}
    )

    def __init__(self, rt: Any, group_id: str, cfg: Mapping[str, Any]) -> None:
        cam_or_base = getattr(LightEntity, "__init__", None)
        if callable(cam_or_base) and cam_or_base is not object.__init__:
            LightEntity.__init__(self)
        self.rt = rt
        self.group_id = group_id
        self._cfg: dict[str, Any] = dict(cfg)
        self._entity_ids: list[str] = list(cfg.get("entities") or ())
        self._member_dids: list[str] = list(cfg.get("member_dids") or ())
        self._all_mode: bool = bool(cfg.get("all_mode", False))
        self._disabled = False
        self._unsub_track: Callable[[], None] | None = None
        self._cached_mstates: list[tuple[str, Any]] | None = None
        self._cached_raw_states: list[Any] | None = None
        self._coalesce_handle: Any = None
        self._last_written_edge: tuple[bool | None, bool] | None = None

    @property
    def unique_id(self) -> str:
        return f"unihome_lg_{self.group_id}"

    @property
    def device_info(self) -> DeviceInfo:
        room = str(self._cfg.get("room") or "").strip()
        kw: dict[str, Any] = {
            "identifiers": {(DOMAIN, f"group.uh_{self.group_id}")},
            "name": str(self._cfg.get("name") or self.group_id),
            "manufacturer": "UniHome",
            "model": "unihome.light.group",
        }
        if room:
            kw["suggested_area"] = room
        return DeviceInfo(**kw)

    def update_group_config(self, cfg: Mapping[str, Any]) -> None:
        old_eids = list(self._entity_ids)
        self._cfg = dict(cfg)
        self._entity_ids = list(cfg.get("entities") or ())
        self._member_dids = list(cfg.get("member_dids") or ())
        self._all_mode = bool(cfg.get("all_mode", False))
        self._disabled = False
        self._cancel_coalesce()
        self._cached_mstates = None
        self._cached_raw_states = None
        self._last_written_edge = None
        if old_eids != self._entity_ids and getattr(self, "hass", None) is not None:
            self._resubscribe()
        if getattr(self, "hass", None) is not None:
            self.async_write_ha_state()

    def mark_disabled(self) -> None:
        self._disabled = True
        self._unsub()

    def _cancel_coalesce(self) -> None:
        handle, self._coalesce_handle = self._coalesce_handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()

    def _unsub(self) -> None:
        self._cancel_coalesce()
        self._cached_mstates = None
        self._cached_raw_states = None
        self._last_written_edge = None
        unsub, self._unsub_track = self._unsub_track, None
        if callable(unsub):
            with contextlib.suppress(Exception):
                unsub()

    def _resubscribe(self) -> None:
        self._unsub()
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids or self._disabled:
            return
        with contextlib.suppress(Exception):
            from homeassistant.helpers.event import async_track_state_change_event

            self._unsub_track = async_track_state_change_event(hass, self._entity_ids, self._on_member_event)
            return
        bus = getattr(hass, "bus", None)
        listen = getattr(bus, "async_listen", None) if bus is not None else None
        if callable(listen):
            wanted = set(self._entity_ids)

            @callback
            def _on_bus_state(ev: Any) -> None:
                eid = (getattr(ev, "data", None) or {}).get("entity_id")
                if eid in wanted:
                    self._on_member_event(ev)

            self._unsub_track = listen("state_changed", _on_bus_state)

    @callback
    def async_write_ha_state(self) -> None:
        """Cache member states for a single write pass so properties avoid re-reading hass.states."""
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        raw_states: list[Any] = []
        m_states: list[tuple[str, Any]] = []
        if states is not None:
            for eid in self._entity_ids:
                st = states.get(eid)
                raw_states.append(st)
                if st is not None:
                    m_states.append((eid, st))
        self._cached_raw_states = raw_states if states is not None else []
        self._cached_mstates = m_states
        try:
            self._last_written_edge = (self.is_on, self.available)
            super().async_write_ha_state()
        finally:
            self._cached_raw_states = None
            self._cached_mstates = None

    @callback
    def _flush_coalesced_state(self) -> None:
        self._coalesce_handle = None
        if not self._disabled and getattr(self, "hass", None) is not None:
            self.async_write_ha_state()

    def _fast_edge_pair(self) -> tuple[bool | None, bool]:
        if not self._entity_ids:
            return (None, False if self._disabled else False)
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        if states is None:
            return (None, False)
        raw_states = [states.get(eid) for eid in self._entity_ids]
        avail = (
            False
            if self._disabled
            else any(st is not None and str(getattr(st, "state", "")) != STATE_UNAVAILABLE for st in raw_states)
        )
        mode = all if self._all_mode else any
        valid = mode(
            st is not None
            and str(getattr(st, "state", "")).lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
            for st in raw_states
        )
        if not valid:
            return (None, avail)
        is_on_val = mode(
            st is not None and str(getattr(st, "state", "")).lower() == "on"
            for st in raw_states
        )
        return (is_on_val, avail)

    @callback
    def _on_member_event(self, _event: Any = None) -> None:
        hass = getattr(self, "hass", None)
        if self._disabled or hass is None:
            return
        if self._coalesce_handle is not None:
            return
        cur_edge = self._fast_edge_pair()
        if self._last_written_edge is None or cur_edge != self._last_written_edge:
            self._cancel_coalesce()
            self.async_write_ha_state()
            return
        loop = getattr(hass, "loop", None)
        if loop is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
        if loop is not None and callable(getattr(loop, "call_soon", None)):
            self._coalesce_handle = loop.call_soon(self._flush_coalesced_state)
        else:
            self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._resubscribe()

    async def async_will_remove_from_hass(self) -> None:
        self._unsub()
        await super().async_will_remove_from_hass()

    def _member_states(self) -> list[tuple[str, Any]]:
        if self._cached_mstates is not None:
            return self._cached_mstates
        hass = getattr(self, "hass", None)
        states = getattr(hass, "states", None) if hass is not None else None
        if states is None:
            return []
        out: list[tuple[str, Any]] = []
        for eid in self._entity_ids:
            st = states.get(eid)
            if st is not None:
                out.append((eid, st))
        return out

    @property
    def available(self) -> bool:
        if self._disabled:
            return False
        m_states = self._member_states()
        return any(str(getattr(st, "state", "")) != STATE_UNAVAILABLE for _, st in m_states)

    @property
    def is_on(self) -> bool | None:
        if not self._entity_ids:
            return None
        if self._cached_raw_states is not None:
            raw_states = self._cached_raw_states
        else:
            hass = getattr(self, "hass", None)
            states = getattr(hass, "states", None) if hass is not None else None
            if states is None:
                return None
            raw_states = [states.get(eid) for eid in self._entity_ids]
        mode = all if self._all_mode else any
        valid = mode(
            st is not None
            and str(getattr(st, "state", "")).lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
            for st in raw_states
        )
        if not valid:
            return None
        return mode(
            st is not None and str(getattr(st, "state", "")).lower() == "on"
            for st in raw_states
        )

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        modes: set[ColorMode] = set()
        for eid, st in self._member_states():
            if not eid.startswith("light."):
                continue
            attrs = getattr(st, "attributes", None) or {}
            ms = _member_mode_strs(attrs)
            if ms & _COLOR_CAPABLE_MODES:
                modes.add(ColorMode.RGB)
            if "color_temp" in ms:
                modes.add(ColorMode.COLOR_TEMP)
            if "brightness" in ms:
                modes.add(ColorMode.BRIGHTNESS)
            if "onoff" in ms:
                modes.add(ColorMode.ONOFF)
        return _filter_color_modes(modes)

    @property
    def min_color_temp_kelvin(self) -> int:
        lo_vals: list[int] = []
        for eid, st in self._member_states():
            if eid.startswith("light."):
                v = _safe_int_attr(getattr(st, "attributes", None) or {}, "min_color_temp_kelvin")
                if v and v > 0:
                    lo_vals.append(v)
        return min(lo_vals) if lo_vals else 2700

    @property
    def max_color_temp_kelvin(self) -> int:
        hi_vals: list[int] = []
        for eid, st in self._member_states():
            if eid.startswith("light."):
                v = _safe_int_attr(getattr(st, "attributes", None) or {}, "max_color_temp_kelvin")
                if v and v > 0:
                    hi_vals.append(v)
        return max(hi_vals) if hi_vals else 6500

    @property
    def brightness(self) -> int | None:
        vals: list[int] = []
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                b = _safe_int_attr(getattr(st, "attributes", None) or {}, "brightness")
                if b is not None and b > 0:
                    vals.append(b)
        return round(sum(vals) / len(vals)) if vals else None

    @property
    def color_temp_kelvin(self) -> int | None:
        vals: list[int] = []
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                k = _safe_int_attr(getattr(st, "attributes", None) or {}, "color_temp_kelvin")
                if k is not None and k > 0:
                    vals.append(k)
        return round(sum(vals) / len(vals)) if vals else None

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        vals: list[tuple[int, int, int]] = []
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                rgb = _safe_rgb_attr(getattr(st, "attributes", None) or {})
                if rgb is not None:
                    vals.append(rgb)
        if not vals:
            return None
        n = len(vals)
        return (
            round(sum(c[0] for c in vals) / n),
            round(sum(c[1] for c in vals) / n),
            round(sum(c[2] for c in vals) / n),
        )

    @property
    def color_mode(self) -> ColorMode:
        supported = self.supported_color_modes
        if ColorMode.RGB in supported:
            for eid, st in self._member_states():
                if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                    cm = str((getattr(st, "attributes", None) or {}).get("color_mode") or "").lower()
                    if cm in _COLOR_CAPABLE_MODES:
                        return ColorMode.RGB
        if ColorMode.COLOR_TEMP in supported:
            return ColorMode.COLOR_TEMP
        return next(iter(supported))

    @property
    def effect_list(self) -> list[str] | None:
        seen: list[str] = []
        seen_set: set[str] = set()
        for eid, st in self._member_states():
            if not eid.startswith("light."):
                continue
            effects = (getattr(st, "attributes", None) or {}).get("effect_list")
            if isinstance(effects, (list, tuple)):
                for fx in effects:
                    fx_s = str(fx or "").strip()
                    if fx_s and fx_s not in seen_set:
                        seen_set.add(fx_s)
                        seen.append(fx_s)
        return seen or None

    @property
    def effect(self) -> str | None:
        for eid, st in self._member_states():
            if eid.startswith("light.") and str(getattr(st, "state", "")).lower() == "on":
                fx = (getattr(st, "attributes", None) or {}).get("effect")
                if isinstance(fx, str) and fx.strip():
                    return fx
        return None

    @property
    def supported_features(self) -> LightEntityFeature:
        feat = LightEntityFeature(LightEntityFeature.TRANSITION)
        if self.effect_list:
            feat |= LightEntityFeature.EFFECT
        return feat

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "entity_id": list(self._entity_ids),
            "member_dids": list(self._member_dids),
            "all_mode": self._all_mode,
            "group_id": self.group_id,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids:
            return
        ctx = getattr(self, "_context", None)
        attr_t = getattr(ha_light, "ATTR_TRANSITION", "transition")
        tasks: list[Any] = []
        sw_eids = [e for e in self._entity_ids if e.startswith("switch.")]
        if sw_eids:
            tasks.append(
                hass.services.async_call("switch", "turn_on", {"entity_id": sw_eids}, blocking=True, context=ctx)
            )
        states = getattr(hass, "states", None)
        buckets: dict[tuple[tuple[str, Any], ...], tuple[dict[str, Any], list[str]]] = {}
        for le in self._entity_ids:
            if not le.startswith("light."):
                continue
            st = states.get(le) if states is not None else None
            attrs = getattr(st, "attributes", None) or {}
            ms = _member_mode_strs(attrs)
            sf = int(attrs.get("supported_features") or 0)
            params: dict[str, Any] = {}
            if attr_t in kwargs and (sf & int(LightEntityFeature.TRANSITION)):
                params[attr_t] = kwargs[attr_t]
            if ATTR_BRIGHTNESS in kwargs and (not ms or (ms & _BRIGHT_CAPABLE_MODES)):
                params[ATTR_BRIGHTNESS] = kwargs[ATTR_BRIGHTNESS]
            if ATTR_COLOR_TEMP_KELVIN in kwargs and (not ms or "color_temp" in ms):
                lo_k = _safe_int_attr(attrs, "min_color_temp_kelvin") or 2000
                hi_k = _safe_int_attr(attrs, "max_color_temp_kelvin") or 6500
                req_k = round(float(kwargs[ATTR_COLOR_TEMP_KELVIN]))
                params[ATTR_COLOR_TEMP_KELVIN] = max(lo_k, min(hi_k, req_k))
            if ATTR_RGB_COLOR in kwargs and (ms & _COLOR_CAPABLE_MODES):
                params[ATTR_RGB_COLOR] = tuple(kwargs[ATTR_RGB_COLOR])
            if ATTR_EFFECT in kwargs:
                fx_list = attrs.get("effect_list") or ()
                if kwargs[ATTR_EFFECT] in fx_list:
                    params[ATTR_EFFECT] = kwargs[ATTR_EFFECT]
            bkey = tuple(sorted(params.items()))
            bucket = buckets.get(bkey)
            if bucket is None:
                buckets[bkey] = (params, [le])
            else:
                bucket[1].append(le)
        for params, eids in buckets.values():
            target: str | list[str] = eids[0] if len(eids) == 1 else eids
            tasks.append(
                hass.services.async_call(
                    "light",
                    "turn_on",
                    {"entity_id": target, **params},
                    blocking=True,
                    context=ctx,
                )
            )
        if tasks:
            await asyncio.gather(*tasks)

    async def async_turn_off(self, **kwargs: Any) -> None:
        hass = getattr(self, "hass", None)
        if hass is None or not self._entity_ids:
            return
        ctx = getattr(self, "_context", None)
        attr_t = getattr(ha_light, "ATTR_TRANSITION", "transition")
        tasks: list[Any] = []
        light_eids = [e for e in self._entity_ids if e.startswith("light.")]
        sw_eids = [e for e in self._entity_ids if e.startswith("switch.")]
        if light_eids:
            svc_data: dict[str, Any] = {"entity_id": light_eids}
            if attr_t in kwargs:
                svc_data[attr_t] = kwargs[attr_t]
            tasks.append(
                hass.services.async_call("light", "turn_off", svc_data, blocking=True, context=ctx)
            )
        if sw_eids:
            tasks.append(
                hass.services.async_call("switch", "turn_off", {"entity_id": sw_eids}, blocking=True, context=ctx)
            )
        if tasks:
            await asyncio.gather(*tasks)


class LightGroupManager:
    """Entry-scoped manager for user-configured UniHome Light Groups."""

    def __init__(self, hass: Any, entry: Any, runtime: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.runtime = runtime
        self._light_adder: Callable[[list[Any]], None] | None = None
        self._entities: dict[str, UniHomeLightGroupEntity] = {}
        self._last_reg_sync_sig: tuple[Any, ...] | None = None
        self._last_applied_config: dict[str, dict[str, Any]] | None = None

    def config(self) -> dict[str, dict[str, Any]]:
        return normalize_light_groups(self.runtime.option("light_groups"))

    def attach_light_platform(self, async_add_entities: Callable[[list[Any]], None]) -> None:
        self._light_adder = async_add_entities
        self.sync_entities()

    def apply_options(self) -> None:
        self._last_reg_sync_sig = None
        self.sync_entities()
        self._sync_registries()
        self._last_applied_config = self.config()

    def apply_options_if_needed(self) -> None:
        """Apply light-group options only when config has changed since last application."""
        if self._last_applied_config == self.config():
            return
        self.apply_options()

    async def async_stop(self) -> None:
        for ent in self._entities.values():
            ent.mark_disabled()
        self._entities.clear()
        self._light_adder = None
        self._last_reg_sync_sig = None
        self._last_applied_config = None

    def sync_entities(self) -> None:
        if self._light_adder is None:
            return
        want = self.config()
        to_add: list[UniHomeLightGroupEntity] = []
        for gid, row in want.items():
            ent = self._entities.get(gid)
            if ent is None:
                ent = UniHomeLightGroupEntity(self.runtime, gid, row)
                self._entities[gid] = ent
                to_add.append(ent)
            else:
                ent.update_group_config(row)
        for gid in [k for k in self._entities if k not in want]:
            ent = self._entities.pop(gid)
            ent.mark_disabled()
            rem = getattr(ent, "async_remove", None)
            if callable(rem) and getattr(ent, "hass", None) is not None and self.hass is not None:
                spawn = getattr(self.hass, "async_create_task", None)
                if callable(spawn):
                    with contextlib.suppress(Exception):
                        spawn(rem(force_remove=True))
        if to_add:
            self._light_adder(to_add)
        self._sync_registries()

    def _sync_registries(self) -> None:
        if self.hass is None or getattr(self.runtime, "_stopped", False):
            return
        want = self.config()
        entry_id = getattr(self.entry, "entry_id", None)
        sig = (
            entry_id,
            tuple((gid, row["name"], row["room"], tuple(row["entities"])) for gid, row in sorted(want.items())),
        )
        if sig == self._last_reg_sync_sig:
            return
        try:
            from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

            dreg = dr.async_get(self.hass)
            ereg = er.async_get(self.hass)
            areg = ar.async_get(self.hass)
            valid_uids = {f"unihome_lg_{gid}" for gid in want}
            valid_dev_idents = {f"group.uh_{gid}" for gid in want}

            ent_for_entry = getattr(er, "async_entries_for_config_entry", None)
            ent_entries = (
                list(ent_for_entry(ereg, entry_id))
                if callable(ent_for_entry) and entry_id
                else list(iter_entity_entries(ereg))
            )
            for reg_e in ent_entries:
                if getattr(reg_e, "platform", "") != DOMAIN:
                    continue
                if entry_id and getattr(reg_e, "config_entry_id", None) != entry_id:
                    continue
                uid = str(getattr(reg_e, "unique_id", "") or "")
                if uid.startswith("unihome_lg_") and uid not in valid_uids:
                    ereg.async_remove(reg_e.entity_id)

            dev_for_entry = getattr(dr, "async_entries_for_config_entry", None)
            dev_entries = (
                list(dev_for_entry(dreg, entry_id))
                if callable(dev_for_entry) and entry_id
                else list(iter_device_entries(dreg))
            )
            rm_dev = getattr(dreg, "async_remove_device", None)
            for dev in dev_entries:
                for ns, ident in getattr(dev, "identifiers", ()) or ():
                    if ns == DOMAIN and isinstance(ident, str) and ident.startswith("group.uh_"):
                        if ident not in valid_dev_idents and callable(rm_dev):
                            rm_dev(dev.id)
                        break

            upd_dev = getattr(dreg, "async_update_device", None)
            area_map = {
                str(getattr(aobj, "name", "") or "").strip(): str(aid)
                for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                if str(getattr(aobj, "name", "") or "").strip()
            }
            for gid, row in want.items():
                dev = dreg.async_get_device(identifiers={(DOMAIN, f"group.uh_{gid}")})
                if dev is not None and callable(upd_dev):
                    kwargs: dict[str, Any] = {}
                    want_name = str(row.get("name") or gid)
                    if getattr(dev, "name", None) != want_name:
                        kwargs["name"] = want_name
                    want_area = area_map.get(str(row.get("room") or "").strip())
                    if want_area and getattr(dev, "area_id", None) != want_area:
                        kwargs["area_id"] = want_area
                    if kwargs:
                        upd_dev(dev.id, **kwargs)
            self._last_reg_sync_sig = sig
        except Exception:
            self._last_reg_sync_sig = None
            _LOG.debug("light group registry sync deferred", exc_info=True)

    def resolve_members_meta(
        self,
        entities: Sequence[str],
        *,
        explicit_dids: Sequence[str] = (),
    ) -> tuple[list[str], str, str]:
        """Resolve member DIDs plus unambiguous inferred ``(room, home)`` from member entities."""
        norm_entities = _norm_entity_list(entities)
        want_eids = set(norm_entities)
        dids: list[str] = list(_norm_did_list(explicit_dids))
        seen_dids = set(dids)
        rooms: set[str] = set()
        homes: set[str] = set()

        eid_to_did: dict[str, str] = {}
        eid_area_room: dict[str, str] = {}
        dreg = areg = None
        rt_mgr = getattr(self.runtime, "manager", None)
        for did, ent in (getattr(rt_mgr, "entities", None) or {}).items():
            eid = str(getattr(ent, "entity_id", "") or "").strip().lower()
            if eid and eid in want_eids:
                eid_to_did[eid] = str(did)
        for ent in (getattr(rt_mgr, "objects", None) or {}).values():
            eid = str(getattr(ent, "entity_id", "") or "").strip().lower()
            edid = str(getattr(ent, "did", "") or "").strip()
            if eid and edid and eid in want_eids:
                eid_to_did[eid] = edid
        if self.hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

                ereg = er.async_get(self.hass)
                dreg = dr.async_get(self.hass)
                areg = ar.async_get(self.hass)
                area_map = {
                    str(aid): str(getattr(aobj, "name", "") or "").strip()
                    for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                    if str(getattr(aobj, "name", "") or "").strip()
                }
                for eid in want_eids:
                    reg_e = ereg.async_get(eid)
                    if reg_e is None:
                        continue
                    dev = dreg.async_get(reg_e.device_id) if getattr(reg_e, "device_id", None) else None
                    aid = str(getattr(reg_e, "area_id", None) or getattr(dev, "area_id", None) or "")
                    if aid and aid in area_map:
                        eid_area_room[eid] = area_map[aid]
                    if eid in eid_to_did or dev is None:
                        continue
                    for ns, ident in getattr(dev, "identifiers", ()) or ():
                        if ns == DOMAIN and isinstance(ident, str):
                            eid_to_did[eid] = ident
                            break
                    else:
                        eid_to_did[eid] = f"ha_{dev.id}"

        hub_devs = getattr(getattr(self.runtime, "hub", None), "devices", None) or {}
        room_of_fn = None
        with contextlib.suppress(Exception):
            from ..runtime import room_of as room_of_fn
        reg_name_room_fn = getattr(self.runtime, "_reg_name_and_room", None)
        batch_home_fn = getattr(self.runtime, "resolve_devices_home_batch", None)
        home_fn = getattr(self.runtime, "resolve_device_home_for_did", None)

        member_queries: list[tuple[str, str | None]] = []
        for eid in norm_entities:
            mdid = eid_to_did.get(eid, "")
            if mdid and mdid not in seen_dids:
                seen_dids.add(mdid)
                dids.append(mdid)
            rm_val = eid_area_room.get(eid, "")
            if not rm_val and mdid and mdid in hub_devs:
                info = hub_devs[mdid]
                if callable(reg_name_room_fn):
                    with contextlib.suppress(Exception):
                        rm_val = str(
                            reg_name_room_fn(mdid, info, _dev_reg=dreg, _area_reg=areg)[1] or ""
                        ).strip()
                if not rm_val and callable(room_of_fn):
                    rm_val = str(room_of_fn(info) or "").strip()
            if rm_val:
                rooms.add(rm_val)
            member_queries.append((mdid, rm_val or None))

        if callable(batch_home_fn):
            for hm_val in batch_home_fn(member_queries):
                hm_s = str(hm_val or "").strip()
                if hm_s:
                    homes.add(hm_s)
        elif callable(home_fn):
            for mdid, rm_opt in member_queries:
                if mdid or rm_opt:
                    hm_val = str(home_fn(mdid, room=rm_opt) or "").strip()
                    if hm_val:
                        homes.add(hm_val)

        inferred_room = next(iter(rooms)) if len(rooms) == 1 else ""
        inferred_home = next(iter(homes)) if len(homes) == 1 else ""
        return dids, inferred_room, inferred_home

    def _build_panel_device_row(
        self,
        gid: str,
        cfg_row: Mapping[str, Any],
        *,
        dreg: Any,
        ereg: Any,
        area_map: Mapping[str, str],
        states: Any,
        excluded: set[str],
        resolved_home: str | None = None,
    ) -> dict[str, Any]:
        did = f"group.uh_{gid}"
        ha_dev = dreg.async_get_device(identifiers={(DOMAIN, did)}) if dreg is not None else None
        custom_name = str(getattr(ha_dev, "name_by_user", None) or "").strip() if ha_dev is not None else ""
        room = (
            area_map.get(str(getattr(ha_dev, "area_id", "") or ""), "")
            if ha_dev is not None
            else ""
        ) or str(cfg_row.get("room") or "").strip()
        disp_name = custom_name or str(cfg_row.get("name") or gid)
        ent = self._entities.get(gid)
        eid = str(getattr(ent, "entity_id", "") or "")
        if not eid and ereg is not None:
            with contextlib.suppress(Exception):
                eid = ereg.async_get_entity_id("light", DOMAIN, f"unihome_lg_{gid}") or ""
        st_obj = states.get(eid) if (states is not None and eid) else None
        if st_obj is not None:
            st_val = str(getattr(st_obj, "state", "") or "unknown")
            attrs = dict(getattr(st_obj, "attributes", None) or {})
            online = st_val != STATE_UNAVAILABLE
        elif ent is not None:
            ent_on = ent.is_on
            st_val = "on" if ent_on is True else ("off" if ent_on is False else "unknown")
            online = ent.available
            attrs = {
                "supported_color_modes": [str(m) for m in ent.supported_color_modes],
                "min_color_temp_kelvin": ent.min_color_temp_kelvin,
                "max_color_temp_kelvin": ent.max_color_temp_kelvin,
                "brightness": ent.brightness,
                "color_temp_kelvin": ent.color_temp_kelvin,
                "rgb_color": ent.rgb_color,
                "color_mode": str(ent.color_mode),
                "effect_list": ent.effect_list,
                "effect": ent.effect,
                **ent.extra_state_attributes,
            }
        else:
            st_val = "off"
            online = True
            attrs = {
                "entity_id": list(cfg_row["entities"]),
                "member_dids": list(cfg_row.get("member_dids") or ()),
                "all_mode": bool(cfg_row.get("all_mode", False)),
                "group_id": gid,
            }
        ent_list = [{
            "key": "light",
            "entity_id": eid,
            "name": disp_name,
            "platform": "light",
            "domain": "light",
            "primary": True,
            "disabled": False,
            "cur_val": st_val,
            "state": st_val,
            "attributes": attrs,
        }]
        row_out: dict[str, Any] = {
            "did": did,
            "ha_device_id": str(getattr(ha_dev, "id", "") or ""),
            "name": disp_name,
            "model": "unihome.light.group",
            "model_name": "本地联动灯组",
            "room": room or None,
            "protocol": "light_group",
            "parent_did": "",
            "category": "light",
            "online": online,
            "local": True,
            "path": "light_group",
            "paths": [{"name": "light_group", "kind": "local", "available": True, "p50_ms": None, "history": []}],
            "p50_ms": None,
            "p95_ms": None,
            "badge": {
                "locality": "local",
                "code": "only_path",
                "why": None,
                "order": ["light_group"],
                "p50_ms": None,
            },
            "fallbacks": [],
            "entity_groups": {"control": 1, "sensor": 0, "config": 0, "diagnostic": 0},
            "entities": ent_list,
            "entity_count": 1,
            "excluded": did in excluded,
            "bridged_ha": True,
            "group_members": list(cfg_row.get("member_dids") or ()),
            "light_group_id": gid,
            "light_group_entities": list(cfg_row["entities"]),
            "light_group_all_mode": bool(cfg_row.get("all_mode", False)),
        }
        home_val = str(cfg_row.get("home") or "").strip()
        if not home_val:
            if resolved_home is not None:
                home_val = str(resolved_home).strip()
            elif room and callable(home_fn := getattr(self.runtime, "resolve_device_home_for_did", None)):
                home_val = str(home_fn(did, room=room) or "").strip()
        if home_val:
            row_out["home"] = home_val
        return row_out

    def _panel_lookups(self) -> tuple[Any, Any, dict[str, str], Any, set[str]]:
        dreg = ereg = None
        area_map: dict[str, str] = {}
        states = getattr(self.hass, "states", None)
        if self.hass is not None:
            with contextlib.suppress(Exception):
                from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

                dreg = dr.async_get(self.hass)
                ereg = er.async_get(self.hass)
                areg = ar.async_get(self.hass)
                area_map = {
                    str(aid): str(getattr(aobj, "name", "") or "").strip()
                    for aid, aobj in (getattr(areg, "areas", None) or {}).items()
                    if str(getattr(aobj, "name", "") or "").strip()
                }
        excluded = getattr(self.runtime, "excluded", set())
        return dreg, ereg, area_map, states, excluded

    def panel_device_row(self, gid: str) -> dict[str, Any] | None:
        """Return a single configured Light Group row for incremental panel delta pushes."""
        want = self.config()
        cfg_row = want.get(gid)
        if cfg_row is None:
            return None
        dreg, ereg, area_map, states, excluded = self._panel_lookups()
        return self._build_panel_device_row(
            gid, cfg_row, dreg=dreg, ereg=ereg, area_map=area_map, states=states, excluded=excluded
        )

    def collect_panel_device_rows(self) -> list[dict[str, Any]]:
        """Return configured Light Groups formatted as UniHome main ``设备`` rows."""
        want = self.config()
        if not want:
            return []
        dreg, ereg, area_map, states, excluded = self._panel_lookups()
        resolved_by_gid: dict[str, str] = {}
        batch_home_fn = getattr(self.runtime, "resolve_devices_home_batch", None)
        if len(want) > 1 and callable(batch_home_fn):
            need_gids: list[str] = []
            need_items: list[tuple[str, str | None]] = []
            for gid, cfg_row in want.items():
                if str(cfg_row.get("home") or "").strip():
                    continue
                did = f"group.uh_{gid}"
                ha_dev = dreg.async_get_device(identifiers={(DOMAIN, did)}) if dreg is not None else None
                room = (
                    area_map.get(str(getattr(ha_dev, "area_id", "") or ""), "")
                    if ha_dev is not None
                    else ""
                ) or str(cfg_row.get("room") or "").strip()
                if room:
                    need_gids.append(gid)
                    need_items.append((did, room))
                else:
                    resolved_by_gid[gid] = ""
            if need_items:
                for gid, hm in zip(need_gids, batch_home_fn(need_items), strict=True):
                    resolved_by_gid[gid] = str(hm or "").strip()
        return [
            self._build_panel_device_row(
                gid,
                cfg_row,
                dreg=dreg,
                ereg=ereg,
                area_map=area_map,
                states=states,
                excluded=excluded,
                resolved_home=resolved_by_gid.get(gid),
            )
            for gid, cfg_row in want.items()
        ]
