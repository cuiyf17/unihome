"""MIoT-shaped specs & property converters for all Panasonic LAN and Cloud models.

Covers:
- Overseas local LAN (ECHONET Lite UDP 3610 / TaiSEIA 101 TCP 57223):
  ``panasonic.ac.lan``, ``panasonic.dehumidifier.lan``, ``panasonic.purifier.lan``,
  ``panasonic.erv.lan``, ``panasonic.humidifier.lan``, ``panasonic.water_heater.lan``,
  ``panasonic.fridge.lan``, ``panasonic.washer.lan``
- Mainland China cloud (``app.psmartcloud.com``):
  ``panasonic.ac.cloud``, ``panasonic.erv.cloud``, ``panasonic.yuba.cloud``,
  ``panasonic.purifier.cloud``, ``panasonic.humidifier.cloud``, ``panasonic.fridge.cloud``,
  ``panasonic.washer.cloud``, ``panasonic.dryer.cloud``, ``panasonic.knob.cloud``
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from unihome.core.types import ActionCall, DeviceInfo, Event, PropKey, PropValue, TransportKind
from unihome.platforms._lan_common import (
    RO,
    RW,
    climate_spec_doc,
    coerce_bool,
    make_prefixed_did,
    norm_mac_colon,
    spec_prop,
)

DID_PREFIX = "panasonic:"
VENDOR_TAG = "pana-uni"

MODEL_AC_LAN = "panasonic.ac.lan"
MODEL_DEHUMIDIFIER_LAN = "panasonic.dehumidifier.lan"
MODEL_PURIFIER_LAN = "panasonic.purifier.lan"
MODEL_ERV_LAN = "panasonic.erv.lan"
MODEL_HUMIDIFIER_LAN = "panasonic.humidifier.lan"
MODEL_WATER_HEATER_LAN = "panasonic.water_heater.lan"
MODEL_FRIDGE_LAN = "panasonic.fridge.lan"
MODEL_WASHER_LAN = "panasonic.washer.lan"

MODEL_AC_CLOUD = "panasonic.ac.cloud"
MODEL_ERV_CLOUD = "panasonic.erv.cloud"
MODEL_YUBA_CLOUD = "panasonic.yuba.cloud"
MODEL_PURIFIER_CLOUD = "panasonic.purifier.cloud"
MODEL_HUMIDIFIER_CLOUD = "panasonic.humidifier.cloud"
MODEL_FRIDGE_CLOUD = "panasonic.fridge.cloud"
MODEL_WASHER_CLOUD = "panasonic.washer.cloud"
MODEL_DRYER_CLOUD = "panasonic.dryer.cloud"
MODEL_KNOB_CLOUD = "panasonic.knob.cloud"

ALL_PANASONIC_MODELS: tuple[tuple[str, str, str, str], ...] = (
    (MODEL_AC_LAN, "Panasonic Local Air Conditioner", "AC", "echonet/taiseia"),
    (MODEL_DEHUMIDIFIER_LAN, "Panasonic Local Dehumidifier", "Dehumidifier", "taiseia"),
    (MODEL_PURIFIER_LAN, "Panasonic Local Air Purifier", "Purifier", "echonet/taiseia"),
    (MODEL_ERV_LAN, "Panasonic Local ERV / Ventilation", "ERV", "echonet/taiseia"),
    (MODEL_HUMIDIFIER_LAN, "Panasonic Local Humidifier", "Humidifier", "echonet"),
    (MODEL_WATER_HEATER_LAN, "Panasonic Local EcoCute Water Heater", "WaterHeater", "echonet"),
    (MODEL_FRIDGE_LAN, "Panasonic Local Refrigerator", "Fridge", "echonet"),
    (MODEL_WASHER_LAN, "Panasonic Local Washer / Dryer", "Washer", "echonet"),
    (MODEL_AC_CLOUD, "Panasonic Smart China AC", "AC", "cloud"),
    (MODEL_ERV_CLOUD, "Panasonic Smart China ERV", "ERV", "cloud"),
    (MODEL_YUBA_CLOUD, "Panasonic Smart China Bath Heater (Yuba)", "BathHeater", "cloud"),
    (MODEL_PURIFIER_CLOUD, "Panasonic Smart China Air Purifier", "Purifier", "cloud"),
    (MODEL_HUMIDIFIER_CLOUD, "Panasonic Smart China Humidifier", "Humidifier", "cloud"),
    (MODEL_FRIDGE_CLOUD, "Panasonic Smart China Refrigerator", "Fridge", "cloud"),
    (MODEL_WASHER_CLOUD, "Panasonic Smart China Washer", "Washer", "cloud"),
    (MODEL_DRYER_CLOUD, "Panasonic Smart China Dryer", "Dryer", "cloud"),
    (MODEL_KNOB_CLOUD, "Panasonic Smart China Smart Knob", "Knob", "cloud"),
)

URN_BY_MODEL: dict[str, str] = {
    MODEL_AC_LAN: f"urn:miot-spec-v2:device:air-conditioner:0000A004:{VENDOR_TAG}-aclan:1",
    MODEL_DEHUMIDIFIER_LAN: f"urn:miot-spec-v2:device:dehumidifier:0000A02D:{VENDOR_TAG}-dehlan:1",
    MODEL_PURIFIER_LAN: f"urn:miot-spec-v2:device:air-purifier:0000A007:{VENDOR_TAG}-purlan:1",
    MODEL_ERV_LAN: f"urn:miot-spec-v2:device:air-fresh:0000A012:{VENDOR_TAG}-ervlan:1",
    MODEL_HUMIDIFIER_LAN: f"urn:miot-spec-v2:device:humidifier:0000A00E:{VENDOR_TAG}-humlan:1",
    MODEL_WATER_HEATER_LAN: f"urn:miot-spec-v2:device:water-heater:0000A02A:{VENDOR_TAG}-ecocute:1",
    MODEL_FRIDGE_LAN: f"urn:miot-spec-v2:device:fridge:0000A00F:{VENDOR_TAG}-frglan:1",
    MODEL_WASHER_LAN: f"urn:miot-spec-v2:device:washer:0000A01F:{VENDOR_TAG}-wshlan:1",
    MODEL_AC_CLOUD: f"urn:miot-spec-v2:device:air-conditioner:0000A004:{VENDOR_TAG}-accn:1",
    MODEL_ERV_CLOUD: f"urn:miot-spec-v2:device:air-fresh:0000A012:{VENDOR_TAG}-ervcn:1",
    MODEL_YUBA_CLOUD: f"urn:miot-spec-v2:device:bath-heater:0000A028:{VENDOR_TAG}-yubacn:1",
    MODEL_PURIFIER_CLOUD: f"urn:miot-spec-v2:device:air-purifier:0000A007:{VENDOR_TAG}-purcn:1",
    MODEL_HUMIDIFIER_CLOUD: f"urn:miot-spec-v2:device:humidifier:0000A00E:{VENDOR_TAG}-humcn:1",
    MODEL_FRIDGE_CLOUD: f"urn:miot-spec-v2:device:fridge:0000A00F:{VENDOR_TAG}-frgcn:1",
    MODEL_WASHER_CLOUD: f"urn:miot-spec-v2:device:washer:0000A01F:{VENDOR_TAG}-wshcn:1",
    MODEL_DRYER_CLOUD: f"urn:miot-spec-v2:device:dryer:0000A020:{VENDOR_TAG}-drycn:1",
    MODEL_KNOB_CLOUD: f"urn:miot-spec-v2:device:switch:0000A003:{VENDOR_TAG}-knobcn:1",
}

AC_MODES: tuple[tuple[int, str], ...] = (
    (0, "Auto"),
    (1, "Cool"),
    (2, "Dry"),
    (3, "Fan"),
    (4, "Heat"),
)
_AC_MODE_NAME_TO_CODE = {
    "auto": 0, "cool": 1, "dry": 2, "fan": 3, "fan_only": 3, "heat": 4,
}
_AC_CODE_TO_NAME = {0: "auto", 1: "cool", 2: "dry", 3: "fan", 4: "heat"}

FAN_LEVELS: tuple[tuple[int, str], ...] = (
    (0, "Auto"),
    (1, "Level 1"),
    (2, "Level 2"),
    (3, "Level 3"),
    (4, "Level 4"),
    (5, "Level 5"),
    (6, "High"),
)
_FAN_NAME_TO_CODE = {
    "auto": 0, "quiet": 1, "min": 1, "level_1": 1, "low": 2, "level_2": 2,
    "medium_low": 3, "level_3": 3, "medium": 4, "level_4": 4,
    "medium_high": 5, "level_5": 5, "high": 6, "level_6": 6, "max": 6, "turbo": 6,
}
_FAN_CODE_TO_NAME = {
    0: "auto", 1: "level_1", 2: "level_2", 3: "level_3", 4: "level_4", 5: "level_5", 6: "level_6",
}


def make_did(ident: str) -> str:
    """Return canonical ``panasonic:<id>`` DID without duplicating prefix."""
    return make_prefixed_did(DID_PREFIX, ident)


def device_info(
    did: str,
    *,
    host: str = "",
    mac: str = "",
    name: str = "",
    model: str = MODEL_AC_LAN,
    transport_kind: TransportKind = TransportKind.MIIO_LAN,
    extra: Mapping[str, Any] | None = None,
) -> DeviceInfo:
    """Create a UniHome :class:`DeviceInfo` record for a Panasonic appliance."""
    clean_mac = norm_mac_colon(mac) if mac else ""
    info_extra: dict[str, Any] = {
        "platform": "panasonic",
        "local": transport_kind != TransportKind.CLOUD_HTTP,
    }
    if extra:
        info_extra.update(extra)
    return DeviceInfo(
        did=did,
        model=model,
        name=name or model,
        ip=host or None,
        mac=clean_mac or None,
        protocol="panasonic",
        extra=info_extra,
    )


def _dev_info_service(tag: str) -> dict[str, Any]:
    return {
        "iid": 1,
        "type": f"urn:miot-spec-v2:service:device-information:00007801:{tag}:1",
        "description": "Device Information",
        "properties": [],
    }


def _build_ac_spec(urn: str, desc: str) -> dict[str, Any]:
    return climate_spec_doc(
        urn=urn,
        vendor_tag=VENDOR_TAG,
        description=desc,
        modes=AC_MODES,
        fans=FAN_LEVELS,
        temp_min=16.0,
        temp_max=30.0,
        temp_step=0.5,
        extra_env_props=(
            spec_prop(2, "relative-humidity", "00000023", "float", RO, VENDOR_TAG, description="Humidity", unit="percentage", **{"value-range": [0, 100, 1]}),
            spec_prop(3, "outdoor-temperature", "00000024", "float", RO, VENDOR_TAG, description="Outdoor Temperature", unit="celsius", **{"value-range": [-40, 80, 0.5]}),
            spec_prop(4, "pm2.5-density", "00000034", "uint16", RO, VENDOR_TAG, description="PM2.5", **{"value-range": [0, 999, 1]}),
        ),
        extra_services=(
            {
                "iid": 5,
                "type": f"urn:miot-spec-v2:service:switch:0000780C:{VENDOR_TAG}:1",
                "description": "nanoeX / Eco",
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="nanoeX"),
                ],
            },
        ),
    )


def _build_fan_appliance_spec(urn: str, svc_name: str, svc_code: str, desc: str, *, with_temp: bool = False) -> dict[str, Any]:
    services: list[dict[str, Any]] = [
        _dev_info_service(VENDOR_TAG),
        {
            "iid": 2,
            "type": f"urn:miot-spec-v2:service:{svc_name}:{svc_code}:{VENDOR_TAG}:1",
            "description": desc,
            "properties": [
                spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                spec_prop(2, "fan-level", "00000016", "uint8", RW, VENDOR_TAG, description="Fan Level", **{"value-list": [{"value": v, "description": t} for v, t in FAN_LEVELS]}),
                spec_prop(3, "mode", "00000008", "uint8", RW, VENDOR_TAG, description="Mode", **{"value-range": [0, 255, 1]}),
            ],
        },
        {
            "iid": 4,
            "type": f"urn:miot-spec-v2:service:environment:0000780A:{VENDOR_TAG}:1",
            "description": "Environment",
            "properties": [
                spec_prop(1, "pm2.5-density", "00000034", "uint16", RO, VENDOR_TAG, description="PM2.5", **{"value-range": [0, 999, 1]}),
                spec_prop(2, "relative-humidity", "00000023", "float", RO, VENDOR_TAG, description="Humidity", unit="percentage", **{"value-range": [0, 100, 1]}),
                *([spec_prop(3, "temperature", "00000020", "float", RO, VENDOR_TAG, description="Temperature", unit="celsius", **{"value-range": [-40, 80, 0.5]})] if with_temp else []),
            ],
        },
    ]
    return {"type": urn, "description": desc, "services": services}


def _build_humidifier_spec(urn: str, svc_name: str, svc_code: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:{svc_name}:{svc_code}:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                    spec_prop(2, "target-humidity", "00000022", "uint8", RW, VENDOR_TAG, description="Target Humidity", unit="percentage", **{"value-range": [30, 85, 5]}),
                    spec_prop(3, "fan-level", "00000016", "uint8", RW, VENDOR_TAG, description="Fan Level", **{"value-list": [{"value": v, "description": t} for v, t in FAN_LEVELS]}),
                ],
            },
            {
                "iid": 4,
                "type": f"urn:miot-spec-v2:service:environment:0000780A:{VENDOR_TAG}:1",
                "description": "Environment",
                "properties": [
                    spec_prop(1, "relative-humidity", "00000023", "float", RO, VENDOR_TAG, description="Humidity", unit="percentage", **{"value-range": [0, 100, 1]}),
                ],
            },
        ],
    }


def _build_water_heater_spec(urn: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:water-heater:0000783E:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                    spec_prop(2, "target-temperature", "00000021", "float", RW, VENDOR_TAG, description="Target Temperature", unit="celsius", **{"value-range": [40, 90, 1]}),
                    spec_prop(3, "temperature", "00000020", "float", RO, VENDOR_TAG, description="Water Temperature", unit="celsius", **{"value-range": [0, 100, 1]}),
                    spec_prop(4, "mode", "00000008", "uint8", RW, VENDOR_TAG, description="Mode", **{"value-list": [{"value": 0, "description": "Auto"}, {"value": 1, "description": "Manual"}, {"value": 2, "description": "Stop"}]}),
                ],
            },
        ],
    }


def _build_fridge_spec(urn: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:fridge:00007819:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "target-temperature", "00000021", "float", RW, VENDOR_TAG, description="Fridge Target Temp", unit="celsius", **{"value-range": [1, 8, 1]}),
                    spec_prop(2, "freezer-target-temperature", "00001001", "float", RW, VENDOR_TAG, description="Freezer Target Temp", unit="celsius", **{"value-range": [-25, -14, 1]}),
                    spec_prop(3, "temperature", "00000020", "float", RO, VENDOR_TAG, description="Fridge Current Temp", unit="celsius", **{"value-range": [-30, 40, 1]}),
                    spec_prop(4, "freezer-temperature", "00001002", "float", RO, VENDOR_TAG, description="Freezer Current Temp", unit="celsius", **{"value-range": [-40, 20, 1]}),
                ],
            },
        ],
    }


def _build_yuba_spec(urn: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:ptc-bath-heater:0000783B:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                    spec_prop(2, "mode", "00000008", "uint8", RW, VENDOR_TAG, description="Mode", **{"value-range": [0, 255, 1]}),
                    spec_prop(3, "target-temperature", "00000021", "float", RW, VENDOR_TAG, description="Target Temperature", unit="celsius", **{"value-range": [20, 45, 1]}),
                ],
            },
            {
                "iid": 3,
                "type": f"urn:miot-spec-v2:service:light:00007802:{VENDOR_TAG}:1",
                "description": "Light",
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Light"),
                ],
            },
        ],
    }


def _build_washer_spec(urn: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:washer:00007833:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                    spec_prop(2, "status", "00000007", "uint8", RO, VENDOR_TAG, description="Run Stage", **{"value-range": [0, 10, 1]}),
                    spec_prop(3, "left-time", "0000003C", "uint16", RO, VENDOR_TAG, description="Remaining Minutes", unit="minutes", **{"value-range": [0, 600, 1]}),
                ],
            },
        ],
    }


def _build_knob_spec(urn: str, desc: str) -> dict[str, Any]:
    return {
        "type": urn,
        "description": desc,
        "services": [
            _dev_info_service(VENDOR_TAG),
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:switch:0000780C:{VENDOR_TAG}:1",
                "description": desc,
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Find Beep"),
                    spec_prop(2, "battery-level", "00000014", "uint8", RO, VENDOR_TAG, description="Battery", unit="percentage", **{"value-range": [0, 100, 1]}),
                ],
            },
        ],
    }


_SPEC_CACHE: dict[str, dict[str, Any]] = {}


def spec_doc_for(model: str) -> dict[str, Any]:
    """Return cached MIoT-shaped SPEC_DOC for any Panasonic model."""
    m = (model or MODEL_AC_LAN).strip()
    if m in _SPEC_CACHE:
        return _SPEC_CACHE[m]
    urn = URN_BY_MODEL.get(m, URN_BY_MODEL[MODEL_AC_LAN])
    if m in (MODEL_AC_LAN, MODEL_AC_CLOUD):
        doc = _build_ac_spec(urn, "Panasonic Air Conditioner")
    elif m == MODEL_DEHUMIDIFIER_LAN:
        doc = _build_humidifier_spec(urn, "dehumidifier", "00007841", "Panasonic Dehumidifier")
    elif m in (MODEL_HUMIDIFIER_LAN, MODEL_HUMIDIFIER_CLOUD):
        doc = _build_humidifier_spec(urn, "humidifier", "00007816", "Panasonic Humidifier")
    elif m in (MODEL_PURIFIER_LAN, MODEL_PURIFIER_CLOUD):
        doc = _build_fan_appliance_spec(urn, "air-purifier", "0000781D", "Panasonic Air Purifier")
    elif m in (MODEL_ERV_LAN, MODEL_ERV_CLOUD):
        doc = _build_fan_appliance_spec(urn, "air-fresh", "00007822", "Panasonic ERV", with_temp=True)
    elif m == MODEL_WATER_HEATER_LAN:
        doc = _build_water_heater_spec(urn, "Panasonic EcoCute Water Heater")
    elif m in (MODEL_FRIDGE_LAN, MODEL_FRIDGE_CLOUD):
        doc = _build_fridge_spec(urn, "Panasonic Refrigerator")
    elif m == MODEL_YUBA_CLOUD:
        doc = _build_yuba_spec(urn, "Panasonic Bath Heater")
    elif m in (MODEL_WASHER_LAN, MODEL_WASHER_CLOUD, MODEL_DRYER_CLOUD):
        doc = _build_washer_spec(urn, "Panasonic Laundry")
    elif m == MODEL_KNOB_CLOUD:
        doc = _build_knob_spec(urn, "Panasonic Smart Knob")
    else:
        doc = _build_ac_spec(urn, "Panasonic Appliance")
    _SPEC_CACHE[m] = doc
    return doc


def _extract_cloud_common(model: str, payload: Mapping[str, Any]) -> dict[tuple[int, int], Any]:
    """Map raw Mainland China JSON payload fields into MIoT property tuples."""
    out: dict[tuple[int, int], Any] = {}
    if model == MODEL_AC_CLOUD:
        # Split AC uses runStatus 48=on/49=off; Ducted uses 1=on/0=off
        rs = payload.get("runStatus")
        if rs is not None:
            out[(2, 1)] = (int(rs) == 48) if int(rs) in (48, 49) else bool(int(rs))
        rm = payload.get("runMode")
        if rm is not None:
            m_i = int(rm)
            split_map = {65: 0, 66: 1, 68: 2, 69: 3, 67: 4}
            duct_map = {0: 0, 3: 1, 2: 2, 4: 4}
            if m_i in split_map:
                out[(2, 2)] = split_map[m_i]
            elif m_i in duct_map:
                out[(2, 2)] = duct_map[m_i]
        st = payload.get("setTemperature")
        if st is not None:
            out[(2, 3)] = float(st) / 2.0
        for tk in ("inhaleTemperature", "insideTemperature"):
            if payload.get(tk) is not None:
                out[(4, 1)] = float(payload[tk]) / 2.0
                break
        if payload.get("outsideTemperature") is not None:
            out[(4, 3)] = float(payload["outsideTemperature"]) / 2.0
        if payload.get("insideHumidity") is not None:
            out[(4, 2)] = float(payload["insideHumidity"])
        if payload.get("nanoe") is not None:
            out[(5, 1)] = bool(int(payload["nanoe"]))
    elif model in (MODEL_ERV_CLOUD, MODEL_PURIFIER_CLOUD):
        rs = payload.get("runSta", payload.get("runningStatus"))
        if rs is not None:
            out[(2, 1)] = bool(int(rs))
        av = payload.get("airVo", payload.get("airVolume"))
        if av is not None:
            out[(2, 2)] = max(0, min(6, int(av)))
        rm = payload.get("runM", payload.get("runningMode"))
        if rm is not None:
            out[(2, 3)] = int(rm)
        for pk in ("raPMC", "oaPMC", "saPMC", "PM25Cur", "pm25Quti"):
            if payload.get(pk) is not None:
                out[(4, 1)] = int(payload[pk])
                break
        for hk in ("raHumC", "oaHumC", "saHumC"):
            if payload.get(hk) is not None:
                out[(4, 2)] = float(payload[hk])
                break
        for tk in ("raTeC", "oaTeC", "saTeC"):
            if payload.get(tk) is not None:
                out[(4, 3)] = float(payload[tk])
                break
    elif model == MODEL_HUMIDIFIER_CLOUD:
        if payload.get("runSta") is not None:
            out[(2, 1)] = bool(int(payload["runSta"]))
        if payload.get("humidSet") is not None:
            out[(2, 2)] = max(30, min(85, 30 + int(payload["humidSet"]) * 5))
        if payload.get("windVoSet") is not None:
            out[(2, 3)] = max(1, min(6, int(payload["windVoSet"])))
        if payload.get("raHumC") is not None:
            out[(4, 1)] = float(payload["raHumC"])
    elif model == MODEL_FRIDGE_CLOUD:
        if payload.get("PCTempSet") is not None:
            out[(2, 1)] = float(payload["PCTempSet"])
        if payload.get("FCTempSet") is not None:
            out[(2, 2)] = float(payload["FCTempSet"])
        if payload.get("PCTempCur") is not None:
            out[(2, 3)] = float(payload["PCTempCur"])
        if payload.get("FCTempCur") is not None:
            out[(2, 4)] = float(payload["FCTempCur"])
    elif model == MODEL_YUBA_CLOUD:
        rm = payload.get("runM", payload.get("runningMode"))
        if rm is not None:
            rm_i = int(rm)
            out[(2, 1)] = rm_i not in (0, 32)
            out[(2, 2)] = rm_i
        if payload.get("warmTempset") is not None:
            out[(2, 3)] = float(payload["warmTempset"])
        if payload.get("lightSet") is not None:
            out[(3, 1)] = bool(int(payload["lightSet"]))
    elif model in (MODEL_WASHER_CLOUD, MODEL_DRYER_CLOUD):
        if payload.get("powerStatus") is not None:
            out[(2, 1)] = bool(int(payload["powerStatus"]))
        elif payload.get("runingStatus") is not None:
            out[(2, 1)] = bool(int(payload["runingStatus"]))
        if payload.get("runingStage") is not None:
            out[(2, 2)] = int(payload["runingStage"])
        if payload.get("remainTimeInMin") is not None:
            out[(2, 3)] = int(payload["remainTimeInMin"])
    elif model == MODEL_KNOB_CLOUD:
        if payload.get("findStatus") is not None:
            out[(2, 1)] = bool(int(payload["findStatus"]))
        if payload.get("electricity") is not None:
            out[(2, 2)] = max(0, min(100, int(payload["electricity"])))
    return out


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
        if "power" in payload and payload["power"] is not None:
            out[(2, 1)] = bool(payload["power"])
        if model == MODEL_AC_LAN:
            if "mode" in payload:
                mc = _AC_MODE_NAME_TO_CODE.get(str(payload["mode"]).strip().lower())
                if mc is not None:
                    out[(2, 2)] = mc
            if "target_temp" in payload:
                out[(2, 3)] = float(payload["target_temp"])
            if "fan_level" in payload:
                fc = _FAN_NAME_TO_CODE.get(str(payload["fan_level"]).strip().lower())
                if fc is not None:
                    out[(3, 1)] = fc
            if "indoor_temp" in payload:
                out[(4, 1)] = float(payload["indoor_temp"])
            if "humidity" in payload:
                out[(4, 2)] = float(payload["humidity"])
            if "outdoor_temp" in payload:
                out[(4, 3)] = float(payload["outdoor_temp"])
            if "pm25" in payload:
                out[(4, 4)] = int(payload["pm25"])
            if "nanoe" in payload:
                out[(5, 1)] = bool(payload["nanoe"])
        elif model in (MODEL_DEHUMIDIFIER_LAN, MODEL_HUMIDIFIER_LAN):
            if "target_humidity" in payload:
                out[(2, 2)] = int(payload["target_humidity"])
            if "fan_level" in payload:
                fc = _FAN_NAME_TO_CODE.get(str(payload["fan_level"]).strip().lower())
                if fc is not None:
                    out[(2, 3)] = fc
            if "humidity" in payload:
                out[(4, 1)] = float(payload["humidity"])
        elif model in (MODEL_PURIFIER_LAN, MODEL_ERV_LAN):
            if "fan_level" in payload:
                fc = _FAN_NAME_TO_CODE.get(str(payload["fan_level"]).strip().lower())
                if fc is not None:
                    out[(2, 2)] = fc
            if "pm25" in payload:
                out[(4, 1)] = int(payload["pm25"])
            if "indoor_temp" in payload and model == MODEL_ERV_LAN:
                out[(4, 3)] = float(payload["indoor_temp"])
        elif model == MODEL_WATER_HEATER_LAN:
            if "target_temp" in payload:
                out[(2, 2)] = float(payload["target_temp"])
            if "water_temp" in payload:
                out[(2, 3)] = float(payload["water_temp"])
            if "mode" in payload:
                wm = {"auto": 0, "manual": 1, "stop": 2}.get(str(payload["mode"]).lower())
                if wm is not None:
                    out[(2, 4)] = wm
        elif model == MODEL_FRIDGE_LAN:
            if "fridge_temp" in payload:
                out[(2, 3)] = float(payload["fridge_temp"])
            if "freezer_temp" in payload:
                out[(2, 4)] = float(payload["freezer_temp"])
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
                    if isinstance(val, int) and val in _AC_CODE_TO_NAME:
                        changes["mode"] = _AC_CODE_TO_NAME[val]
                    else:
                        changes["mode"] = str(val).strip().lower()
                elif key == (2, 3):
                    changes["target_temp"] = float(val)
                elif key == (3, 1):
                    if isinstance(val, int) and val in _FAN_CODE_TO_NAME:
                        changes["fan_level"] = _FAN_CODE_TO_NAME[val]
                    else:
                        changes["fan_level"] = str(val).strip().lower()
                elif key == (5, 1):
                    changes["nanoe"] = coerce_bool(val, strict=True)
            elif model in (MODEL_DEHUMIDIFIER_LAN, MODEL_HUMIDIFIER_LAN):
                if key == (2, 2):
                    changes["target_humidity"] = int(val)
                elif key == (2, 3):
                    changes["fan_level"] = _FAN_CODE_TO_NAME.get(int(val), "auto") if isinstance(val, int) else str(val)
            elif model in (MODEL_PURIFIER_LAN, MODEL_ERV_LAN):
                if key == (2, 2):
                    changes["fan_level"] = _FAN_CODE_TO_NAME.get(int(val), "auto") if isinstance(val, int) else str(val)
            elif model == MODEL_WATER_HEATER_LAN:
                if key == (2, 2):
                    changes["target_temp"] = float(val)
                elif key == (2, 4):
                    changes["mode"] = {0: "auto", 1: "manual", 2: "stop"}.get(int(val), "auto") if isinstance(val, int) else str(val)
            elif model == MODEL_FRIDGE_LAN:
                if key == (2, 1):
                    changes["fridge_temp"] = float(val)
                elif key == (2, 2):
                    changes["freezer_temp"] = float(val)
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
                    code = int(val)
                    if is_split:
                        changes["runMode"] = {0: 65, 1: 66, 2: 68, 3: 69, 4: 67}.get(code, 66)
                    else:
                        changes["runMode"] = {0: 0, 1: 3, 2: 2, 4: 4}.get(code, 3)
                elif key == (2, 3):
                    changes["setTemperature"] = round(float(val) * 2.0)
                elif key == (5, 1):
                    changes["nanoe"] = 1 if coerce_bool(val) else 0
            elif model in (MODEL_ERV_CLOUD, MODEL_PURIFIER_CLOUD):
                if key == (2, 1):
                    changes["runSta"] = 1 if coerce_bool(val) else 0
                elif key == (2, 2):
                    changes["airVo"] = int(val)
                elif key == (2, 3):
                    changes["runM"] = int(val)
            elif model == MODEL_HUMIDIFIER_CLOUD:
                if key == (2, 1):
                    changes["runSta"] = 1 if coerce_bool(val) else 0
                elif key == (2, 2):
                    changes["humidSet"] = max(2, min(10, round((float(val) - 30.0) / 5.0)))
                elif key == (2, 3):
                    changes["windVoSet"] = max(1, min(4, int(val)))
            elif model == MODEL_FRIDGE_CLOUD:
                if key == (2, 1):
                    changes["PCTempSet"] = round(float(val))
                elif key == (2, 2):
                    changes["FCTempSet"] = round(float(val))
            elif model == MODEL_YUBA_CLOUD:
                if key == (2, 1):
                    standby = 32 if subtype == "YUBA_54BA1C" else 0
                    default_on = 37 if subtype == "YUBA_54BA1C" else 38
                    changes["runM"] = default_on if coerce_bool(val) else standby
                elif key == (2, 2):
                    changes["runM"] = int(val)
                elif key == (2, 3):
                    changes["warmTempset"] = round(float(val))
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


CONVERTERS: dict[str, PanasonicConverter] = {
    m: PanasonicConverter(m) for m, _, _, _ in ALL_PANASONIC_MODELS
}
