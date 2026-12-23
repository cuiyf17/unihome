from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_ESP_BACKUP_RE = re.compile(r"^(.+?)_esphome_backup(?:_\d+)?$")
_ESP_SUFFIX_RE = re.compile(r"^(.+)_(\d+)$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_SPACE_SEP_RE = re.compile(r"[\s_\-]+")
_LEGACY_SUBDEV_TAIL_RE = re.compile(r"@\d+$")
_TAIL_DIGITS_RE = re.compile(r"(\d+)$")
_CO2_RE = re.compile(r"carbon_dioxide|\bco2\b", re.I)
_AQ_MODEL_RE = re.compile(r"bry88ab151k|air[_.\s-]?(?:sensor|monitor)|空气检测", re.I)
_AUX_SWITCH_RE = re.compile(r"adaptive|led|indicator|lock|child|restart|指示灯|童锁|按键锁|采样|key[_ -]?lock|btn[_ -]?lock|button[_ -]?lock", re.I)
_AUX_LIGHT_RE = re.compile(
    r"指示灯|状态灯|背光|按键灯|电源灯|信号灯|提示灯|wifi\s*灯|"
    r"\b(?:indicator|status[_ -]?led|backlight|power[_ -]?led|wifi[_ -]?led|sys(?:tem)?[_ -]?led|btn[_ -]?led|led[_ -]?(?:status|indicator|power|wifi|ring))\b",
    re.I,
)
_PLUG_HINT_RE = re.compile(r"plug|strip|outlet|socket|power[_ -]?strip|powerbar|cmpower|排插|插座|插排|插线板|接线板|拖线板", re.I)
_MAJOR_CTL_PLATFORMS = ("climate", "water_heater", "humidifier", "fan", "cover", "lock", "vacuum", "camera", "media_player")
_UNLOADING_ENTRY_STATES = frozenset({"loaded", "unload_in_progress", "setup_in_progress"})
