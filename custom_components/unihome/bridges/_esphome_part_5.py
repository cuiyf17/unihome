from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'esphome' == '__init__' else _il.import_module('.esphome', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
_INFO_KIND_MAP: dict[str, tuple[str, str]] = {
    "SensorInfo": ("sensor", "sensor"),
    "TextSensorInfo": ("sensor", "text_sensor"),
    "BinarySensorInfo": ("binary_sensor", "binary_sensor"),
    "SwitchInfo": ("switch", "switch"),
    "NumberInfo": ("number", "number"),
    "ButtonInfo": ("button", "button"),
    "LightInfo": ("light", "light"),
    "SelectInfo": ("select", "select"),
    "ClimateInfo": ("climate", "climate"),
    "CoverInfo": ("cover", "cover"),
    "FanInfo": ("fan", "fan"),
    "LockInfo": ("lock", "lock"),
    "TextInfo": ("text", "text"),
    "WaterHeaterInfo": ("water_heater", "water_heater"),
}
_CLIMATE_INT_TO_HVAC: dict[int, HVACMode] = {
    0: HVACMode.OFF,
    1: HVACMode.HEAT_COOL,
    2: HVACMode.COOL,
    3: HVACMode.HEAT,
    4: HVACMode.FAN_ONLY,
    5: HVACMode.DRY,
    6: HVACMode.AUTO,
}
_CLIMATE_NAME_TO_HVAC: dict[str, HVACMode] = {m.name: m for m in HVACMode}
_HVAC_TO_CLIMATE_INT: dict[HVACMode, int] = {v: k for k, v in _CLIMATE_INT_TO_HVAC.items()}
_CLIMATE_ACTION_MAP: dict[int | str, str] = {
    0: "off",
    "OFF": "off",
    2: "cooling",
    "COOLING": "cooling",
    3: "heating",
    "HEATING": "heating",
    4: "idle",
    "IDLE": "idle",
    5: "drying",
    "DRYING": "drying",
    6: "fan",
    "FAN": "fan",
    7: "defrosting",
    "DEFROSTING": "defrosting",
}
_FAN_MODE_INT_TO_STR: dict[int, str] = {
    0: "on",
    1: "off",
    2: "auto",
    3: "low",
    4: "medium",
    5: "high",
    6: "middle",
    7: "focus",
    8: "diffuse",
    9: "quiet",
}
_FAN_MODE_STR_TO_INT: dict[str, int] = {v: k for k, v in _FAN_MODE_INT_TO_STR.items()}
_SWING_MODE_INT_TO_STR: dict[int, str] = {
    0: "off",
    1: "both",
    2: "vertical",
    3: "horizontal",
}
_SWING_MODE_STR_TO_INT: dict[str, int] = {v: k for k, v in _SWING_MODE_INT_TO_STR.items()}
_PRESET_INT_TO_STR: dict[int, str] = {
    0: "none",
    1: "home",
    2: "away",
    3: "boost",
    4: "comfort",
    5: "eco",
    6: "sleep",
    7: "activity",
}
_PRESET_STR_TO_INT: dict[str, int] = {v: k for k, v in _PRESET_INT_TO_STR.items()}
_WH_MODE_INT_TO_STR: dict[int, str] = {
    0: "off",
    1: "eco",
    2: "electric",
    3: "performance",
    4: "high_demand",
    5: "heat_pump",
    6: "gas",
}
_WH_MODE_STR_TO_INT: dict[str, int] = {v: k for k, v in _WH_MODE_INT_TO_STR.items()}
_STATE_CLASS_INT_MAP: dict[int, str] = {
    1: "measurement",
    2: "total_increasing",
    3: "total",
    4: "measurement_angle",
}
_NUMBER_MODE_INT_MAP: dict[int, NumberMode] = {
    0: NumberMode.AUTO,
    1: NumberMode.BOX,
    2: NumberMode.SLIDER,
}
def esphome_kind_for_info(info: Any) -> tuple[str, str] | None:
    """Return ``(ha_domain, esp_kind)`` for an ESPHome EntityInfo object."""
    return _INFO_KIND_MAP.get(type(info).__name__)
_UPDATE_UNIQUE_ID_KEY = "firmware"
_FIRMWARE_UID_NAME = _UPDATE_UNIQUE_ID_KEY
def esphome_unique_id(mac: str, esp_kind: str, name_or_obj: str) -> str:
    """Return canonical HA entity unique_id matching migrated ESPHome entities."""
    clean_mac = str(mac or "").strip().upper()
    return f"esphome:{clean_mac}:{esp_kind}:{name_or_obj}"
def _coerce_enum(enum_cls: Any, raw: Any) -> Any:
    if enum_cls is None or raw in (None, ""):
        return None
    if isinstance(raw, str):
        try:
            return enum_cls(raw.lower())
        except ValueError:
            try:
                return enum_cls(raw)
            except ValueError:
                return None
    return None
def _coerce_entity_category(raw: Any) -> EntityCategory | None:
    if raw is None or raw == 0:
        return None
    if isinstance(raw, int):
        if raw == 1:
            return EntityCategory.CONFIG
        if raw == 2:
            return EntityCategory.DIAGNOSTIC
        return None
    name = str(getattr(raw, "name", raw) or "").lower()
    if "config" in name:
        return EntityCategory.CONFIG
    if "diagnostic" in name:
        return EntityCategory.DIAGNOSTIC
    return None
def _mireds_to_kelvin(mireds: float | None) -> int | None:
    if not mireds or mireds <= 0:
        return None
    return max(1, round(1_000_000.0 / float(mireds)))
def _kelvin_to_mireds(kelvin: float | None) -> float | None:
    if not kelvin or kelvin <= 0:
        return None
    return round(1_000_000.0 / float(kelvin), 2)
def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f
def _ratio_to_pct(val: Any) -> int | None:
    f = _finite_float(val)
    if f is None:
        return None
    return max(0, min(100, round(f * 100.0)))
def _esp_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    val = getattr(raw, "value", None)
    return int(val) if isinstance(val, int) else None
def _esp_model_enum(_cls_name: str, code: int) -> int:
    return int(code)
def _map_esp_modes(raw_modes: Any, table: Mapping[int, str]) -> list[str]:
    """Decode ESPHome enum/int mode items using *table* with lowercase name fallback."""
    return [
        table.get(_esp_int(m)) or str(getattr(m, "name", m) or "").lower()
        for m in (raw_modes or ())
    ]
def _collect_esp_modes(
    info: Any,
    builtin_attr: str,
    custom_attr: str,
    table: Mapping[int, str],
) -> tuple[set[str], list[str]]:
    """Return ``(builtin_set, combined_unique_list)`` for climate mode fields."""
    builtin = _map_esp_modes(getattr(info, builtin_attr, None), table)
    custom = [str(m) for m in (getattr(info, custom_attr, None) or ()) if str(m)]
    combined = list(dict.fromkeys([*(m for m in builtin if m), *custom]))
    return {s for s in builtin if s}, combined
def _apply_esp_temp_range(
    entity: Any,
    info: Any,
    *,
    min_attr: str,
    max_attr: str,
    step_attr: str,
    prec_attr: str | None = None,
) -> None:
    """Apply finite min/max temperature bounds, step, and optional display precision."""
    min_t = _finite_float(getattr(info, min_attr, None))
    max_t = _finite_float(getattr(info, max_attr, None))
    step_t = _finite_float(getattr(info, step_attr, None))
    if min_t is not None and max_t is not None and max_t > min_t:
        entity._attr_min_temp = min_t
        entity._attr_max_temp = max_t
    if step_t is not None and step_t > 0:
        entity._attr_target_temperature_step = step_t
    if prec_attr:
        prec_t = _finite_float(getattr(info, prec_attr, None))
        if prec_t is not None and prec_t > 0:
            entity._attr_precision = prec_t
def _mgr_device_info(mgr: Any, node_id: str) -> Mapping[str, Any]:
    nodes = getattr(mgr, "_nodes", None)
    if isinstance(nodes, Mapping):
        rt = nodes.get(node_id)
        return rt.device_info if rt is not None else {}
    return mgr.device_info(node_id)
def _esp_float_prop(attr: str) -> property:
    return property(lambda self: None if (st := self._raw_state()) is None else _finite_float(getattr(st, attr, None)))
def _esp_pct_prop(attr: str) -> property:
    return property(lambda self: None if (st := self._raw_state()) is None else _ratio_to_pct(getattr(st, attr, None)))
def _esp_bool_prop(attr: str = "state", *, valid: bool = False) -> property:
    if valid:
        return property(lambda self: None if (val := self._valid_state()) is None else bool(val))
    return property(
        lambda self: None
        if (st := self._raw_state()) is None or (val := getattr(st, attr, None)) is None
        else bool(val)
    )
def _esp_int_eq_prop(code: int, attr: str = "state") -> property:
    return property(
        lambda self: _esp_int(getattr(st, attr, None)) == code if (st := self._raw_state()) is not None else False
    )
