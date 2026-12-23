from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'engine' == '__init__' else _il.import_module('.engine', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

DOMAIN_PRIORITY: dict[str, int] = {
    "climate": 100,
    "water_heater": 95,
    "humidifier": 90,
    "cover": 85,
    "fan": 80,
    "vacuum": 75,
    "valve": 72,
    "lock": 70,
    "alarm_control_panel": 70,
    "light": 60,
    "switch": 50,
    "media_player": 30,
    "remote": 10,
    "camera": 20,
    "binary_sensor": 15,
    "sensor": 10,
}
CONTROLLABLE_DOMAINS = frozenset({
    "alarm_control_panel",
    "camera",
    "climate",
    "cover",
    "fan",
    "humidifier",
    "light",
    "lock",
    "media_player",
    "remote",
    "switch",
    "vacuum",
    "valve",
    "water_heater",
})
SECURITY_DOMAINS = frozenset({"lock", "alarm_control_panel"})
SAFETY_BINARY_CLASSES = frozenset({
    "smoke",
    "gas",
    "moisture",
    "door",
    "window",
    "opening",
    "carbon_monoxide",
    "safety",
})
CLIMATE_SENSOR_CLASSES = frozenset({
    "temperature",
    "humidity",
    "pm25",
    "carbon_dioxide",
    "aqi",
    "volatile_organic_compounds",
})
HOMEKIT_LINKED_PRIMARY_DOMAINS = frozenset({
    "climate",
    "humidifier",
    "fan",
    "camera",
    "lock",
})
_INDICATOR_LIGHT_RE = re.compile(
    r"(?:^|[\s._-])(?:l[1-9]\b.*指示灯|indicator(?:[_ -]?light)?|status[_ -]?led|backlight|"
    r"power[_ -]?led|wifi[_ -]?led)|指示灯|状态灯|背光灯|按键灯",
    re.I,
)
_AUX_SWITCH_RE = re.compile(
    r"指示灯|状态灯|背光|\bled\b|"
    r"按键锁|童锁|锁定禁止|双源速热|预约\d+(?:启停|循环)?|按需静音|超干|卫生\s*\+|强化区|"
    r"延时|专注模式|灯唤醒模式|灯助眠模式|唤醒模式|助眠模式|假期模式|红外夜视补光|"
    r"提示音|提壶记忆|自动保温|自动息屏|污水箱提示|音量开.?关|静音|开始.?停止(?:加水|自清洁)|自清洁|加水|"
    r"勿扰|物理控制锁|翻盖熄灯|灯光编辑|喂食保护|温度提醒|提醒开关|推送开关|"
    r"indicator|led[_ -]?(?:switch|指示灯)|child[_ -]?lock|key[_ -]?lock|btn[_ -]?lock|"
    r"physical[_ -]?controls?[_ -]?locked|silence[_ -]?on[_ -]?demand|extra[_ -]?dry|"
    r"hygiene|intensive[_ -]?zone|holiday[_ -]?mode|vacation[_ -]?mode|focus[_ -]?mode|"
    r"sleep[_ -]?aid|wake[_ -]?up|night[_ -]?vision|ir[_ -]?led|delay(?:[_ -]?time)?$|"
    r"buzzer|beep|sound[_ -]?prompt|keep[_ -]?warm|screen[_ -]?off|auto[_ -]?off|self[_ -]?clean|"
    r"do[_ -]?not[_ -]?disturb|feeding[_ -]?protect",
    re.I,
)
_OCCUPANCY_LIGHT_RE = re.compile(r"sensor_occupy|sensor_motion|sensor_presence|存在传感器|人体存在", re.I)
_CRITICAL_POWER_RE = re.compile(
    r"冰箱|fridge|refrigerator|路由器|router|光猫|modem|\bont\b|\bnas\b|服务器|server|鱼缸|"
    r"fish[_ -]?tank|aquarium|主电源|总电源",
    re.I,
)
_PLUG_RE = PLUG_HINT_RE
_LIGHT_NAME_RE = re.compile(r"灯带|灯|射灯|筒灯|吊灯|台灯|吸顶灯|落地灯|lamp|light|strip", re.I)
_NON_LIGHT_NAME_RE = re.compile(r"电源|插座|插线板|插排|排插|指示灯|indicator|switch_?as_?x", re.I)
_APPLIANCE_POWER_RE = re.compile(
    r"dishwasher|洗碗机|sjs\d|washer|洗衣机|dryer|烘干机|干衣机|cooker|电饭煲|电压力锅|oven|烤箱|蒸烤|"
    r"microwave|微波炉|coffee|咖啡机|净水器|waterpuri|饮水机|养生壶|电水壶|水壶|kettle|health[_ -]?pot|"
    r"洗地机|擦地机|scrubber|空气炸锅|airfryer|破壁机|blender|计时器|hoto\.timer",
    re.I,
)
_APPLIANCE_INTERNAL_SENSOR_RE = re.compile(
    r"热水器.*(?:水箱|目标)|hotwater_(?:tank|target)_temperature|养生壶.*温|净水器.*温|"
    r"waterpuri.*(?:temp|wen_du)|鱼缸.*温|kettle.*(?:temp|wen_du)|洗碗机.*(?:门|温)|"
    r"洗衣机.*(?:门|温)|电饭煲.*(?:温|wen_du)|烤箱.*温|微波炉.*温|咖啡机.*温|"
    r"aquarium.*temp|fish[_ -]?tank.*temp",
    re.I,
)
_NON_HARDWARE_SENSOR_PLATFORMS = frozenset({
    "mobile_app",
    "sun",
    "weather",
    "systemmonitor",
    "glances",
    "uptime",
    "backup",
    "hacs",
    "time_date",
    "workday",
    "hass",
    "updater",
    "version",
})
_LOCK_DEVICE_RE = re.compile(r"\.lock\.|door[_ -]?lock|门锁", re.I)
_HUB_DEVICE_RE = re.compile(r"gateway|hub|router|bridge|中枢|网关|路由器", re.I)
_GENERIC_ENTITY_TITLE_RE = re.compile(r"^(?:开关|电源|switch|power|light|灯|main)$", re.I)
_LONG_MODEL_TOK_RE = re.compile(r"[a-z0-9]{6,}")
_EN_WORD_TYPE_MAP: tuple[tuple[str, str], ...] = (
    ("插线板", "Power Strip"),
    ("插座", "Outlet"),
    ("电源", "Power Outlet"),
    ("打印机", "Printer"),
    ("电视", "TV Outlet"),
    ("洗碗机", "Dishwasher"),
    ("洗衣机", "Washer"),
    ("空气净化器", "Air Purifier"),
    ("新风机", "Fresh Air"),
    ("空调", "AC"),
    ("除湿机", "Dehumidifier"),
    ("加湿器", "Humidifier"),
    ("热水器", "Water Heater"),
    ("浴霸", "Bath Heater"),
    ("凉霸", "Ceiling Fan"),
    ("扫地机器人", "Vacuum"),
    ("灯带", "Light Strip"),
    ("阳台灯", "Balcony Light"),
    ("射灯", "Spotlight"),
    ("吊灯", "Chandelier"),
    ("落地灯", "Floor Lamp"),
    ("右台灯", "Desk Lamp"),
    ("台灯", "Desk Lamp"),
    ("廊灯", "Hall Light"),
    ("背景灯", "Accent Light"),
    ("阅读灯", "Reading Light"),
    ("开关", "Switch"),
    ("灯", "Light"),
    ("风扇", "Fan"),
    ("窗帘", "Curtain"),
    ("循环泵", "Water Pump"),
    ("清理器", "Disposal"),
)
@dataclass(slots=True)
class CurateOptions:
    target: str = "homekit"
    entry_id: str = ""
    light_group_policy: str = "prefer_individual"  # prefer_individual | prefer_group | keep_both
    include_safety_sensors: bool = False
    include_climate_sensors: bool = False
    include_security_domains: bool = False
    include_cameras: bool = False
    include_media_players: bool = False
    include_appliance_switches: bool = False
    critical_power_guard: bool = True
    bilingual_aliases: bool = True
    name_prefix_policy: str = ""
    reset_changed_types: bool = False

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any] | None, *, default_target: str = "homekit") -> CurateOptions:
        d = raw if isinstance(raw, Mapping) else {}
        target = str(d.get("target") or default_target).strip().lower()
        if target not in ("homekit", "google_assistant", "matter_bridge"):
            target = default_target
        lgp = str(d.get("light_group_policy") or "prefer_individual").strip().lower()
        if lgp not in ("prefer_individual", "prefer_group", "keep_both"):
            lgp = "prefer_individual"
        return cls(
            target=target,
            entry_id=str(d.get("entry_id") or "").strip(),
            light_group_policy=lgp,
            include_safety_sensors=bool(d.get("include_safety_sensors", False)),
            include_climate_sensors=bool(d.get("include_climate_sensors", False)),
            include_security_domains=bool(d.get("include_security_domains", False)),
            include_cameras=bool(d.get("include_cameras", False)),
            include_media_players=bool(d.get("include_media_players", False)),
            include_appliance_switches=bool(d.get("include_appliance_switches", False)),
            critical_power_guard=bool(d.get("critical_power_guard", True)),
            bilingual_aliases=bool(d.get("bilingual_aliases", True)),
            name_prefix_policy=str(d.get("name_prefix_policy") or "").strip(),
            reset_changed_types=bool(d.get("reset_changed_types", False)),
        )
@dataclass(slots=True)
class EntityRecord:
    entity_id: str
    domain: str
    platform: str
    name: str
    raw_name: str
    device_id: str
    via_device_id: str
    device_name: str
    manufacturer: str
    model: str
    area_id: str
    ha_area_name: str
    device_class: str
    entity_category: str
    disabled_by: str
    hidden_by: str
    mac: str
    strong_ids: tuple[str, ...]
    unique_id: str
    capabilities: Mapping[str, Any]
    attributes: Mapping[str, Any]
    existing_aliases: tuple[str, ...] = ()
    state: str = ""
    orphaned_restored: bool = False
    cluster_id: str = ""
    decision: str = "include"
    reason: str = "primary_control"
    flags: list[str] = field(default_factory=list)
    advisory: str = ""
    recommended_type: str = ""
    risk_level: str = "normal"
    clean_name: str = ""
    target_room: str = ""
    aliases: list[str] = field(default_factory=list)
    mapping: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "domain": self.domain,
            "platform": self.platform,
            "name": self.name,
            "clean_name": self.clean_name or self.name,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "area_id": self.area_id,
            "ha_area_name": self.ha_area_name,
            "target_room": self.target_room,
            "device_class": self.device_class,
            "entity_category": self.entity_category,
            "decision": self.decision,
            "reason": self.reason,
            "flags": list(self.flags),
            "advisory": self.advisory,
            "recommended_type": self.recommended_type,
            "risk_level": self.risk_level,
            "aliases": list(self.aliases),
            "cluster_id": self.cluster_id,
            "mapping": dict(self.mapping),
        }
def is_blocked_by_registry(rec: EntityRecord) -> str | None:
    """Return block reason if entity MUST NEVER be included in any whitelist."""
    if rec.orphaned_restored:
        return "orphaned_restored_entity"
    if rec.disabled_by:
        return "disabled"
    if rec.hidden_by:
        return "hidden"
    if rec.entity_category in ("config", "diagnostic"):
        return "entity_category"
    return None
def _extract_strong_ids(dev: Any) -> tuple[str, tuple[str, ...]]:
    if dev is None:
        return "", ()
    mac = ""
    for ctype, cval in iter_pairs(getattr(dev, "connections", ())):
        if ctype.lower() == "mac":
            nm = norm_mac_colon(cval)
            if nm:
                mac = nm
                break
    sids: list[str] = []
    for ns, ident in iter_pairs(getattr(dev, "identifiers", ())):
        if not ident:
            continue
        low_ident = ident.lower()
        if not mac:
            if low_ident.startswith("esphome:"):
                nm = norm_mac_colon(low_ident.split(":", 1)[1])
                if nm:
                    mac = nm
            elif low_ident.startswith("haier:"):
                nm = norm_mac_colon(low_ident.split(":", 1)[1])
                if nm:
                    mac = nm
            else:
                nm = norm_mac_colon(low_ident)
                if nm and len(low_ident) <= 20:
                    mac = nm
        tok = low_ident.split(":", 1)[1] if ":" in low_ident and ns == "unihome" else low_ident
        if tok and len(tok) >= 6 and not norm_mac_colon(tok):
            if tok not in sids:
                sids.append(tok)
    return mac, tuple(sids)
def _display_name_for_entity(
    eid: str,
    raw_ent_name: str,
    dev_name: str,
    attrs: Mapping[str, Any],
) -> str:
    fn = str(attrs.get("friendly_name") or "").strip()
    if fn and fn != eid:
        return fn
    if raw_ent_name:
        if dev_name and _GENERIC_ENTITY_TITLE_RE.match(raw_ent_name) and raw_ent_name.lower() not in dev_name.lower():
            return dev_name
        if dev_name and raw_ent_name not in dev_name and dev_name not in raw_ent_name:
            # Keep compact entity names like L1.白色指示灯 / 延时 directly visible alongside device name
            return f"{dev_name} {raw_ent_name}"
        return raw_ent_name
    return dev_name or eid
def clean_entity_name(
    raw_name: str,
    ha_area_name: str,
    target_room: str,
    *,
    policy: str = "strip_for_hk_keep_for_voice",
    target: str = "homekit",
    is_new_for_hk: bool = False,
) -> str:
    """Deduplicate repeated room prefixes and apply ecosystem naming policy."""
    text = re.sub(r"\s+", " ", str(raw_name or "").strip())
    if not text:
        return text
    if ha_area_name:
        # Collapse duplicate consecutive room prefixes like "客厅 客厅落地灯" or "客厅客厅落地灯"
        dup_sp = f"{ha_area_name} {ha_area_name}"
        if text.startswith(dup_sp):
            text = text[len(ha_area_name) :].strip()
        elif text.startswith(ha_area_name * 2):
            text = text[len(ha_area_name) :].strip()

    if policy == "strip" and ha_area_name and text.startswith(ha_area_name) and len(text) > len(ha_area_name) + 1:
        text = text[len(ha_area_name) :].lstrip(" -_")
    elif target == "homekit" and policy == "strip_for_hk_keep_for_voice":
        if is_new_for_hk and ha_area_name and not text.startswith(ha_area_name):
            text = f"{ha_area_name} {text}".strip()
        elif not is_new_for_hk and ha_area_name and text.startswith(f"{ha_area_name} ") and len(text) > len(ha_area_name) + 1:
            # Strip explicit space-separated duplicate prefix for already-assigned HK bridge entities
            text = text[len(ha_area_name) :].strip()
    return text or raw_name
def generate_voice_aliases(
    clean_name: str,
    ha_area_name: str,
    target_room: str,
    *,
    bilingual: bool = True,
    existing_aliases: tuple[str, ...] = (),
) -> list[str]:
    """Generate clean, non-redundant CN + EN colloquial aliases for Google/Gemini Home."""
    out: list[str] = []
    seen_low: set[str] = set()

    def _add(val: str) -> None:
        v = re.sub(r"\s+", " ", str(val or "").strip())
        if not v or len(v) > 48:
            return
        low = v.lower()
        if low in seen_low or low == clean_name.lower():
            return
        seen_low.add(low)
        out.append(v)

    for a in existing_aliases:
        _add(a)

    if ha_area_name:
        if clean_name.startswith(ha_area_name) and len(clean_name) > len(ha_area_name) + 1:
            short = clean_name[len(ha_area_name) :].lstrip(" -_")
            if len(short) > 1:
                _add(short)
        elif ha_area_name not in clean_name:
            _add(f"{ha_area_name}{clean_name}")

    if bilingual:
        en_room = ""
        if target_room and target_room.isascii():
            en_room = target_room
        elif ha_area_name:
            en_room = bilingual_en_for_cn(ha_area_name)
        en_type = ""
        for zh_kw, en_kw in _EN_WORD_TYPE_MAP:
            if zh_kw in clean_name:
                en_type = en_kw
                break
        if en_room and en_type:
            en_alias = en_type if en_type.lower().startswith(en_room.lower()) else f"{en_room} {en_type}"
            num_m = re.search(r"(\d+)$", clean_name)
            if num_m and not en_alias.endswith(num_m.group(1)):
                en_alias = f"{en_alias} {num_m.group(1)}"
            _add(en_alias)
            # Also handle secondary room token in bilingual dict reverse lookup if needed
            norm_r = en_room.lower()
            if norm_r in _EN_ALIAS_TO_CN and _EN_ALIAS_TO_CN[norm_r] != ha_area_name:
                _add(f"{_EN_ALIAS_TO_CN[norm_r]}{clean_name}")

    return out[:5]
def _discover_light_groups(
    hass: Any,
    records_by_eid: Mapping[str, EntityRecord],
    switch_to_light: Mapping[str, str],
) -> dict[str, set[str]]:
    """Map ``group_light_eid -> set(resolved_member_entity_ids)``."""
    groups: dict[str, set[str]] = {}

    # 1. HA group/light entities whose attributes expose member entity_id list
    states_mgr = getattr(hass, "states", None)
    if states_mgr is not None and hasattr(states_mgr, "async_all"):
        for st in states_mgr.async_all():
            eid = str(getattr(st, "entity_id", "") or "")
            if not eid.startswith("light."):
                continue
            attrs = getattr(st, "attributes", None)
            if isinstance(attrs, Mapping):
                mem = attrs.get("entity_id")
                if isinstance(mem, (list, tuple, set)):
                    mset = {str(x).strip() for x in mem if str(x).strip()}
                    if mset:
                        groups[eid] = mset

    # 2. UniHome configured light_groups (resolve raw switch members AND switch_as_x lights!)
    ce = getattr(hass, "config_entries", None)
    if ce is not None and hasattr(ce, "async_entries"):
        try:
            uh_entries = list(ce.async_entries("unihome") or ())
        except Exception:
            uh_entries = []
        # Index member_did -> entity_ids on that device
        did_to_eids: dict[str, set[str]] = {}
        for rec in records_by_eid.values():
            for sid in rec.strong_ids:
                did_to_eids.setdefault(sid, set()).add(rec.entity_id)

        for entry in uh_entries:
            opts = getattr(entry, "options", None)
            if not isinstance(opts, Mapping):
                continue
            lg_map = opts.get("light_groups")
            if not isinstance(lg_map, Mapping):
                continue
            for gid, cfg in lg_map.items():
                if not isinstance(cfg, Mapping):
                    continue
                target_uid = f"unihome_lg_{gid}"
                group_eid = ""
                for rec in records_by_eid.values():
                    if rec.unique_id == target_uid:
                        group_eid = rec.entity_id
                        break
                if not group_eid:
                    continue
                resolved: set[str] = set()
                dev_ids_touched: set[str] = set()
                for meid in cfg.get("entities") or ():
                    sm = str(meid or "").strip()
                    if not sm:
                        continue
                    resolved.add(sm)
                    if sm in switch_to_light:
                        resolved.add(switch_to_light[sm])
                    mrec = records_by_eid.get(sm)
                    if mrec and mrec.device_id:
                        dev_ids_touched.add(mrec.device_id)
                for mdid in cfg.get("member_dids") or ():
                    for deid in did_to_eids.get(str(mdid), ()):
                        resolved.add(deid)
                        if deid in switch_to_light:
                            resolved.add(switch_to_light[deid])
                        drec = records_by_eid.get(deid)
                        if drec and drec.device_id:
                            dev_ids_touched.add(drec.device_id)
                # Include light entities living on the same device as a group member switch
                for rec in records_by_eid.values():
                    if rec.device_id in dev_ids_touched and rec.domain in ("light", "switch") and rec.entity_id != group_eid:
                        resolved.add(rec.entity_id)
                if resolved:
                    groups[group_eid] = resolved
    return groups
