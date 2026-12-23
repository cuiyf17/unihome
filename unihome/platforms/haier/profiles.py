# ruff: noqa: E402, F401, F811, F821, F822
"""Clean-room device attribute profiles for Haier local LAN appliances."""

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


from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import functools
import re
from typing import Any

from unihome.core.values import safe_bool, safe_float
_load_split_part('_profiles_part_1', globals())

_AC_MODE_LABELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("auto", ("自动", "智能", "auto")),
    ("cool", ("制冷", "冷风", "cool")),
    ("dry", ("除湿", "抽湿", "干燥", "dry", "dehumid")),
    ("heat", ("制热", "暖", "heat", "warm")),
    ("fan_only", ("送风", "通风", "吹风", "fan", "wind", "ventilat")),
    ("off", ("关闭", "关机", "off")),
)

_GAS_DESC_TOKS = ("燃气", "用气", "气量")
_GAS_M3_UNITS = frozenset({"m³", "m3", "立方", "方"})
_ENERGY_DESC_TOKS = ("用电", "耗电", "电能", "电度数", "节电", "能耗")
_ENERGY_KEY_TOKS = ("energy", "powerconsumption", "electricquantity", "electricity")
_VOLUME_DESC_TOKS = ("水量", "容积", "水箱容量", "升")
_VOLUME_KEY_TOKS = ("waterl", "watervolume", "tankcapacity", "hotwater", "usewater")
_MIN_DESC_TOKS = ("分钟", "剩余时间", "时长", "定时", "时间")
_MIN_KEY_TOKS = ("remaintime", "lefttime", "duration")
_SEC_UNITS = frozenset({"s", "sec", "seconds"})
_MIN_UNITS = frozenset({"min", "mins", "minute", "minutes"})
_HR_UNITS = frozenset({"h", "hr", "hour", "hours"})
_PASSTHROUGH_UNITS = frozenset({"W", "kWh", "L", "m³", "min", "s", "h"})


def _detect_category(names: set[str], model: str, title: str) -> str:
    ml = (model or "").lower()
    tl = (title or "").lower()
    if not _COVER_ATTRS.isdisjoint(names):
        return "cover"
    if (
        not _DISHWASHER_ATTRS.isdisjoint(names)
        or _MODEL_DISHWASHER_RE.search(ml)
        or "dish" in ml
        or "洗碗" in tl
    ):
        return "dishwasher"
    if not _WASHER_ATTRS.isdisjoint(names):
        return "washer"
    if "dryCycle" in names or "dryLevel" in names or (
        "dryMode" in names and "targetTemperature" not in names and "operationMode" not in names
    ):
        return "dryer"
    if "runningMode" in names and "targetTemperature" not in names and "operationMode" not in names:
        if "dry" in ml or "干衣" in tl or "烘" in tl:
            return "dryer"
        return "washer"
    if not _FRIDGE_ATTRS.isdisjoint(names):
        return "fridge"
    if "operationMode" in names and (
        not _AC_WIND_ATTRS.isdisjoint(names)
        or ("targetTemperature" in names and "indoorTemperature" in names)
    ):
        return "climate"
    if "targetHumidity" in names or (
        "humidity" in names and "targetTemperature" not in names and "operationMode" not in names
    ) or "dehumidMode" in names:
        return "humidifier"
    if not _PURIFIER_ATTRS.isdisjoint(names) and "targetTemperature" not in names:
        return "air_purifier"
    if "smokeWindSpeed" in names or "hoodLight" in names or (
        "windSpeed" in names and "lightStatus" in names and "operationMode" not in names
    ) or "油烟机" in tl or "hood" in ml:
        return "range_hood"
    if (
        not _FAN_WIND_ATTRS.isdisjoint(names)
        and "targetTemperature" not in names
        and "operationMode" not in names
        and "openDegree" not in names
    ):
        return "fan"
    if "outWaterTemp" in names and "targetTemp" in names:
        return "water_heater"
    if "targetTemperature" in names and "currentTemperature" in names and "heatingMode" in names:
        return "water_heater"
    return infer_haier_category_from_model(model, title) or "water_heater"


def _normalize_ac_mode_label(code: str, desc: str) -> str:
    d = (desc or "").strip().lower()
    for canonical, words in _AC_MODE_LABELS:
        if any(w in d for w in words):
            return canonical
    return (desc or code).strip()


def _infer_unit_and_class(
    ckey: str,
    desc: str,
    step_m: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    low = ckey.lower()
    raw_unit = str(step_m.get("unit") or "").strip()
    raw_unit_low = raw_unit.lower()
    if "温度" in desc or (("temp" in low) and "unit" not in low and "mode" not in low):
        return "°C", "temperature"
    if "湿度" in desc or "humidity" in low:
        return "%", "humidity"
    if low == "opendegree" or "开度" in desc or "position" in low:
        return "%", None
    if "电池" in desc or "battery" in low:
        return "%", "battery"
    if "转速" in desc or "spinspeed" in low or raw_unit_low == "rpm":
        return "rpm", None
    if "gas" in low or any(w in desc for w in _GAS_DESC_TOKS):
        if raw_unit in _GAS_M3_UNITS or "m³" in desc or "立方" in desc:
            return "m³", "gas"
        if ckey.endswith("L") or "升" in desc or raw_unit == "L":
            return "L", "gas"
        return "m³", "gas"
    if any(w in desc for w in _ENERGY_DESC_TOKS) or any(w in low for w in _ENERGY_KEY_TOKS):
        return "kWh", "energy"
    if "功率" in desc or (
        "power" in low
        and "consumption" not in low
        and "saved" not in low
        and "onoff" not in low
        and "status" not in low
    ):
        return "W", "power"
    if any(w in desc for w in _VOLUME_DESC_TOKS) or any(w in low for w in _VOLUME_KEY_TOKS):
        return "L", "volume"
    if (
        ckey.endswith(("SS", "Sec"))
        or "秒" in desc
        or "second" in low
        or raw_unit_low in _SEC_UNITS
    ):
        return "s", "duration"
    if (
        ckey.endswith(("MM", "Min"))
        or any(w in desc for w in _MIN_DESC_TOKS)
        or any(w in low for w in _MIN_KEY_TOKS)
        or raw_unit_low in _MIN_UNITS
    ):
        return "min", "duration"
    if ckey.endswith("HH") or "小时" in desc or raw_unit_low in _HR_UNITS:
        return "h", "duration"
    if raw_unit in ("°C", "℃"):
        return "°C", "temperature"
    if raw_unit == "%":
        return "%", None
    if raw_unit in _PASSTHROUGH_UNITS:
        return raw_unit, None
    return None, None


def profile_from_digital_model(
    model: str,
    title: str,
    raw_attrs: Sequence[Mapping[str, Any]],
    *,
    base: HaierProfile | None = None,
) -> HaierProfile:
    """Synthesize a :class:`HaierProfile` from Haier cloud digital-model attributes."""
    attrs: list[HaierAttrSpec] = list(base.attrs) if base is not None else []
    actions: list[tuple[str, str, str]] = list(base.actions) if base is not None else []
    known_cloud = {a.cloud_key for a in attrs if a.cloud_key} | {act[2] for act in actions if act[2]}
    known_keys = {a.key for a in attrs} | {act[0] for act in actions}

    raw_by_name = {
        str(r.get("name") or "").strip(): r
        for r in raw_attrs
        if isinstance(r, Mapping) and r.get("name")
    }
    raw_names = set(raw_by_name)
    category = base.category if base is not None else _detect_category(raw_names, model, title)
    tgt_raw = raw_by_name.get("targetTemperature")
    scour_raw = raw_by_name.get("scourTargetTemp")
    has_scour_setter = bool(
        category == "water_heater"
        and isinstance(scour_raw, Mapping)
        and scour_raw.get("writable")
        and not (isinstance(tgt_raw, Mapping) and tgt_raw.get("writable"))
    )

    for raw in raw_attrs:
        if not isinstance(raw, Mapping):
            continue
        ckey = str(raw.get("name") or "").strip()
        if not ckey or ckey in _SKIP_CLOUD_ATTRS or ckey in known_cloud:
            continue
        desc = str(raw.get("desc") or ckey).strip()
        writable = bool(raw.get("writable"))
        readable = bool(raw.get("readable", True))
        vr = raw.get("valueRange")
        vr_map = vr if isinstance(vr, Mapping) else {}
        vtype = str(vr_map.get("type") or "").upper()
        key = "reported_target_temp" if (has_scour_setter and ckey == "targetTemperature") else (_camel_to_snake(ckey) or ckey.lower())
        if key in known_keys:
            key = f"{key}_dm"

        if vtype == "LIST":
            dlist = [x for x in (vr_map.get("dataList") or ()) if isinstance(x, Mapping)]
            is_bool = len(dlist) in (1, 2) and {
                str(dlist[i].get("data")).lower() for i in range(len(dlist))
            } <= {"true", "false"}
            if writable and is_bool and (len(dlist) == 1 or not readable):
                actions.append((key, desc, ckey))
                known_cloud.add(ckey)
                known_keys.add(key)
                continue
            if not readable and not writable:
                known_cloud.add(ckey)
                known_keys.add(key)
                continue
            if is_bool and len(dlist) == 2:
                plat = "switch" if writable else "binary_sensor"
                attrs.append(HaierAttrSpec(key, desc, plat, writable=writable, cloud_key=ckey))
            else:
                raw_pairs = [
                    (str(it.get("data", "")), str(it.get("desc") or it.get("data", "")))
                    for it in dlist
                ]
                if category == "climate" and ckey == "operationMode":
                    seen_lbl: set[str] = set()
                    norm_pairs: list[tuple[str, str]] = []
                    for code, lbl in raw_pairs:
                        nlbl = _normalize_ac_mode_label(code, lbl)
                        if nlbl in seen_lbl:
                            nlbl = f"{nlbl}_{code}"
                        seen_lbl.add(nlbl)
                        norm_pairs.append((code, nlbl))
                    pairs = tuple(norm_pairs)
                else:
                    pairs = tuple(raw_pairs)
                if category == "water_heater" and ckey == "heatingMode":
                    filtered = [lbl for code, lbl in pairs if code != "0"]
                    opts = tuple(filtered) if filtered else tuple(lbl for _, lbl in pairs)
                else:
                    opts = tuple(lbl for _, lbl in pairs)
                plat = "select" if writable else "sensor"
                attrs.append(
                    HaierAttrSpec(
                        key, desc, plat, options=opts, writable=writable, cloud_key=ckey, value_map=pairs
                    )
                )
                if (
                    not writable
                    and readable
                    and len(pairs) > 1
                    and ckey in _PROGRAM_SELECT_CLOUD_KEYS
                ):
                    sel_key = f"{key}_sel"
                    if sel_key not in known_keys:
                        attrs.append(
                            HaierAttrSpec(
                                sel_key,
                                f"{desc}选择",
                                "select",
                                options=opts,
                                writable=True,
                                cloud_key=ckey,
                                value_map=pairs,
                            )
                        )
                        known_keys.add(sel_key)
        elif vtype == "STEP":
            step_m = vr_map.get("dataStep") if isinstance(vr_map.get("dataStep"), Mapping) else {}
            mn = safe_float(step_m.get("minValue"))
            mx = safe_float(step_m.get("maxValue"))
            st = safe_float(step_m.get("step")) or 1.0
            dtype = str(step_m.get("dataType") or "").lower()
            is_int = "int" in dtype
            unit, dc = _infer_unit_and_class(ckey, desc, step_m)
            if writable and readable:
                attrs.append(
                    HaierAttrSpec(
                        key,
                        desc,
                        "number",
                        unit=unit,
                        device_class=dc,
                        min_value=mn,
                        max_value=mx,
                        step=st,
                        writable=True,
                        cloud_key=ckey,
                        int_value=is_int,
                    )
                )
            elif readable:
                attrs.append(
                    HaierAttrSpec(
                        key,
                        desc,
                        "sensor",
                        unit=unit,
                        device_class=dc,
                        cloud_key=ckey,
                        entity_category="diagnostic" if (has_scour_setter and ckey == "targetTemperature") else None,
                    )
                )
        elif vtype == "TIME" and writable:
            attrs.append(HaierAttrSpec(key, desc, "time", writable=True, cloud_key=ckey))
        elif vtype == "BOOLEAN":
            if not readable and not writable:
                known_cloud.add(ckey)
                known_keys.add(key)
                continue
            plat = "switch" if writable else "binary_sensor"
            attrs.append(HaierAttrSpec(key, desc, plat, writable=writable, cloud_key=ckey))
        known_cloud.add(ckey)
        known_keys.add(key)

    raw_title = str(title or (base.title if base else model))
    if category == "dishwasher" and "洗衣机" in raw_title:
        raw_title = raw_title.replace("洗衣机", "洗碗机")
    if category == "dishwasher" and "海尔/卡萨帝洗碗机" not in raw_title and (model or "").strip():
        if raw_title == (model or "").strip():
            raw_title = _DEFAULT_TITLES.get("dishwasher", raw_title)
    return HaierProfile(
        model=model,
        title=raw_title,
        category=category,
        attrs=tuple(attrs),
        actions=tuple(actions),
    )


def profile_for(model: str) -> HaierProfile:
    """Return registered digital-model profile, model-inferred baseline profile, or LHPA200 default."""
    m = (model or "").strip()
    if not m or m == LHPA200_PROFILE.model:
        return LHPA200_PROFILE
    registered = HAIER_PROFILES.get(m)
    if registered is not None:
        return registered
    fb = _FALLBACK_PROFILES.get(m)
    if fb is None:
        fb = fallback_profile_for_model(m)
        if len(_FALLBACK_PROFILES) >= _MAX_PROFILE_CACHE:
            _FALLBACK_PROFILES.pop(next(iter(_FALLBACK_PROFILES)))
        _FALLBACK_PROFILES[m] = fb
    return fb


def profile_descriptors(model: str) -> list[dict[str, Any]]:
    """Return JSON-serializable entity descriptors for *model*."""
    prof = profile_for(model)
    return [
        {
            "key": a.key,
            "name": a.name,
            "platform": a.platform,
            "unit": a.unit,
            "device_class": a.device_class,
            "writable": a.writable,
            "options": list(a.options),
            "min": a.min_value,
            "max": a.max_value,
            "step": a.step,
            "entity_category": a.entity_category,
        }
        for a in prof.attrs
    ]


_POWER_MIOT_KEYS: frozenset[str] = frozenset({
    "power",
    "on",
    "on_off",
    "on_off_status",
    "power_status",
    "power_switch",
})

_MIOT_PROP_MAP: dict[str, tuple[str, str]] = {
    "power": ("on", "00000006"),
    "on": ("on", "00000006"),
    "on_off": ("on", "00000006"),
    "on_off_status": ("on", "00000006"),
    "power_status": ("on", "00000006"),
    "power_switch": ("on", "00000006"),
    "mode": ("mode", "00000008"),
    "operation_mode": ("mode", "00000008"),
    "heating_mode": ("mode", "00000008"),
    "target_temp": ("target-temperature", "00000021"),
    "target_temperature": ("target-temperature", "00000021"),
    "scour_target_temp": ("target-temperature", "00000021"),
    "current_temp": ("temperature", "00000020"),
    "current_temperature": ("temperature", "00000020"),
    "indoor_temp": ("temperature", "00000020"),
    "indoor_temperature": ("temperature", "00000020"),
    "out_water_temp": ("temperature", "00000020"),
    "outdoor_temperature": ("outdoor-temperature", "00000020"),
    "fan_level": ("fan-level", "00000016"),
    "wind_speed": ("fan-level", "00000016"),
    "wind_speed_l": ("fan-level", "00000016"),
    "fan_speed": ("fan-level", "00000016"),
    "speed": ("speed-level", "0000001B"),
    "swing": ("vertical-swing", "00000032"),
    "vertical_swing": ("vertical-swing", "00000032"),
    "wind_direction_vertical": ("vertical-swing", "00000032"),
    "wind_direction_vertical_l": ("vertical-swing", "00000032"),
    "horizontal_swing": ("horizontal-swing", "00000033"),
    "wind_direction_horizontal": ("horizontal-swing", "00000033"),
    "wind_direction_horizontal_l": ("horizontal-swing", "00000033"),
    "oscillating": ("oscillating", "00000034"),
    "target_position": ("target-position", "00000041"),
    "open_degree": ("target-position", "00000041"),
    "current_position": ("current-position", "0000003A"),
    "motor_control": ("motor-control", "00000040"),
    "status": ("status", "00000007"),
    "work_status": ("status", "00000007"),
    "left_time": ("left-time", "0000003C"),
    "remain_time": ("left-time", "0000003C"),
    "remain_time_mm": ("left-time", "0000003C"),
    "target_humidity": ("target-humidity", "00000022"),
    "current_humidity": ("relative-humidity", "00000007"),
    "relative_humidity": ("relative-humidity", "00000007"),
    "humidity": ("relative-humidity", "00000007"),
    "child_lock": ("physical-controls-locked", "0000001D"),
    "child_lock_status": ("physical-controls-locked", "0000001D"),
    "power_w": ("electric-power", "00000090"),
    "energy_kwh": ("power-consumption", "00000091"),
    "device_time": ("device-time", "0000101F"),
}

_UNIT_TO_MIOT: dict[str, str] = {
    "°C": "celsius",
    "°F": "fahrenheit",
    "%": "percentage",
    "W": "watt",
    "kW": "kw",
    "Wh": "wh",
    "kWh": "kwh",
    "L": "L",
    "m³": "m³",
    "min": "minutes",
    "s": "seconds",
    "h": "hours",
    "rpm": "rpm",
}


def profile_spec_doc(model_or_profile: str | HaierProfile) -> dict[str, Any]:
    """Synthesize a valid MIoT v2 instance spec document for *model_or_profile*."""
    prof = model_or_profile if isinstance(model_or_profile, HaierProfile) else profile_for(model_or_profile)
    slug = prof.slug
    _, _, svc_name, svc_code = _CATEGORY_MIOT.get(
        prof.category, ("water-heater", "0000A02A", "water-heater", "0000783E")
    )
    used_prop_names: set[str] = set()
    has_primary_target = any(a.key in ("target_temp", "target_temperature") for a in prof.attrs)
    props: list[dict[str, Any]] = []
    for idx, attr in enumerate(prof.attrs):
        if attr.key == "scour_target_temp" and has_primary_target:
            prop_name, prop_code = attr.key.replace("_", "-"), f"{0x00001000 + idx:08X}"
        elif attr.key in _POWER_MIOT_KEYS and attr.platform != "switch":
            prop_name, prop_code = attr.key.replace("_", "-"), f"{0x00001000 + idx:08X}"
        else:
            prop_name, prop_code = _MIOT_PROP_MAP.get(
                attr.key, (attr.key.replace("_", "-"), f"{0x00001000 + idx:08X}")
            )
        if prop_name in used_prop_names:
            prop_name = attr.key.replace("_", "-")
            prop_code = f"{0x00001000 + idx:08X}"
        if attr.platform == "time" and not prop_name.endswith("-time"):
            prop_name = f"{prop_name}-time"
        used_prop_names.add(prop_name)
        if attr.platform in ("switch", "binary_sensor"):
            fmt = "bool"
        elif attr.platform in ("select", "time") or (attr.platform == "sensor" and attr.options):
            fmt = "string"
        elif attr.platform in ("sensor", "number"):
            fmt = "float"
        else:
            fmt = "string"
        pdoc: dict[str, Any] = {
            "iid": idx + 1,
            "type": f"urn:miot-spec-v2:property:{prop_name}:{prop_code}:haier-{slug}:1",
            "description": attr.name,
            "format": fmt,
            "access": ["read", "write", "notify"] if attr.writable else ["read", "notify"],
        }
        if attr.unit:
            pdoc["unit"] = _UNIT_TO_MIOT.get(attr.unit, attr.unit)
        if attr.min_value is not None and attr.max_value is not None:
            step = attr.step if attr.step is not None else 1.0
            pdoc["value-range"] = [float(attr.min_value), float(attr.max_value), float(step)]
        if attr.options:
            pdoc["value-list"] = [{"value": opt, "description": opt} for opt in attr.options]
        if attr.entity_category:
            pdoc["x-unihome-entity-category"] = attr.entity_category
        props.append(pdoc)
    actions = [
        {
            "iid": idx + 1,
            "type": f"urn:miot-spec-v2:action:{akey.replace('_', '-')}:{0x00002801 + idx:08X}:haier-{slug}:1",
            "description": aname,
            "in": [],
            "out": [],
        }
        for idx, (akey, aname, _ck) in enumerate(prof.actions)
    ]
    return {
        "type": prof.urn,
        "description": prof.title,
        "services": [
            {
                "iid": 1,
                "type": f"urn:miot-spec-v2:service:device-information:00007801:haier-{slug}:1",
                "description": "Device Information",
                "properties": [],
            },
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:{svc_name}:{svc_code}:haier-{slug}:1",
                "description": prof.title,
                "properties": props,
                **({"actions": actions} if actions else {}),
            },
        ],
    }
