# ruff: noqa: E402, F401, F811, F821, F822
"""Mainland China Panasonic Smart Cloud (``app.psmartcloud.com``) protocol registry & payload builders.

Pure stdlib module covering all 9 appliance categories (10 category codes, 23 protocol subtypes):
- ``0100`` Refrigerator (``FRIDGE_0100``)
- ``0600`` Washer (``WASHER_0600``), ``0610`` Dryer (``DRYER_0610``), ``0630`` Knob (``KNOB_0630``)
- ``0800`` / ``0850`` ERV ventilation (``CABINET``, ``ERV``, ``SMALLERV``, ``MIDERV``, ``MIDERV_DEHUMID``,
  ``SMALLERVSEC``, ``DCERV``, ``LD5C_X``, ``LD5C``, ``LD6C``, ``NEWDCERV``)
- ``0810`` / ``0830`` Air purifiers (``VXR110C``, ``PXP60C``, ``AIR_CLEANER_0830``)
- ``0820`` Bathroom heater / Yuba (``YUBA_54BA1C``, ``YUBA``)
- ``0840`` Humidifier (``HUMIDIFIER_0840``)
- ``0900`` Air conditioners (``AC_SPLIT_0900``, ``AC_DUCTED_0900``)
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


from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
_load_split_part('_china_protocols_part_1', globals())


def _match_erv_hint(raw: str) -> str | None:
    upper = str(raw or "").upper()
    if upper.startswith(("LD5C-X", "LD5CX")):
        return "LD5C_X"
    for hint in _ERV_PREFIX_HINTS:
        if upper.startswith(hint):
            return "LD5C_X" if hint in ("LD5C-X", "LD5CX") else hint
    return None


def _match_signature_in_bucket(
    info: Mapping[str, Any],
    allowed: set[str] | None,
) -> str | None:
    candidates: list[Mapping[str, Any]] = [info]
    status_all = info.get("statusAll")
    if isinstance(status_all, Mapping):
        candidates.append(status_all)
    sub_type_id = str(info.get("devSubTypeId") or "").strip().upper()

    best_subtype: str | None = None
    best_score = 0
    for subtype, proto in CHINA_PROTOCOLS.items():
        if allowed is not None and subtype not in allowed:
            continue
        if not proto.signature_keys:
            continue
        if proto.dev_sub_type_prefixes and not any(sub_type_id.startswith(p) for p in proto.dev_sub_type_prefixes):
            continue
        score = max(sum(1 for k in proto.signature_keys if k in cand) for cand in candidates)
        if score > best_score:
            best_score = score
            best_subtype = subtype
    return best_subtype if best_score >= 2 else None


def detect_device_subtype(device_id: str, info: Mapping[str, Any] | None = None) -> str:
    """Three-tier subtype inference matching Panasonic Smart China protocol rules."""
    category = extract_device_category(device_id)
    if category is not None and category not in SUPPORTED_DEVICE_CATEGORIES:
        return DEVICE_SUBTYPE_UNSUPPORTED

    allowed = set(protocols_for_category(category)) if category else None
    sub_type_id = str((info or {}).get("devSubTypeId") or "").strip().upper()

    if category is not None and category not in ERV_CATEGORIES and sub_type_id:
        for cat, prefix, subtype in NON_ERV_PREFIX_MAP:
            if cat == category and sub_type_id.startswith(prefix):
                return subtype

    if (category is None or category in ERV_CATEGORIES) and sub_type_id:
        erv_hint = _match_erv_hint(sub_type_id)
        if erv_hint:
            return erv_hint

    if info:
        sig = _match_signature_in_bucket(info, allowed)
        if sig:
            return sig

    if category is None or category in ERV_CATEGORIES:
        id_hint = _match_erv_hint(device_id)
        if id_hint:
            return id_hint

    if category in CATEGORY_DEFAULT_SUBTYPE:
        default_sub = CATEGORY_DEFAULT_SUBTYPE[category]
        prefixes = CHINA_PROTOCOLS[default_sub].dev_sub_type_prefixes
        if not prefixes or not sub_type_id or any(sub_type_id.startswith(p) for p in prefixes):
            return default_sub

    return DEVICE_SUBTYPE_AUTO


def resolve_protocol(device_id: str, subtype: str | None = None, info: Mapping[str, Any] | None = None) -> ChinaProtocol:
    """Return concrete :class:`ChinaProtocol` for *device_id* / *subtype*."""
    cand = (subtype or "").strip()
    if cand in CHINA_PROTOCOLS:
        return CHINA_PROTOCOLS[cand]
    inferred = detect_device_subtype(device_id, info)
    if inferred in CHINA_PROTOCOLS:
        return CHINA_PROTOCOLS[inferred]
    cat = extract_device_category(device_id)
    bucket = protocols_for_category(cat)
    if bucket:
        return CHINA_PROTOCOLS[bucket[0]]
    return CHINA_PROTOCOLS["SMALLERV"]


def model_for_china_subtype(subtype: str, category: str | None = None) -> str:
    """Return canonical UniHome ``panasonic.*.cloud`` model string."""
    if subtype in _SUBTYPE_TO_CLOUD_MODEL:
        return _SUBTYPE_TO_CLOUD_MODEL[subtype]
    if subtype in CHINA_PROTOCOLS and CHINA_PROTOCOLS[subtype].categories & ERV_CATEGORIES:
        return "panasonic.erv.cloud"
    if category in _CATEGORY_TO_CLOUD_MODEL:
        return _CATEGORY_TO_CLOUD_MODEL[category]
    return "panasonic.erv.cloud"


def filter_invalid_sentinels(
    raw: Mapping[str, Any],
    invalid_values: frozenset[int] = _INVALID_SENTINELS,
) -> dict[str, Any]:
    """Replace Panasonic sentinel placeholder ints (127/255/65535) with ``None`` in telemetry."""
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if isinstance(v, int) and not isinstance(v, bool) and v in invalid_values:
            out[k] = None
        else:
            out[k] = v
    return out


def build_status_request(
    protocol: ChinaProtocol,
    *,
    usr_id: str,
    device_id: str,
    token: str,
) -> dict[str, Any]:
    """Build JSON body for status POST endpoint."""
    if protocol.status_identity_top_level:
        body: dict[str, Any] = {
            "id": protocol.status_request_id,
            "usrId": usr_id,
            "deviceId": device_id,
            "token": token,
        }
    else:
        body = {
            "id": protocol.status_request_id,
            "params": {
                "token": token,
                "deviceId": device_id,
                "usrId": usr_id,
            },
        }
    if protocol.status_ui_version is not None:
        body["uiVersion"] = protocol.status_ui_version
    return body


def build_control_request(
    protocol: ChinaProtocol,
    *,
    usr_id: str,
    device_id: str,
    token: str,
    changes: Mapping[str, Any],
    current_state: Mapping[str, Any] | None = None,
    command_cache: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build SET JSON request body and applied internal change dict."""
    wire_changes = {
        protocol.set_field_name_map.get(k, k): v
        for k, v in changes.items()
    }
    safe_set = frozenset(protocol.safe_control_keys)
    allowed_wire = {k: v for k, v in wire_changes.items() if k in safe_set}
    if not allowed_wire:
        raise ValueError(f"no writable control fields in {sorted(wire_changes)}")

    if protocol.sparse_control_payload:
        params: dict[str, Any] = dict(allowed_wire)
        if not protocol.set_identity_top_level:
            params["deviceId"] = device_id
            params["token"] = token
            params["usrId"] = usr_id
        params = {
            k: v
            for k, v in params.items()
            if k in safe_set or k in ("deviceId", "token", "usrId")
        }
    else:
        cur: dict[str, Any] = dict(protocol.control_params)
        if protocol.merge_current_status_for_control:
            merged = dict(current_state or {})
            for k, v in merged.items():
                if v is not None:
                    cur[k] = v
            for src, dst in protocol.status_to_set_snapshot_map.items():
                if src in merged and merged[src] is not None:
                    cur[dst] = merged[src]
            for k, v in (command_cache or {}).items():
                if v is not None:
                    cur[k] = v
        cur.update(allowed_wire)
        if not protocol.set_identity_top_level:
            cur["deviceId"] = device_id
            cur["token"] = token
            cur["usrId"] = usr_id
        bean_keys = protocol.effective_bean_keys
        params = {k: cur[k] for k in bean_keys if k in cur}

    if protocol.set_identity_top_level:
        body: dict[str, Any] = {
            "id": protocol.set_request_id,
            "usrId": usr_id,
            "deviceId": device_id,
            "token": token,
            "params": params,
        }
    else:
        body = {
            "id": protocol.set_request_id,
            "params": params,
        }

    applied_internal = {
        k: v
        for k, v in changes.items()
        if protocol.set_field_name_map.get(k, k) in safe_set
    }
    return body, applied_internal
