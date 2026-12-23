# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'china_protocols' == '__init__' else _il.import_module('.china_protocols', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

API_BASE = "https://app.psmartcloud.com/App/"
CATEGORY_FRIDGE = "0100"
CATEGORY_WASHER = "0600"
CATEGORY_DRYER = "0610"
CATEGORY_KNOB = "0630"
CATEGORY_ERV = "0800"
CATEGORY_PURIFIER = "0810"
CATEGORY_YUBA = "0820"
CATEGORY_AIR_CLEANER = "0830"
CATEGORY_HUMIDIFIER = "0840"
CATEGORY_ERV_ALT = "0850"
CATEGORY_AC = "0900"
ERV_CATEGORIES = frozenset({CATEGORY_ERV, CATEGORY_ERV_ALT})
SUPPORTED_DEVICE_CATEGORIES = frozenset({
    CATEGORY_FRIDGE,
    CATEGORY_WASHER,
    CATEGORY_DRYER,
    CATEGORY_KNOB,
    CATEGORY_ERV,
    CATEGORY_PURIFIER,
    CATEGORY_YUBA,
    CATEGORY_AIR_CLEANER,
    CATEGORY_HUMIDIFIER,
    CATEGORY_ERV_ALT,
    CATEGORY_AC,
})
CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_FRIDGE: "冰箱",
    CATEGORY_WASHER: "洗衣机",
    CATEGORY_DRYER: "烘护干衣机",
    CATEGORY_KNOB: "智能投放旋钮",
    CATEGORY_ERV: "新风机",
    CATEGORY_ERV_ALT: "小型新风机",
    CATEGORY_PURIFIER: "空气净化器",
    CATEGORY_YUBA: "风暖浴霸",
    CATEGORY_AIR_CLEANER: "空气净化/气候站",
    CATEGORY_HUMIDIFIER: "加湿器",
    CATEGORY_AC: "空调/风管机",
}
DEVICE_SUBTYPE_AUTO = "AUTO"
DEVICE_SUBTYPE_UNSUPPORTED = "UNSUPPORTED"
_INVALID_SENTINELS = frozenset({127, 255, 65535})
@dataclass(frozen=True, slots=True)
class ChinaProtocol:
    """Wire specification for one Panasonic Smart China appliance subtype."""

    subtype: str
    categories: frozenset[str]
    get_url: str
    set_url: str
    safe_control_keys: tuple[str, ...]
    control_params: Mapping[str, Any] = field(default_factory=dict)
    default_params: Mapping[str, Any] = field(default_factory=dict)
    control_bean_keys: tuple[str, ...] | None = None
    signature_keys: tuple[str, ...] = ()
    dev_sub_type_prefixes: tuple[str, ...] = ()
    set_field_name_map: Mapping[str, str] = field(default_factory=dict)
    status_all_field_map: Mapping[str, str] = field(default_factory=dict)
    status_to_set_snapshot_map: Mapping[str, str] = field(default_factory=dict)
    status_request_id: int = 2
    set_request_id: int = 0
    status_ui_version: float | None = None
    status_identity_top_level: bool = False
    set_identity_top_level: bool = False
    use_xtoken_header: bool = False
    referer_template: str = ""
    uses_status_all: bool = False
    merge_current_status_for_control: bool = False
    sparse_control_payload: bool = False
    allow_non_json_set_response: bool = False
    aux_get_url: str = ""
    aux_sensor_keys: frozenset[str] = frozenset()
    power_field: str = "runSta"
    power_on_value: int = 1
    power_off_value: int = 0
    power_via_run_mode: bool = False
    standby_run_mode: int = 0
    default_on_run_mode: int | None = None

    @property
    def effective_bean_keys(self) -> tuple[str, ...]:
        return self.control_bean_keys if self.control_bean_keys is not None else self.safe_control_keys
def _u(ep: str) -> str:
    return f"{API_BASE}{ep}"
def _timer_defaults(count: int = 6, *, with_mode_wind: bool = True, sent_hi: int = 127) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in range(1, count + 1):
        out[f"tSta{i}"] = 255
        if with_mode_wind:
            out[f"tM{i}"] = 255
            out[f"tWind{i}"] = 255
        out[f"tSet{i}"] = 255
        out[f"tH{i}"] = sent_hi
        out[f"tMin{i}"] = sent_hi
        out[f"tWeek{i}"] = 255
    return out
_DCERV_CTRL = {
    "runSta": 0, "runM": 255, "airVo": 255, "preSet": 255, "preM": 255, "holM": 255,
    "pmSen": 255, "coSen": 255, "tvSen": 255, "userSupWind": 255, "userExhWind": 255,
    "aircJoi": 255, "oaFilEx": 255, **_timer_defaults(6, with_mode_wind=True, sent_hi=127),
}
_NEWDCERV_CTRL = {
    "runSta": 255, "runM": 255, "airVo": 255, "preM": 255, "holM": 255, "autoSen": 255,
    "nanoe": 255, "oaPMC": 255, "pmFstFilCl": 255, "pmFstFilEx": 255, "oaFilEx": 255,
    "returnInFilEx": 255, "InLoopFilEx": 255, **_timer_defaults(6, with_mode_wind=False, sent_hi=127),
}
_LD6C_CTRL = {
    "runSta": 255, "runM": 255, "airVo": 255, "winDir": 255, "heatM": 255, "nanoe": 255,
    "preSet": 255, "preM": 255, "holM": 255, "pmSen": 255, "co2Sen": 255, "tvSen": 255,
    "saFilCl": 255, "oaFilCl": 255, "resFilCl": 255, "saFilEx": 255, "oaFilEx": 255,
    "resFilEx": 255, "saFilSet": 255, "tSet": 255, "slfSendW": 255, "slfOutW": 255,
    "airBind": 255, "clFilReset": 255, "saFilExReset": 255, "oaFilExReset": 255,
    "raFilExReset": 255, "resFilExReset": 255, "dehumid": 255, "humidSet": 255,
    "breathLight": 255, **_timer_defaults(6, with_mode_wind=True, sent_hi=127),
    **{f"res{i}": 255 for i in range(1, 11)},
}
_MIDERV_CTRL = {
    "runSta": 0, "runM": 255, "airVo": 255, "preM": 255, "holM": 255, "autoSen": 255,
    "coldF": 255, "saSet": 255, "HeatM": 255, "oaFilCl": 255, "raFilCl": 255,
    "raFilEx": 255, "saFilCl": 255, "oaFilEx": 255, "saFilEx": 255,
    "tOnH": 127, "tOnMin": 127, "tOnSta": 255, "tOffH": 127, "tOffMin": 127, "tOffSta": 255,
}
_SMALLERV_CTRL = {
    "runSta": 0, "airVo": 1, "filSet": 0, "oaFilExPM": 255, "holM": 255, "saFilEx": 255,
    **_timer_defaults(6, with_mode_wind=False, sent_hi=255),
}
_LD5C_CTRL = {
    "runningStatus": 255, "runningMode": 255, "airVolume": 255, "heatingMode": 255,
    "pPressureMode": 255, "holidayMode": 255, "autoSensitivity": 255, "oaFilterExist": 255,
    "saFilterClCycle": 255, "oaFilterClCycle": 255, "saFilterExCycle": 255, "oaFilterExCycle": 255,
    "saFilterExist": 255, "onTimerSetting": 255, "onTimerHour": 127, "onTimerMinute": 127,
    "offTimerSetting": 255, "offTimerHour": 127, "offTimerMinute": 127,
}
_LD5C_MAP = {
    "runSta": "runningStatus", "runM": "runningMode", "airVo": "airVolume",
    "holM": "holidayMode", "windPath": "windPath",
}
_LD5C_STATUS_MAP = {
    **_LD5C_MAP, "runningStatus": "runSta", "runningMode": "runM", "airVolume": "airVo",
    "holidayMode": "holM", "heatingMode": "heatingMode",
    "oaPM25Cur": "oaPMC", "saPM25Cur": "saPMC", "raPM25Cur": "raPMC",
    "oaTempCur": "oaTeC", "saTempCur": "saTeC", "raTempCur": "raTeC",
    "oaHumidityCur": "oaHumC", "raHumidityCur": "raHumC", "saHumidityCur": "saHumC",
}
_ERV_STATUS_MAP = {
    "runningStatus": "runSta", "runningMode": "runM", "airVolume": "airVo",
    "holidayMode": "holM", "windPath": "windPath", "pPressureMode": "pPressureMode",
    "heatingMode": "HeatM", "oaFilterExTimeLeft": "oaFilExTL", "saFilterExTimeLeft": "saFilExTL",
    "raPM25Cur": "raPMC", "raCO2Cur": "raCO2C", "raTempCur": "raTeC",
    "raHumidityCur": "raHumC", "saTempCur": "saTeC", "saPM25Cur": "saPMC",
}
_YUBA_BEAN_KEYS = (
    "runningMode", "warmTempset", "windDirectionSet", "windKindSet", "timeSet",
    "gasCheckSet", "lightSet", "DIYnextRunningMode", "DIYnextWarmTempset",
    "DIYnextwindDirectionSet", "DIYnextwindKindSet", "DIYnextTimeSet", "DIYnextStepNo",
)
_LAUNDRY_COMMON_CTRL = {
    "washModel": 0, "powerStatus": 1, "runingStatus": 0, "program": 5,
    "washCycle": 1, "rinseCycle": 1, "spinCycle": 1, "dryCycle": 0,
    "preWashCycle": 0, "easyIroningCycle": 0, "nanoeCycle": 0, "supplyAirCycle": 0,
    "coolCycle": 0, "selfPutCycle": 0, "bitsCleanCycle": 0, "preHandleCycle": 0,
    "washTime": 45, "rinseTime": 2, "spinTime": 6, "dryTime": 0,
    "preWash": 0, "easyIroning": 0, "nanoe": 0, "spinSpeed": 4, "waterLevel": 1,
    "temperature": 0, "mute": 0, "activeFoam": 1, "cycpump": 1, "agPlus": 0,
    "childLock": 0, "timeDelayTotal": 0, "extraRinse": 0, "dryType": 0,
    "selfPut": 0, "waterLevelSwitch": 1, "runTimeSwitch": 0, "detergent": 1,
    "softener": 1, "detergentLevel": 2, "softenerLevel": 2, "rinseType": 0,
    "programType": 0, "popupStatus": 0, "washType": 0, "customizeName": "", "cpId": 0,
}
_LAUNDRY_SNAPSHOT_MAP = {
    "washCycleOrg": "washCycle", "rinseCycleOrg": "rinseCycle",
    "spinCycleOrg": "spinCycle", "supplyAirCycleStatus": "supplyAirCycle",
}
_FRIDGE_SAFE_KEYS = (
    "PCTempSet", "PCTempCur", "PCTempCurAlarm", "SCS1TempSet", "SCS1TempCur", "SCS1TempCurAlarm",
    "SCS2TempSet", "SCS2TempCur", "SCS2TempCurAlarm", "SCB1TempSet", "SCB1TempCur", "SCB1TempCurAlarm",
    "SCB2TempSet", "SCB2TempCur", "SCB2TempCurAlarm", "FCTempSet", "FCTempCur", "FCTempCurAlarm",
    "quickFreeze", "quickCooling", "vacation", "quickicing", "icingStop", "icingDeice", "eraseOdor",
    "ecoNaviSet", "speed", "RAModeCur", "SAModeCur", "bodyOperating", "iceDetection", "waterLack",
    "silver", "preservation", "nanoe", "freshFrozen", "smartHumi", "autoIcing", "WCModeCur",
    "SCB1ModeCur", "SCB2ModeCur", "SCB1ExtraMode", "SCB2ExtraMode", "PCGate1", "PCGate2", "SCGate",
    "SCB1Gate", "SCB2Gate", "FCGate1", "FCGate2", "ICGate", "gateAlarm", "ecoMode", "bodyOffline",
    "waterFresh", "PCMicroFreeze", "SCS1DryStore", "PCMilkStore",
)
_AC_DUCTED_KEYS = (
    "runMode", "forceRunning", "runStatus", "remoteForbidMode", "remoteMode", "setTemperature",
    "setHumidity", "windSet", "exchangeWindSet", "portraitWindSet", "orientationWindSet",
    "nanoeG", "nanoe", "ecoMode", "muteMode", "filterReset", "powerful", "powerfulMode",
    "thermoMode", "buzzer", "autoRunMode", "unusualPresent", "runForbidden",
    "inhaleTemperature", "outsideTemperature", "insideHumidity", "alarmCode", "nanoeModule",
    "TDWindModule",
)
_AC_SPLIT_KEYS = (
    "buzzer", "runStatus", "setTemperature", "runMode", "windSet", "portraitWindSet",
    "orientationWindSet", "cleanSet", "ervWind", "ervMode", "scene", "cool", "highCool",
    "elecHeat", "lamp", "uvc", "voiceSet", "spaceClean",
)
def _id_wrap(keys: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(("deviceId", "token", "usrId", *keys)))
CHINA_PROTOCOLS: dict[str, ChinaProtocol] = {
    "YUBA_54BA1C": ChinaProtocol(
        subtype="YUBA_54BA1C",
        categories=frozenset({CATEGORY_YUBA}),
        get_url=_u("ADevGetStatusInfoFV54BA1C"),
        set_url=_u("ADevSetStatusInfoFV54BA1C"),
        safe_control_keys=("runningMode", "warmTempset", "windDirectionSet", "windKindSet", "timeSet", "gasCheckSet"),
        control_params={k: 255 for k in _YUBA_BEAN_KEYS[:-1]} | {"DIYnextStepNo": 5},
        default_params={"runM": 255, "lightSet": 255, "timeSet": 255, "warmTempset": 255},
        control_bean_keys=tuple(k for k in _YUBA_BEAN_KEYS if k != "lightSet"),
        signature_keys=("windDirectionSet", "warmTempset", "timeMinuteLeft", "gasCheckSet", "DIYnextStepNo"),
        dev_sub_type_prefixes=("54BA1C", "FV-54BA1C"),
        set_field_name_map={"runM": "runningMode"},
        status_all_field_map={"runningMode": "runM"},
        status_request_id=100, set_request_id=52,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
        referer_template="https://app.psmartcloud.com/ca/cn/0820/54BA1C/index.html?deviceId={device_id}&devType=FV-54BA1C",
        power_field="runM", power_via_run_mode=True, standby_run_mode=32, default_on_run_mode=37,
    ),
    "YUBA": ChinaProtocol(
        subtype="YUBA",
        categories=frozenset({CATEGORY_YUBA}),
        get_url=_u("ADevGetStatusInfoFV54BA1C"),
        set_url=_u("ADevSetStatusInfoFV54BA1C"),
        safe_control_keys=("runningMode", "warmTempset", "windDirectionSet", "windKindSet", "timeSet", "lightSet"),
        control_params={k: 255 for k in _YUBA_BEAN_KEYS if k != "gasCheckSet"} | {"DIYnextStepNo": 2},
        default_params={"runM": 255, "lightSet": 255, "timeSet": 255, "warmTempset": 255},
        control_bean_keys=tuple(k for k in _YUBA_BEAN_KEYS if k != "gasCheckSet"),
        signature_keys=("windDirectionSet", "warmTempset", "timeMinuteLeft", "lightSet", "DIYnextStepNo"),
        dev_sub_type_prefixes=("AIRCLE", "RB20VL1", "FV-RB20VL1"),
        set_field_name_map={"runM": "runningMode"},
        status_all_field_map={"runningMode": "runM"},
        status_request_id=100, set_request_id=52,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
        power_field="runM", power_via_run_mode=True, standby_run_mode=0, default_on_run_mode=38,
    ),
    "VXR110C": ChinaProtocol(
        subtype="VXR110C",
        categories=frozenset({CATEGORY_PURIFIER}),
        get_url=_u("ADevGetStatusInfoVXR110C"),
        set_url=_u("ADevSetStatusInfoVXR110C"),
        safe_control_keys=("runningStatus", "runningMode", "airVolume", "childLock", "nanoe", "led", "dustSensorSensitivity", "gasSensorSensitivity", "humidification"),
        control_params={"runningStatus": 255, "runningMode": 255, "airVolume": 255, "childLock": 255, "nanoe": 255, "led": 255, "dustSensorSensitivity": 255, "gasSensorSensitivity": 255, "humidification": 255},
        signature_keys=("dustSensorSensitivity", "humidification", "gasSensorSensitivity", "pm25Quti"),
        dev_sub_type_prefixes=("VXR110C", "F-VXR110C", "113C8VX", "F-113C8VX"),
        set_field_name_map={"runSta": "runningStatus", "runM": "runningMode", "airVo": "airVolume"},
        status_all_field_map={"runningStatus": "runSta", "runningMode": "runM", "airVolume": "airVo"},
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
    ),
    "PXP60C": ChinaProtocol(
        subtype="PXP60C",
        categories=frozenset({CATEGORY_PURIFIER}),
        get_url=_u("ADevGetStatusInfoPXP60C"),
        set_url=_u("ADevSetStatusInfoPXP60C"),
        safe_control_keys=("runningStatus", "airVolume", "nanoe", "led", "sensorSensitivity"),
        control_params={"runningStatus": 255, "airVolume": 255, "nanoe": 255, "led": 255, "sensorSensitivity": 255},
        signature_keys=("filterTimeLeft", "houseDustCur", "sensorSensitivity"),
        dev_sub_type_prefixes=("PXP60C", "F-PXP60C", "63C8PX", "F-63C8PX"),
        set_field_name_map={"runSta": "runningStatus", "airVo": "airVolume"},
        status_all_field_map={"runningStatus": "runSta", "airVolume": "airVo"},
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
    ),
    "AIR_CLEANER_0830": ChinaProtocol(
        subtype="AIR_CLEANER_0830",
        categories=frozenset({CATEGORY_AIR_CLEANER}),
        get_url=_u("ADevGetStatusNeedsAP"),
        set_url=_u("ADevSetStatusNeedsAP"),
        safe_control_keys=_id_wrap(("runSta", "airVo", "nanoe", "led", "dust", "gas", "sensiTVOC", "childLock", "lcdSwitch", "fliterRemind")),
        control_params={"runSta": 255, "airVo": 255, "nanoe": 255, "led": 255, "dust": 255, "gas": 255, "sensiTVOC": 255, "childLock": 255, "lcdSwitch": 255, "fliterRemind": 255},
        signature_keys=("lcdSwitch", "sensiTVOC", "fliterRemind"),
        dev_sub_type_prefixes=("AIRCLE",),
    ),
    "HUMIDIFIER_0840": ChinaProtocol(
        subtype="HUMIDIFIER_0840",
        categories=frozenset({CATEGORY_HUMIDIFIER}),
        get_url=_u("ADevGetStatusHumi"),
        set_url=_u("ADevSetStatusHumi"),
        safe_control_keys=_id_wrap(("runSta", "runningMode", "windVoSet", "humidSet", "childLock", "uvSterilization", "led")),
        default_params={"runSta": 0, "runningMode": 2, "windVoSet": 1, "humidSet": 6, "childLock": 0, "uvSterilization": 0, "led": 1},
        signature_keys=("uvSterilization", "waterCheck", "humidSet", "windVoSet"),
        dev_sub_type_prefixes=("FE-Z16C", "AIRCLE"),
        status_request_id=1065, set_request_id=2001, sparse_control_payload=True,
    ),
    "AC_SPLIT_0900": ChinaProtocol(
        subtype="AC_SPLIT_0900",
        categories=frozenset({CATEGORY_AC}),
        get_url=_u("ACDevGetStatusInfoAW"),
        set_url=_u("ACDevSetStatusNewProtocol"),
        safe_control_keys=_AC_SPLIT_KEYS,
        signature_keys=("portraitWindSet", "scene", "lampEx", "cleanSetEx"),
        dev_sub_type_prefixes=("AIRCONCOMMON",),
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        merge_current_status_for_control=True,
        power_field="runStatus", power_on_value=48, power_off_value=49,
    ),
    "AC_DUCTED_0900": ChinaProtocol(
        subtype="AC_DUCTED_0900",
        categories=frozenset({CATEGORY_AC}),
        get_url=_u("ACDevGetStatusInfoAW"),
        set_url=_u("ACDevSetStatusInfoAW"),
        safe_control_keys=_AC_DUCTED_KEYS,
        default_params={"runStatus": 0, "runMode": 3, "setTemperature": 52, "windSet": 10, "muteMode": 0},
        signature_keys=("windSet", "inhaleTemperature", "runStatus", "setTemperature"),
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        merge_current_status_for_control=True,
        power_field="runStatus", power_on_value=1, power_off_value=0,
    ),
    "FRIDGE_0100": ChinaProtocol(
        subtype="FRIDGE_0100",
        categories=frozenset({CATEGORY_FRIDGE}),
        get_url=_u("FDevGetStatusInfo"),
        set_url=_u("FDevSetStatusInfo"),
        safe_control_keys=_FRIDGE_SAFE_KEYS,
        signature_keys=("FCTempSet", "PCTempSet", "PCTempCur", "FCTempCur"),
        dev_sub_type_prefixes=("FRIDGE", "NR-"),
        status_request_id=1, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        merge_current_status_for_control=True,
    ),
    "WASHER_0600": ChinaProtocol(
        subtype="WASHER_0600",
        categories=frozenset({CATEGORY_WASHER}),
        get_url=_u("WDevGetStatusInfoBD158"),
        set_url=_u("WDevSetStatusInfoCommon"),
        safe_control_keys=(*_LAUNDRY_COMMON_CTRL.keys(), "startType", "smartCloudProgram"),
        control_params=_LAUNDRY_COMMON_CTRL,
        default_params={"runingStage": 0, "runingStatus": 0},
        signature_keys=("runingStage", "washCycleOrg", "runingStatus", "detergentResidual"),
        status_to_set_snapshot_map=_LAUNDRY_SNAPSHOT_MAP,
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        use_xtoken_header=True, merge_current_status_for_control=True,
        power_field="powerStatus",
    ),
    "DRYER_0610": ChinaProtocol(
        subtype="DRYER_0610",
        categories=frozenset({CATEGORY_DRYER}),
        get_url=_u("WDevGetStatusInfoBD158"),
        set_url=_u("WDevSetStatusInfoCommon"),
        safe_control_keys=(*_LAUNDRY_COMMON_CTRL.keys(), "drySpend", "dryMode", "dryTemp", "dryStyle", "startType", "smartCloudProgram"),
        control_params={
            **_LAUNDRY_COMMON_CTRL, "washModel": 2, "program": 3, "washCycle": 0, "rinseCycle": 0,
            "spinCycle": 0, "dryCycle": 1, "supplyAirCycle": 1, "drySpend": 0, "dryMode": 0,
            "dryTemp": 0, "dryStyle": 1, "washTime": 0, "rinseTime": 0, "spinTime": 0,
            "dryTime": 20, "spinSpeed": 0, "waterLevel": 0, "activeFoam": 0, "cycpump": 0,
            "dryType": 1, "waterLevelSwitch": 0, "detergent": 0, "softener": 0,
        },
        default_params={"runingStage": 0, "runingStatus": 0},
        signature_keys=("runingStage", "runingStatus", "dryStyle", "dryMode"),
        status_to_set_snapshot_map=_LAUNDRY_SNAPSHOT_MAP,
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        use_xtoken_header=True, merge_current_status_for_control=True,
        power_field="powerStatus",
    ),
    "KNOB_0630": ChinaProtocol(
        subtype="KNOB_0630",
        categories=frozenset({CATEGORY_KNOB}),
        get_url=_u("WDevGetKnobStatus"),
        set_url=_u("WDevSetKnobStatus"),
        safe_control_keys=("findStatus",),
        signature_keys=("chargeStatus", "adsorbedStatus", "knobOfflineStatus", "electricity"),
        status_request_id=100, set_request_id=200,
        status_identity_top_level=True, set_identity_top_level=True,
        use_xtoken_header=True, sparse_control_payload=True,
        power_field="findStatus",
    ),
    "CABINET": ChinaProtocol(
        subtype="CABINET",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusMidERV"),
        set_url=_u("ADevSetStatusInfoFloorPlacedERV"),
        safe_control_keys=tuple(_LD5C_CTRL.keys()) + ("nanoe", "airDirection", "PM25AutoSensitivity", "CO2AutoSensitivity", "panelLockSetting"),
        control_params={
            **_LD5C_CTRL, "nanoe": 255, "airDirection": 255,
            "PM25AutoSensitivity": 255, "CO2AutoSensitivity": 255, "panelLockSetting": 255,
        },
        signature_keys=("airVolume", "oaFilterClCycle", "pPressureMode", "raCO2Cur", "saFilterExTimeLeft", "raPM25Cur", "raCO2Max", "raPM25Max", "windPath"),
        set_field_name_map={**_LD5C_MAP, "windPath": "airDirection", "pPressureMode": "pPressureMode", "HeatM": "heatingMode"},
        status_all_field_map=_ERV_STATUS_MAP,
        set_request_id=2, set_identity_top_level=True, use_xtoken_header=True, uses_status_all=True,
        referer_template="https://app.psmartcloud.com/ca/cn/0800/{dev_type}/index.html?deviceId={device_id}&usrId={usr_id}&SSID={ssid}&devType={dev_type}&deviceName={device_name}",
    ),
    "ERV": ChinaProtocol(
        subtype="ERV",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusMidERV"),
        set_url=_u("ADevSetStatusInfoERV"),
        safe_control_keys=tuple(_LD5C_CTRL.keys()),
        control_params=_LD5C_CTRL,
        signature_keys=("airVolume", "oaFilterClCycle", "pPressureMode", "autoSensitivity", "saFilterExCycle", "saTempCur", "raPM25Cur", "heatingMode"),
        dev_sub_type_prefixes=("ERV",),
        set_field_name_map={**_LD5C_MAP, "pPressureMode": "pPressureMode", "HeatM": "heatingMode"},
        status_all_field_map=_ERV_STATUS_MAP,
        set_request_id=2, set_identity_top_level=True, use_xtoken_header=True, uses_status_all=True,
    ),
    "SMALLERV": ChinaProtocol(
        subtype="SMALLERV",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusSmallERV"),
        set_url=_u("ADevSetStatusSmallERV"),
        safe_control_keys=_id_wrap(_SMALLERV_CTRL.keys()),
        control_params=_SMALLERV_CTRL,
        signature_keys=("oaFilExPM", "filSet"),
        merge_current_status_for_control=True,
    ),
    "MIDERV": ChinaProtocol(
        subtype="MIDERV",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusMidERV"),
        set_url=_u("ADevSetStatusMidERV"),
        safe_control_keys=_id_wrap(_MIDERV_CTRL.keys()),
        control_params=_MIDERV_CTRL,
        signature_keys=("saSet", "HeatM", "preM", "autoSen", "runM", "coldF"),
    ),
    "MIDERV_DEHUMID": ChinaProtocol(
        subtype="MIDERV_DEHUMID",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusMidERV"),
        set_url=_u("ADevSetStatusMidERV"),
        safe_control_keys=_id_wrap(("runSta", "runM")),
        control_params={"runSta": 0, "runM": 54},
        signature_keys=("dehumid", "runM"),
    ),
    "SMALLERVSEC": ChinaProtocol(
        subtype="SMALLERVSEC",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusDCERV"),
        set_url=_u("ADevSetStatusDCERV"),
        safe_control_keys=_id_wrap(_DCERV_CTRL.keys()),
        control_params=_DCERV_CTRL,
        dev_sub_type_prefixes=("SMALLERVSEC",),
        status_request_id=1, set_request_id=1, status_ui_version=4.0,
        merge_current_status_for_control=True,
    ),
    "DCERV": ChinaProtocol(
        subtype="DCERV",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusDCERV"),
        set_url=_u("ADevSetStatusDCERV"),
        safe_control_keys=_id_wrap(_DCERV_CTRL.keys()),
        control_params=_DCERV_CTRL,
        signature_keys=("saPMC", "raCO2C", "raFilExTL", "userExhWind", "raTVC", "pmSen", "saTeC", "coSen", "userSupWind", "tvSen", "oaFilExTL", "preSet", "aircJoi", "saFilExTL"),
        status_request_id=1, set_request_id=1, status_ui_version=4.0,
        merge_current_status_for_control=True,
    ),
    "LD5C_X": ChinaProtocol(
        subtype="LD5C_X",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusInfoLD5CX"),
        set_url=_u("ADevSetStatusInfoLD5C"),
        safe_control_keys=tuple(_LD5C_CTRL.keys()),
        control_params=_LD5C_CTRL,
        signature_keys=("runningStatus", "runningMode", "airVolume", "coldRunningMode"),
        dev_sub_type_prefixes=("LD5C-X", "LD5CX"),
        set_field_name_map=_LD5C_MAP,
        status_all_field_map=_LD5C_STATUS_MAP,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
        aux_get_url=_u("ADevGetStatusMidERV"),
        aux_sensor_keys=frozenset({"oaPMC", "oaHumC", "oaTeC", "raFilExTL"}),
    ),
    "LD5C": ChinaProtocol(
        subtype="LD5C",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusInfoLD5C"),
        set_url=_u("ADevSetStatusInfoLD5C"),
        safe_control_keys=tuple(_LD5C_CTRL.keys()),
        control_params=_LD5C_CTRL,
        signature_keys=("airVo", "runSta", "runM"),
        set_field_name_map=_LD5C_MAP,
        status_all_field_map=_LD5C_STATUS_MAP,
        status_identity_top_level=True, set_identity_top_level=True, use_xtoken_header=True,
        aux_get_url=_u("ADevGetStatusMidERV"),
        aux_sensor_keys=frozenset({"oaPMC", "oaHumC", "oaTeC", "raFilExTL"}),
    ),
    "LD6C": ChinaProtocol(
        subtype="LD6C",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusLD6C"),
        set_url=_u("ADevSetStatusLD6C"),
        safe_control_keys=_id_wrap(_LD6C_CTRL.keys()),
        control_params=_LD6C_CTRL,
        signature_keys=("winP", "linkStatus", "heatM", "raTvC", "raCo2C", "remRunM", "saFilSet", "breathLight", "winDir", "autoAirVo", "humidSet"),
        status_request_id=1, set_request_id=1, status_ui_version=4.0,
        merge_current_status_for_control=True,
    ),
    "NEWDCERV": ChinaProtocol(
        subtype="NEWDCERV",
        categories=ERV_CATEGORIES,
        get_url=_u("ADevGetStatusNewDCERV"),
        set_url=_u("ADevSetStatusNewDCERV"),
        safe_control_keys=_id_wrap(_NEWDCERV_CTRL.keys()),
        control_params=_NEWDCERV_CTRL,
        signature_keys=("returnInFilEx", "pmFstFilCl", "pmFstFilEx", "InLoopFilEx"),
        status_request_id=1, set_request_id=1, status_ui_version=4.0,
        merge_current_status_for_control=True,
    ),
}
CATEGORY_DEFAULT_SUBTYPE: dict[str, str] = {
    CATEGORY_FRIDGE: "FRIDGE_0100",
    CATEGORY_WASHER: "WASHER_0600",
    CATEGORY_DRYER: "DRYER_0610",
    CATEGORY_KNOB: "KNOB_0630",
    CATEGORY_AIR_CLEANER: "AIR_CLEANER_0830",
    CATEGORY_HUMIDIFIER: "HUMIDIFIER_0840",
    CATEGORY_AC: "AC_DUCTED_0900",
}
NON_ERV_PREFIX_MAP: tuple[tuple[str, str, str], ...] = (
    (CATEGORY_YUBA, "FV-54BA1C", "YUBA_54BA1C"),
    (CATEGORY_YUBA, "54BA1C", "YUBA_54BA1C"),
    (CATEGORY_YUBA, "FV-RB20VL1", "YUBA"),
    (CATEGORY_YUBA, "RB20VL1", "YUBA"),
    (CATEGORY_PURIFIER, "F-VXR110C", "VXR110C"),
    (CATEGORY_PURIFIER, "VXR110C", "VXR110C"),
    (CATEGORY_PURIFIER, "F-113C8VX", "VXR110C"),
    (CATEGORY_PURIFIER, "113C8VX", "VXR110C"),
    (CATEGORY_PURIFIER, "F-PXP60C", "PXP60C"),
    (CATEGORY_PURIFIER, "PXP60C", "PXP60C"),
    (CATEGORY_PURIFIER, "F-63C8PX", "PXP60C"),
    (CATEGORY_PURIFIER, "63C8PX", "PXP60C"),
    (CATEGORY_AC, "AIRCONCOMMON", "AC_SPLIT_0900"),
    (CATEGORY_HUMIDIFIER, "FE-Z16C", "HUMIDIFIER_0840"),
)
_ERV_PREFIX_HINTS: tuple[str, ...] = tuple(
    sorted(
        ("CABINET", "ERV", "SMALLERVSEC", "SMALLERV", "MIDERV", "DCERV", "NEWDCERV", "LD5C-X", "LD5CX", "LD5C", "LD6C"),
        key=len,
        reverse=True,
    )
)
_CATEGORY_TO_CLOUD_MODEL: dict[str, str] = {
    CATEGORY_FRIDGE: "panasonic.fridge.cloud",
    CATEGORY_WASHER: "panasonic.washer.cloud",
    CATEGORY_DRYER: "panasonic.dryer.cloud",
    CATEGORY_KNOB: "panasonic.knob.cloud",
    CATEGORY_ERV: "panasonic.erv.cloud",
    CATEGORY_ERV_ALT: "panasonic.erv.cloud",
    CATEGORY_PURIFIER: "panasonic.purifier.cloud",
    CATEGORY_YUBA: "panasonic.yuba.cloud",
    CATEGORY_AIR_CLEANER: "panasonic.purifier.cloud",
    CATEGORY_HUMIDIFIER: "panasonic.humidifier.cloud",
    CATEGORY_AC: "panasonic.ac.cloud",
}
_SUBTYPE_TO_CLOUD_MODEL: dict[str, str] = {
    "FRIDGE_0100": "panasonic.fridge.cloud",
    "WASHER_0600": "panasonic.washer.cloud",
    "DRYER_0610": "panasonic.dryer.cloud",
    "KNOB_0630": "panasonic.knob.cloud",
    "YUBA_54BA1C": "panasonic.yuba.cloud",
    "YUBA": "panasonic.yuba.cloud",
    "VXR110C": "panasonic.purifier.cloud",
    "PXP60C": "panasonic.purifier.cloud",
    "AIR_CLEANER_0830": "panasonic.purifier.cloud",
    "HUMIDIFIER_0840": "panasonic.humidifier.cloud",
    "AC_SPLIT_0900": "panasonic.ac.cloud",
    "AC_DUCTED_0900": "panasonic.ac.cloud",
}
def extract_device_category(device_id: str | None) -> str | None:
    """Extract 4-digit Panasonic China category code from ``<MAC>_<CATEGORY>_<SUFFIX>``."""
    if not device_id:
        return None
    parts = str(device_id).split("_")
    if len(parts) >= 2 and len(parts[1]) == 4 and parts[1].isdigit():
        return parts[1]
    return None
def protocols_for_category(category: str | None) -> list[str]:
    """Return China protocol subtypes belonging to *category*."""
    if not category:
        return list(CHINA_PROTOCOLS)
    return [sub for sub, proto in CHINA_PROTOCOLS.items() if category in proto.categories]
