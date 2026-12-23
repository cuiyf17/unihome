# ruff: noqa: E402, F401, F811, F821, F822
"""MiBeacon object id (eid) decoding and the UniHome virtual BLE spec.

BLE advertisements carry no MIoT spec, so decoded readings are mapped onto a
small fixed virtual spec (``VIRTUAL_PROPS`` / ``VIRTUAL_EVENTS``). The mapping
is stable and documented here so the HA lane and the router can rely on it.

Properties (service id, property id)::

    2 environment : 1 temperature C, 2 humidity %, 3 illuminance lx,
                    4 soil_moisture %, 5 conductivity uS/cm, 6 formaldehyde mg/m3,
                    7 body_temperature C, 8 co2 ppm, 9 pressure hPa,
                    10 pm25 ug/m3, 11 pm10 ug/m3
    3 battery     : 1 battery %, 2 voltage V
    4 state       : 1 door_open, 2 motion, 3 moisture_leak, 4 smoke, 5 gas,
                    6 bright, 7 locked, 8 switch, 9 armed, 11 sleep,
                    12 occupancy_close_range, 13 door_left_open,
                    14 tamper, 15 door_stuck, 16 knock
    5 misc        : 1 no_motion_seconds, 2 consumable %, 3 light_raw, 4 rssi,
                    5 occupancy_zones_mask, 6 occupancy_distance_m,
                    7 lock_action, 8 lock_method, 9 lock_key_id,
                    10 no_one_minutes, 11 has_someone_minutes,
                    12 occupancy_close_range_mask

Events (service id, event id; args are ``{"piid": n, "value": v}``)::

    6 button      : 1 press   piid 1 button index, 2 value, 3 press type
    7 lock        : 1 action  piid 1 action, 2 method, 3 key id, 4 device time
    7 lock        : 2 fingerprint  piid 1 key id, 2 result
    4 state       : 10 door_alert  piid 1 kind (knock / pry / stuck)
    6 button      : 2 action  piid 1 action name from the per-model catalog
                    (``unihome.ble.catalog``), e.g. ``button_1_double``, ``left``, ``lock``
"""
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


import math
import struct
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from unihome.core.codes import LOCK_ACTIONS
_load_split_part('_objects_part_1', globals())


def _dec_miot_doorbell(eid: int, d: bytes, n: int) -> list[Reading]:
    del eid, d, n
    return [Reading("action", {"action": "doorbell"}, "event")]


def _is_xiaomi_v2_lock_model(model: str | int | None) -> bool:
    m = str(model or "").strip().lower()
    return m.startswith("xiaomi.lock.") and not m.startswith("xiaomi.lock.4cs")


def _is_loock_lock_model(model: str | int | None) -> bool:
    return str(model or "").strip().lower().startswith("loock.lock.")


def _emit_miot_lock_readings(
    action: int,
    method: int,
    position: int,
    op_id: int,
    ts: int,
    *,
    schema: str,
) -> list[Reading]:
    pos_name = _MIOT_LOCK_POSITIONS.get(position)
    if schema == "v2":
        act_tbl, method_tbl = _MIOT_LOCK_V2_ACTIONS, _MIOT_LOCK_V2_METHODS
        lock_actions, away_pair = (1, 3), (7, 8)
    elif schema == "4cs":
        act_tbl, method_tbl = _MIOT_LOCK_4CS_ACTIONS, _MIOT_LOCK_4CS_METHODS
        lock_actions, away_pair = (1, 3, 4), (7, 8)
    else:
        act_tbl, method_tbl = _MIOT_LOCK_STD_ACTIONS, _MIOT_LOCK_STD_METHODS
        lock_actions, away_pair = (1, 3, 4), (8, 9)

    act_name = act_tbl.get(action)
    if action == 2:
        if pos_name == "outdoor":
            act_name = "unlock_outside"
        elif pos_name == "indoor":
            act_name = "unlock_inside"
    method_name = method_tbl.get(method)

    ev_args: dict[str, Any] = {
        "action": act_name if act_name is not None else str(action),
        "method": method_name if method_name is not None else f"method_{method}",
        "key_id": _key_id_from_int(op_id),
        "device_time": ts,
    }
    if pos_name is not None:
        ev_args["position"] = pos_name
    out: list[Reading] = [Reading("lock", ev_args, "event")]
    if pos_name is not None:
        out.append(Reading("lock_position", pos_name, "prop"))
    if action == 2:
        out.append(_R_LOCKED_F)
    elif action in lock_actions:
        out.append(_R_LOCKED_T)
    if action == away_pair[0]:
        out.append(_R_ARMED_T)
    elif action == away_pair[1]:
        out.append(_R_ARMED_F)
    return out


def _dec_miot_lock_event(eid: int, d: bytes, n: int, *, model: str | int | None = "") -> list[Reading]:
    del eid
    if n < 9:
        return []
    m_low = str(model or "").strip().lower()
    schema_b = "4cs" if m_low.startswith("xiaomi.lock.4cs") else "std"
    act_b = _MIOT_LOCK_4CS_ACTIONS if schema_b == "4cs" else _MIOT_LOCK_STD_ACTIONS
    method_b = _MIOT_LOCK_4CS_METHODS if schema_b == "4cs" else _MIOT_LOCK_STD_METHODS

    cand_a = (_U32_LE.unpack_from(d, 2)[0], d[6], d[7], d[8], _U16_LE.unpack_from(d, 0)[0], "std", _MIOT_LOCK_STD_ACTIONS, _MIOT_LOCK_STD_METHODS)
    cand_c = (_U32_LE.unpack_from(d, 3)[0], d[8], d[0], d[7], _U16_LE.unpack_from(d, 1)[0], "v2", _MIOT_LOCK_V2_ACTIONS, _MIOT_LOCK_V2_METHODS)
    cand_b = (_U32_LE.unpack_from(d, 5)[0], d[2], d[1], d[0], _U16_LE.unpack_from(d, 3)[0], schema_b, act_b, method_b)

    if _is_xiaomi_v2_lock_model(m_low):
        ordered = (cand_c, cand_a, cand_b)
    elif _is_loock_lock_model(m_low) or m_low.startswith("xiaomi.lock.4cs"):
        ordered = (cand_b, cand_a, cand_c)
    else:
        ordered = (cand_a, cand_c, cand_b)

    scored = [
        (
            _MIOT_TS_MIN <= ts <= _MIOT_TS_MAX,
            action in act_tbl and method in method_tbl and pos in _MIOT_LOCK_POSITIONS,
            action,
            method,
            pos,
            op_id,
            ts,
            schema,
        )
        for ts, action, method, pos, op_id, schema, act_tbl, method_tbl in ordered
    ]
    for need_ts, need_enums in ((True, True), (True, False), (False, True)):
        for ts_ok, enums_ok, action, method, pos, op_id, ts, schema in scored:
            if (not need_ts or ts_ok) and (not need_enums or enums_ok):
                return _emit_miot_lock_readings(action, method, pos, op_id, ts, schema=schema)
    return []


def _dec_miot_lock_event_3(eid: int, d: bytes, n: int, *, model: str = "") -> list[Reading]:
    if n < 9:
        return []
    ts_d = _U32_LE.unpack_from(d, 5)[0]
    if (
        _MIOT_TS_MIN <= ts_d <= _MIOT_TS_MAX
        and d[2] in _MIOT_LOCK_STD_METHODS
        and d[3] in _MIOT_LOCK_STD_ACTIONS
        and d[4] in _MIOT_LOCK_POSITIONS
    ):
        op_id = _U16_LE.unpack_from(d, 0)[0]
        return _emit_miot_lock_readings(d[3], d[2], d[4], op_id, ts_d, schema="std")
    return _dec_miot_lock_event(eid, d, n, model=model)


def _dec_miot_lock_exception(
    eid: int,
    d: bytes,
    n: int,
    *,
    model: str = "",
    is_service_3: bool = False,
) -> list[Reading]:
    del eid
    if n < 5:
        return []
    ts_after = _U32_LE.unpack_from(d, 1)[0]
    ts_before = _U32_LE.unpack_from(d, 0)[0]
    is_v2 = (not is_service_3) and _is_xiaomi_v2_lock_model(model)

    if _MIOT_TS_MIN <= ts_after <= _MIOT_TS_MAX:
        err_id, layout = d[0], "bi"
    elif _MIOT_TS_MIN <= ts_before <= _MIOT_TS_MAX:
        err_id, layout = d[4], "ib"
    else:
        cand_table = _MIOT_LOCK_V2_ERRORS if is_v2 else _MIOT_LOCK_STD_ERRORS
        prefer_bi = is_v2 or is_service_3
        bi_ok = d[0] in cand_table
        ib_ok = d[4] in _MIOT_LOCK_STD_ERRORS
        if prefer_bi and bi_ok:
            err_id, layout = d[0], "bi"
        elif ib_ok and not bi_ok:
            err_id, layout = d[4], "ib"
        elif bi_ok and not ib_ok:
            err_id, layout = d[0], "bi"
        elif ib_ok:
            err_id, layout = d[4], "ib"
        else:
            return []

    if is_service_3:
        err_table = _MIOT_LOCK_OMS_ERRORS
        tamper_ids, bat_ids, left_open_ids, ajar_ids, closed_ajar_ids = (9,), (19, 20), (24,), (23,), ()
    elif layout == "bi" and is_v2:
        err_table = _MIOT_LOCK_V2_ERRORS
        tamper_ids, bat_ids, left_open_ids, ajar_ids, closed_ajar_ids = (2,), (4, 5, 14, 15), (9,), (7, 11), (10,)
    else:
        err_table = _MIOT_LOCK_STD_ERRORS
        tamper_ids = (9, 25)
        bat_ids = (19, 20, 21, 22, 26, 27, 28, 29, 34)
        left_open_ids, ajar_ids, closed_ajar_ids = (23,), (24,), ()

    err_name = err_table.get(err_id, f"error_{err_id}")
    out: list[Reading] = [
        Reading("lock_error", err_name, "prop"),
        Reading("action", {"action": err_name}, "event"),
    ]
    if err_id in tamper_ids:
        out.append(_R_TAMPER_T)
    elif err_id in bat_ids:
        out.append(_R_BAT_LOW_T)
    elif err_id in left_open_ids:
        out.extend((_R_DOOR_OPEN_T, _R_DOOR_LEFT_T))
    elif err_id in ajar_ids:
        out.extend((_R_DOOR_OPEN_T, _R_DOOR_STUCK_T))
    elif err_id in closed_ajar_ids:
        out.extend((_R_DOOR_OPEN_F, _R_DOOR_STUCK_F))
    return out


def _dec_miot_lock_exception_3(eid: int, d: bytes, n: int, *, model: str = "") -> list[Reading]:
    return _dec_miot_lock_exception(eid, d, n, model=model, is_service_3=True)


def _dec_miot_door_state(eid: int, d: bytes, n: int, *, model: str = "") -> list[Reading]:
    del eid
    if n < 1:
        return []
    code = d[0]
    loock = _is_loock_lock_model(model)
    v2 = _is_xiaomi_v2_lock_model(model)
    if code in (1, 16, 17, 24, 28, 33, 49) or (code == 20 and loock):
        return [_R_DOOR_OPEN_F, _R_LOCKED_T, _R_DOOR_LEFT_F, _R_DOOR_STUCK_F]
    if code in (2, 18, 32, 34, 40, 44, 50) or (code == 36 and loock):
        return [_R_DOOR_OPEN_T, _R_LOCKED_F, _R_DOOR_LEFT_F, _R_DOOR_STUCK_F]
    if code in (19, 35, 51) or (code == 3 and v2):
        return [_R_DOOR_OPEN_F, _R_DOOR_LEFT_F, _R_DOOR_STUCK_F]
    if code in (5, 21, 37, 48, 53, 56, 60) or (code == 3 and not v2) or (code == 52 and loock):
        return [_R_DOOR_OPEN_T, _R_DOOR_LEFT_T]
    if code in (4, 6, 20, 22, 36, 38, 52, 54, 64, 68, 72, 76):
        return [_R_DOOR_OPEN_T, _R_DOOR_STUCK_T]
    return []


_DECODERS: dict[int, Callable[[int, bytes, int], list[Reading]]] = {
    0x0003: _dec_motion_on,
    0x0006: _dec_fingerprint,
    0x0007: _dec_door_0007,
    0x0008: _dec_armed,
    0x000A: _dec_body_temp,
    0x000B: _dec_lock,
    0x000F: _dec_motion_light,
    0x0010: _dec_action,
    0x1001: _dec_button_1001,
    0x1004: _dec_temp_x10,
    0x1005: _dec_switch_temp,
    0x1006: _dec_humi_x10,
    0x1007: _dec_lux_24,
    0x1008: _dec_soil,
    0x1009: _dec_conductivity,
    0x100A: _dec_battery,
    0x100D: _dec_temp_humi,
    0x100E: _dec_locked,
    0x100F: _dec_door_100f,
    0x1010: _dec_formaldehyde,
    0x1013: _dec_consumable,
    0x1017: _dec_no_motion_u32,
    0x1019: _dec_door_1019,
    0x101B: _dec_motion_off,
    0x3003: _dec_action,
    0x4802: _dec_humi_flex,
    0x4803: _dec_battery,
    0x4804: _dec_door_4804,
    0x480C: _dec_door_480c,
    0x4818: _dec_no_motion_4818,
    0x4835: _dec_no_motion_minutes,
    0x484E: _dec_radar_484e,
    0x484F: _dec_no_one_min,
    0x4850: _dec_has_someone_min,
    0x4851: _dec_has_someone_min,
    0x4852: _dec_no_one_min,
    0x4A08: _dec_motion_lux_4a08,
    0x4A0C: _dec_button_nibble,
    0x4A0D: _dec_button_nibble,
    0x4A0E: _dec_button_nibble,
    0x4A0F: _dec_door_4a0f,
    0x4A1A: _dec_door_4a1a,
    0x4A1C: _dec_device_reset,
    0x4C02: _dec_humi_flex,
    0x4C03: _dec_battery,
    0x4C1D: _dec_co2,
    0x4E01: _dec_button_pair,
    0x4E02: _dec_button_pair,
    0x4E0C: _dec_button_nibble,
    0x4E0D: _dec_button_nibble,
    0x4E0E: _dec_button_nibble,
    0x4E16: _dec_motion_4e16,
    0x4E17: _dec_motion_4e17,
    0x5003: _dec_battery,
    0x5403: _dec_battery,
    0x5803: _dec_battery,
    0x5C02: _dec_humi_flex,
    0x5C03: _dec_battery,
    0x6003: _dec_battery,
    0x5201: _dec_battery_low,
    0x5601: _dec_battery_low,
    0x5A01: _dec_battery_low,
    0x5E01: _dec_battery_low,
    0x5412: _dec_occ_close_5412,
    0x5606: _dec_miot_doorbell,
    0x5A06: _dec_miot_doorbell,
    0x5E06: _dec_miot_doorbell,
    0x560C: _dec_button_nibble,
    0x560D: _dec_button_nibble,
    0x560E: _dec_button_nibble,
    0x561C: _dec_device_reset,
    0x5661: _dec_es5b_custom_event,
    **dict.fromkeys(_BOOL_KEYS, _dec_bool),
    **dict.fromkeys(_FLOAT_SPECS, _dec_float_range),
}

_MODEL_DECODERS: dict[int, Callable[..., list[Reading]]] = {
    0x4A14: _dec_miot_lock_event,
    0x4E14: _dec_miot_lock_event_3,
    0x4A07: _dec_miot_lock_exception,
    0x4E07: _dec_miot_lock_exception_3,
    0x4C15: _dec_miot_door_state,
    0x5015: _dec_miot_door_state,
}


_NATIVE_DECODE_EID = getattr(
    __import__("unihome.core.native", fromlist=["get_native_core"]).get_native_core(),
    "decode_mibeacon_eid",
    None,
)


def decode_object(eid: int, d: bytes, *, model: str | int | None = "") -> list[Reading]:
    """Decode one MiBeacon object. Unknown ids and malformed lengths return ``[]``."""
    if _NATIVE_DECODE_EID is not None:
        raw_rows = _NATIVE_DECODE_EID(int(eid), d, str(model or ""))
        if not raw_rows:
            return []
        out: list[Reading] = []
        for k, v, kind in raw_rows:
            if kind == "prop" and type(v) is bool and k in _BOOL_READINGS:
                out.append(_BOOL_READINGS[k][1 if v else 0])
            else:
                out.append(Reading(k, v, kind))
        return out
    mfn = _MODEL_DECODERS.get(eid)
    if mfn is not None:
        return mfn(eid, d, len(d), model=str(model or "").strip().lower())
    fn = _DECODERS.get(eid)
    return fn(eid, d, len(d)) if fn is not None else []


def event_args(args: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Convert an event args dict into MIoT style ``[{"piid", "value"}]`` using the fixed order."""
    order = _EVENT_ARG_ORDER[key]
    return [{"piid": i + 1, "value": args[name]} for i, name in enumerate(order) if name in args]
