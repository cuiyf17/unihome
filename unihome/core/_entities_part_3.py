# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'entities' == '__init__' else _il.import_module('.entities', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
class Platform(str, enum.Enum):
    SWITCH = "switch"
    LIGHT = "light"
    CLIMATE = "climate"
    FAN = "fan"
    COVER = "cover"
    SENSOR = "sensor"
    BINARY_SENSOR = "binary_sensor"
    NUMBER = "number"
    SELECT = "select"
    BUTTON = "button"
    LOCK = "lock"
    VACUUM = "vacuum"
    HUMIDIFIER = "humidifier"
    MEDIA_PLAYER = "media_player"
    EVENT = "event"
    WATER_HEATER = "water_heater"
    TEXT = "text"
    TIME = "time"
    NOTIFY = "notify"
    ALARM_CONTROL_PANEL = "alarm_control_panel"
    DEVICE_TRACKER = "device_tracker"
    REMOTE = "remote"
    CAMERA = "camera"
    SIREN = "siren"
    VALVE = "valve"
    UPDATE = "update"
@dataclass(frozen=True, slots=True)
class PropRef:
    siid: int
    piid: int
@dataclass(frozen=True, slots=True)
class ActionRef:
    siid: int
    aiid: int
@dataclass(frozen=True, slots=True)
class EventRef:
    siid: int
    eiid: int
@dataclass(slots=True)
class EntityDesc:
    """One entity. ``props`` / ``actions`` map a role name to a spec element.

    Roles used by primary platforms:

    * light: on, brightness, color_temp, color, mode, transition
    * switch: on
    * climate: on, mode, target_temperature, current_temperature,
      current_humidity, target_humidity, fan_level, swing, swing_horizontal, preset
    * fan: on, fan_level, speed, mode, swing, direction
    * cover: motor, position, target_position, status, tilt_position, target_tilt_position
    * humidifier: on, target_humidity, current_humidity, mode
    * vacuum: status, battery, fan_level; actions start, stop, pause, dock, locate
    * lock: state, locked; actions lock, unlock
    * media_player: volume, mute, playing_state; actions play, pause, next,
      previous, power_on, power_off
    * water_heater: on, target_temperature, current_temperature, mode
    * alarm_control_panel: mode (arming mode); options["arm_states"] maps value -> HA state
    * generic (sensor, binary_sensor, number, select, switch, text, time): value
    * button: press   * event: event
    * notify: action "notify" with options["inputs"] (string piids, in order)
    * device_tracker: latitude, longitude, accuracy, address; options["coord_type"]
    * camera: on, motion_detection, night_shot, recording_mode, battery_level,
      stream_url, image_url
    """

    platform: Platform
    key: str                       # unique within the device
    name: str
    siid: int
    props: dict[str, PropRef] = field(default_factory=dict)
    actions: dict[str, ActionRef] = field(default_factory=dict)
    events: dict[str, EventRef] = field(default_factory=dict)
    device_class: str | None = None
    unit: str | None = None
    options: dict[str, Any] = field(default_factory=dict)  # platform specific
    primary: bool = False
    disabled: bool = False

    def prop(self, role: str = "value") -> PropRef | None:
        return self.props.get(role)
# ------------------------------------------------------------ name tables

_PRIMARY_SERVICES: dict[str, Platform] = {
    "light": Platform.LIGHT,
    "switch": Platform.SWITCH,
    "outlet": Platform.SWITCH,
    "air-conditioner": Platform.CLIMATE,
    "thermostat": Platform.CLIMATE,
    "heater": Platform.CLIMATE,
    "ptc-bath-heater": Platform.CLIMATE,
    "fan": Platform.FAN,
    "ceiling-fan": Platform.FAN,
    "air-purifier": Platform.FAN,
    "air-fresh": Platform.FAN,
    "curtain": Platform.COVER,
    "window-opener": Platform.COVER,
    "airer": Platform.COVER,
    "clothes-dryer": Platform.COVER,
    "motor-controller": Platform.COVER,
    "humidifier": Platform.HUMIDIFIER,
    "dehumidifier": Platform.HUMIDIFIER,
    "vacuum": Platform.VACUUM,
    "sweep": Platform.VACUUM,
    "lock": Platform.LOCK,
    "physical-controls-locked": Platform.SWITCH,
    "speaker": Platform.MEDIA_PLAYER,
    "television": Platform.MEDIA_PLAYER,
    "play-control": Platform.MEDIA_PLAYER,
    "water-heater": Platform.WATER_HEATER,
    "kettle": Platform.WATER_HEATER,
    "arming": Platform.ALARM_CONTROL_PANEL,
    "siren": Platform.SIREN,
    "audible-visual-alarm": Platform.SIREN,
    "valve": Platform.VALVE,
    "electronic-valve": Platform.VALVE,
    "water-valve": Platform.VALVE,
    "gas-valve": Platform.VALVE,
    "ota": Platform.UPDATE,
    "firmware-upgrade": Platform.UPDATE,
}
# services whose content is never exposed
_SKIP_SERVICES = {"device-information", "virtual-service"}
_INTERNAL_CAMERA_SERVICES = frozenset({"p2p-stream"})
_CAMERA_COMPACT_SERVICES = frozenset({"video-doorbell", "camera-control"})
_PET_FEED_ACTIONS = frozenset({"pet-food-out", "pet-food-out-left", "pet-food-out-right"})
_RAW_STEP_SENSORS = frozenset({"co2-density", "co2"})
_CONFIG_PROPS = frozenset({
    "default-power-on-state",
    "power-on-state",
    "default-state",
    "default",
    "flex-switch",
    "wireless-switch",
    "inteligent-switch",
    "intelligent-switch",
    "jog",
    "inching",
    "interlock",
    "switch-mode",
    "button-mode",
    "quick-mode",
    "fast-mode",
    "indicator-light",
    "alarm",
    "physical-controls-locked",
    "physical-control-locked",
    "motor-reverse",
    "sensitivity",
    "no-one-determine-time",
    "off-delay-time",
    "delay-time",
    "delaytime",
    "no-disturb",
    "device-time",
    "screen-on",
    "screen-switch",
    "auto-screen-on",
    "auto-screen-time",
    "brightness-switch",
    "light-edit-on",
    "off-flipcover-switch",
    "beep",
    "buzzer",
    "button-tone",
    "prompt-sound",
    "child-lock",
    "led",
    "led-switch",
    "remote-switch",
    "remote-add",
    "reboot",
    "restart",
    "auto-keep-warm",
    "keep-warm",
    "pot-lift-memory",
    "boiling-point",
    "winter-mode",
    "silence-on-demand",
    "extra-dry",
    "hygiene-plus",
    "intensiv-zone",
    "start-in-relative",
    "fade-time",
    "sleep-aid-mode",
    "wake-up-mode",
    "delay",
    "focus-mode",
    "holiday-mode",
    "vacation-mode",
})
_CONFIG_PREFIXES = (
    "hand-pull",
    "reset-",
    "keep-warm-",
    "fade-",
    "gradient-",
    "auto-screen-",
    "feed-",
    "feeding-",
    "reservation-",
)
_READONLY_DIAGNOSTIC_PROPS = frozenset({
    "wdr-mode",
    "wide-dynamic-range",
    "wide-dynamic-range-mode",
    "image-distortion-correction",
    "distortion-correction",
    "night-shot",
    "detection-sensitivity",
    "has-someone-duration",
    "no-one-duration",
    "ble-switch-mode",
    "switch-sensor-mode",
    "bind-timestamp",
    "self-check-result",
    "today-feeded-num",
})
_DIAGNOSTIC_EVENTS = frozenset({"reset", "device-be-reset", "low-battery"})
_PRIMARY_SENSING_PROPS = frozenset({
    "occupancy-status",
    "presence-status",
    "motion-state",
    "contact-state",
    "submersion-state",
    "smoke-status",
    "gas-status",
})
_PRIMARY_ON_SERVICES = frozenset({
    "dishwasher",
    "washer",
    "dryer",
    "fridge",
    "hood",
    "oven",
    "microwave-oven",
})
_DIAGNOSTIC_PROPS = frozenset({
    "fault",
    "error-code",
    "voltage",
    "electric-current",
    "rssi",
    "signal-strength",
    "wifi-ssid",
    "ip-address",
    "working-time",
    "work-time",
    "lamp-work-time",
    "on-time",
    "run-time",
    "running-time",
    "uptime",
    "on-count",
    "switch-count",
    "turn-on-count",
    "power-on-count",
    "power-on-times",
    "boot-count",
    "cycle-count",
    "use-count",
    "remote-list",
    "remote-control-list",
    "ble-remote-list",
    "mac-list",
    "bound-remote",
    "bound-remotes",
    "mac-address",
    "bssid",
    "firmware-version",
    "mcu-version",
    "connectivity",
    "remote-control-active",
    "remote-start-allowed",
})
_DIAGNOSTIC_SUFFIXES = (
    "-life-level",
    "-left-time",
    "-used-time",
    "-work-time",
    "-working-time",
    "-run-time",
    "-on-time",
    "-on-count",
    "-switch-count",
    "-boot-count",
    "-cycle-count",
    "-times",
    "-remote-list",
    "-mac-list",
)
def _norm_dash(s: str) -> str:
    if not s:
        return ""
    if "_" in s:
        s = s.replace("_", "-")
    return s if s.islower() else s.lower()
def _default_entity_category(
    svc: SpecService, p: SpecProperty, *, p_norm: str | None = None
) -> str | None:
    """Return built-in default HA entity_category (config/diagnostic) for generic properties."""
    explicit_cat = str(getattr(p, "entity_category", None) or "").strip().lower()
    if explicit_cat in ("config", "diagnostic"):
        return explicit_cat
    if p_norm is None:
        p_norm = _norm_dash(p.name)
    s_norm = _norm_dash(svc.name)
    if p_norm in _DIAGNOSTIC_PROPS or (not p.writable and p_norm.endswith(_DIAGNOSTIC_SUFFIXES)):
        return "diagnostic"
    if not p.writable and p_norm in _READONLY_DIAGNOSTIC_PROPS:
        return "diagnostic"
    if p.writable and (
        p_norm in _CONFIG_PROPS
        or p_norm.startswith(_CONFIG_PREFIXES)
        or s_norm in ("indicator-light", "delay", "focus-mode")
    ):
        return "config"
    return None
_NOISE_TEXT_RE = re.compile(
    r"bitmask|位掩码|字节\s*\[?\d|byte\s*\[?\d|预留|1-4类型|5-8类型|"
    r"debug[-_]?level|废弃|deprecated|配网时间戳|异常卡片|今日不再提醒|"
    r"auth[-_]or[-_]not|recipe[-_]?(?:id|command)|remote[-_]del|"
    r"\bremote[-_][a-h]$|-(?:ltype|htype)$|raw[-_]cmd|"
    r"遥控(?:cmd|指令|[1-8]$|1-4类型|5-8类型)|删除遥控|遥控获取|"
    r"模式[1-4]配置|自定义模式[1-4]|助眠自定义参数|唤醒自定义参数|yeelight-scene|"
    r"智能场景(?:亮度|色温|开/关|开或切换)|上报状态获取|获取所有菜谱|"
    r"联动水浸卫士|是否授权|默认展示模式序号|是否全天开启|"
    r"充满断电持续时间和|灯光模式列表|食谱id|食谱指令|参数重置|"
    r"待机超过\d+天为|^自定义功能$",
    re.I,
)
_DEVICE_SETTING_BUTTON_RE = re.compile(
    r"\b(?:reset|reboot|restart|calibrate|calibration|factory|restore)\b|"
    r"重置|复位|重启|校准|恢复出厂|滤芯复位",
    re.I,
)
_DEVICE_SETTING_RE = re.compile(
    r"default[-_]?power|power[-_]?on[-_]?state|power[-_]?memory|^default(?:-state)?$|"
    r"indicator[-_]?light|\bled(?:[-_]switch)?\b|child[-_]?lock|physical[-_]?controls?[-_]?locked|"
    r"flex[-_]?switch|wireless[-_]?switch|intel+igent[-_]?switch|inching|\bjog\b|interlock|"
    r"switch[-_]?mode|button[-_]?mode|motor[-_]?reverse|\bbeep\b|buzzer|button[-_]?tone|"
    r"prompt[-_]?sound|screen[-_]?(?:on|switch)|auto[-_]?screen|device[-_]?time|"
    r"remote[-_]?(?:switch|add)|brightness[-_]?switch",
    re.I,
)
_FEATURE_SETTING_RE = re.compile(
    r"delay[-_]?time|delaytime|off[-_]?delay|no[-_]?disturb|\bdnd\b|sensitivity|"
    r"no[-_]?one[-_]?determine|quick[-_]?mode|fast[-_]?mode|fade[-_]|gradient|"
    r"night[-_]?light|sleep[-_]?config|wake[-_]?config|auto[-_]?keep[-_]?warm|"
    r"keep[-_]?warm|pot[-_]?lift|flipcover|boiling[-_]?point|winter[-_]?mode|"
    r"feed[-_]|feeding[-_]|pump[-_]?flux|silence[-_]?on[-_]?demand|extra[-_]?dry|"
    r"hygiene[-_]?plus|intensiv[-_]?zone|reservation[-_]",
    re.I,
)
def classify_settings_group(
    svc_name: str,
    prop_name: str,
    desc: str,
    platform: Platform,
    *,
    writable: bool = False,
    value_range: Any = None,
    value_list: Sequence[Any] = (),
    unit: str | None = None,
    disabled: bool = False,
    entity_category: str | None = None,
    _check_button_re: bool = True,
) -> str | None:
    """Classify an actionable entity into ``'device'``, ``'feature'``, or ``'noise'``."""
    if platform in (Platform.EVENT, Platform.DEVICE_TRACKER):
        return None
    if platform in (Platform.SENSOR, Platform.BINARY_SENSOR):
        if not disabled:
            return None
        d_strip = (desc or "").strip()
        if d_strip == "自定义功能":
            return "noise"
        s_norm = _norm_dash(svc_name)
        p_norm = _norm_dash(prop_name)
        if _NOISE_TEXT_RE.search(f"{s_norm} {p_norm} {d_strip}"):
            return "noise"
        return None

    s_norm = _norm_dash(svc_name)
    p_norm = _norm_dash(prop_name)
    txt = f"{s_norm} {p_norm} {desc or ''}"

    if disabled:
        if (
            value_range is not None
            and not unit
            and (
                getattr(value_range, "max", 0) >= 2147483647
                or getattr(value_range, "min", 0) <= -2147483647
            )
        ):
            return "noise"
        if _NOISE_TEXT_RE.search(txt):
            return "noise"
        if platform is Platform.NOTIFY and "speaker" not in s_norm and "ai" not in s_norm:
            return "noise"
        if len(value_list) == 1 and "toggle" in p_norm:
            return "noise"

    if getattr(platform, "value", str(platform)) == "update":
        return "device"
    if _check_button_re and platform is Platform.BUTTON and _DEVICE_SETTING_BUTTON_RE.search(txt):
        return "device"
    if (
        s_norm == "indicator-light"
        or _DEVICE_SETTING_RE.search(p_norm)
        or (p_norm == "alarm" and entity_category == "config" and writable)
    ):
        return "device"
    if entity_category == "config" or _FEATURE_SETTING_RE.search(p_norm):
        return "feature"
    return None
# sensor device classes by property name
_SENSOR_CLASS: dict[str, str] = {
    "temperature": "temperature",
    "indoor-temperature": "temperature",
    "outdoor-temperature": "temperature",
    "water-temperature": "temperature",
    "ambient-temp": "temperature",
    "ambient-temperature": "temperature",
    "environment-temperature": "temperature",
    "tank-temp": "temperature",
    "tank-temperature": "temperature",
    "coil-temp": "temperature",
    "coil-temperature": "temperature",
    "inlet-temperature": "temperature",
    "outlet-temperature": "temperature",
    "relative-humidity": "humidity",
    "humidity": "humidity",
    "pm1": "pm1",
    "pm1-density": "pm1",
    "pm2.5-density": "pm25",
    "pm2.5": "pm25",
    "pm10-density": "pm10",
    "pm10": "pm10",
    "co2-density": "carbon_dioxide",
    "co2": "carbon_dioxide",
    "co-density": "carbon_monoxide",
    "tvoc-density": "volatile_organic_compounds",
    "hcho-density": "volatile_organic_compounds",
    "battery-level": "battery",
    "ble-battery-level": "battery",
    "illumination": "illuminance",
    "electric-power": "power",
    "power": "power",
    "power-consumption": "energy",
    "electric-quantity": "energy",
    "electric-current": "current",
    "voltage": "voltage",
    "atmospheric-pressure": "pressure",
    "signal-strength": "signal_strength",
    "rssi": "signal_strength",
    "noise-decibel": "sound_pressure",
    "water-flow": "volume_flow_rate",
    "odd-hot-water": "volume_storage",
    "remaining-hot-water": "volume_storage",
    "hot-water-volume": "volume_storage",
    "program-finish-time": "timestamp",
    "body-distance": "distance",
    "detection-distance": "distance",
    "target-distance": "distance",
    "approach-distance": "distance",
}
# value units that must agree with a device class, else the class is dropped
_CLASS_UNITS: dict[str, frozenset[str]] = {
    "temperature": frozenset({"°C", "°F", "K"}),
    "humidity": frozenset({"%"}),
    "battery": frozenset({"%"}),
    "illuminance": frozenset({"lx"}),
    "power": frozenset({"W", "kW"}),
    "energy": frozenset({"mWh", "Wh", "kWh"}),
    "current": frozenset({"A", "mA"}),
    "voltage": frozenset({"V", "mV"}),
    "pressure": frozenset({"Pa", "kPa", "hPa", "bar", "mbar"}),
    "pm1": frozenset({"µg/m³"}),
    "pm25": frozenset({"µg/m³"}),
    "pm10": frozenset({"µg/m³"}),
    "carbon_dioxide": frozenset({"ppm"}),
    "carbon_monoxide": frozenset({"ppm"}),
    "volatile_organic_compounds": frozenset({"µg/m³"}),
    "signal_strength": frozenset({"dB", "dBm"}),
    "sound_pressure": frozenset({"dB"}),
    "volume_flow_rate": frozenset({"L/min", "m³/h"}),
    "volume_storage": frozenset({"L", "mL", "m³", "gal", "fl. oz.", "ft³", "CCF", "MCF"}),
    "distance": frozenset({"m", "cm", "mm", "km"}),
}
# unit HA needs for a class when the spec has none (power-consumption without a unit is kWh)
_DEFAULT_CLASS_UNIT: dict[str, str] = {"energy": "kWh", "power": "W"}
# Physical measurement device_classes eligible for HA long-term statistics (`state_class="measurement"`).
_MEASUREMENT_DEVICE_CLASSES = frozenset({
    "temperature",
    "humidity",
    "power",
    "voltage",
    "current",
    "illuminance",
    "pm1",
    "pm25",
    "pm10",
    "carbon_dioxide",
    "carbon_monoxide",
    "volatile_organic_compounds",
    "volatile_organic_compounds_parts",
    "battery",
    "pressure",
    "sound_pressure",
    "volume_flow_rate",
    "volume_storage",
})
_MEASUREMENT_PROP_NAMES = frozenset({"tds-in", "tds-out", "tds", "filter-life-level"})
_INTERNAL_TEMP_RE = re.compile(r"\b(?:chip|mcu|pcb|cpu|soc|board|driver)\b|芯片|主板|驱动板", re.I)
# counters that only go up
_TOTAL_INCREASING = frozenset({"power-consumption", "electric-quantity", "filter-used-time"})
_BINARY_CLASS: dict[str, str] = {
    "contact-state": "door",
    "door-state": "door",
    "window-state": "window",
    "motion-state": "motion",
    "occupancy-status": "occupancy",
    "presence-status": "presence",
    "submersion-state": "moisture",
    "water-leak": "moisture",
    "smoke-status": "smoke",
    "gas-status": "gas",
    "charging-state": "battery_charging",
    "low-battery": "battery",
    "fault": "problem",
    "tamper-alarm": "tamper",
    "vibration-state": "vibration",
    "co-status": "carbon_monoxide",
    "connectivity": "connectivity",
    "remote-control-active": "running",
}
