# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'converter' == '__init__' else _il.import_module('.converter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

DID_PREFIX = "homeconnect:"
MODEL = "bosch.dishwasher.hc"
URN = "urn:miot-spec-v2:device:dishwasher:0000A034:bsh-hc:1"
VENDOR_TAG = "bsh-hc"
POWER = (2, 1)
OPERATION_STATE = (2, 2)
PROGRAM = (2, 3)
PROGRESS = (2, 4)
REMAINING_TIME = (2, 5)
DOOR_OPEN = (2, 6)
CHILD_LOCK = (2, 7)
SILENCE_ON_DEMAND = (2, 8)
INTENSIV_ZONE = (2, 9)
EXTRA_DRY = (2, 10)
HYGIENE_PLUS = (2, 11)
START_IN_RELATIVE = (2, 12)
PROGRAM_FINISH_TIME = (2, 13)
REMOTE_CONTROL_ACTIVE = (2, 14)
REMOTE_START_ALLOWED = (2, 15)
ACTIVE_PROGRAM = (2, 16)
CONNECTIVITY = (2, 17)
ACT_START_PROGRAM = (2, 1)
ACT_STOP_PROGRAM = (2, 2)
ACT_PAUSE_PROGRAM = (2, 3)
ACT_RESUME_PROGRAM = (2, 4)
_DEFAULT_PROGRAMS: list[dict[str, Any]] = [
    {"value": "Dishcare.Dishwasher.Program.Eco50", "description": "Eco 50"},
    {"value": "Dishcare.Dishwasher.Program.Auto1", "description": "Auto 1"},
    {"value": "Dishcare.Dishwasher.Program.Auto2", "description": "Auto 2"},
    {"value": "Dishcare.Dishwasher.Program.Auto3", "description": "Auto 3"},
    {"value": "Dishcare.Dishwasher.Program.Intensiv70", "description": "Intensive 70"},
    {"value": "Dishcare.Dishwasher.Program.Kurz60", "description": "Express 60"},
    {"value": "Dishcare.Dishwasher.Program.Quick45", "description": "Quick 45"},
    {"value": "Dishcare.Dishwasher.Program.Quick65", "description": "Quick 65"},
    {"value": "Dishcare.Dishwasher.Program.Glas40", "description": "Glass 40"},
    {"value": "Dishcare.Dishwasher.Program.NightWash", "description": "Night Wash"},
    {"value": "Dishcare.Dishwasher.Program.MagicDaily", "description": "Magic Daily"},
    {"value": "Dishcare.Dishwasher.Program.SteamFresh", "description": "Steam Fresh"},
    {"value": "Dishcare.Dishwasher.Program.MaximumCleaning", "description": "Maximum Cleaning"},
    {"value": "Dishcare.Dishwasher.Program.QuickD", "description": "Quick D"},
    {"value": "Dishcare.Dishwasher.Program.MachineCare", "description": "Machine Care"},
    {"value": "Dishcare.Dishwasher.Program.PreRinse", "description": "PreRinse"},
    {"value": "BSH.Common.Program.Favorite.001", "description": "Favorite 001"},
]
_PROG_LABELS: dict[str, str] = {p["value"]: p["description"] for p in _DEFAULT_PROGRAMS}
_ACTIVE_FINISH_STATES: frozenset[str] = frozenset({"run", "delayedstart", "pause", "actionrequired"})
_OP_STATES: list[dict[str, Any]] = [
    {"value": s.lower(), "description": s}
    for s in (
        "Inactive",
        "Ready",
        "DelayedStart",
        "Run",
        "Pause",
        "ActionRequired",
        "Finished",
        "Error",
        "Aborting",
    )
]
def build_spec_doc(
    model: str = MODEL,
    urn: str = URN,
    description: str = "Home Connect Appliance",
    programs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build MIoT-shaped spec doc for Home Connect appliances."""
    progs = programs if programs else list(_DEFAULT_PROGRAMS)
    return {
        "type": urn,
        "description": description,
        "services": [
            {
                "iid": 1,
                "type": f"urn:miot-spec-v2:service:device-information:00007801:{VENDOR_TAG}:1",
                "description": "Device Information",
                "properties": [],
            },
            {
                "iid": 2,
                "type": f"urn:miot-spec-v2:service:dishwasher:000078D2:{VENDOR_TAG}:1",
                "description": "Dishwasher",
                "properties": [
                    spec_prop(1, "on", "00000006", "bool", RW, VENDOR_TAG, description="Power"),
                    spec_prop(
                        2,
                        "status",
                        "00000007",
                        "string",
                        RO,
                        VENDOR_TAG,
                        description="Operation State",
                        **{"value-list": _OP_STATES},
                    ),
                    spec_prop(
                        3,
                        "mode",
                        "00000008",
                        "string",
                        RW,
                        VENDOR_TAG,
                        description="Program",
                        **{"value-list": progs},
                    ),
                    spec_prop(
                        4,
                        "progress",
                        "000000F1",
                        "uint8",
                        RO,
                        VENDOR_TAG,
                        description="Program Progress",
                        unit="percentage",
                        **{"value-range": [0, 100, 1]},
                    ),
                    spec_prop(
                        5,
                        "left-time",
                        "0000003C",
                        "uint16",
                        RO,
                        VENDOR_TAG,
                        description="Remaining Time",
                        unit="minutes",
                        **{"value-range": [0, 1440, 1]},
                    ),
                    spec_prop(
                        6,
                        "door-state",
                        "00000043",
                        "bool",
                        RO,
                        VENDOR_TAG,
                        description="Door Open",
                    ),
                    spec_prop(
                        7,
                        "child-lock",
                        "00000055",
                        "bool",
                        RW,
                        VENDOR_TAG,
                        description="Child Lock",
                    ),
                    spec_prop(
                        8,
                        "silence",
                        "00000056",
                        "bool",
                        RW,
                        VENDOR_TAG,
                        description="Silence On Demand",
                    ),
                    spec_prop(
                        9,
                        "intensiv-zone",
                        "00000057",
                        "bool",
                        RW,
                        VENDOR_TAG,
                        description="Intensiv Zone",
                    ),
                    spec_prop(
                        10,
                        "extra-dry",
                        "00000058",
                        "bool",
                        RW,
                        VENDOR_TAG,
                        description="Extra Dry",
                    ),
                    spec_prop(
                        11,
                        "hygiene-plus",
                        "00000059",
                        "bool",
                        RW,
                        VENDOR_TAG,
                        description="Hygiene Plus",
                    ),
                    spec_prop(
                        12,
                        "start-in-relative",
                        "0000005A",
                        "uint32",
                        RW,
                        VENDOR_TAG,
                        description="Start In Relative",
                        unit="seconds",
                        **{"value-range": [0, 86400, 1]},
                    ),
                    spec_prop(
                        13,
                        "program-finish-time",
                        "0000005B",
                        "string",
                        RO,
                        VENDOR_TAG,
                        description="Program Finish Time",
                    ),
                    spec_prop(
                        14,
                        "remote-control-active",
                        "0000005C",
                        "bool",
                        RO,
                        VENDOR_TAG,
                        description="Remote Control Active",
                    ),
                    spec_prop(
                        15,
                        "remote-start-allowed",
                        "0000005D",
                        "bool",
                        RO,
                        VENDOR_TAG,
                        description="Remote Start Allowed",
                    ),
                    spec_prop(
                        16,
                        "active-program",
                        "0000005E",
                        "string",
                        RO,
                        VENDOR_TAG,
                        description="Active Program",
                    ),
                    spec_prop(
                        17,
                        "connectivity",
                        "0000005F",
                        "bool",
                        RO,
                        VENDOR_TAG,
                        description="Connectivity",
                    ),
                ],
                "actions": [
                    {
                        "iid": 1,
                        "type": f"urn:miot-spec-v2:action:start-wash:00002824:{VENDOR_TAG}:1",
                        "description": "Start Program",
                        "in": [],
                        "out": [],
                    },
                    {
                        "iid": 2,
                        "type": f"urn:miot-spec-v2:action:stop-washing:00002845:{VENDOR_TAG}:1",
                        "description": "Stop Program",
                        "in": [],
                        "out": [],
                    },
                    {
                        "iid": 3,
                        "type": f"urn:miot-spec-v2:action:pause:0000280C:{VENDOR_TAG}:1",
                        "description": "Pause Program",
                        "in": [],
                        "out": [],
                    },
                    {
                        "iid": 4,
                        "type": f"urn:miot-spec-v2:action:resume:0000280D:{VENDOR_TAG}:1",
                        "description": "Resume Program",
                        "in": [],
                        "out": [],
                    },
                ],
            },
        ],
    }
SPEC_DOC: dict[str, Any] = build_spec_doc()
def make_did(ident: str) -> str:
    clean = str(ident or "").strip()
    if clean.startswith(DID_PREFIX):
        return clean
    return f"{DID_PREFIX}{clean}"
def make_model(brand: str = "bosch", appliance_type: str = "dishwasher", vib: str = "") -> str:
    b = (brand or "bosch").strip().lower().replace(" ", "_")
    t = (appliance_type or "dishwasher").strip().lower().replace(" ", "_")
    v = (vib or "hc").strip().lower().replace(" ", "_")
    return f"{b}.{t}.{v}"
def device_info(
    did: str,
    *,
    host: str,
    ha_id: str = "",
    mac: str = "",
    name: str = "",
    brand: str = "Bosch",
    appliance_type: str = "Dishwasher",
    vib: str = "",
    urn: str = URN,
) -> DeviceInfo:
    model = make_model(brand, appliance_type, vib)
    clean_mac = norm_mac_colon(mac)
    compact = norm_mac_compact(mac)
    display_name = str(name or "").strip() or " ".join(p for p in (brand, vib or appliance_type) if p) or did
    return DeviceInfo(
        did=did,
        model=model,
        name=display_name,
        urn=urn,
        mac=clean_mac or None,
        ip=host or None,
        protocol="homeconnect",
        extra={
            "manufacturer": brand.title() if brand.isupper() else brand,
            "ha_id": ha_id,
            "mac": compact,
            "vib": vib,
            "appliance_type": appliance_type,
        },
    )
_ROLE_POWER = 1
_ROLE_OP_STATE = 2
_ROLE_DOOR_STATE = 3
_ROLE_PROGRESS = 4
_ROLE_REMAINING = 5
_ROLE_CHILD_LOCK = 6
_ROLE_SILENCE = 7
_ROLE_ACTIVE_PROG = 8
_ROLE_SELECTED_PROG = 9
_ROLE_INTENSIV_ZONE = 10
_ROLE_EXTRA_DRY = 11
_ROLE_HYGIENE_PLUS = 12
_ROLE_START_IN_RELATIVE = 13
_ROLE_REMOTE_CONTROL_ACTIVE = 14
_ROLE_REMOTE_START_ALLOWED = 15
def _find_uid_by_suffix(by_name: Mapping[str, int], suffix: str) -> int | None:
    low_sfx = suffix.lower()
    for nm, uid in by_name.items():
        if nm.lower().endswith(low_sfx):
            return uid
    return None
def _program_label(raw_prog: str) -> str:
    return _PROG_LABELS.get(raw_prog) or raw_prog.rsplit(".", 1)[-1]
def _compile_enum_lookup(
    values: Any, *, lower: bool = False, bool_on: bool = False
) -> dict[Any, Any] | None:
    if not isinstance(values, Mapping) or not values:
        return None
    out: dict[Any, Any] = {}
    for k, v in values.items():
        mapped: Any
        if bool_on:
            mapped = str(v).strip().lower() in ("on", "true", "2")
        elif lower:
            mapped = str(v).lower()
        else:
            mapped = v
        sk = str(k)
        out[sk] = mapped
        try:
            out[int(sk)] = mapped
        except (TypeError, ValueError):
            pass
    return out
def _build_feature_index_raw(raw_features: Any) -> dict[str, Any]:
    """Build precompiled UID role, command UID, and program lookup tables."""
    by_uid = normalize_features_map(raw_features)
    by_name: dict[str, int] = {}
    uid_roles: dict[int, tuple[int, dict[Any, Any] | None]] = {}
    programs_by_uid: dict[int, str] = {}
    programs_by_name: dict[str, int] = {}

    for uid, meta in by_uid.items():
        nm = str(meta.get("name") or "")
        if not nm:
            continue
        by_name[nm] = uid
        low = nm.lower()
        if meta.get("kind") == "program":
            programs_by_uid[uid] = nm
            programs_by_name[nm] = uid
            programs_by_name[low] = uid
            programs_by_name[nm.rsplit(".", 1)[-1].lower()] = uid
        if nm == "BSH.Common.Setting.PowerState" or low.endswith(".powerstate"):
            uid_roles[uid] = (_ROLE_POWER, _compile_enum_lookup(meta.get("values"), bool_on=True))
        elif nm == "BSH.Common.Status.OperationState" or low.endswith(".operationstate"):
            uid_roles[uid] = (_ROLE_OP_STATE, _compile_enum_lookup(meta.get("values"), lower=True))
        elif nm == "BSH.Common.Status.DoorState" or low.endswith(".doorstate"):
            uid_roles[uid] = (_ROLE_DOOR_STATE, _compile_enum_lookup(meta.get("values"), lower=True))
        elif nm == "BSH.Common.Option.ProgramProgress" or low.endswith(".programprogress"):
            uid_roles[uid] = (_ROLE_PROGRESS, None)
        elif nm == "BSH.Common.Option.RemainingProgramTime" or low.endswith(".remainingprogramtime"):
            uid_roles[uid] = (_ROLE_REMAINING, None)
        elif nm == "BSH.Common.Setting.ChildLock" or low.endswith(".childlock"):
            uid_roles[uid] = (_ROLE_CHILD_LOCK, None)
        elif low.endswith(".silenceondemand"):
            uid_roles[uid] = (_ROLE_SILENCE, None)
        elif nm == "BSH.Common.Root.ActiveProgram" or low.endswith(".activeprogram"):
            uid_roles[uid] = (_ROLE_ACTIVE_PROG, None)
        elif nm == "BSH.Common.Root.SelectedProgram" or low.endswith(".selectedprogram"):
            uid_roles[uid] = (_ROLE_SELECTED_PROG, None)
        elif nm == "Dishcare.Dishwasher.Option.IntensivZone" or low.endswith(".intensivzone"):
            uid_roles[uid] = (_ROLE_INTENSIV_ZONE, None)
        elif nm == "Dishcare.Dishwasher.Option.ExtraDry" or low.endswith(".extradry"):
            uid_roles[uid] = (_ROLE_EXTRA_DRY, None)
        elif nm == "Dishcare.Dishwasher.Option.HygienePlus" or low.endswith(".hygieneplus"):
            uid_roles[uid] = (_ROLE_HYGIENE_PLUS, None)
        elif nm == "BSH.Common.Option.StartInRelative" or low.endswith(".startinrelative"):
            uid_roles[uid] = (_ROLE_START_IN_RELATIVE, None)
        elif nm == "BSH.Common.Status.RemoteControlActive" or low.endswith(".remotecontrolactive"):
            uid_roles[uid] = (_ROLE_REMOTE_CONTROL_ACTIVE, None)
        elif nm == "BSH.Common.Status.RemoteControlStartAllowed" or low.endswith(".remotecontrolstartallowed"):
            uid_roles[uid] = (_ROLE_REMOTE_START_ALLOWED, None)

    def _rev_power(uid: int, want: str) -> int:
        vals = (by_uid.get(uid) or {}).get("values") or {}
        wl = want.lower()
        for k, v in vals.items():
            if str(v).lower() == wl:
                return int(k)
        return 2 if wl == "on" else 1

    power_uid = by_name.get("BSH.Common.Setting.PowerState", 539)
    cmd_uids: dict[str, Any] = {
        "power": (power_uid, _rev_power(power_uid, "On"), _rev_power(power_uid, "Off")),
        "child_lock": by_name.get("BSH.Common.Setting.ChildLock", 524),
        "silence": (
            by_name.get("Dishcare.Dishwasher.Option.SilenceOnDemand")
            or _find_uid_by_suffix(by_name, ".silenceondemand")
            or 5136
        ),
        "intensiv_zone": (
            by_name.get("Dishcare.Dishwasher.Option.IntensivZone")
            or _find_uid_by_suffix(by_name, ".intensivzone")
            or 5121
        ),
        "extra_dry": (
            by_name.get("Dishcare.Dishwasher.Option.ExtraDry")
            or _find_uid_by_suffix(by_name, ".extradry")
            or 5126
        ),
        "hygiene_plus": (
            by_name.get("Dishcare.Dishwasher.Option.HygienePlus")
            or _find_uid_by_suffix(by_name, ".hygieneplus")
            or 5123
        ),
        "start_in_relative": (
            by_name.get("BSH.Common.Option.StartInRelative")
            or _find_uid_by_suffix(by_name, ".startinrelative")
            or 558
        ),
        "stop": (
            by_name.get("BSH.Common.Command.AbortProgram")
            or by_name.get("BSH.Common.Command.StopProgram")
            or 512
        ),
        "pause": by_name.get("BSH.Common.Command.PauseProgram"),
        "resume": by_name.get("BSH.Common.Command.ResumeProgram", 525),
        "default_program": (
            programs_by_name.get("Dishcare.Dishwasher.Program.Eco50")
            or next(iter(programs_by_name.values()), None)
            or 8196
        ),
    }
    return {
        "uid_roles": uid_roles,
        "cmd_uids": cmd_uids,
        "programs_by_uid": programs_by_uid,
        "programs_by_name": programs_by_name,
    }
_DEFAULT_FEATURE_INDEX: dict[str, Any] = _build_feature_index_raw(None)
def build_feature_index(raw_features: Any) -> dict[str, Any]:
    """Build fast precompiled UID role, command UID, and program lookup tables."""
    if not raw_features:
        return _DEFAULT_FEATURE_INDEX
    return _build_feature_index_raw(raw_features)
def _fast_enum_lower(enum_map: dict[Any, Any] | None, raw_val: Any) -> str:
    if enum_map is not None:
        hit = enum_map.get(raw_val)
        if hit is not None:
            return hit
        if isinstance(raw_val, float):
            hit = enum_map.get(int(raw_val))
            if hit is not None:
                return hit
        hit = enum_map.get(str(raw_val))
        if hit is not None:
            return hit
    return str(raw_val).lower()
def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "on", "yes", "present", "confirmed")
    return bool(val)
def _resolve_program(
    val: Any,
    progs_by_uid: Mapping[int, str],
    progs_by_name: Mapping[str, int],
) -> tuple[int | None, str | None]:
    raw = val
    if isinstance(val, Mapping):
        if "program" in val:
            raw = val.get("program")
        elif "value" in val:
            raw = val.get("value")
        else:
            raw = val.get("uid")
    if isinstance(raw, int) and not isinstance(raw, bool):
        if raw == 0:
            return 0, None
        return raw, progs_by_uid.get(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s == "0":
            return 0, None
        if s.isdigit():
            iv = int(s)
            return (0, None) if iv == 0 else (iv, progs_by_uid.get(iv))
        puid = progs_by_name.get(s) or progs_by_name.get(s.lower())
        return puid, (progs_by_uid.get(puid, s) if puid is not None else s)
    return None, None
def _flatten_rows(payload: list[Any]) -> list[Mapping[str, Any]]:
    """Expand top-level UID rows and any nested ``options`` arrays (1 level deep)."""
    rows: list[Mapping[str, Any]] = []
    for row in payload:
        if not isinstance(row, Mapping):
            continue
        rows.append(row)
        nested = row.get("options")
        if isinstance(nested, list):
            for opt in nested:
                if isinstance(opt, Mapping) and "uid" in opt:
                    rows.append(opt)
        val = row.get("value")
        if isinstance(val, Mapping) and isinstance(val.get("options"), list):
            for opt in val["options"]:
                if isinstance(opt, Mapping) and "uid" in opt:
                    rows.append(opt)
    return rows
