# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'manager' == '__init__' else _il.import_module('.manager', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
DEFAULT_IDLE_TTL_S = 120.0
CONNECT_TIMEOUT_S = 10.0
_MAX_YAML_BYTES = 512 * 1024
_UNSET = object()
SWITCH_ALLOWED: tuple[str, ...] = ("A1.开关",)
_AUX_CARD_SWITCH_TOKENS: tuple[str, ...] = (
    "按键锁",
    "童锁",
    "child_lock",
    "button_lock",
    "key_lock",
    "lock",
    "led",
    "指示灯",
    "indicator",
    "backlight",
    "背光",
    "buzzer",
    "蜂鸣",
    "beep",
    "adaptive",
    "自适应",
    "校准",
    "calibration",
    "abc",
)
_BLOCKED_SWITCH_TOKENS: tuple[str, ...] = (
    "restart",
    "reboot",
    "factory",
    "reset",
    "safe_mode",
    "shutdown",
    "ota",
    "diagnostic",
)
def _is_switch_blocked(entity_name: str, meta: dict[str, Any] | None) -> bool:
    low_name = entity_name.strip().lower()
    low_oid = str((meta or {}).get("object_id") or "").strip().lower()
    if any(tok in low_name or tok in low_oid for tok in _BLOCKED_SWITCH_TOKENS):
        return True
    if meta is not None:
        ecat = meta.get("entity_category")
        if ecat in (1, 2, "config", "diagnostic"):
            return True
        if str(meta.get("device_class") or "").strip().lower() == "restart":
            return True
    return False
def _is_switch_allowed(entity_name: str, meta: dict[str, Any] | None) -> bool:
    if _is_switch_blocked(entity_name, meta):
        return False
    if entity_name in SWITCH_ALLOWED:
        return True
    return meta is not None and meta.get("kind") == "SwitchInfo"
def _is_card_power_switch(entity_name: str, meta: dict[str, Any] | None) -> bool:
    """Return True only for primary power-outlet switches rendered on ESPHome cards."""
    if entity_name in SWITCH_ALLOWED:
        return True
    if not _is_switch_allowed(entity_name, meta):
        return False
    low_name = entity_name.strip().lower()
    low_oid = str((meta or {}).get("object_id") or "").strip().lower()
    return not any(tok in low_name or tok in low_oid for tok in _AUX_CARD_SWITCH_TOKENS)
_METRIC_EXCLUDE_TOKENS: tuple[str, ...] = (
    "led",
    "指示灯",
    "threshold",
    "告警",
    "阈值",
    "offset",
    "补偿",
    "微调",
    "校准",
    "chip",
    "芯片",
    "raw",
    "model",
    "型号",
)
_CURATED_METRIC_RULES: tuple[tuple[str, str, str, int, tuple[str, ...]], ...] = (
    ("co2", "carbon_dioxide", "ppm", 0, ("co2",)),
    ("pm25", "pm25", "µg/m³", 0, ("pm2.5", "pm25")),
    ("tvoc", "volatile_organic_compounds_parts", "ppb", 0, ("tvoc",)),
    ("ch2o", "", "µg/m³", 0, ("ch2o", "甲醛", "hcho")),
    ("temperature", "temperature", "°C", 1, ("temperature", "温度")),
    ("humidity", "humidity", "%", 1, ("humidity", "湿度")),
    ("pm10", "pm10", "µg/m³", 0, ("pm10",)),
    ("aqi", "aqi", "", 0, ("aqi",)),
    ("rssi", "signal_strength", "dBm", 0, ("rssi",)),
    ("uptime", "", "s", 0, ("uptime", "运行时间")),
)
def _match_curated_sensor_metric(meta: dict[str, Any]) -> tuple[str, str, int] | None:
    """Map an ESPHome SensorInfo descriptor to a curated node-card metric key."""
    if meta.get("kind") != "SensorInfo":
        return None
    name = str(meta.get("name") or "").strip()
    oid = str(meta.get("object_id") or "").strip()
    low = f"{name} {oid}".lower()
    if any(tok in low for tok in _METRIC_EXCLUDE_TOKENS):
        return None
    dc = str(meta.get("device_class") or "").strip().lower()
    ecat = meta.get("entity_category")
    is_cfg_diag = ecat in (1, 2, "config", "diagnostic")
    for metric_key, expected_dc, default_unit, prec, tokens in _CURATED_METRIC_RULES:
        if is_cfg_diag and metric_key not in ("rssi", "uptime"):
            continue
        if expected_dc and dc == expected_dc:
            return metric_key, str(meta.get("unit") or default_unit), prec
        if metric_key == "uptime" and dc == "duration" and any(tok in low for tok in tokens):
            return metric_key, str(meta.get("unit") or default_unit), prec
        if any(tok in low for tok in tokens):
            return metric_key, str(meta.get("unit") or default_unit), prec
    return None
def _entity_card_priority(meta: dict[str, Any]) -> tuple[int, str]:
    """Sort key keeping primary non-LED sensors ahead of LED/config/diagnostic items."""
    kind = str(meta.get("kind") or "")
    name = str(meta.get("name") or meta.get("object_id") or "").strip()
    low = f"{name} {meta.get('object_id') or ''}".lower()
    ecat = meta.get("entity_category")
    is_aux = (
        ecat in (1, 2, "config", "diagnostic")
        or kind in ("LightInfo", "SelectInfo", "NumberInfo", "ButtonInfo")
        or any(tok in low for tok in _METRIC_EXCLUDE_TOKENS)
    )
    if is_aux:
        rank = 3
    elif kind == "SensorInfo":
        rank = 0
    elif kind in ("BinarySensorInfo", "ClimateInfo"):
        rank = 1
    else:
        rank = 2
    return (rank, name.lower())
ESP_FIELDS: tuple[tuple[str, str, str, int], ...] = (
    ("B1.功率", "power", "W", 1),
    ("B3.电压", "voltage", "V", 1),
    ("B2.电流", "current", "A", 3),
    ("C3.今日用电量", "energy_today", "kWh", 3),
    ("C9.累计总用电量", "energy_total", "kWh", 3),
    ("M20.可用内存", "free_mem", "B", 0),
    ("M21.内存碎片率", "mem_frag", "%", 1),
    ("M4.信号强度", "rssi", "dBm", 0),
    ("M9.运行时间", "uptime", "s", 0),
    ("M16.保护状态", "protection", "", 0),
)
_FAKE_NET_V4 = ipaddress.ip_network("198.18.0.0/15")
_FAKE_NET_V6 = ipaddress.ip_network("fdfe:dcba:9876::/64")
_SUBST_KEY_RE = re.compile(r"^\s{2,4}([a-zA-Z0-9_]+):\s*(.*?)\s*$")
_PORT_RE = re.compile(r"^\s*port:\s*(\d+)\s*$")
_HOST_RE = re.compile(r"^\s*use_address:\s*[\"']?([^\"'\s#]+)[\"']?")
_API_KEY_RE = re.compile(r"^\s*key:\s*[\"']?([^\"'\s#]+)[\"']?")
def is_fake_ip(value: str) -> bool:
    """Return True if *value* falls inside proxy/TUN reserved fake-IP ranges."""
    s = value.strip()
    if not s or s.endswith(".local") or (":" not in s and (not s[0].isdigit() or "." not in s)):
        return False
    try:
        addr = ipaddress.ip_address(s)
    except ValueError:
        return False
    if addr.version == 4:
        return addr in _FAKE_NET_V4
    return addr in _FAKE_NET_V6
def _fast_int(val: Any, default: int) -> int:
    if type(val) is int:
        return val
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default
def _strip_quotes(raw: str) -> str:
    raw = raw.split("#", 1)[0].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
        return raw[1:-1]
    return raw
def parse_esphome_yaml(path: Path) -> EspHomeNodeSpec | None:
    """Parse lightweight node metadata from an ESPHome YAML file without full YAML loading."""
    if path.name.startswith("."):
        return None
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_YAML_BYTES:
            return None
        subs: dict[str, str] = {}
        in_subs = False
        in_api = False
        in_encryption = False
        port = 6053
        use_address = ""
        api_key = ""
        total_chars = 0

        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for raw_line in fh:
                total_chars += len(raw_line)
                if total_chars > _MAX_YAML_BYTES:
                    return None
                line = raw_line.rstrip("\r\n")
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip(" "))
                if indent == 0:
                    in_subs = stripped == "substitutions:"
                    in_api = stripped == "api:"
                    in_encryption = False
                    continue
                if in_subs:
                    m = _SUBST_KEY_RE.match(line)
                    if m:
                        subs[m.group(1)] = _strip_quotes(m.group(2))
                    continue
                if in_api:
                    if stripped == "encryption:":
                        in_encryption = True
                        continue
                    if indent <= 2:
                        in_encryption = False
                    pm = _PORT_RE.match(line)
                    if pm:
                        port = int(pm.group(1))
                    elif in_encryption:
                        km = _API_KEY_RE.match(line)
                        if km and not km.group(1).startswith("!secret"):
                            api_key = km.group(1)
                    continue
                hm = _HOST_RE.match(line)
                if hm and not use_address:
                    use_address = hm.group(1)
    except OSError:
        return None

    name = subs.get("node_name") or path.stem
    friendly = subs.get("node_name_friendly") or name
    host = subs.get("device_address") or use_address or f"{name}.local"
    project = subs.get("node_project_name") or ""
    if "${" in host:
        host = f"{name}.local"
    return EspHomeNodeSpec(
        node_id=name,
        name=name,
        friendly_name=friendly,
        host=host,
        port=port,
        noise_psk=api_key or None,
        project=project,
        yaml_path=str(path),
    )
def scan_yaml_dir(yaml_dir: str | Path | None) -> list[EspHomeNodeSpec]:
    """Scan *yaml_dir* for valid ESPHome node specs sorted by node_id."""
    if not yaml_dir:
        return []
    root = Path(yaml_dir).expanduser()
    if not root.is_dir():
        return []
    specs: list[EspHomeNodeSpec] = []
    for path in sorted(root.glob("*.y*ml")):
        if path.name.startswith("secrets") or path.stem.startswith("."):
            continue
        spec = parse_esphome_yaml(path)
        if spec is not None:
            specs.append(spec)
    return specs
@dataclass(slots=True)
class EspHomeNodeSpec:
    """Static definition of an ESPHome node discovered from YAML or HA."""

    node_id: str
    name: str
    friendly_name: str
    host: str
    port: int = 6053
    noise_psk: str | None = None
    password: str = ""
    project: str = ""
    yaml_path: str = ""
    ha_entry_id: str = ""
    mac: str = ""
    official_active: bool = False
def _info_to_meta(ikey: int, info: Any) -> dict[str, Any]:
    return {
        "key": ikey,
        "name": str(getattr(info, "name", "") or ""),
        "object_id": str(getattr(info, "object_id", "") or ""),
        "kind": type(info).__name__,
        "unit": str(getattr(info, "unit_of_measurement", "") or "").strip(),
        "accuracy_decimals": getattr(info, "accuracy_decimals", None),
        "entity_category": getattr(info, "entity_category", 0),
        "device_class": str(getattr(info, "device_class", "") or ""),
    }
def _raw_state_scalar(raw_st: Any) -> Any:
    val = getattr(raw_st, "state", getattr(raw_st, "mode", None))
    if val is not None:
        return val
    pos = getattr(raw_st, "position", None)
    if pos is not None:
        return pos
    return getattr(raw_st, "current_operation", None)
@dataclass(slots=True)
class _RawStateValue:
    key: int
    state: Any
class _EntityMetaView(MutableMapping[int, dict[str, Any]]):
    """On-demand MutableMapping view over ``_NodeRuntime.raw_infos`` (no duplicate dict stored)."""

    __slots__ = ("_rt",)

    def __init__(self, rt: _NodeRuntime) -> None:
        self._rt = rt

    def __getitem__(self, key: int) -> dict[str, Any]:
        rt = self._rt
        if rt._entities_override is not None:
            return rt._entities_override[key]
        return _info_to_meta(key, rt.raw_infos[key])

    def __setitem__(self, key: int, value: dict[str, Any]) -> None:
        rt = self._rt
        if rt._entities_override is None:
            rt._entities_override = {k: _info_to_meta(k, info) for k, info in rt.raw_infos.items()}
        rt._entities_override[key] = value
        rt._by_name_keys = None

    def __delitem__(self, key: int) -> None:
        rt = self._rt
        if rt._entities_override is not None:
            del rt._entities_override[key]
        else:
            del rt.raw_infos[key]
        rt._by_name_keys = None

    def __iter__(self) -> Iterator[int]:
        rt = self._rt
        return iter(rt._entities_override if rt._entities_override is not None else rt.raw_infos)

    def __len__(self) -> int:
        rt = self._rt
        return len(rt._entities_override if rt._entities_override is not None else rt.raw_infos)

    def __contains__(self, key: object) -> bool:
        rt = self._rt
        return key in (rt._entities_override if rt._entities_override is not None else rt.raw_infos)

    def clear(self) -> None:
        rt = self._rt
        if rt._entities_override is not None:
            rt._entities_override.clear()
        rt.raw_infos.clear()
        rt._by_name_keys = None
class _NodeStatesView(MutableMapping[int, Any]):
    """On-demand MutableMapping view over ``_NodeRuntime.raw_states`` (no duplicate dict stored)."""

    __slots__ = ("_rt",)

    def __init__(self, rt: _NodeRuntime) -> None:
        self._rt = rt

    def __getitem__(self, key: int) -> Any:
        rt = self._rt
        if rt._states_override is not None:
            return rt._states_override[key]
        return _raw_state_scalar(rt.raw_states[key])

    def __setitem__(self, key: int, value: Any) -> None:
        rt = self._rt
        if rt._states_override is not None:
            rt._states_override[key] = value
        else:
            rt.raw_states[key] = _RawStateValue(key=key, state=value)

    def __delitem__(self, key: int) -> None:
        rt = self._rt
        if rt._states_override is not None:
            del rt._states_override[key]
        else:
            del rt.raw_states[key]

    def __iter__(self) -> Iterator[int]:
        rt = self._rt
        return iter(rt._states_override if rt._states_override is not None else rt.raw_states)

    def __len__(self) -> int:
        rt = self._rt
        return len(rt._states_override if rt._states_override is not None else rt.raw_states)

    def __contains__(self, key: object) -> bool:
        rt = self._rt
        return key in (rt._states_override if rt._states_override is not None else rt.raw_states)

    def clear(self) -> None:
        rt = self._rt
        if rt._states_override is not None:
            rt._states_override.clear()
        rt.raw_states.clear()
@dataclass(slots=True)
class _NodeRuntime:
    """Volatile connection state for an ESPHome client."""

    spec: EspHomeNodeSpec
    client: Any = None
    raw_infos: dict[int, Any] = field(default_factory=dict)
    services: dict[str, Any] = field(default_factory=dict)
    raw_states: dict[int, Any] = field(default_factory=dict)
    device_info: dict[str, Any] = field(default_factory=dict)
    connected: bool = False
    last_active: float = 0.0
    last_error: str = ""
    reconnect_logic: Any = None
    unsubs: list[Callable[[], Any]] = field(default_factory=list)
    ble_unsub: Callable[[], Any] | None = None
    ble_conn_unsub: Callable[[], Any] | None = None
    ble_slots_free: int = 0
    ble_slots_limit: int = 0
    adv_rx_count: int = 0
    adv_rx_window_start: float = 0.0
    adv_rx_per_s: float = 0.0
    supports_mesh_service: bool = False
    conn_gen: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    connected_event: asyncio.Event = field(default_factory=asyncio.Event)
    _by_name: dict[str, int] = field(default_factory=dict)
    _by_name_keys: set[int] | None = None
    _entities_override: dict[int, dict[str, Any]] | None = field(default=None, repr=False, compare=False)
    _states_override: dict[int, Any] | None = field(default=None, repr=False, compare=False)

    @property
    def entities(self) -> MutableMapping[int, dict[str, Any]]:
        if self._entities_override is not None:
            return self._entities_override
        return _EntityMetaView(self)

    @entities.setter
    def entities(self, value: dict[int, dict[str, Any]]) -> None:
        self._entities_override = value
        self._by_name_keys = None

    @property
    def states(self) -> MutableMapping[int, Any]:
        if self._states_override is not None:
            return self._states_override
        return _NodeStatesView(self)

    @states.setter
    def states(self, value: dict[int, Any]) -> None:
        self._states_override = value

    def get_state(self, key: int, default: Any = _UNSET) -> Any:
        if self._states_override is not None:
            return self._states_override.get(key, default)
        raw_st = self.raw_states.get(key)
        return default if raw_st is None else _raw_state_scalar(raw_st)

    def has_state(self, key: int) -> bool:
        if self._states_override is not None:
            return key in self._states_override
        return key in self.raw_states

    def iter_entity_meta(self) -> list[tuple[int, dict[str, Any]]]:
        if self._entities_override is not None:
            return list(self._entities_override.items())
        return [(k, _info_to_meta(k, info)) for k, info in self.raw_infos.items()]

    def entity_meta(self, key: int) -> dict[str, Any] | None:
        if self._entities_override is not None:
            return self._entities_override.get(key)
        info = self.raw_infos.get(key)
        return _info_to_meta(key, info) if info is not None else None

    def entity_count(self) -> int:
        if self._entities_override is not None:
            return len(self._entities_override)
        return len(self.raw_infos)
