# ruff: noqa: E402, F401, F811, F821, F822
"""Local Light Group entities and manager for UniHome."""
from __future__ import annotations

def _load_split_part(_part: str, _g: dict) -> None:
    import pathlib as _pl
    _base = _pl.Path(_g.get("__xiaomi_mesh_dir__") or _g["__file__"]).resolve()
    if _base.is_file():
        _base = _base.parent
    _p = _base / f"{_part}.py"
    _prev = _g.get("__load_split_active__")
    _g["__load_split_active__"] = True
    try:
        exec(compile(_p.read_bytes(), str(_p), "exec"), _g)
    finally:
        if _prev is None:
            _g.pop("__load_split_active__", None)
        else:
            _g["__load_split_active__"] = _prev


import asyncio
import collections
from collections.abc import Callable, Mapping, Sequence
import contextlib
import hashlib
import logging
import re
import time
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ATTR_TRANSITION,
    ColorMode,
    LightEntity,
    LightEntityFeature,
    filter_supported_color_modes,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, callback
from homeassistant.helpers.device_registry import DeviceInfo

from unihome.core.native import NativeKernelUnavailableError, get_native_core

from .._util import get_device_by_did, iter_device_entries, iter_entity_entries, iter_pairs
from ..const import DOMAIN
from .light_group_state import GroupMemberStore
from .primary_label import apply_primary_label, feature_enabled

try:
    _NATIVE_AGG_LIGHT_GROUP = getattr(get_native_core(), "aggregate_light_group_py", None)
except NativeKernelUnavailableError:
    _NATIVE_AGG_LIGHT_GROUP = None

_LOG = logging.getLogger(__name__)

_ENTITY_ID_RE = re.compile(r"^(light|switch)\.[a-z0-9_]+$")
_SLUG_RE = re.compile(r"[^a-z0-9_]+")
_MAX_GROUPS = 128
_MAX_MEMBERS = 64
_COLOR_CAPABLE_MODES = frozenset({"rgb", "hs", "xy", "rgbw", "rgbww"})
_BRIGHT_CAPABLE_MODES = _COLOR_CAPABLE_MODES | frozenset({"brightness", "color_temp", "white"})
_SYNC_DEBOUNCE_HA_S = 0.03
_SYNC_DEBOUNCE_LOCAL_S = 0.12
_SYNC_DEBOUNCE_MESH_CLOUD_S = 0.20
_LOCAL_NON_MESH_TRANSPORTS = frozenset({"miio_lan", "central_mips", "xiaomihub", "gateway_root"})
_MESH_CLOUD_TRANSPORTS = frozenset({"esphome_mesh", "cloud_mqtt", "cloud_http"})
_NON_UNIHOME_LOCAL_PLATFORMS = frozenset({
    "aqara",
    "daikin",
    "demo",
    "esphome",
    "gree",
    "group",
    "haier",
    "homeconnect_local",
    "homeconnect_ws",
    "homekit_controller",
    "hue",
    "kasa",
    "lifx",
    "light",
    "localtuya",
    "lutron_caseta",
    "matter",
    "midea_ac_lan",
    "mqtt",
    "nanoleaf",
    "roborock",
    "shelly",
    "sonos",
    "switch",
    "template",
    "tplink",
    "tuya_local",
    "wiz",
    "wled",
    "yeelight",
    "zha",
    "zigbee2mqtt",
})
_SYNC_CMD_VERIFY_S = 1.0
_SYNC_CMD_WINDOW_S = 3.5
_MAX_SYNC_RETRIES = 2
_SYNC_COOLDOWN_S = 15.0
_EXPOSE_ASSISTANTS = ("conversation", "cloud.alexa", "cloud.google_assistant")


def _slug_gid(raw: str, fallback_seed: str = "") -> str:
    slug = _SLUG_RE.sub("_", str(raw or "").strip().lower()).strip("_")[:48]
    if slug:
        return slug
    seed = fallback_seed or str(raw or "group")
    return f"lg_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:8]}"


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


def _norm_member_did_map(raw: Any, entities: Sequence[str]) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    allowed = {str(e or "").strip().lower() for e in entities if str(e or "").strip()}
    out: dict[str, str] = {}
    for raw_eid, raw_did in raw.items():
        eid = str(raw_eid or "").strip().lower()
        did = str(raw_did or "").strip()[:128]
        if eid and eid in allowed and did:
            out[eid] = did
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
            "member_did_map": _norm_member_did_map(row.get("member_did_map"), entities),
            "all_mode": bool(row.get("all_mode", False)),
            "sync_on_off": bool(row.get("sync_on_off", False)),
            "hide_members": bool(row.get("hide_members", False)),
        }
        if len(out) >= _MAX_GROUPS:
            break
    return out


def _member_mode_strs(attrs: Mapping[str, Any]) -> set[str]:
    raw = attrs.get("supported_color_modes")
    if not isinstance(raw, (list, tuple, set, frozenset)):
        return set()
    return {str(m).strip().lower() for m in raw if m}


def _mode_strs_to_color_modes(ms: set[str]) -> set[ColorMode]:
    modes: set[ColorMode] = set()
    if ms & _COLOR_CAPABLE_MODES:
        modes.add(ColorMode.RGB)
    if "color_temp" in ms:
        modes.add(ColorMode.COLOR_TEMP)
    if "brightness" in ms:
        modes.add(ColorMode.BRIGHTNESS)
    if "onoff" in ms:
        modes.add(ColorMode.ONOFF)
    return modes


def _filter_color_modes(modes: set[ColorMode]) -> set[ColorMode]:
    if not modes:
        return {ColorMode.ONOFF}
    with contextlib.suppress(Exception):
        filtered = filter_supported_color_modes(modes)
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


_load_split_part('_light_groups_unihomelightgroupentity_1_1', globals())
_load_split_part('_light_groups_unihomelightgroupentity_2_2', globals())
class _UniHomeLightGroupBase(_UniHomeLightGroupEntitySplitMixin1, _UniHomeLightGroupEntitySplitMixin2, LightEntity):
    __slots__ = ()


class UniHomeLightGroupEntity(_UniHomeLightGroupBase):
    """Unified Home Assistant ``light`` group entity supporting mixed lights & light switches."""
    __slots__ = (
        "_all_mode",
        "_cached_mstates",
        "_cached_raw_states",
        "_cap_effects",
        "_cap_max_k",
        "_cap_min_k",
        "_cap_modes",
        "_cfg",
        "_coalesce_handle",
        "_consensus_on",
        "_disabled",
        "_entity_ids",
        "_first_edge_eid",
        "_flex_clean_syncs",
        "_flex_skew_s",
        "_group_cmd_count",
        "_group_cmd_inflight",
        "_group_cmd_until",
        "_hide_members",
        "_last_member_edge_on",
        "_last_written_edge",
        "_member_did_map",
        "_member_dids",
        "_members",
        "_observed_in_write",
        "_own_sync_ctx_ids",
        "_pending_sync_eids",
        "_split_since",
        "_sync_cooldown_until",
        "_sync_handle",
        "_sync_on_off",
        "_sync_reschedule",
        "_sync_retries",
        "_sync_sending",
        "_sync_target_on",
        "_sync_target_until",
        "_sync_task",
        "_target_on",
        "_unsub_track",
        "group_id",
        "rt",
    )
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _unrecorded_attributes = getattr(LightEntity, "_unrecorded_attributes", frozenset()) | frozenset(
        {"entity_id", "member_dids", "all_mode", "sync_on_off", "hide_members", "group_id"}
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
        self._sync_on_off: bool = bool(cfg.get("sync_on_off", False))
        self._hide_members: bool = bool(cfg.get("hide_members", False))
        self._disabled = False
        self._unsub_track: Callable[[], None] | None = None
        self._cached_mstates: list[tuple[str, Any]] | None = None
        self._cached_agg: tuple[Any, ...] | None = None
        self._cached_raw_states: list[Any] | None = None
        self._observed_in_write: bool = False
        self._coalesce_handle: Any = None
        self._last_written_edge: tuple[bool | None, bool] | None = None
        self._consensus_on: bool | None = None
        self._target_on: bool | None = None
        self._group_cmd_until: float = 0.0
        self._group_cmd_count: int = 0
        self._group_cmd_inflight: bool = False
        self._last_member_edge_on: bool | None = None
        self._sync_handle: Any = None
        self._sync_task: asyncio.Task[None] | None = None
        self._sync_retries: int = 0
        self._sync_cooldown_until: float = 0.0
        self._sync_sending: bool = False
        self._own_sync_ctx_ids: collections.deque[str] = collections.deque(maxlen=8)
        self._sync_target_on: bool | None = None
        self._sync_target_until: float = 0.0
        self._pending_sync_eids: set[str] = set()
        self._sync_reschedule: bool = False
        self._split_since: float = 0.0
        self._flex_skew_s: float = 0.0
        self._first_edge_eid: str | None = None
        self._flex_clean_syncs: int = 0
        self._cap_modes: set[ColorMode] = set()
        self._cap_min_k: int | None = None
        self._cap_max_k: int | None = None
        self._cap_effects: list[str] = []
        self._member_did_map: dict[str, str] = {}
        self._members = GroupMemberStore()
        self._member_did_map = self._resolve_member_did_map(cfg)
        self._members.sync_members(
            self._entity_ids,
            self._member_dids,
            member_did_map=self._member_did_map,
            hide_members=self._hide_members,
            sync_on_off=self._sync_on_off,
            room=str(cfg.get("room") or ""),
        )
    @callback
    def _async_write_ha_state(self) -> None:
        """Cache member states for a single write pass so properties avoid re-reading hass.states."""
        self._cancel_coalesce()
        raw_states, m_states = self._snapshot_member_states()
        self._cached_raw_states = raw_states
        self._cached_mstates = m_states
        self._observed_in_write = False
        try:
            self._last_written_edge = (self.is_on, self.available)
            sup = getattr(super(), "_async_write_ha_state", None)
            if callable(sup):
                sup()
        finally:
            self._cached_raw_states = None
            self._cached_mstates = None
            self._cached_agg = None
            self._observed_in_write = False
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._refresh_consensus()
        self._resubscribe()
        if feature_enabled(self.rt, "primary_labels"):
            apply_primary_label(getattr(self, "hass", None), getattr(self, "entity_id", None))
    async def async_will_remove_from_hass(self) -> None:
        self._unsub()
        await super().async_will_remove_from_hass()


_load_split_part('_light_groups_lightgroupmanager_1_3', globals())
_load_split_part('_light_groups_lightgroupmanager_2_4', globals())
class LightGroupManager(_LightGroupManagerSplitMixin1, _LightGroupManagerSplitMixin2):
    """Entry-scoped manager for user-configured UniHome Light Groups."""
    def __init__(self, hass: Any, entry: Any, runtime: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.runtime = runtime
        self._light_adder: Callable[[list[Any]], None] | None = None
        self._entities: dict[str, UniHomeLightGroupEntity] = {}
        self._last_reg_sync_sig: tuple[Any, ...] | None = None
        self._last_applied_config: dict[str, dict[str, Any]] | None = None
        self._managed_hidden_eids: set[str] = set()
        self._hidden_store_loaded: bool = False
        self._hidden_store_task: asyncio.Task[None] | None = None
        self._hidden_store_lock: asyncio.Lock = asyncio.Lock()
        self._hidden_store_dirty: bool = False
        self._latest_wanted_hidden: set[str] = set()
        self._hidden_store: Any = None
        self._hidden_store_retry_handle: Any = None
        self._hidden_store_retry_attempts: int = 0
        self._stopped: bool = False
