# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'profiles' == '__init__' else _il.import_module('.profiles', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_CAMEL_SPLIT_RE = re.compile(r"([a-z0-9])([A-Z])")
_NON_ALNUM_US_RE = re.compile(r"[^a-zA-Z0-9]+")
@dataclass(frozen=True, slots=True)
class HaierAttrSpec:
    """Single Haier appliance attribute mapped to a Home Assistant entity role."""

    key: str
    name: str
    platform: str
    unit: str | None = None
    device_class: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    options: tuple[str, ...] = ()
    writable: bool = False
    cloud_key: str = ""
    value_map: tuple[tuple[str, str], ...] = ()
    int_value: bool = False
    entity_category: str | None = None
_CATEGORY_MIOT: dict[str, tuple[str, str, str, str]] = {
    "water_heater": ("water-heater", "0000A02A", "water-heater", "0000783E"),
    "climate": ("air-conditioner", "0000A004", "air-conditioner", "00007818"),
    "cover": ("curtain", "0000A00C", "curtain", "00007810"),
    "washer": ("washer", "0000A01F", "washer", "00007833"),
    "dryer": ("dryer", "0000A020", "dryer", "00007834"),
    "fridge": ("fridge", "0000A00F", "fridge", "00007819"),
    "humidifier": ("humidifier", "0000A00E", "humidifier", "00007816"),
    "dehumidifier": ("dehumidifier", "0000A02D", "dehumidifier", "00007841"),
    "fan": ("fan", "0000A005", "fan", "00007815"),
    "air_purifier": ("air-purifier", "0000A007", "air-purifier", "0000781D"),
    "dishwasher": ("dishwasher", "0000A034", "dishwasher", "0000784D"),
    "range_hood": ("hood", "0000A01B", "hood", "0000782B"),
}
@dataclass(frozen=True, slots=True)
class HaierProfile:
    """Attribute and action map for a Haier LAN + cloud appliance model."""

    model: str
    title: str
    category: str
    attrs: tuple[HaierAttrSpec, ...]
    actions: tuple[tuple[str, str, str], ...] = ()

    @property
    def slug(self) -> str:
        return _SLUG_RE.sub("-", self.model.lower()).strip("-") or "generic"

    @property
    def urn(self) -> str:
        dev_name, dev_code, _, _ = _CATEGORY_MIOT.get(
            self.category, ("water-heater", "0000A02A", "water-heater", "0000783E")
        )
        return f"urn:miot-spec-v2:device:{dev_name}:{dev_code}:haier-{self.slug}:1"
LHPA200_PROFILE = HaierProfile(
    model="LHPA200-1.0HU1",
    title="海尔空气能热水器",
    category="water_heater",
    attrs=(
        HaierAttrSpec("power", "电源开关", "switch", writable=True, cloud_key="onOffStatus"),
        HaierAttrSpec(
            "mode",
            "运行模式",
            "select",
            options=("heat_pump", "dual_heat"),
            writable=True,
            cloud_key="dualHeaterMode",
            value_map=(("false", "heat_pump"), ("true", "dual_heat")),
        ),
        HaierAttrSpec(
            "target_temp",
            "目标温度",
            "number",
            unit="°C",
            device_class="temperature",
            min_value=35.0,
            max_value=75.0,
            step=1.0,
            writable=True,
            cloud_key="targetTemperature",
            int_value=True,
        ),
        HaierAttrSpec(
            "current_temp",
            "当前水温",
            "sensor",
            unit="°C",
            device_class="temperature",
            cloud_key="currentTemperature",
        ),
        HaierAttrSpec(
            "tank_temp",
            "水箱温度",
            "sensor",
            unit="°C",
            device_class="temperature",
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "coil_temp",
            "盘管温度",
            "sensor",
            unit="°C",
            device_class="temperature",
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "ambient_temp",
            "环境温度",
            "sensor",
            unit="°C",
            device_class="temperature",
            entity_category="diagnostic",
        ),
        HaierAttrSpec("heating", "制热状态", "binary_sensor", device_class="heat"),
        HaierAttrSpec("defrost", "化霜状态", "binary_sensor"),
        HaierAttrSpec("power_w", "实时功率", "sensor", unit="W", device_class="power"),
        HaierAttrSpec(
            "energy_kwh",
            "累计用电量",
            "sensor",
            unit="kWh",
            device_class="energy",
            cloud_key="energySaved",
        ),
        HaierAttrSpec("dual_heater", "双源速热", "switch", writable=True, cloud_key="dualHeaterMode", entity_category="config"),
        HaierAttrSpec(
            "odd_hot_water",
            "剩余热水量",
            "sensor",
            unit="L",
            cloud_key="oddHotWater",
        ),
        HaierAttrSpec(
            "work_status",
            "工作状态",
            "sensor",
            options=("保温", "加热"),
            cloud_key="workStatus",
            value_map=(("1", "保温"), ("2", "加热")),
        ),
        # Cloud digital-model reservation, limit, and clock attributes (piids 15..31).
        HaierAttrSpec("resn1_running", "预约1启停", "switch", writable=True, cloud_key="resn1RunningStatus", entity_category="config"),
        HaierAttrSpec(
            "resn1_cycle",
            "预约1循环",
            "switch",
            writable=True,
            cloud_key="resn1CycleStatus",
            entity_category="config",
        ),
        HaierAttrSpec(
            "resn1_hour",
            "预约1小时",
            "number",
            min_value=0.0,
            max_value=23.0,
            step=1.0,
            writable=True,
            cloud_key="resn1TimeHH",
            int_value=True,
        ),
        HaierAttrSpec(
            "resn1_minute",
            "预约1分钟",
            "number",
            min_value=0.0,
            max_value=59.0,
            step=1.0,
            writable=True,
            cloud_key="resn1TimeMM",
            int_value=True,
        ),
        HaierAttrSpec(
            "resn1_temp",
            "预约1温度",
            "number",
            unit="°C",
            device_class="temperature",
            min_value=35.0,
            max_value=75.0,
            step=1.0,
            writable=True,
            cloud_key="resn1Temperature",
            int_value=True,
        ),
        HaierAttrSpec("resn1_result", "预约1执行结果", "binary_sensor", cloud_key="resn1Result"),
        HaierAttrSpec("resn2_running", "预约2启停", "switch", writable=True, cloud_key="resn2RunningStatus", entity_category="config"),
        HaierAttrSpec(
            "resn2_cycle",
            "预约2循环",
            "switch",
            writable=True,
            cloud_key="resn2CycleStatus",
            entity_category="config",
        ),
        HaierAttrSpec(
            "resn2_hour",
            "预约2小时",
            "number",
            min_value=0.0,
            max_value=23.0,
            step=1.0,
            writable=True,
            cloud_key="resn2TimeHH",
            int_value=True,
        ),
        HaierAttrSpec(
            "resn2_minute",
            "预约2分钟",
            "number",
            min_value=0.0,
            max_value=59.0,
            step=1.0,
            writable=True,
            cloud_key="resn2TimeMM",
            int_value=True,
        ),
        HaierAttrSpec(
            "resn2_temp",
            "预约2温度",
            "number",
            unit="°C",
            device_class="temperature",
            min_value=35.0,
            max_value=75.0,
            step=1.0,
            writable=True,
            cloud_key="resn2Temperature",
            int_value=True,
        ),
        HaierAttrSpec("resn2_result", "预约2执行结果", "binary_sensor", cloud_key="resn2Result"),
        HaierAttrSpec(
            "heat_mode_max_temp",
            "速热最高设定温度",
            "sensor",
            options=("80℃", "75℃", "65℃", "55℃"),
            cloud_key="heatModeMaxTemp",
            value_map=(("0", "80℃"), ("1", "75℃"), ("2", "65℃"), ("3", "55℃")),
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "pump_mode_max_temp",
            "热泵最高设定温度",
            "sensor",
            options=("80℃", "75℃", "65℃", "55℃"),
            cloud_key="pumpModeMaxTemp",
            value_map=(("0", "80℃"), ("1", "75℃"), ("2", "65℃"), ("3", "55℃")),
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "pump_state",
            "热泵工作状态",
            "sensor",
            cloud_key="pumpState",
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "resn_supported",
            "预约功能支持",
            "sensor",
            options=("无预约功能", "有预约1功能", "有预约2功能", "有预约1、2功能"),
            cloud_key="resnSupported",
            value_map=(
                ("0", "无预约功能"),
                ("1", "有预约1功能"),
                ("2", "有预约2功能"),
                ("3", "有预约1、2功能"),
            ),
            entity_category="diagnostic",
        ),
        HaierAttrSpec(
            "device_time",
            "当前时间",
            "time",
            writable=True,
            cloud_key="time",
            entity_category="config",
        ),
        HaierAttrSpec(
            "dual_heater_lock",
            "锁定禁止双源速热",
            "switch",
            writable=True,
            entity_category="config",
        ),
    ),
    actions=(("stop_alarm", "停止报警", "stopCurrentAlarm"),),
)
HAIER_PROFILES: dict[str, HaierProfile] = {
    LHPA200_PROFILE.model: LHPA200_PROFILE,
}
_MAX_PROFILE_CACHE = 64
_FALLBACK_PROFILES: dict[str, HaierProfile] = {}
_BY_CLOUD_CACHE: dict[int, tuple[HaierProfile, dict[str, tuple[HaierAttrSpec, ...]]]] = {}
def cloud_attr_index(profile: HaierProfile) -> dict[str, tuple[HaierAttrSpec, ...]]:
    """Return cached ``cloud_key -> tuple[HaierAttrSpec, ...]`` index for *profile*."""
    pid = id(profile)
    cached = _BY_CLOUD_CACHE.get(pid)
    if cached is not None and cached[0] is profile:
        return cached[1]
    grouped: dict[str, list[HaierAttrSpec]] = {}
    for attr in profile.attrs:
        if attr.cloud_key:
            grouped.setdefault(attr.cloud_key, []).append(attr)
    index = {k: tuple(v) for k, v in grouped.items()}
    if len(_BY_CLOUD_CACHE) >= _MAX_PROFILE_CACHE:
        _BY_CLOUD_CACHE.pop(next(iter(_BY_CLOUD_CACHE)))
    _BY_CLOUD_CACHE[pid] = (profile, index)
    return index
@functools.lru_cache(maxsize=64)
def profile_key_index(profile: HaierProfile) -> dict[str, tuple[int, HaierAttrSpec]]:
    """Return cached ``attr_key -> (1-based piid, HaierAttrSpec)`` index for *profile*."""
    return {attr.key: (idx, attr) for idx, attr in enumerate(profile.attrs, 1)}
@functools.lru_cache(maxsize=256)
def _value_map_tables(
    value_map: tuple[tuple[str, str], ...],
) -> tuple[dict[str, str], dict[str, str], bool, bool]:
    vmap = dict(value_map)
    rev = {lbl: code for code, lbl in value_map}
    lower_keys = {k.lower() for k in vmap}
    return vmap, rev, {"true", "false"} <= lower_keys, {"true", "false"} == lower_keys
_MODEL_WASHER_RE = re.compile(
    r"(?:^|[\s_-])(?:xqg|xqb|eg\d|eb\d|hd\d|hb\d|hbd|g100|b100|c1\s*hd|c1\s*hb|c8\b|c9\b|mate)"
)
_MODEL_DRYER_RE = re.compile(r"(?:^|[\s_-])(?:hgs|hg\d|fhg|hbns|fhbns|ehgs|c1\s*hg)")
_MODEL_DISHWASHER_RE = re.compile(
    r"(?:^|[\s_-])(?:wqp|eybw|ewqp|cyzw|czw|eyzw|ezw|yzw|c1\s*(?:wqp|cyzw|zw))"
)
_MODEL_FRIDGE_RE = re.compile(r"(?:^|[\s_-])(?:bcd|bc-|bd-|lc-|jc-|ws\d|c1\s*bcd)")
_MODEL_CLIMATE_RE = re.compile(r"(?:^|[\s_-])(?:kfr|rfc|pkf)")
_MODEL_HOOD_RE = re.compile(r"(?:^|[\s_-])(?:cxw|c1\s*cxw)")
_MODEL_WATER_HEATER_RE = re.compile(r"(?:^|[\s_-])(?:lhpa|ec\d|es\d|jsq|fjsq|kf\d)")
_DEFAULT_TITLES: dict[str, str] = {
    "washer": "海尔/卡萨帝洗衣机",
    "dryer": "海尔/卡萨帝干衣机",
    "dishwasher": "海尔/卡萨帝洗碗机",
    "fridge": "海尔/卡萨帝冰箱",
    "climate": "海尔空调",
    "range_hood": "海尔油烟机",
    "cover": "海尔智能窗帘",
    "water_heater": "海尔热水器",
}
def infer_haier_category_from_model(model: str, title: str = "") -> str | None:
    """Infer an appliance category from a Haier/Casarte model code or title."""
    ml = (model or "").strip().lower()
    tl = (title or "").strip().lower()
    if _MODEL_DISHWASHER_RE.search(ml) or "dish" in ml or "洗碗" in tl:
        return "dishwasher"
    if _MODEL_DRYER_RE.search(ml) or "dryer" in ml or "干衣" in tl or "烘干" in tl:
        if _MODEL_WASHER_RE.search(ml) or "洗烘" in tl or "洗衣" in tl:
            return "washer"
        return "dryer"
    if _MODEL_WASHER_RE.search(ml) or "wash" in ml or "洗衣" in tl:
        return "washer"
    if _MODEL_FRIDGE_RE.search(ml) or "fridge" in ml or "冰箱" in tl or "冷柜" in tl or "酒柜" in tl:
        return "fridge"
    if _MODEL_CLIMATE_RE.search(ml) or "空调" in tl:
        return "climate"
    if _MODEL_HOOD_RE.search(ml) or "hood" in ml or "烟机" in tl:
        return "range_hood"
    if "curtain" in ml or "窗帘" in tl:
        return "cover"
    if _MODEL_WATER_HEATER_RE.search(ml) or "热水" in tl:
        return "water_heater"
    return None
def fallback_profile_for_model(model: str, title: str = "") -> HaierProfile:
    """Build a baseline profile for a non-LHPA200 Haier/Casarte model until full digitalModel loads."""
    m = (model or "").strip()
    cat = infer_haier_category_from_model(m, title)
    if cat in ("washer", "dryer", "dishwasher"):
        attrs: tuple[HaierAttrSpec, ...] = (
            HaierAttrSpec("power", "电源开关", "switch", writable=True, cloud_key="onOffStatus"),
            HaierAttrSpec("work_status", "工作状态", "sensor", cloud_key="machMode"),
            HaierAttrSpec(
                "remain_time",
                "剩余时间",
                "sensor",
                unit="min",
                device_class="duration",
                cloud_key="remainTimeMM",
            ),
            HaierAttrSpec("child_lock", "童锁", "switch", writable=True, cloud_key="lockStatus"),
        )
        eff_cat = cat
    elif cat == "fridge":
        attrs = (
            HaierAttrSpec(
                "fridge_temp",
                "冷藏目标温度",
                "number",
                unit="°C",
                device_class="temperature",
                min_value=1.0,
                max_value=9.0,
                step=1.0,
                writable=True,
                cloud_key="refrigeratorTemperature",
                int_value=True,
            ),
            HaierAttrSpec(
                "freezer_temp",
                "冷冻目标温度",
                "number",
                unit="°C",
                device_class="temperature",
                min_value=-24.0,
                max_value=-15.0,
                step=1.0,
                writable=True,
                cloud_key="freezerTemperature",
                int_value=True,
            ),
            HaierAttrSpec("quick_cool", "速冷", "switch", writable=True, cloud_key="quickCoolMode"),
            HaierAttrSpec("quick_freeze", "速冻", "switch", writable=True, cloud_key="quickFreezeMode"),
        )
        eff_cat = cat
    elif cat == "climate":
        attrs = (
            HaierAttrSpec("power", "电源开关", "switch", writable=True, cloud_key="onOffStatus"),
            HaierAttrSpec(
                "target_temp",
                "目标温度",
                "number",
                unit="°C",
                device_class="temperature",
                min_value=16.0,
                max_value=30.0,
                step=1.0,
                writable=True,
                cloud_key="targetTemperature",
                int_value=True,
            ),
            HaierAttrSpec(
                "current_temp",
                "室内温度",
                "sensor",
                unit="°C",
                device_class="temperature",
                cloud_key="indoorTemperature",
            ),
        )
        eff_cat = cat
    else:
        attrs = (HaierAttrSpec("power", "电源开关", "switch", writable=True, cloud_key="onOffStatus"),)
        eff_cat = cat or "washer"
    resolved_title = title or _DEFAULT_TITLES.get(eff_cat, m or "海尔智能家电")
    if eff_cat == "dishwasher" and "洗衣机" in resolved_title:
        resolved_title = resolved_title.replace("洗衣机", "洗碗机")
    return HaierProfile(model=m, title=resolved_title, category=eff_cat, attrs=attrs)
_SKIP_CLOUD_ATTRS = frozenset({"getAllProperty", "getAllAlarm"})
_PROGRAM_SELECT_CLOUD_KEYS = frozenset(
    {"washProg", "dishWashProg", "partitionWashStatus", "runningMode", "dryCycle"}
)
def is_lhpa200_digital_model(
    raw_attrs: Sequence[Mapping[str, Any]], title: str = ""
) -> bool:
    """Return True only when *raw_attrs* matches an ``LHPA200`` heat-pump water heater."""
    names = {
        str(a.get("name") or "").strip()
        for a in raw_attrs
        if isinstance(a, Mapping) and a.get("name")
    }
    if not names:
        return True
    if "dualHeaterMode" in names:
        return True
    if "heatingMode" in names or "scourTargetTemp" in names:
        return False
    return _detect_category(names, "", title) == "water_heater" and "oddHotWater" in names
def register_profile(profile: HaierProfile) -> HaierProfile:
    """Register *profile* in :data:`HAIER_PROFILES` for model lookup."""
    if profile.model and profile.model != LHPA200_PROFILE.model:
        old_fb = _FALLBACK_PROFILES.pop(profile.model, None)
        if old_fb is not None:
            _BY_CLOUD_CACHE.pop(id(old_fb), None)
        old_reg = HAIER_PROFILES.get(profile.model)
        if old_reg is not None and old_reg is not profile:
            _BY_CLOUD_CACHE.pop(id(old_reg), None)
        HAIER_PROFILES[profile.model] = profile
    return profile
def decode_cloud_value(spec: HaierAttrSpec, raw: Any) -> Any:
    """Decode a raw Haier digital-model string/primitive into *spec*'s normalized HA value."""
    if raw is None:
        return None
    if spec.platform in ("switch", "binary_sensor"):
        b = safe_bool(raw)
        return bool(b) if b is not None else None
    if spec.value_map:
        sraw = str(raw).strip()
        if spec.cloud_key == "heatingMode" and sraw == "0" and spec.options:
            return "整胆加热" if "整胆加热" in spec.options else spec.options[0]
        vmap, _rev, has_bool, _exact_bool = _value_map_tables(spec.value_map)
        if sraw in vmap:
            return vmap[sraw]
        if has_bool:
            b = safe_bool(raw)
            if b is not None:
                return vmap.get("true" if b else "false", sraw)
        return vmap.get(sraw, sraw)
    if spec.platform in ("sensor", "number") and not spec.options:
        fv = safe_float(raw)
        if fv is not None:
            return fv
    return str(raw) if spec.platform in ("select", "time", "sensor") else raw
def encode_cloud_value(spec: HaierAttrSpec, value: Any) -> Any:
    """Encode a normalized UniHome value into the wire format expected by Haier ``BatchCmdReq``."""
    if spec.platform in ("switch", "binary_sensor"):
        return bool(value)
    if spec.value_map:
        sval = str(value).strip()
        if spec.cloud_key == "dualHeaterMode" and spec.key == "mode":
            low = sval.lower()
            if low in ("dual_heat", "fast_heat", "performance", "1", "true"):
                return True
            if low in ("heat_pump", "normal", "eco", "smart", "0", "false"):
                return False
        _vmap, rev, _has_bool, exact_bool = _value_map_tables(spec.value_map)
        mapped = rev.get(sval, sval)
        if exact_bool:
            b = safe_bool(mapped)
            if b is not None:
                return b
        return mapped
    if spec.int_value and not isinstance(value, bool):
        fv = safe_float(value)
        if fv is not None:
            return str(round(fv))
    if spec.platform == "number" and not isinstance(value, bool):
        fv = safe_float(value)
        if fv is not None:
            return str(round(fv)) if float(spec.step or 1.0).is_integer() else str(fv)
    return str(value)
def _camel_to_snake(name: str) -> str:
    s1 = _CAMEL_SPLIT_RE.sub(r"\1_\2", str(name or "").strip())
    return _NON_ALNUM_US_RE.sub("_", s1).strip("_").lower()
_COVER_ATTRS = frozenset({"openDegree", "motorControl", "curtainState"})
_DISHWASHER_ATTRS = frozenset(
    {
        "dishWashProg",
        "rinseAidStatus",
        "rinseAidLackStatus",
        "saltLackStatus",
        "saltStatus",
        "waterHardness",
        "softWaterLevel",
        "autoOpenDoor",
        "autoDoorOpenStatus",
        "upperBasketWash",
        "lowerBasketWash",
        "partitionWashZone",
    }
)
_WASHER_ATTRS = frozenset({"washProg", "partitionWashStatus", "spinSpeed", "washTemp"})
_FRIDGE_ATTRS = frozenset(
    {
        "refrigeratorTemperature",
        "freezerTemperature",
        "freshRoomTemperature",
        "varTempZoneTemperature",
        "quickCoolMode",
        "quickFreezeMode",
        "refrigeratorMode",
    }
)
_AC_WIND_ATTRS = frozenset({"windSpeed", "windSpeedL", "windSpeedR"})
_PURIFIER_ATTRS = frozenset({"pm25", "indoorPM25", "filterLife", "purifyMode"})
_FAN_WIND_ATTRS = frozenset({"windSpeed", "fanSpeed"})
