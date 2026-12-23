# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'converter' == '__init__' else _il.import_module('.converter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class PanasonicConverter:
    """UniHome :class:`~unihome.platforms.base.Converter` for Panasonic LAN & Cloud."""

    __slots__ = ("model", "name")

    def __init__(self, model: str = MODEL_AC_LAN) -> None:
        self.model = model
        self.name = f"panasonic:{model}"

    def decode(
        self,
        payload: Any,
        *,
        device: DeviceInfo | None = None,
    ) -> tuple[list[PropValue], list[Event]]:
        if not isinstance(payload, Mapping):
            return [], []
        model = (device.model if device is not None else "") or self.model
        src = TransportKind.CLOUD_HTTP if model.endswith(".cloud") else TransportKind.MIIO_LAN
        did = device.did if device is not None else make_did(str(payload.get("device_id") or payload.get("mac") or "unknown"))
        if model.endswith(".cloud"):
            props = _extract_cloud_common(model, payload)
        else:
            props = self._decode_lan_map(model, payload)
        return [PropValue(PropKey(did, s, p), v, source=src) for (s, p), v in props.items()], []

    def _decode_lan_map(self, model: str, payload: Mapping[str, Any]) -> dict[tuple[int, int], Any]:
        out: dict[tuple[int, int], Any] = {}
        pb = _safe_bool_flag(payload.get("power"))
        if pb is not None:
            out[(2, 1)] = pb
        if model == MODEL_AC_LAN:
            if isinstance(payload.get("mode"), str):
                mc = _AC_MODE_NAME_TO_CODE.get(payload["mode"].strip().lower())
                if mc is not None:
                    out[(2, 2)] = mc
            tt = _safe_float(payload.get("target_temp"))
            if tt is not None:
                out[(2, 3)] = tt
            if isinstance(payload.get("fan_level"), str):
                fc = _FAN_NAME_TO_CODE.get(payload["fan_level"].strip().lower())
                if fc is not None:
                    out[(3, 1)] = fc
            it = _safe_float(payload.get("indoor_temp"))
            if it is not None:
                out[(4, 1)] = it
            hm = _safe_float(payload.get("humidity"))
            if hm is not None:
                out[(4, 2)] = hm
            ot = _safe_float(payload.get("outdoor_temp"))
            if ot is not None:
                out[(4, 3)] = ot
            pm = _safe_int(payload.get("pm25"))
            if pm is not None:
                out[(4, 4)] = pm
            nb = _safe_bool_flag(payload.get("nanoe"))
            if nb is not None:
                out[(5, 1)] = nb
        elif model in (MODEL_DEHUMIDIFIER_LAN, MODEL_HUMIDIFIER_LAN):
            th = _safe_int(payload.get("target_humidity"))
            if th is not None:
                out[(2, 2)] = th
            if isinstance(payload.get("fan_level"), str):
                fc = _FAN_NAME_TO_CODE.get(payload["fan_level"].strip().lower())
                if fc is not None:
                    out[(2, 3)] = fc
            hm = _safe_float(payload.get("humidity"))
            if hm is not None:
                out[(4, 1)] = hm
        elif model in (MODEL_PURIFIER_LAN, MODEL_ERV_LAN):
            if isinstance(payload.get("fan_level"), str):
                fc = _FAN_NAME_TO_CODE.get(payload["fan_level"].strip().lower())
                if fc is not None:
                    out[(2, 2)] = fc
            pm = _safe_int(payload.get("pm25"))
            if pm is not None:
                out[(4, 1)] = pm
            if model == MODEL_ERV_LAN:
                it = _safe_float(payload.get("indoor_temp"))
                if it is not None:
                    out[(4, 3)] = it
        elif model == MODEL_WATER_HEATER_LAN:
            tt = _safe_float(payload.get("target_temp"))
            if tt is not None:
                out[(2, 2)] = tt
            wt = _safe_float(payload.get("water_temp"))
            if wt is not None:
                out[(2, 3)] = wt
            if isinstance(payload.get("mode"), str):
                wm = {"auto": 0, "manual": 1, "stop": 2}.get(payload["mode"].strip().lower())
                if wm is not None:
                    out[(2, 4)] = wm
        elif model == MODEL_FRIDGE_LAN:
            ft = _safe_float(payload.get("fridge_temp"))
            if ft is not None:
                out[(2, 3)] = ft
            fzt = _safe_float(payload.get("freezer_temp"))
            if fzt is not None:
                out[(2, 4)] = fzt
        return out

    def encode_set(
        self,
        did: str,
        values: Iterable[PropValue],
        *,
        device: DeviceInfo | None = None,
    ) -> dict[str, Any]:
        del did
        model = (device.model if device is not None else "") or self.model
        if model.endswith(".cloud"):
            return self._encode_cloud_set(model, values, subtype=str((device.extra if device else {}).get("subtype") or ""))
        changes: dict[str, Any] = {}
        for pv in values:
            key = (pv.key.siid, pv.key.piid)
            val = pv.value
            if key == (2, 1):
                changes["power"] = coerce_bool(val, strict=True)
            elif model == MODEL_AC_LAN:
                if key == (2, 2):
                    if isinstance(val, int) and not isinstance(val, bool) and val in _AC_CODE_TO_NAME:
                        changes["mode"] = _AC_CODE_TO_NAME[val]
                    else:
                        changes["mode"] = str(val).strip().lower()
                elif key == (2, 3):
                    changes["target_temp"] = _require_float(val, "target_temp")
                elif key == (3, 1):
                    if isinstance(val, int) and not isinstance(val, bool) and val in _FAN_CODE_TO_NAME:
                        changes["fan_level"] = _FAN_CODE_TO_NAME[val]
                    else:
                        changes["fan_level"] = str(val).strip().lower()
                elif key == (5, 1):
                    changes["nanoe"] = coerce_bool(val, strict=True)
            elif model in (MODEL_DEHUMIDIFIER_LAN, MODEL_HUMIDIFIER_LAN):
                if key == (2, 2):
                    changes["target_humidity"] = _require_int(val, "target_humidity")
                elif key == (2, 3):
                    changes["fan_level"] = _FAN_CODE_TO_NAME.get(val, "auto") if isinstance(val, int) and not isinstance(val, bool) else str(val)
            elif model in (MODEL_PURIFIER_LAN, MODEL_ERV_LAN):
                if key == (2, 2):
                    changes["fan_level"] = _FAN_CODE_TO_NAME.get(val, "auto") if isinstance(val, int) and not isinstance(val, bool) else str(val)
            elif model == MODEL_WATER_HEATER_LAN:
                if key == (2, 2):
                    changes["target_temp"] = _require_float(val, "target_temp")
                elif key == (2, 4):
                    changes["mode"] = {0: "auto", 1: "manual", 2: "stop"}.get(val, "auto") if isinstance(val, int) and not isinstance(val, bool) else str(val)
            elif model == MODEL_FRIDGE_LAN:
                if key == (2, 1):
                    changes["fridge_temp"] = _require_float(val, "fridge_temp")
                elif key == (2, 2):
                    changes["freezer_temp"] = _require_float(val, "freezer_temp")
        return changes

    def _encode_cloud_set(self, model: str, values: Iterable[PropValue], *, subtype: str) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        is_split = subtype == "AC_SPLIT_0900"
        for pv in values:
            key = (pv.key.siid, pv.key.piid)
            val = pv.value
            if model == MODEL_AC_CLOUD:
                if key == (2, 1):
                    on = coerce_bool(val)
                    changes["runStatus"] = (48 if on else 49) if is_split else (1 if on else 0)
                elif key == (2, 2):
                    code = _require_int(val, "mode")
                    if is_split:
                        changes["runMode"] = {0: 65, 1: 66, 2: 68, 3: 69, 4: 67}.get(code, 66)
                    else:
                        changes["runMode"] = {0: 0, 1: 3, 2: 2, 4: 4}.get(code, 3)
                elif key == (2, 3):
                    changes["setTemperature"] = round(_require_float(val, "target_temp") * 2.0)
                elif key == (3, 1):
                    code = _require_int(val, "fan_level")
                    if is_split:
                        changes["windSet"] = {0: 65, 1: 49, 2: 50, 3: 52, 4: 53, 5: 54, 6: 55}.get(code, 65)
                    else:
                        changes["windSet"] = {0: 10, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6}.get(code, 10)
                elif key == (5, 1):
                    changes["nanoe"] = 1 if coerce_bool(val) else 0
            elif model in (MODEL_ERV_CLOUD, MODEL_PURIFIER_CLOUD):
                if key == (2, 1):
                    changes["runSta"] = 1 if coerce_bool(val) else 0
                elif key == (2, 2):
                    changes["airVo"] = _require_int(val, "fan_level")
                elif key == (2, 3):
                    changes["runM"] = _require_int(val, "mode")
            elif model == MODEL_HUMIDIFIER_CLOUD:
                if key == (2, 1):
                    changes["runSta"] = 1 if coerce_bool(val) else 0
                elif key == (2, 2):
                    changes["humidSet"] = max(2, min(10, round((_require_float(val, "target_humidity") - 30.0) / 5.0)))
                elif key == (2, 3):
                    changes["windVoSet"] = max(1, min(4, _require_int(val, "fan_level")))
            elif model == MODEL_FRIDGE_CLOUD:
                if key == (2, 1):
                    changes["PCTempSet"] = round(_require_float(val, "fridge_target_temp"))
                elif key == (2, 2):
                    changes["FCTempSet"] = round(_require_float(val, "freezer_target_temp"))
            elif model == MODEL_YUBA_CLOUD:
                if key == (2, 1):
                    standby = 32 if subtype == "YUBA_54BA1C" else 0
                    default_on = 37 if subtype == "YUBA_54BA1C" else 38
                    changes["runM"] = default_on if coerce_bool(val) else standby
                elif key == (2, 2):
                    changes["runM"] = _require_int(val, "mode")
                elif key == (2, 3):
                    changes["warmTempset"] = round(_require_float(val, "target_temp"))
                elif key == (3, 1):
                    changes["lightSet"] = 1 if coerce_bool(val) else 0
            elif model in (MODEL_WASHER_CLOUD, MODEL_DRYER_CLOUD):
                if key == (2, 1):
                    changes["powerStatus"] = 1 if coerce_bool(val) else 0
            elif model == MODEL_KNOB_CLOUD:
                if key == (2, 1):
                    changes["findStatus"] = 1 if coerce_bool(val) else 0
        return changes

    def encode_action(self, call: ActionCall, *, device: DeviceInfo | None = None) -> Any:
        del call, device
        raise ValueError("Panasonic device has no actions")

    def encode_get(self, did: str, keys: Iterable[PropKey], *, device: DeviceInfo | None = None) -> Any:
        del did, keys, device
        return None
