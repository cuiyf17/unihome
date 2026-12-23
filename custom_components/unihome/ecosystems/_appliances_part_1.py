from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'appliances' == '__init__' else _il.import_module('.appliances', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

BRIDGE_HA_DOMAINS: tuple[str, ...] = (
    "home_connect",
    "homeconnect_ws",
    "homeconnect_local",
    "smartthings",
    "smartthinq_sensors",
    "lg_thinq",
    "miele",
    "haier",
    "midea_ac_lan",
    "midea_ac",
    "gree",
    "daikin",
    "roborock",
    "dreame_vacuum",
    "ecovacs",
    "webostv",
    "samsungtv",
    "braviatv",
    "apple_tv",
    "sonos",
)
APPLIANCE_STATE_ZH: dict[str, str] = {
    "inactive": "关机/待命",
    "ready": "待机就绪",
    "delayed_start": "预约延时中",
    "delayedstart": "预约延时中",
    "run": "运行中",
    "running": "运行中",
    "pause": "已暂停",
    "paused": "已暂停",
    "action_required": "需人工干预",
    "actionrequired": "需人工干预",
    "finished": "已完成",
    "aborting": "正在终止",
    "error": "故障报警",
    "open": "开启",
    "closed": "关闭",
    "on": "开启",
    "off": "关闭",
    "idle": "空闲",
    "standby": "待机",
    "washing": "洗涤中",
    "rinsing": "漂洗中",
    "drying": "烘干中",
    "spinning": "脱水中",
    "cooling": "制冷中",
    "heating": "加热中",
    "preheating": "预热中",
    "cleaning": "清洁中",
    "returning": "返回充电座",
    "docked": "回充待命",
    "charging": "充电中",
    "playing": "播放中",
}
APPLIANCE_PROGRAM_ZH: dict[str, str] = {
    "eco50": "节能洗 50°",
    "auto1": "智能洗 35-45°",
    "auto2": "智能洗 45-65°",
    "auto3": "智能洗 65-75°",
    "auto_half_load": "智能半载",
    "intensiv70": "超净强洗 70°",
    "intensive70": "超净强洗 70°",
    "intensiv45": "强洗 45°",
    "intensive45": "强洗 45°",
    "intensiv_power": "强力洗",
    "kurz60": "超快洗 60°",
    "express60": "超快洗 60°",
    "quick65": "快洗 65°",
    "quick45": "快洗 45°",
    "expresssparkle65": "晶亮快洗 65°",
    "glas40": "晶柔洗 40°",
    "glass40": "晶柔洗 40°",
    "glass_care": "玻璃护理",
    "machine_care": "自清洁 70°",
    "machinecare": "自清洁",
    "pre_rinse": "预冲洗",
    "prerinse": "预冲洗",
    "night_wash": "静音夜洗",
    "nightwash": "静音夜洗",
    "magic_daily": "日常洗",
    "magicdaily": "日常洗",
    "steam_fresh": "蒸汽除菌洗",
    "steamfresh": "蒸汽除菌洗",
    "maximum_cleaning": "超净洗",
    "maximumcleaning": "超净洗",
    "quick_d": "智能快洗",
    "quickd": "智能快洗",
    "favorite_001": "收藏程序",
    "favorite001": "收藏程序",
    "001": "收藏程序",
    "mixed_load": "混合洗",
    "normal45": "常规洗 45°",
    "normal65": "常规洗 65°",
    "super60": "超级洗 60°",
    "learning_dishwasher": "智能学习洗",
    "cotton": "棉麻洗",
    "synthetics": "化纤洗",
    "mix": "混合洗",
    "delicates_silk": "轻柔洗",
    "delicate": "轻柔洗",
    "wool": "羊毛洗",
    "quick_wash": "快速洗",
    "bedding": "大件/床品",
    "hygiene": "除菌洗",
    "baby_care": "婴童洗",
    "sportswear": "运动服",
    "shirts": "衬衫",
    "towels": "毛巾",
    "duvet": "羽绒/被褥",
    "allergie_plus": "除敏洗",
    "eco_40_60": "节能 40-60°",
    "cupboard_dry": "即穿烘干",
    "cupboard_dry_plus": "超干即穿",
    "extra_dry": "超干",
    "iron_dry": "微潮熨烫",
    "super15": "超快 15 分钟",
    "super30": "超快 30 分钟",
    "rinse": "单漂洗",
    "spin": "单脱水",
    "drain": "排水",
    "hot_air": "热风烘干",
    "dry": "烘干",
    "espresso": "浓缩咖啡",
    "cappuccino": "卡布奇诺",
    "caffe_latte": "拿铁",
    "latte_macchiato": "拿铁玛奇朵",
    "americano": "美式咖啡",
    "ristretto": "精萃浓缩",
    "hot_water": "热水",
    "warm_milk": "温牛奶",
    "milk_froth": "奶泡",
}
_BRIDGE_DOMAIN_RANK: dict[str, int] = {dom: idx for idx, dom in enumerate(BRIDGE_HA_DOMAINS)}
_PRIMARY_DOMAINS = frozenset({"climate", "water_heater", "vacuum", "humidifier", "media_player", "fan"})
_CONTROL_DOMAINS = frozenset({"switch", "light", "lock", "cover", "valve"})
_INTERACTIVE_DOMAINS = frozenset({"button", "select", "number"})
_KEEP_MISSING_DOMAINS = frozenset({"button"}) | _PRIMARY_DOMAINS | _CONTROL_DOMAINS
_OP_PLATFORMS = frozenset({
    "climate", "water_heater", "vacuum", "media_player", "light",
    "fan", "humidifier", "cover", "lock", "switch", "select",
})
_DOT_ENUM_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.]*$")
_COLON_DASH_RE = re.compile(r"[:\-]")
_TRAILING_VIB_RE = re.compile(r"([a-z0-9]{5,})$")
_OP_STATE_RE = re.compile(r"(operation_state|op_state|machine_state|job_state|run_state|status|运行状态)", re.I)
_PROGRAM_RE = re.compile(r"(active_program|selected_program|program\b|course|模式|程序)", re.I)
_PROGRESS_RE = re.compile(r"(program_progress|progress|remaining.*time|finish_time|completion_time|进度|剩余时间|完成时间)", re.I)
_POWER_CTL_RE = re.compile(r"(\bpower\b|\bstart\b|\bpause\b|\bresume\b|\bstop\b|电源|开关|启动|暂停|停止)", re.I)
_ALERT_RE = re.compile(r"(\bdoor\b|child_lock|childlock|\bsalt\b|rinse_aid|fault|problem|error|alarm|leak|moisture|门|童锁|软水盐|光亮剂|故障)", re.I)
_TELEM_RE = re.compile(r"(temperature|humidity|watt|power|energy|battery|water|温度|湿度|功率|电量|水位)", re.I)
_DIAG_RE = re.compile(r"(remote_control|remote_start|local_control|connectivity|\brssi\b|\bip\b|遥控|远程启动|连通性)", re.I)
_UNDERSCORE_PROG_RE = re.compile(
    r"^(?:dishcare_dishwasher|laundry_?care_washer|laundry_?care_dryer|cooking_oven|"
    r"cooking_common|consumer_?products_coffee_?maker|consumer_?products_cleaning_?robot|"
    r"b_?s_?h_common)_program_(?:(?:beverage|cleaning|basic)_)?",
    re.I,
)
_UNDERSCORE_ENUM_RE = re.compile(
    r"^(?:b_?s_?h_common|dishcare_dishwasher|laundry_?care_washer|laundry_?care_dryer|"
    r"consumer_?products_coffee_?maker|consumer_?products_cleaning_?robot)_enum_?type_"
    r"(?:operation_state|door_state|program_phase|drying_target|spin_speed|temperature|"
    r"ambient_light_color|bean_amount|cleaning_mode|fan_level|water_hardness|[a-z]+)_",
    re.I,
)
def _strip_enum_prefix(text: str) -> tuple[str, bool, bool]:
    """Return ``(leaf, had_dot, had_underscore_prefix)`` for dot or HA translation-key enums."""
    if "." in text and _DOT_ENUM_RE.match(text):
        parts = text.split(".")
        if len(parts) >= 2 and parts[-2].lower() == "favorite":
            return f"favorite_{parts[-1]}", True, False
        return parts[-1], True, False
    for rx in (_UNDERSCORE_PROG_RE, _UNDERSCORE_ENUM_RE):
        stripped = rx.sub("", text, count=1)
        if stripped != text and stripped:
            return stripped, False, True
    return text, False, False
def localize_appliance_value(raw: Any, *, is_zh: bool = True) -> str:
    """Return a friendly localized state/program label when known."""
    text = str(raw or "").strip()
    if not text:
        return ""
    leaf, had_dot, had_us = _strip_enum_prefix(text)
    norm = leaf.lower().replace("-", "_").replace(" ", "_")
    compact = norm.replace("_", "")
    if is_zh:
        for cand in (norm, compact):
            if cand in APPLIANCE_STATE_ZH:
                return APPLIANCE_STATE_ZH[cand]
            if cand in APPLIANCE_PROGRAM_ZH:
                return APPLIANCE_PROGRAM_ZH[cand]
    if had_us:
        return " ".join(w.capitalize() for w in leaf.replace("_", " ").split())
    return text.rsplit(".", 1)[-1] if had_dot else text
def entity_priority_key(ent: Mapping[str, Any]) -> tuple[int, int, str]:
    """Compute a deterministic priority tuple so key appliance states sort first."""
    dom = str(ent.get("domain") or ent.get("platform") or "").lower()
    eid = str(ent.get("entity_id") or "").lower()
    name = str(ent.get("name") or "").lower()
    key = str(ent.get("key") or ent.get("translation_key") or "").lower()
    dc = str(ent.get("device_class") or "").lower()
    ec = str(ent.get("entity_category") or "").lower()
    state = str(ent.get("state") if ent.get("state") is not None else ent.get("cur_val") or "").strip().lower()
    txt = f"{eid} {key} {name}"

    is_missing_state = state in ("unavailable", "unknown", "")
    if is_missing_state and dom not in _KEEP_MISSING_DOMAINS:
        return (9, 0, eid or name)

    if _OP_STATE_RE.search(txt) or (dom in _PRIMARY_DOMAINS and ec not in ("config", "diagnostic")):
        tier = 0
    elif dom != "button" and _PROGRAM_RE.search(txt):
        tier = 1
    elif dc == "timestamp" or (dom != "button" and _PROGRESS_RE.search(txt)):
        tier = 2
    elif _POWER_CTL_RE.search(txt) or dom in _CONTROL_DOMAINS:
        tier = 3
    elif _ALERT_RE.search(txt):
        tier = 4
    elif dc in ("temperature", "humidity", "power", "energy", "battery") or _TELEM_RE.search(txt):
        tier = 5
    elif dom in _INTERACTIVE_DOMAINS and not _DIAG_RE.search(txt):
        tier = 6
    elif ec == "diagnostic" or _DIAG_RE.search(txt):
        tier = 7
    else:
        tier = 8

    # Prefer active/selected over passive or unknown within tier
    sub = 0
    if "active_program" in txt:
        sub = 0
    elif "selected_program" in txt:
        sub = 1
    elif "progress" in txt or "进度" in txt:
        sub = 0
    elif dc == "timestamp" or "finish" in txt or "完成时间" in txt:
        sub = 1
    elif dom == "switch" and "power" in txt:
        sub = 0
    elif dom == "button" and "start" in txt:
        sub = 1
    elif dom == "button":
        sub = 2
    if ec in ("config", "diagnostic"):
        sub += 3
    return (tier, sub, eid or name)
def sort_ecosystem_entities(ents: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return entities copied and ordered by :func:`entity_priority_key`."""
    items = [dict(e) for e in ents if isinstance(e, Mapping)]
    items.sort(key=entity_priority_key)
    return items
def build_appliance_hero(ents: Iterable[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Extract a concise hero summary dict (state/program/progress/finish/door/power)."""
    hero: dict[str, Any] = {}
    items = list(ents)
    for e in items:
        txt = f"{e.get('entity_id') or ''} {e.get('translation_key') or ''} {e.get('key') or ''} {e.get('name') or ''}".lower()
        dc = str(e.get("device_class") or "").lower()
        dom = str(e.get("domain") or e.get("platform") or "").lower()
        raw_val = e.get("state") if e.get("state") is not None else e.get("cur_val")
        s_raw = str(raw_val or "").strip()
        s_low = s_raw.lower()
        valid = s_low not in ("", "unknown", "unavailable", "none")

        if "state" not in hero and _OP_STATE_RE.search(txt) and valid:
            hero["state"] = localize_appliance_value(s_raw, is_zh=True)
            hero["state_raw"] = s_raw
        elif "program" not in hero and "active_program" in txt and valid:
            hero["program"] = localize_appliance_value(s_raw, is_zh=True)
            hero["program_raw"] = s_raw
        elif "program" not in hero and _PROGRAM_RE.search(txt) and valid:
            hero["program"] = localize_appliance_value(s_raw, is_zh=True)
            hero["program_raw"] = s_raw
        elif "progress" not in hero and ("progress" in txt or "进度" in txt) and valid:
            try:
                pct = float(s_raw)
                if 0.0 <= pct <= 100.0:
                    hero["progress"] = round(pct, 1) if pct % 1 else int(pct)
            except (TypeError, ValueError):
                pass
        elif "finish_time" not in hero and (dc == "timestamp" or "finish_time" in txt or "completion_time" in txt or "完成时间" in txt) and valid:
            hero["finish_time"] = s_raw
        elif "door" not in hero and dom == "binary_sensor" and ("door" in txt or "门" in txt) and valid:
            hero["door"] = localize_appliance_value(s_raw, is_zh=True)
            hero["door_raw"] = s_raw
        elif "power" not in hero and dom == "switch" and ("power" in txt or "电源" in txt) and valid:
            hero["power"] = s_low == "on"

    if not any(k in hero for k in ("state", "program", "progress")):
        return None
    return hero
def _infer_bridged_category(name: str, model: str, ents: list[Mapping[str, Any]]) -> str:
    txt = f"{name} {model}".lower()
    if any(k in txt for k in ("dishwash", "洗碗", "sjs", "sms", "smv", "sn6", "sgv")):
        return "dishwasher"
    if any(k in txt for k in ("washer", "washing", "洗衣", "烘干", "dryer")):
        return "washer"
    if any(k in txt for k in ("oven", "cook", "hood", "hob", "蒸", "烤", "烟机", "灶")):
        return "oven"
    if any(k in txt for k in ("fridge", "freezer", "冰箱", "冷柜")):
        return "fridge"
    if any(k in txt for k in ("bath-heater", "bath_heater", "bhf_light", "浴霸", "yuba")):
        return "climate"
    active = [
        e for e in ents
        if e.get("entity_category") not in ("config", "diagnostic") and not e.get("disabled")
    ] or ents
    doms = [str(e.get("domain") or e.get("platform") or "").lower() for e in active]
    for dom in ("climate", "water_heater", "vacuum", "media_player", "humidifier", "fan", "cover", "lock"):
        if dom in doms:
            return dom
    if any(k in txt for k in ("plug", "outlet", "strip", "插座", "插线板", "插排", "排插")) and "switch" in doms:
        return "plug"
    for e in active:
        dom = str(e.get("domain") or e.get("platform") or "").lower()
        ename = f"{e.get('key') or ''} {e.get('name') or ''} {e.get('entity_id') or ''}".lower()
        if dom == "light" and not any(k in ename for k in ("指示灯", "状态灯", "背光", "indicator", "status_led", "backlight")):
            return "light"
    if "switch" in doms:
        return "switch"
    return "appliance"
def _is_mac_or_ip(val: str) -> bool:
    s = val.strip()
    return bool(s) and (bool(norm_mac_colon(s)) or "." in s or ":" in s)
def _native_strong_ha_id(row: Mapping[str, Any]) -> str:
    ha_id = str(row.get("ha_id") or "").strip().lower()
    if ha_id and not _is_mac_or_ip(ha_id):
        return ha_id
    did_s = str(row.get("did") or "").strip()
    if did_s.lower().startswith("homeconnect:") and ":" in did_s:
        suf = did_s.split(":", 1)[1].strip()
        if suf and not _is_mac_or_ip(suf):
            return suf.lower()
    return ""
def _native_mac(row: Mapping[str, Any]) -> str:
    mac_s = norm_mac_colon(str(row.get("mac") or ""))
    if mac_s:
        return mac_s
    did_s = str(row.get("did") or "").strip()
    if ":" in did_s:
        return norm_mac_colon(did_s.split(":", 1)[1].strip())
    return ""
def _ext_strong_ids(dev: Any) -> set[str]:
    out: set[str] = set()
    for ns, raw_ident in iter_pairs(getattr(dev, "identifiers", ())):
        if not ns or ns == "unihome":
            continue
        ident = raw_ident.lower()
        if ident and not _is_mac_or_ip(ident):
            out.add(ident)
    return out
def _strong_ids_conflict(
    native_row: Mapping[str, Any],
    dev_mac: str,
    dev_strong_ids: set[str],
) -> bool:
    if dev_mac:
        nat_mac = _native_mac(native_row)
        if nat_mac and dev_mac != nat_mac:
            return True
    if dev_strong_ids:
        nat_ha = _native_strong_ha_id(native_row)
        if nat_ha:
            nat_comp = _COLON_DASH_RE.sub("", nat_ha)
            if not any(
                ext_id == nat_ha or _COLON_DASH_RE.sub("", ext_id) == nat_comp
                for ext_id in dev_strong_ids
            ):
                return True
    return False
_LOCAL_HA_DOMAINS = frozenset({
    "homeconnect_ws", "homeconnect_local", "haier", "midea_ac_lan",
    "gree", "daikin", "roborock", "webostv", "apple_tv", "sonos",
})
_GENERIC_TOKENS = frozenset({"hc", "lan", "v1", "v2", "ac", "indoor", "plug", "light", "switch", "device"})
_CANON_SLOT_RULES: tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...] = (
    ("power", ("switch", "light"), re.compile(r"(?:\bpower\b|\bpower_state\b|\bkai_guan\b|电源|开关)", re.I)),
    ("operation_state", ("sensor",), re.compile(r"(?:operation_state|\bzhuang_tai\b|运行状态|洗碗机状态|洗衣机状态)", re.I)),
    ("selected_program", ("select",), re.compile(r"(?:selected_program|\bmo_shi\b|选定程序|模式)", re.I)),
    ("program_progress", ("sensor",), re.compile(r"(?:program_progress|\bprogress\b|进度)", re.I)),
    ("remaining_time", ("sensor",), re.compile(r"(?:remaining_time|left_time|剩余时间)", re.I)),
    ("door", ("sensor", "binary_sensor"), re.compile(r"(?:\bdoor\b|door_open|door_state|门状态|^门$)", re.I)),
    ("child_lock", ("switch",), re.compile(r"(?:child_lock|childlock|童锁)", re.I)),
    ("silence_on_demand", ("switch",), re.compile(r"(?:silence_on_demand|\bsilence\b|静音)", re.I)),
    ("stop_program", ("button",), re.compile(r"(?:stop_program|停止程序)", re.I)),
    ("start_program", ("button",), re.compile(r"(?:start_program|启动程序)", re.I)),
    ("pause_program", ("button",), re.compile(r"(?:pause_program|暂停程序)", re.I)),
    ("resume_program", ("button",), re.compile(r"(?:resume_program|继续程序)", re.I)),
)
def _canon_ent_slot(ent: Mapping[str, Any]) -> str | None:
    dom = str(ent.get("platform") or ent.get("domain") or "").lower()
    txt = f"{ent.get('key') or ''} {ent.get('translation_key') or ''} {ent.get('name') or ''}".strip()
    if not txt:
        return None
    for slot, doms, rx in _CANON_SLOT_RULES:
        if dom in doms and rx.search(txt):
            return slot
    return None
def _active_bridged_entries(hass: Any) -> dict[str, tuple[str, Any]]:
    if hass is None or not hasattr(hass, "config_entries"):
        return {}
    entries_fn = getattr(hass.config_entries, "async_entries", None)
    if not callable(entries_fn):
        return {}
    active: dict[str, tuple[str, Any]] = {}
    for dom in BRIDGE_HA_DOMAINS:
        try:
            entries = entries_fn(dom) or ()
        except Exception:
            continue
        for entry in entries:
            if getattr(entry, "disabled_by", None) is not None or getattr(entry, "source", None) == "ignore":
                continue
            eid = str(getattr(entry, "entry_id", "") or "")
            if eid:
                active[eid] = (dom, entry)
    return active
def _dev_room(dev_obj: Any, areas: Any, area_reg: Any) -> str:
    aid = getattr(dev_obj, "area_id", None)
    if not aid:
        return ""
    area_obj = areas.get(aid) if isinstance(areas, Mapping) else None
    if area_obj is None:
        get_area = getattr(area_reg, "async_get_area", None)
        if callable(get_area):
            area_obj = get_area(aid)
    return str(getattr(area_obj, "name", "") or "") if area_obj is not None else ""
def _dev_mac_conn(dev: Any) -> str:
    return norm_mac_colon(
        next(
            (c_val for c_kind, c_val in iter_pairs(getattr(dev, "connections", ())) if c_kind == "mac" and c_val),
            "",
        )
    )
def _extract_ha_device_entities(
    raw_dev_ents: Iterable[Any],
    states: Any,
    *,
    source_domain: str = "",
) -> tuple[list[dict[str, Any]], bool]:
    ent_rows_raw: list[dict[str, Any]] = []
    any_avail = False
    for ent in raw_dev_ents:
        eid = str(ent.entity_id)
        st = states.get(eid) if states is not None else None
        attrs = getattr(st, "attributes", None) or {}
        st_val = getattr(st, "state", "unavailable") if st is not None else "unavailable"
        if str(st_val).lower() not in ("", "unavailable"):
            any_avail = True
        e_dom = str(getattr(ent, "domain", None) or eid.partition(".")[0])
        e_key = eid.split(".", 1)[-1]
        e_name = str(getattr(ent, "name", None) or getattr(ent, "original_name", None) or attrs.get("friendly_name") or eid)
        e_row: dict[str, Any] = {
            "entity_id": eid,
            "platform": e_dom,
            "domain": e_dom,
            "name": e_name,
            "key": e_key,
            "translation_key": str(getattr(ent, "translation_key", None) or ""),
            "device_class": str(attrs.get("device_class") or getattr(ent, "device_class", None) or getattr(ent, "original_device_class", None) or ""),
            "entity_category": str(getattr(ent, "entity_category", None) or "") or None,
            "unit": str(attrs.get("unit_of_measurement") or ""),
            "cur_val": st_val,
            "state": st_val,
            "disabled": getattr(ent, "disabled_by", None) is not None,
            "supported_features": int(attrs.get("supported_features") or getattr(ent, "supported_features", 0) or 0),
        }
        if source_domain:
            e_row["bridged_ha"] = True
            e_row["source_domain"] = source_domain
        s_hint = f"{e_key} {e_row['translation_key']} {e_name}".lower()
        if any(k in s_hint for k in ("child_lock", "power_on", "indicator", "beep", "reset", "restart")):
            e_row["settings_group"] = "device"
        elif any(
            k in s_hint
            for k in (
                "option_", "extra_dry", "hygiene_plus", "intensiv_zone",
                "silence_on_demand", "start_in_relative", "delay", "eco", "schedule", "no_disturb",
            )
        ):
            e_row["settings_group"] = "feature"
        if isinstance(attrs.get("options"), list) and attrs["options"]:
            e_row["options"] = list(attrs["options"])
            e_row["choices"] = [{"v": opt, "l": str(opt)} for opt in attrs["options"]]
        if e_dom == "number":
            mn, mx, step = attrs.get("min"), attrs.get("max"), attrs.get("step", 1)
            if mn is not None and mx is not None:
                e_row["vrange"] = [mn, mx, step]
        ent_rows_raw.append(e_row)
    return sort_ecosystem_entities(ent_rows_raw), any_avail
