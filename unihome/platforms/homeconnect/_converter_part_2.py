# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'converter' == '__init__' else _il.import_module('.converter', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

class HomeConnectConverter:
    """Converter mapping BSH UID updates <-> UniHome PropValue / ActionCall."""

    __slots__ = ("_idx", "_now_fn", "_state")

    name = "homeconnect"

    def __init__(
        self,
        features: Any = None,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._idx = build_feature_index(features)
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._state: dict[str, dict[str, Any]] = {}

    def _dev_state(self, did: str) -> dict[str, Any]:
        return self._state.setdefault(
            did,
            {
                "selected_program_uid": None,
                "op_state": None,
                "remaining_secs": None,
                "options": {},
            },
        )

    def _active_options(self, did: str) -> list[dict[str, Any]]:
        cmd_uids: dict[str, Any] = self._idx["cmd_uids"]
        start_rel_uid = cmd_uids["start_in_relative"]
        opts: dict[int, Any] = self._dev_state(did)["options"]
        out: list[dict[str, Any]] = []
        for uid, val in opts.items():
            if uid == start_rel_uid:
                if isinstance(val, (int, float)) and not isinstance(val, bool) and int(val) > 0:
                    out.append({"uid": int(uid), "value": int(val)})
            elif bool(val):
                out.append({"uid": int(uid), "value": True})
        return out

    def decode(self, payload: Any, *, device: DeviceInfo) -> tuple[list[PropValue], list[Event]]:
        if not isinstance(payload, list):
            return [], []
        uid_roles: dict[int, tuple[int, dict[Any, Any] | None]] = self._idx["uid_roles"]
        progs_by_uid: dict[int, str] = self._idx["programs_by_uid"]
        progs_by_name: dict[str, int] = self._idx["programs_by_name"]
        did = device.did
        st = self._dev_state(did)
        props: list[PropValue] = []
        active_prog_val: str | None = None
        active_prog_inactive = False
        selected_prog_val: str | None = None
        saw_op_or_rem = False

        for row in _flatten_rows(payload):
            if "uid" not in row:
                continue
            try:
                uid = int(row["uid"])
            except (TypeError, ValueError):
                continue
            entry = uid_roles.get(uid)
            if entry is None:
                continue
            role, enum_map = entry
            val = row.get("value")

            if role == _ROLE_POWER:
                on_b: bool | None = None
                if enum_map is not None:
                    on_b = enum_map.get(val)
                    if on_b is None and isinstance(val, float):
                        on_b = enum_map.get(int(val))
                    if on_b is None:
                        on_b = enum_map.get(str(val))
                if on_b is None:
                    if isinstance(val, bool):
                        on_b = val
                    elif isinstance(val, str):
                        on_b = val.strip().lower() in ("on", "true", "2")
                    else:
                        try:
                            on_b = int(val or 0) == 2
                        except (TypeError, ValueError):
                            on_b = False
                props.append(PropValue(PropKey(did, *POWER), on_b, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_OP_STATE:
                op_state = _fast_enum_lower(enum_map, val)
                st["op_state"] = op_state
                saw_op_or_rem = True
                props.append(
                    PropValue(
                        PropKey(did, *OPERATION_STATE),
                        op_state,
                        source=TransportKind.MIIO_LAN,
                    )
                )
            elif role == _ROLE_DOOR_STATE:
                door_val = _fast_enum_lower(enum_map, val)
                props.append(
                    PropValue(
                        PropKey(did, *DOOR_OPEN),
                        door_val in ("closed", "locked"),
                        source=TransportKind.MIIO_LAN,
                    )
                )
            elif role == _ROLE_PROGRESS:
                try:
                    pct = max(0, min(100, round(float(val)))) if val not in (None, "") else 0
                except (TypeError, ValueError):
                    pct = 0
                props.append(PropValue(PropKey(did, *PROGRESS), pct, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_REMAINING:
                try:
                    secs = max(0.0, float(val)) if val not in (None, "") else 0.0
                except (TypeError, ValueError):
                    secs = 0.0
                st["remaining_secs"] = secs
                saw_op_or_rem = True
                mins = max(0, round(secs / 60))
                props.append(PropValue(PropKey(did, *REMAINING_TIME), mins, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_CHILD_LOCK:
                props.append(PropValue(PropKey(did, *CHILD_LOCK), _parse_bool(val), source=TransportKind.MIIO_LAN))
            elif role == _ROLE_SILENCE:
                b = _parse_bool(val)
                st["options"][uid] = b
                props.append(PropValue(PropKey(did, *SILENCE_ON_DEMAND), b, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_INTENSIV_ZONE:
                b = _parse_bool(val)
                st["options"][uid] = b
                props.append(PropValue(PropKey(did, *INTENSIV_ZONE), b, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_EXTRA_DRY:
                b = _parse_bool(val)
                st["options"][uid] = b
                props.append(PropValue(PropKey(did, *EXTRA_DRY), b, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_HYGIENE_PLUS:
                b = _parse_bool(val)
                st["options"][uid] = b
                props.append(PropValue(PropKey(did, *HYGIENE_PLUS), b, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_START_IN_RELATIVE:
                try:
                    delay_secs = max(0, min(86400, round(float(val)))) if val not in (None, "") else 0
                except (TypeError, ValueError):
                    delay_secs = 0
                st["options"][uid] = delay_secs
                props.append(PropValue(PropKey(did, *START_IN_RELATIVE), delay_secs, source=TransportKind.MIIO_LAN))
            elif role == _ROLE_REMOTE_CONTROL_ACTIVE:
                props.append(PropValue(PropKey(did, *REMOTE_CONTROL_ACTIVE), _parse_bool(val), source=TransportKind.MIIO_LAN))
            elif role == _ROLE_REMOTE_START_ALLOWED:
                props.append(PropValue(PropKey(did, *REMOTE_START_ALLOWED), _parse_bool(val), source=TransportKind.MIIO_LAN))
            elif role == _ROLE_ACTIVE_PROG:
                puid, pname = _resolve_program(val, progs_by_uid, progs_by_name)
                if puid == 0:
                    active_prog_inactive = True
                elif pname:
                    active_prog_val = pname
            elif role == _ROLE_SELECTED_PROG:
                puid, pname = _resolve_program(val, progs_by_uid, progs_by_name)
                if puid is not None and puid > 0:
                    st["selected_program_uid"] = puid
                if pname:
                    selected_prog_val = pname

        prog = active_prog_val or selected_prog_val
        if prog:
            props.append(PropValue(PropKey(did, *PROGRAM), prog, source=TransportKind.MIIO_LAN))
        if active_prog_val:
            props.append(
                PropValue(
                    PropKey(did, *ACTIVE_PROGRAM),
                    _program_label(active_prog_val),
                    source=TransportKind.MIIO_LAN,
                )
            )
        elif active_prog_inactive or (saw_op_or_rem and st.get("op_state") in ("inactive", "ready", "finished")):
            props.append(PropValue(PropKey(did, *ACTIVE_PROGRAM), None, source=TransportKind.MIIO_LAN))

        if saw_op_or_rem:
            rem_secs = st.get("remaining_secs")
            op_state = st.get("op_state")
            finish_dt: datetime | None = None
            if rem_secs is not None and rem_secs > 0 and op_state in _ACTIVE_FINISH_STATES:
                finish_dt = self._now_fn() + timedelta(seconds=rem_secs)
            props.append(PropValue(PropKey(did, *PROGRAM_FINISH_TIME), finish_dt, source=TransportKind.MIIO_LAN))

        return props, []

    def encode_set(
        self,
        did: str,
        values: Iterable[PropValue],
        *,
        device: DeviceInfo,
    ) -> list[tuple[str, int, Any]]:
        """Encode ``PropValue`` writes into ``(kind, uid_or_prog, wire_val)`` steps."""
        cmd_uids: dict[str, Any] = self._idx["cmd_uids"]
        progs_by_name: dict[str, int] = self._idx["programs_by_name"]
        dev_did = device.did if device is not None else did
        st = self._dev_state(dev_did)

        out: list[tuple[str, int, Any]] = []
        for pv in values:
            prop = (pv.key.siid, pv.key.piid)
            if prop == POWER:
                p_uid, p_on, p_off = cmd_uids["power"]
                out.append(("value", p_uid, p_on if bool(pv.value) else p_off))
            elif prop == CHILD_LOCK:
                out.append(("value", cmd_uids["child_lock"], bool(pv.value)))
            elif prop == SILENCE_ON_DEMAND:
                b = bool(pv.value)
                uid = cmd_uids["silence"]
                st["options"][uid] = b
                out.append(("value", uid, b))
            elif prop == INTENSIV_ZONE:
                b = bool(pv.value)
                uid = cmd_uids["intensiv_zone"]
                st["options"][uid] = b
                out.append(("value", uid, b))
            elif prop == EXTRA_DRY:
                b = bool(pv.value)
                uid = cmd_uids["extra_dry"]
                st["options"][uid] = b
                out.append(("value", uid, b))
            elif prop == HYGIENE_PLUS:
                b = bool(pv.value)
                uid = cmd_uids["hygiene_plus"]
                st["options"][uid] = b
                out.append(("value", uid, b))
            elif prop == START_IN_RELATIVE:
                try:
                    secs = max(0, min(86400, round(float(pv.value))))
                except (TypeError, ValueError):
                    secs = 0
                uid = cmd_uids["start_in_relative"]
                st["options"][uid] = secs
                out.append(("value", uid, secs))
            elif prop == PROGRAM:
                sval = str(pv.value or "").strip()
                puid = progs_by_name.get(sval) or progs_by_name.get(sval.lower())
                if puid is not None:
                    st["selected_program_uid"] = puid
                    out.append(("select_program", puid, self._active_options(dev_did)))
        return out

    def encode_action(self, call: ActionCall, *, device: DeviceInfo) -> tuple[str, int, Any] | None:
        cmd_uids: dict[str, Any] = self._idx["cmd_uids"]
        act = (call.siid, call.aiid)
        if act == ACT_START_PROGRAM:
            progs_by_name: dict[str, int] = self._idx["programs_by_name"]
            puid = None
            if call.params:
                raw = str(call.params[0])
                puid = progs_by_name.get(raw) or progs_by_name.get(raw.lower())
            if puid is None:
                puid = self._dev_state(device.did).get("selected_program_uid")
            if puid is None:
                puid = cmd_uids["default_program"]
            return ("start_program", int(puid), self._active_options(device.did))
        if act == ACT_STOP_PROGRAM:
            return ("command", cmd_uids["stop"], True)
        if act == ACT_PAUSE_PROGRAM:
            uid = cmd_uids["pause"]
            if uid is None:
                return None
            return ("command", uid, True)
        if act == ACT_RESUME_PROGRAM:
            return ("command", cmd_uids["resume"], True)
        return None
