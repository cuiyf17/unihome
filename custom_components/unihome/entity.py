# ruff: noqa: E402, F401, F811, F821, F822
"""Base entity and the per-entry entity manager (push model, no coordinator)."""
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
import contextlib
import copy
import logging
import re
import time
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sized
from contextlib import contextmanager
from functools import lru_cache
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity

from . import _util
from .const import DOMAIN, PLATFORMS
from .core.primary_label import apply_primary_label, feature_enabled
from .core.stack_adapter import kind_str
from unihome.core.customizes.names import clean_spec_label
from unihome.core.device_classify import is_lumi_motion_model, is_zigbee_or_lumi_device
from unihome.core.values import coerce_value, decode_value

if TYPE_CHECKING:
    from .runtime import UniHomeRuntime

_LOG = logging.getLogger(__name__)

EntityFactory = Callable[["UniHomeRuntime", Any, Any, bool], Entity]
_V = TypeVar("_V")

SPEC_MISSING_KEY = "spec_missing"
_NUMERIC_SENSOR_COALESCE_S = 5.0
_PUSH_KINDS = frozenset({"prop", "avail", "device", "event", "display"})
_ENTITY_CAT_MAP: dict[str, EntityCategory] = {
    "config": EntityCategory.CONFIG,
    "diagnostic": EntityCategory.DIAGNOSTIC,
}
_NONE_TYPE = type(None)
_SNAP_AVAIL: tuple[bool] = (True,)
_SNAP_UNAVAIL: tuple[bool] = (False,)
_SNAP_NONE: dict[bool, tuple[bool, type, None]] = {
    True: (True, _NONE_TYPE, None),
    False: (False, _NONE_TYPE, None),
}
_SNAP_BOOL: dict[tuple[bool, bool], tuple[bool, type, bool]] = {
    (True, True): (True, bool, True),
    (True, False): (True, bool, False),
    (False, True): (False, bool, True),
    (False, False): (False, bool, False),
}
_EMPTY_MAP: Mapping[Any, Any] = MappingProxyType({})
_EMPTY_REFS: frozenset[tuple[int, int]] = frozenset()
_ENTITY_SLOT_DEFAULTS: dict[str, Any] = {
    "_refs": _EMPTY_REFS,
    "_sorted_refs": (),
    "_last_snap": None,
    "_throttle_numeric": False,
    "_last_write_ts": None,
    "_coalesce_handle": None,
    "_enum_cache": None,
    "_optimistic": None,
}
_BLE_DEDUP_DCS = frozenset({
    "battery",
    "door",
    "lock",
    "motion",
    "occupancy",
    "temperature",
    "humidity",
    "illuminance",
    "moisture",
    "smoke",
})


def _freeze_desc(d: Any) -> Any:
    """Return a shallow copy of ``d`` whose mapping fields are shared read-only proxies."""
    nd = copy.copy(d)
    for attr in ("props", "actions", "events", "options"):
        val = getattr(nd, attr, None)
        if not val:
            setattr(nd, attr, _EMPTY_MAP)
        elif not isinstance(val, MappingProxyType):
            setattr(nd, attr, MappingProxyType(dict(val)))
    return nd


def spec_missing_desc() -> Any:
    """Diagnostic sensor for a device whose spec could not be fetched.

    The device keeps its HA device entry and availability; this entity says why it has no
    other entities and carries the model and urn a user needs for a report.
    """
    from unihome.core.entities import EntityDesc, Platform

    return EntityDesc(platform=Platform.SENSOR, key=SPEC_MISSING_KEY, name="Spec missing", siid=0,
                      options={"diagnostic": SPEC_MISSING_KEY})


def first_keyword(description: str, table: tuple[tuple[tuple[str, ...], _V], ...]) -> _V | None:
    """Value of the first ``(words, value)`` row with a word inside ``description`` (any case)."""
    d = description.lower()
    for words, value in table:
        if any(w in d for w in words):
            return value
    return None


def role_ref(desc: Any, role: str) -> tuple[int, int] | None:
    r = (getattr(desc, "props", None) or {}).get(role)
    if r is None:
        return None
    return int(r.siid), int(r.piid)


@lru_cache(maxsize=1024)
def _shared_refs(refs: tuple[tuple[int, int], ...]) -> tuple[frozenset[tuple[int, int]], tuple[tuple[int, int], ...]]:
    """One ``(frozenset, tuple)`` per distinct sorted ref tuple: devices of one model share them."""
    return frozenset(refs), refs


def coerce_device_class(enum_cls: Any, raw: Any) -> Any:
    """Convert a raw device_class string to *enum_cls*, returning None if unknown."""
    if not raw:
        return None
    try:
        return enum_cls(raw)
    except ValueError:
        return None


def _map_get(mapping: Mapping[Any, Any], key: Any, default: Any = None) -> Any:
    """Lookup *key* in *mapping* with int/str key fallback for JSON-deserialized dicts."""
    if key in mapping:
        return mapping[key]
    if not isinstance(key, bool) and isinstance(key, (int, float)):
        s = str(key)
        if s in mapping:
            return mapping[s]
    elif isinstance(key, str):
        try:
            ik = int(key)
            if ik in mapping:
                return mapping[ik]
        except ValueError:
            pass
    return default


def _value_matches(a: Any, b: Any) -> bool:
    """Compare option values, allowing int/str equality from JSON-deserialized dicts."""
    if a == b:
        return True
    if a is None or b is None or isinstance(a, bool) or isinstance(b, bool):
        return False
    if isinstance(a, (int, str)) and isinstance(b, (int, str)):
        return str(a) == str(b)
    return False


def _match_value_label(pairs: list[tuple[Any, str]], value: Any) -> str | None:
    """Return the label matching *value* (exact first, then int/str fallback)."""
    for v, d in pairs:
        if v == value:
            return d
    for v, d in pairs:
        if _value_matches(v, value):
            return d
    return None


def _find_value_by_text(pairs: list[tuple[Any, str]], text: str) -> tuple[bool, Any]:
    """Find ``(found, value)`` in *pairs* matching *text* case-insensitively."""
    want = text.strip().lower()
    for v, d in pairs:
        if d.strip().lower() == want:
            return True, v
    return False, None


def _disambiguate_labels(pairs: list[tuple[Any, str]]) -> list[tuple[Any, str]]:
    """Ensure option labels are non-empty and unique by appending ``(value)`` on collisions."""
    if not pairs:
        return pairs
    cleaned = [(v, (lbl.strip() if isinstance(lbl, str) else str(lbl).strip()) or str(v)) for v, lbl in pairs]
    counts: dict[str, int] = {}
    for _, lbl in cleaned:
        k = lbl.lower()
        counts[k] = counts.get(k, 0) + 1
    if all(c == 1 for c in counts.values()):
        return cleaned
    used: set[str] = set()
    out: list[tuple[Any, str]] = []
    for v, lbl in cleaned:
        if counts[lbl.lower()] > 1:
            cand = f"{lbl} ({v})"
            while cand.lower() in used:
                cand = f"{cand}*"
            lbl = cand
        used.add(lbl.lower())
        out.append((v, lbl))
    return out


LINK_STATS = ("last_seen", "path", "latency", "failed")


def link_descs(info: Any) -> list[Any]:
    """Diagnostic link statistics for one device (option ``link_stats``)."""
    from unihome.core.entities import EntityDesc, Platform

    names = {"last_seen": "Last seen", "path": "Active path", "latency": "Path latency",
             "failed": "Failed requests", "rssi": "Signal strength"}
    stats = list(LINK_STATS)
    if isinstance((getattr(info, "extra", None) or {}).get("rssi"), (int, float)):
        stats.append("rssi")
    return [EntityDesc(platform=Platform.SENSOR, key=f"link_{k}", name=names[k], siid=0,
                       options={"diagnostic": "link", "stat": k}) for k in stats]


def _normalize_split_names(info: Any) -> dict[int, str]:
    raw = (getattr(info, "extra", None) or {}).get("split_names") if info is not None else None
    if not isinstance(raw, Mapping) or not raw:
        return {}
    return {
        int(k): v.strip()
        for k, v in raw.items()
        if isinstance(k, (int, str)) and str(k).isdigit() and isinstance(v, str) and v.strip()
    }


_ORPHAN_SUFFIX_RE = re.compile(
    r"(?:switch|select|number|sensor|binary_sensor|text|time)_(\d+)_(\d+)"
)
_ORPHAN_BUTTON_RE = re.compile(r"button_(\d+)_(\d+)")


_PROMOTABLE_PLATFORMS = frozenset({
    "switch", "select", "number", "time", "button", "light", "sensor", "binary_sensor",
})
_PROMOTABLE_CONFIG_PLATFORMS = frozenset({"switch", "select", "number", "time", "button", "light"})
_PROMOTE_NOISE_RE = re.compile(
    r"debug|private|counter|bitmask|位掩码|字节\s*\[?\d|byte\s*\[?\d|预留|废弃|deprecated|"
    r"遥控(?:[1-8]\b|cmd|指令|获取)|删除遥控|模式[1-4]配置|自定义模式[1-4]|"
    r"助眠自定义参数|唤醒自定义参数|yeelight-scene|智能场景(?:开|亮度|色温)|"
    r"异常卡片|不再提醒|配网时间戳|充满断电持续时间和|是否全天开启|待机超过\d+天为|"
    r"上报状态获取|联动水浸|获取所有菜谱|是否授权|默认展示模式序号|参数重置|^自定义功能$",
    re.I,
)
_ZH_EXACT_ENT_NAMES: dict[str, str] = {
    "motion": "人体移动",
    "idle time": "空闲时长",
    "firmware": "固件更新",
    "has someone duration": "有人持续时长",
    "no one duration": "无人持续时长",
    "customized property": "自定义属性",
    "led": "指示灯",
    "smoke": "烟雾告警",
    "conductivity": "电导率",
    "door": "门状态",
    "door open": "门状态",
    "formaldehyde": "甲醛",
    "gas": "燃气告警",
    "humidity": "湿度",
    "illuminance": "光照度",
    "lock": "门锁状态",
    "moisture": "浸水状态",
    "power": "电源",
    "sleep": "睡眠状态",
    "supply": "供电",
    "temperature": "温度",
    "water leak": "漏水检测",
    "pause program": "暂停程序",
    "resume program": "继续程序",
    "start program": "启动程序",
    "stop program": "停止程序",
    "remaining time": "剩余时间",
    "program progress": "程序进度",
    "silence on demand": "按需静音",
    "child lock": "童锁",
}
_ZH_YEELIGHT_SCENE_MAP: dict[str, str] = {
    "bright-adjust": "亮度调节",
    "bright-scene": "亮度情景",
    "color-scene": "色彩情景",
    "ct-adjust": "色温调节",
    "ct-scene": "色温情景",
    "delay-off": "延时关灯",
    "delay-scene": "延时情景",
    "smart-switch": "灵动开关",
    "toggle": "开关切换",
}
_ZH_REDUNDANT_PREFIX_RE = re.compile(
    r"^(?:BLE专用开关传感器|BLE专用自定义服务|自定义灯光内容|自定义水泵内容|自定义喂食器内容|"
    r"自定义勿扰模式内容|自定义鱼缸内容|自定义服务|自定义功能|自定义设置|推送&自动化|"
    r"默认状态|功能\s*\d*)[\s·_:：-]*"
)
_ZH_DISHWASHER_PREFIX_RE = re.compile(r"^洗碗机\s+(?=[A-Za-z])")
_ZH_SET_PREFIX_RE = re.compile(r"^设置[\s·_:：-]*(?=.{3,})")
_ZH_CUSTOM_PREFIX_RE = re.compile(r"^自定义[\s·_:：-]*(?=.{2,})")
_ZH_RECIPE_ID_RE = re.compile(r"食谱id\b", re.I)
_ZH_REMOTE_CMD_RE = re.compile(r"遥控cmd\b", re.I)


def _polish_zh_entity_name(name: str, platform: str) -> str:
    """Clean redundant MIoT service prefixes and translate residual English entity names to Chinese."""
    if not isinstance(name, str) or not name.strip():
        return name
    s = name.strip()
    s = _ZH_DISHWASHER_PREFIX_RE.sub("", s)
    if s.lower().startswith("yeelight-scene "):
        tail = s[15:].strip()
        s = _ZH_YEELIGHT_SCENE_MAP.get(tail.lower(), tail)
    stripped = _ZH_REDUNDANT_PREFIX_RE.sub("", s).strip()
    if stripped != s and len(stripped) >= 2:
        s = stripped
    else:
        for pat in (_ZH_SET_PREFIX_RE, _ZH_CUSTOM_PREFIX_RE):
            cand = pat.sub("", s).strip()
            if cand != s and len(cand) >= 2:
                s = cand
                break
    s = s.replace("TDS检测入水水质", "入水水质 TDS").replace("TDS检测出水水质", "出水水质 TDS")
    s = _ZH_RECIPE_ID_RE.sub("食谱 ID", s)
    s = _ZH_REMOTE_CMD_RE.sub("遥控指令", s)
    low = s.lower()
    if low == "light":
        return "光照状态" if platform == "binary_sensor" else "照明开关"
    return _ZH_EXACT_ENT_NAMES.get(low, s)


def _sanitize_entity_name(name: str | None) -> str | None:
    """Delegate MIoT engineering-note cleanup to shared core label sanitizer."""
    if not isinstance(name, str) or not name:
        return name
    cleaned = clean_spec_label(name)
    return cleaned or name.strip() or name


def _sanitize_desc_names(descs: list[Any], *, is_zh: bool = False) -> list[Any]:
    out: list[Any] = []
    for d in descs:
        raw_name = getattr(d, "name", None)
        cleaned = _sanitize_entity_name(raw_name)
        if is_zh and isinstance(cleaned, str):
            cleaned = _polish_zh_entity_name(cleaned, kind_str(getattr(d, "platform", "")))
        if cleaned != raw_name:
            d = copy.copy(d)
            d.name = cleaned
        out.append(d)
    return out


def _promote_useful_vendor_descs(
    descs: list[Any], *, hide_non_standard: bool, is_router: bool = False
) -> list[Any]:
    """Retain core-disabled status on vendor aux entities to minimize active Recorder load."""
    return descs


def effective_platform(desc: Any) -> str | None:
    """Resolve the effective HA platform for *desc*, mapping ``binary_text`` to ``sensor`` and ``expose_as_light`` to ``light``."""
    platform = kind_str(desc.platform)
    opts = getattr(desc, "options", None) or {}
    if opts.get("binary_text") and platform == "binary_sensor":
        platform = "sensor"
    elif opts.get("expose_as_light") and platform == "switch":
        platform = "light"
    return platform if platform in PLATFORMS else None


def binary_invert_flag(desc: Any) -> bool:
    """Return whether a binary-sensor description inverts raw device bools for HA."""
    opts = getattr(desc, "options", None) or {}
    dc = str(getattr(desc, "device_class", "") or "").lower()
    base_inv = bool(opts.get("invert", dc == "door"))
    return (not base_inv) if opts.get("reverse_state") else base_inv


_EMPTY_LABEL_BUNDLE: tuple[list[tuple[Any, str]], list[str], dict[Any, str], dict[str, str], dict[str, Any]] = (
    [],
    [],
    {},
    {},
    {},
)


def _build_label_bundle_uncached(
    lst: Iterable[tuple[Any, Any]],
    tr: Mapping[Any, Any] | None,
) -> tuple[list[tuple[Any, str]], list[str], dict[Any, str], dict[str, str], dict[str, Any]]:
    raw = (
        [(v, str(_map_get(tr, v, d))) for v, d in lst]
        if isinstance(tr, Mapping)
        else [(v, str(d)) for v, d in lst]
    )
    if not raw:
        return _EMPTY_LABEL_BUNDLE
    pairs = _disambiguate_labels(raw)
    opts = [d for _, d in pairs]
    val_map: dict[Any, str] = {}
    str_map: dict[str, str] = {}
    rev_map: dict[str, Any] = {}
    for v, lbl in pairs:
        if isinstance(v, Hashable):
            val_map.setdefault(v, lbl)
        if not isinstance(v, bool) and isinstance(v, (int, str)):
            str_map.setdefault(str(v), lbl)
        rev_map.setdefault(lbl.strip().lower(), v)
    return pairs, opts, val_map, str_map, rev_map


@lru_cache(maxsize=512)
def _cached_label_bundle(
    lst_key: tuple[tuple[Any, Any], ...],
    tr_key: tuple[tuple[Any, str], ...] | None,
) -> tuple[list[tuple[Any, str]], list[str], dict[Any, str], dict[str, str], dict[str, Any]]:
    if not lst_key:
        return _EMPTY_LABEL_BUNDLE
    tr_map = dict(tr_key) if tr_key is not None else None
    return _build_label_bundle_uncached(lst_key, tr_map)


def _apply_split_names(info: Any, descs: list[Any]) -> list[Any]:
    """Rename multi-gang primary switch/light entities using Mi Home per-key ``split_names``."""
    splits = _normalize_split_names(info)
    if not splits:
        return descs
    dev_name = (getattr(info, "name", None) or "").strip()
    out: list[Any] = []
    for d in descs:
        if (
            bool(getattr(d, "primary", False))
            and kind_str(d.platform) in ("switch", "light")
            and getattr(d, "siid", 0) in splits
        ):
            custom = splits[d.siid]
            if custom and custom != dev_name:
                d = copy.copy(d)
                d.name = custom
                d.options = {**(getattr(d, "options", None) or {}), "split_name": True}
        out.append(d)
    return out


_load_split_part('_entity_unihomeentity_1_1', globals())
class UniHomeEntity(_UniHomeEntitySplitMixin1, Entity):
    """One HA entity backed by one core ``EntityDesc``."""
    __slots__ = (
        "_coalesce_handle",
        "_enum_cache",
        "_last_snap",
        "_last_write_ts",
        "_optimistic",
        "_refs",
        "_sorted_refs",
        "_throttle_numeric",
        "desc",
        "did",
        "rt",
    )
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_entity_registry_enabled_default = True
    _attr_entity_registry_visible_default = True
    _unrecorded_attributes = getattr(Entity, "_unrecorded_attributes", frozenset()) | frozenset({
        "rssi",
        "ble_rssi",
        "proxy_node",
        "proxy_nodes",
        "proxy_rssi",
        "heartbeat_count",
        "frame_counter",
        "p2p_debug",
        "last_seen_proxy",
        "mesh_route",
        "raw_spec",
    })
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        own = cls.__dict__.get("_unrecorded_attributes")
        if own is not None and not UniHomeEntity._unrecorded_attributes.issubset(own):
            return
        merged: set[str] = set()
        for base in cls.__mro__:
            attrs = getattr(base, "_unrecorded_attributes", None)
            if attrs:
                merged.update(attrs)
        if merged:
            cls._unrecorded_attributes = frozenset(merged)
    def __init__(self, rt: UniHomeRuntime, info: Any, desc: Any, use_device_name: bool = False) -> None:
        self.rt = rt
        self.did: str = info.did
        self.desc = desc
        self._refs: frozenset[tuple[int, int]] = _EMPTY_REFS
        self._sorted_refs: tuple[tuple[int, int], ...] = ()
        self._last_snap: tuple[Any, ...] | None = None
        self._throttle_numeric: bool = False
        self._last_write_ts: float | None = None
        self._coalesce_handle: Any = None
        self._enum_cache: tuple[Any, ...] | None = None
        self._optimistic: dict[tuple[int, int], tuple[Any, object]] | None = None
        self._attr_unique_id = f"{info.did}_{desc.key}"
        self._attr_name = None if use_device_name else desc.name
        mgr = getattr(rt, "manager", None)
        dinfo_for = getattr(mgr, "device_info_for", None)
        self._attr_device_info = dinfo_for(info) if callable(dinfo_for) else rt.device_info(info)
        if getattr(desc, "disabled", False):
            self._attr_entity_registry_enabled_default = False
        opts = getattr(desc, "options", None)
        if (
            kind_str(getattr(desc, "platform", "")) == "sensor"
            and not (opts or {}).get("binary_text")
            and getattr(desc, "device_class", None) != "enum"
        ):
            self._throttle_numeric = True
        if opts:
            if opts.get("hidden_default"):
                self._attr_entity_registry_visible_default = False
            icon = opts.get("icon")
            if isinstance(icon, str) and icon.strip():
                self._attr_icon = icon.strip()
            cat = opts.get("entity_category")
            if (
                not cat
                and opts.get("settings_group") == "feature"
                and feature_enabled(rt, "feature_settings_as_config")
            ):
                cat = "config"
            if cat == "config" and kind_str(getattr(desc, "platform", "")) in ("sensor", "binary_sensor", "event"):
                cat = "diagnostic"
            ec = _ENTITY_CAT_MAP.get(cat) if isinstance(cat, str) else None
            if ec is not None:
                self._attr_entity_category = ec
        props = desc.props
        if props:
            if len(props) == 1:
                r0 = next(iter(props.values()))
                if r0 is not None:
                    self._refs, self._sorted_refs = _shared_refs(((int(r0.siid), int(r0.piid)),))
            else:
                refs = {(int(r.siid), int(r.piid)) for r in props.values() if r is not None}
                if refs:
                    self._refs, self._sorted_refs = _shared_refs(tuple(sorted(refs)))
    def __getattr__(self, name: str) -> Any:
        if name in _ENTITY_SLOT_DEFAULTS:
            return _ENTITY_SLOT_DEFAULTS[name]
        sup_getattr = getattr(super(), "__getattr__", None)
        if sup_getattr is not None:
            return sup_getattr(name)
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")
    async def async_will_remove_from_hass(self) -> None:
        self._cancel_coalesce()
        self._release_manager_object()
        await super().async_will_remove_from_hass()
    def add_to_platform_abort(self) -> None:
        """Release disabled entity reference from EntityManager when HA aborts platform add."""
        self._release_manager_object()
        sup = getattr(super(), "add_to_platform_abort", None)
        if callable(sup):
            sup()
    @callback
    def _async_write_ha_state(self) -> None:
        self._cancel_coalesce()
        sup = getattr(super(), "_async_write_ha_state", None)
        if callable(sup):
            sup()


_load_split_part('_entity_entitymanager_1_2', globals())
_load_split_part('_entity_entitymanager_2_3', globals())
class EntityManager(_EntityManagerSplitMixin1, _EntityManagerSplitMixin2):
    """Turns hub devices into entities, adding new ones as devices appear."""
    __slots__ = (
        "__dict__",
        "rt",
        "_adders",
        "_pending",
        "known",
        "by_device",
        "descs",
        "objects",
        "_built",
        "_row_tpl_cache",
        "_shared_row_tpls",
        "_model_desc_cache",
        "_model_desc_inflight",
        "_dinfo",
        "_reg_idx_reg",
        "_reg_idx_buckets",
        "_reg_idx_len",
        "_reg_idx_del_len",
        "_disabled_descs_dids",
        "_did_reg_cache",
        "_did_reg_cache_sig",
        "_did_add_locks",
        "_known_by_did",
    )
    def __init__(self, rt: UniHomeRuntime) -> None:
        self.rt = rt
        self._adders: dict[str, tuple[Callable[[list[Entity]], None], EntityFactory]] = {}
        # descriptions waiting for their platform module to be set up
        self._pending: dict[str, list[tuple[Any, Any, bool]]] = {}
        self.known: set[str] = set()
        self._known_by_did: dict[str, set[str]] = {}
        self.by_device: dict[str, int] = {}
        self.descs: dict[str, list[Any]] = {}        # did -> active descriptions (disabled descs derived lazily)
        self.objects: dict[str, Entity] = {}         # unique id -> entity object
        # did -> the inputs of the last complete build; a repeat call with the same inputs adds nothing
        self._built: dict[str, tuple[Any, ...]] = {}
        self._row_tpl_cache: dict[str, tuple[tuple[Any, ...], Any, bool, tuple[Any, ...]]] = {}
        self._shared_row_tpls: dict[tuple[tuple[int, ...], int], tuple[tuple[Any, ...], Any, tuple[Any, ...]]] = {}
        self._model_desc_cache: dict[tuple[Any, ...], tuple[Any, Any, tuple[Any, ...]]] = {}
        self._model_desc_inflight: dict[tuple[Any, ...], asyncio.Future[tuple[Any, ...] | None]] = {}
        self._dinfo: dict[str, Any] | None = None    # device info shared while one device's entities are made
        self._reg_idx_reg: Any = None
        self._reg_idx_buckets: dict[str, list[Any]] | None = None
        self._reg_idx_len: int = -1
        self._reg_idx_del_len: int = -1
        self._disabled_descs_dids: set[str] = set()
        self._did_reg_cache: dict[str, list[Any]] = {}
        self._did_reg_cache_sig: tuple[int, int, int] | None = None
        self._did_add_locks: dict[str, asyncio.Lock] = {}


async def async_setup_platform_entities(hass: Any, entry: Any, async_add_entities: Any,
                                        platform: str, factory: EntityFactory,
                                        *, esphome: bool = False) -> None:
    """Shared ``async_setup_entry`` body of every platform module."""
    rt: UniHomeRuntime = entry.runtime_data
    rt.manager.register(platform, async_add_entities, factory)
    if esphome:
        esp_enabled_fn = getattr(rt, "is_esphome_enabled", None)
        if not callable(esp_enabled_fn) or esp_enabled_fn():
            from .bridges.esphome import async_setup_esphome_entities

            await async_setup_esphome_entities(hass, entry, async_add_entities, platform)
