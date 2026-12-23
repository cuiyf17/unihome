# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'objects' == '__init__' else _il.import_module('.objects', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

PROPS: dict[str, tuple[int, int]] = {
    "temperature": (2, 1),
    "humidity": (2, 2),
    "illuminance": (2, 3),
    "soil_moisture": (2, 4),
    "conductivity": (2, 5),
    "formaldehyde": (2, 6),
    "body_temperature": (2, 7),
    "co2": (2, 8),
    "pressure": (2, 9),
    "pm25": (2, 10),
    "pm10": (2, 11),
    "battery": (3, 1),
    "voltage": (3, 2),
    "battery_low": (3, 3),
    "door_open": (4, 1),
    "motion": (4, 2),
    "moisture_leak": (4, 3),
    "smoke": (4, 4),
    "gas": (4, 5),
    "bright": (4, 6),
    "locked": (4, 7),
    "switch": (4, 8),
    "armed": (4, 9),
    "sleep": (4, 11),
    "occupancy_close_range": (4, 12),
    "door_left_open": (4, 13),
    "tamper": (4, 14),
    "door_stuck": (4, 15),
    "knock": (4, 16),
    "no_motion_seconds": (5, 1),
    "consumable": (5, 2),
    "light_raw": (5, 3),
    "rssi": (5, 4),
    "occupancy_zones_mask": (5, 5),
    "occupancy_distance_m": (5, 6),
    "lock_action": (5, 7),
    "lock_method": (5, 8),
    "lock_key_id": (5, 9),
    "no_one_minutes": (5, 10),
    "has_someone_minutes": (5, 11),
    "occupancy_close_range_mask": (5, 12),
    "lock_position": (5, 13),
    "lock_error": (5, 14),
}
EVENTS: dict[str, tuple[int, int]] = {
    "button": (6, 1),
    "lock": (7, 1),
    "fingerprint": (7, 2),
    "door_alert": (4, 10),
    "action": (6, 2),
}
BUTTON_PRESS = {0: "single", 1: "double", 2: "long", 3: "triple", 4: "rotate", 5: "hold"}
LOCK_METHODS = {
    0: "bluetooth", 1: "password", 2: "biometrics", 3: "key", 4: "turntable",
    5: "nfc", 6: "one_time_password", 7: "two_step", 8: "coercion",
    9: "manual", 10: "automatic", 15: "abnormal",
}
FINGERPRINT_RESULTS = {
    0: "match_successful", 1: "match_failed", 2: "timeout", 3: "low_quality",
    4: "insufficient_area", 5: "skin_too_dry", 6: "skin_too_wet",
}
DOOR_ALERTS = {3: "knock", 4: "pry", 5: "stuck"}
_MIOT_TS_MIN = 1_500_000_000
_MIOT_TS_MAX = 2_500_000_000
_MIOT_LOCK_POSITIONS = {1: "indoor", 2: "outdoor", 3: "unknown"}
_MIOT_LOCK_STD_ACTIONS = {
    1: "lock", 2: "unlock", 3: "lock_outside", 4: "lock_inside",
    5: "release_lock_inside", 6: "child_lock_on", 7: "child_lock_off",
    8: "away_mode_on", 9: "away_mode_off", 10: "add_key",
    11: "delete_key", 12: "add_key", 13: "delete_key", 14: "cancel_share",
}
_MIOT_LOCK_V2_ACTIONS = {
    1: "lock", 2: "unlock", 3: "lock_inside", 4: "release_lock_inside",
    5: "child_lock_on", 6: "child_lock_off", 7: "away_mode_on",
    8: "away_mode_off", 9: "close_door", 10: "child_and_inside_lock_on",
    11: "child_and_inside_lock_off",
}
_MIOT_LOCK_4CS_ACTIONS = {2: "unlock", 7: "away_mode_on", 8: "away_mode_off"}
_MIOT_LOCK_STD_METHODS = {
    1: "mobile", 2: "fingerprint", 3: "password", 4: "nfc", 5: "face",
    6: "finger_vein", 7: "palm_print", 8: "key", 9: "one_time_password",
    10: "periodic_password", 11: "homekit", 12: "coerce",
    13: "two_step_verification", 14: "turntable", 15: "manual", 16: "auto", 20: "member",
}
_MIOT_LOCK_V2_METHODS = {
    1: "mobile", 2: "fingerprint", 3: "password", 4: "nfc", 5: "key",
    6: "one_time_password", 7: "periodic_password", 8: "coerce",
    9: "button_unlock_inside", 11: "face", 12: "palm_print", 13: "remote",
}
_MIOT_LOCK_4CS_METHODS = {
    1: "mobile", 2: "fingerprint", 3: "password", 4: "nfc",
    7: "one_time_password", 8: "periodic_password", 9: "coerce",
    11: "manual", 15: "remote", 16: "wechat", 18: "temp_passcode",
}
_MIOT_LOCK_STD_ERRORS = {
    1: "frequent_unlock_failed", 2: "frequent_password_failed", 3: "frequent_fingerprint_failed",
    4: "frequent_nfc_failed", 5: "frequent_face_failed", 6: "frequent_palmprint_failed",
    7: "frequent_finger_vein_failed", 8: "frequent_key_failed", 9: "lock_damaged",
    10: "lock_failed", 11: "unlock_inside_after_away", 12: "lock_reset",
    13: "keyhole_foreign_object", 14: "key_not_removed", 15: "fingerprint_sensor_error",
    16: "mechanical_failure", 17: "lock_sensor_failure", 18: "battery_overheat",
    19: "battery_low", 20: "battery_depleted", 21: "camera_battery_low",
    22: "camera_battery_depleted", 23: "door_left_open", 24: "door_ajar", 25: "door_forced_open",
    26: "small_battery_depleted", 27: "small_battery_depleted_large_low",
    28: "large_battery_depleted", 29: "large_battery_depleted_small_low",
    30: "large_battery_removed", 31: "large_battery_installed",
    32: "small_battery_removed", 33: "small_battery_installed",
    34: "battery_low_cat_eye_suspended", 35: "ultrasonic_sensitivity_decreased",
}
_MIOT_LOCK_V2_ERRORS = {
    1: "frequent_unlock_failed", 2: "lock_damaged", 3: "lock_reset",
    4: "battery_low", 5: "battery_depleted", 6: "unlock_inside_after_away",
    7: "door_ajar", 9: "door_left_open", 10: "door_closed_after_ajar",
    11: "door_not_closed", 12: "unlock_exception", 13: "battery_overheat",
    14: "camera_battery_low", 15: "camera_battery_depleted", 16: "lithium_battery_overheat",
    19: "lithium_battery_removed", 20: "aa_battery_removed",
    21: "lithium_battery_installed", 22: "aa_battery_installed", 23: "lithium_battery_temp_normal",
}
_MIOT_LOCK_OMS_ERRORS = {
    **_MIOT_LOCK_STD_ERRORS,
    23: "door_ajar", 24: "door_left_open", 25: "unlock_inside_after_away",
}
_ES5B_CUSTOM_EVENTS = {
    0: "device_reset", 1: "off_light_leave", 2: "off_light_leave_exit",
    3: "off_light_sleep", 4: "off_light_sleep_exit", 5: "radar_noise_minor",
    6: "radar_noise_critical", 7: "radar_noise_normal", 8: "radar_noise_error",
}
@dataclass(frozen=True, slots=True)
class Reading:
    """One decoded value. ``kind`` is ``"prop"`` or ``"event"``."""

    key: str                    # PROPS / EVENTS key
    value: Any                  # prop value, or event args dict
    kind: str = "prop"

    @property
    def spec_id(self) -> tuple[int, int]:
        return (PROPS if self.kind == "prop" else EVENTS)[self.key]
_I16_LE = struct.Struct("<h")
_U16_LE = struct.Struct("<H")
_TH_LE = struct.Struct("<hH")
_U32_LE = struct.Struct("<I")
_F32_LE = struct.Struct("<f")
_LOCK_STRUCT = struct.Struct("<BII")
_EVENT_ARG_ORDER: dict[str, tuple[str, ...]] = {
    "button": ("button", "value", "press"),
    "lock": ("action", "method", "key_id", "device_time"),
    "fingerprint": ("key_id", "result"),
    "door_alert": ("kind",),
    "action": ("action",),
}
def _key_id_from_int(v: int) -> str:
    if v == 0:
        return "administrator"
    if v == 0xFFFFFFFF:
        return "unknown"
    if v == 0xDEADBEEF:
        return "invalid"
    return str(v)
_BOOL_KEYS: dict[int, str] = {
    0x1012: "switch",
    0x1014: "moisture_leak",
    0x4A12: "moisture_leak",
    0x4806: "moisture_leak",
    0x487B: "moisture_leak",
    0x1015: "smoke",
    0x1016: "gas",
    0x1018: "bright",
    0x483C: "motion",
    0x5413: "occupancy_close_range",
    0x4A01: "motion",
}
# Prebuilt immutable Reading singletons for binary properties (Reading is frozen=True, slots=True).
_BOOL_READINGS: dict[str, tuple[Reading, Reading]] = {
    k: (Reading(k, False, "prop"), Reading(k, True, "prop"))
    for k in (
        "battery_low", "switch", "moisture_leak", "smoke", "gas", "bright", "motion",
        "occupancy_close_range", "door_open", "door_left_open", "door_stuck",
        "tamper", "knock", "locked", "armed",
    )
}
_BOOL_READINGS_BY_EID: dict[int, tuple[Reading, Reading]] = {
    eid: _BOOL_READINGS[key] for eid, key in _BOOL_KEYS.items()
}
_R_BAT_LOW_F, _R_BAT_LOW_T = _BOOL_READINGS["battery_low"]
_R_SWITCH_F, _R_SWITCH_T = _BOOL_READINGS["switch"]
_R_MOTION_F, _R_MOTION_T = _BOOL_READINGS["motion"]
_R_DOOR_OPEN_F, _R_DOOR_OPEN_T = _BOOL_READINGS["door_open"]
_R_DOOR_LEFT_F, _R_DOOR_LEFT_T = _BOOL_READINGS["door_left_open"]
_R_DOOR_STUCK_F, _R_DOOR_STUCK_T = _BOOL_READINGS["door_stuck"]
_R_TAMPER_F, _R_TAMPER_T = _BOOL_READINGS["tamper"]
_R_KNOCK_F, _R_KNOCK_T = _BOOL_READINGS["knock"]
_R_LOCKED_F, _R_LOCKED_T = _BOOL_READINGS["locked"]
_R_ARMED_F, _R_ARMED_T = _BOOL_READINGS["armed"]
_FLOAT_SPECS: dict[int, tuple[str, float, float]] = {
    0x4801: ("temperature", -60.0, 125.0),
    0x4C01: ("temperature", -60.0, 125.0),
    0x4808: ("humidity", 0.0, 100.0),
    0x4C08: ("humidity", 0.0, 100.0),
    0x4805: ("illuminance", 0.0, 200000.0),
    0x4807: ("illuminance", 0.0, 200000.0),
    0x5C01: ("temperature", -60.0, 125.0),
}
_BTN_PRESS_NIBBLE: dict[int, str] = {0xC: "single", 0xD: "double", 0xE: "long"}
def _dec_temp_x10(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("temperature", round(_I16_LE.unpack_from(d, 0)[0] / 10.0, 1), "prop")] if n == 2 else []
def _dec_humi_x10(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("humidity", round(_U16_LE.unpack_from(d, 0)[0] / 10.0, 1), "prop")] if n == 2 else []
def _dec_temp_humi(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 4:
        return []
    t, h = _TH_LE.unpack_from(d, 0)
    return [
        Reading("temperature", round(t / 10.0, 1), "prop"),
        Reading("humidity", round(h / 10.0, 1), "prop"),
    ]
def _dec_float_range(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 4:
        return []
    v = _F32_LE.unpack_from(d, 0)[0]
    if not math.isfinite(v):
        return []
    v = round(v, 1)
    key, lo, hi = _FLOAT_SPECS[eid]
    return [Reading(key, v, "prop")] if lo <= v <= hi else []
def _dec_humi_flex(eid: int, d: bytes, n: int) -> list[Reading]:
    if n not in (1, 4):
        return []
    v = float(d[0]) if n == 1 else _F32_LE.unpack_from(d, 0)[0]
    if not math.isfinite(v):
        return []
    if n == 4:
        v = round(v, 1)
    return [Reading("humidity", v, "prop")] if 0.0 <= v <= 100.0 else []
def _dec_switch_temp(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 2:
        return []
    return [
        _R_SWITCH_T if d[0] else _R_SWITCH_F,
        Reading("temperature", float(d[1]), "prop"),
    ]
def _dec_lux_24(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("illuminance", d[0] | (d[1] << 8) | (d[2] << 16), "prop")] if n == 3 else []
def _dec_soil(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("soil_moisture", d[0], "prop")] if n == 1 else []
def _dec_conductivity(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("conductivity", _U16_LE.unpack_from(d, 0)[0], "prop")] if n == 2 else []
def _dec_battery(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("battery", min(100, d[0]), "prop")] if n >= 1 else []
def _dec_body_temp(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("body_temperature", round(_I16_LE.unpack_from(d, 0)[0] / 100.0, 2), "prop")] if n == 2 else []
def _dec_formaldehyde(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("formaldehyde", round(_U16_LE.unpack_from(d, 0)[0] / 100.0, 2), "prop")] if n == 2 else []
def _dec_consumable(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("consumable", min(100, d[0]), "prop")] if n >= 1 else []
def _dec_bool(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_BOOL_READINGS_BY_EID[eid][1 if d[0] else 0]] if n >= 1 else []
def _dec_no_motion_u32(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 4:
        return []
    idle = _U32_LE.unpack_from(d, 0)[0]
    if idle > 0:
        return [Reading("no_motion_seconds", idle, "prop"), _R_MOTION_F]
    return [Reading("no_motion_seconds", idle, "prop")]
def _dec_door_1019(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    code = d[0]
    if code == 0:
        return [_R_DOOR_OPEN_T]
    if code == 1:
        return [_R_DOOR_OPEN_F, _R_DOOR_LEFT_F]
    if code == 2:
        return [_R_DOOR_OPEN_T, _R_DOOR_LEFT_T]
    return []
def _dec_door_4804(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    code = d[0]
    if code == 1:
        return [_R_DOOR_OPEN_T]
    if code == 2:
        return [_R_DOOR_OPEN_F, _R_DOOR_LEFT_F, _R_TAMPER_F]
    return []
def _dec_door_480c(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    if d[0] == 0:
        return [_R_DOOR_OPEN_T]
    if d[0] == 1:
        return [_R_DOOR_OPEN_F]
    return []
def _dec_door_4a0f(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_DOOR_OPEN_T, _R_TAMPER_T] if n >= 1 and d[0] == 1 else []
def _dec_door_4a1a(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_DOOR_OPEN_T, _R_DOOR_LEFT_T] if n >= 1 and d[0] == 1 else []
def _dec_radar_484e(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    mask = d[0]
    out = [_R_MOTION_T if mask > 0 else _R_MOTION_F, Reading("occupancy_zones_mask", mask, "prop")]
    if mask > 0:
        low_bit = (mask & -mask).bit_length() - 1
        dist_m = round((low_bit + 1) * 0.75, 2)
        if math.isfinite(dist_m) and 0.0 < dist_m <= 10.0:
            out.append(Reading("occupancy_distance_m", dist_m, "prop"))
    return out
def _dec_motion_off(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_MOTION_F]
def _unpack_uint_le_strict(d: bytes, n: int) -> int | None:
    if n == 4:
        return _U32_LE.unpack_from(d, 0)[0]
    if n == 2:
        return _U16_LE.unpack_from(d, 0)[0]
    if n == 1:
        return d[0]
    return None
def _dec_no_one_min(eid: int, d: bytes, n: int) -> list[Reading]:
    mins = _unpack_uint_le_strict(d, n)
    if mins is None or mins > 100_000:
        return []
    if mins > 0:
        return [Reading("no_one_minutes", mins, "prop"), _R_MOTION_F]
    return [Reading("no_one_minutes", 0, "prop")]
def _dec_has_someone_min(eid: int, d: bytes, n: int) -> list[Reading]:
    mins = _unpack_uint_le_strict(d, n)
    if mins is None or mins > 100_000:
        return []
    if mins > 0:
        return [Reading("has_someone_minutes", mins, "prop"), _R_MOTION_T]
    return [Reading("has_someone_minutes", 0, "prop")]
def _dec_no_motion_minutes(eid: int, d: bytes, n: int) -> list[Reading]:
    """Decode `0x4835` (2.p.1053 custom-no-motion-time in minutes, Linptech HS1BB2)."""
    mins = _unpack_uint_le_strict(d, n)
    if mins is None or mins > 100_000:
        return []
    return [Reading("no_motion_seconds", mins * 60, "prop"), _R_MOTION_F if mins > 0 else _R_MOTION_T]
def _dec_occ_close_5412(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    mask = d[0]
    return [
        _BOOL_READINGS["occupancy_close_range"][1 if mask else 0],
        Reading("occupancy_close_range_mask", mask, "prop"),
    ]
def _dec_co2(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 2:
        return []
    co2 = _U16_LE.unpack_from(d, 0)[0]
    return [Reading("co2", co2, "prop")] if 200 <= co2 <= 10000 else []
def _dec_door_100f(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 1:
        return []
    if d[0] == 0:
        return [_R_DOOR_OPEN_T]
    if d[0] == 1:
        return [_R_DOOR_OPEN_F]
    return []
def _dec_motion_on(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_MOTION_T]
def _dec_motion_light(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 3:
        return []
    return [
        _R_MOTION_T,
        Reading("light_raw", d[0] | (d[1] << 8) | (d[2] << 16), "prop"),
    ]
def _dec_motion_lux_4a08(eid: int, d: bytes, n: int) -> list[Reading]:
    out = [_R_MOTION_T]
    if n == 4:
        v = _F32_LE.unpack_from(d, 0)[0]
        if math.isfinite(v):
            v = round(v, 1)
            if 0.0 <= v <= 200000.0:
                out.append(Reading("illuminance", v, "prop"))
    elif n in (2, 3):
        out.append(Reading("illuminance", int.from_bytes(d, "little"), "prop"))
    return out
def _dec_no_motion_4818(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 2:
        return []
    idle = _U16_LE.unpack_from(d, 0)[0] if n < 4 else _U32_LE.unpack_from(d, 0)[0]
    return [Reading("no_motion_seconds", idle, "prop"), _R_MOTION_T if idle == 0 else _R_MOTION_F]
def _dec_motion_4e16(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_MOTION_T] if n == 0 or d[0] != 0 else []
def _dec_motion_4e17(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_MOTION_F] if n == 0 or d[0] != 0 else []
def _dec_door_0007(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 1:
        return []
    code = d[0]
    if code == 0:
        return [_R_DOOR_OPEN_T, _R_KNOCK_F, _R_DOOR_STUCK_F]
    if code == 1:
        return [_R_DOOR_OPEN_F, _R_DOOR_LEFT_F, _R_DOOR_STUCK_F]
    if code == 2:
        return [_R_DOOR_OPEN_T, _R_DOOR_LEFT_T]
    if code == 3:
        return [
            _R_DOOR_OPEN_F,
            _R_KNOCK_T,
            Reading("door_alert", {"kind": DOOR_ALERTS[3]}, "event"),
        ]
    if code == 4:
        return [
            _R_DOOR_OPEN_T,
            _R_TAMPER_T,
            Reading("door_alert", {"kind": DOOR_ALERTS[4]}, "event"),
        ]
    if code == 5:
        return [
            _R_DOOR_OPEN_F,
            _R_DOOR_STUCK_T,
            Reading("door_alert", {"kind": DOOR_ALERTS[5]}, "event"),
        ]
    return []
def _dec_armed(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_ARMED_F if (d[0] & 1) else _R_ARMED_T] if n >= 1 else []
def _dec_locked(eid: int, d: bytes, n: int) -> list[Reading]:
    return [_R_LOCKED_T if (d[0] & 0x01) else _R_LOCKED_F] if n == 1 else []
def _dec_lock(eid: int, d: bytes, n: int) -> list[Reading]:
    if n < 9:
        return []
    b0, key_int, dev_time = _LOCK_STRUCT.unpack_from(d, 0)
    action, method = b0 & 0x0F, b0 >> 4
    act_name = LOCK_ACTIONS.get(action)
    if act_name is None:
        return []
    method_name = LOCK_METHODS.get(method, f"method_{method}")
    out = [
        Reading(
            "lock",
            {
                "action": act_name,
                "method": method_name,
                "key_id": _key_id_from_int(key_int),
                "device_time": dev_time,
            },
            "event",
        )
    ]
    if action in (0, 4):
        out.append(_R_LOCKED_F)
    elif action in (1, 2, 5, 6, 7, 8):
        out.append(_R_LOCKED_T)
    return out
def _dec_fingerprint(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 5:
        return []
    res = FINGERPRINT_RESULTS.get(d[4])
    if res is None:
        return []
    return [Reading("fingerprint", {"key_id": _key_id_from_int(_U32_LE.unpack_from(d, 0)[0]), "result": res}, "event")]
def _dec_button_1001(eid: int, d: bytes, n: int) -> list[Reading]:
    if n != 3:
        return []
    return [
        Reading(
            "button",
            {"button": d[0], "value": d[1], "press": BUTTON_PRESS.get(d[2], f"type_{d[2]}")},
            "event",
        )
    ]
def _dec_button_pair(eid: int, d: bytes, n: int) -> list[Reading]:
    return [
        Reading(
            "button",
            {"button": d[0] if n else 0, "value": 0, "press": "single" if eid == 0x4E01 else "double"},
            "event",
        )
    ]
def _dec_action(eid: int, d: bytes, n: int) -> list[Reading]:
    return [Reading("action", {"action": "start" if d[0] == 0 else "finish"}, "event")] if n >= 2 else []
def _dec_button_nibble(eid: int, d: bytes, n: int) -> list[Reading]:
    return [
        Reading(
            "button",
            {"button": d[0] if n else 0, "value": 0, "press": _BTN_PRESS_NIBBLE[eid & 0xF]},
            "event",
        )
    ]
def _dec_battery_low(eid: int, d: bytes, n: int) -> list[Reading]:
    del eid, d, n
    return [_R_BAT_LOW_T]
def _dec_device_reset(eid: int, d: bytes, n: int) -> list[Reading]:
    del eid, d, n
    return [Reading("action", {"action": "device_reset"}, "event")]
def _dec_es5b_custom_event(eid: int, d: bytes, n: int) -> list[Reading]:
    del eid
    if n < 1:
        return []
    code = d[0]
    return [Reading("action", {"action": _ES5B_CUSTOM_EVENTS.get(code, f"custom_event_{code}")}, "event")]
