# ruff: noqa: E402, F401, F811, F821, F822
"""Authoritative ecosystem device mapping rules derived from HA Core 2026.12 & Matter 1.4."""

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


from collections.abc import Iterable, Mapping
import re
from typing import TYPE_CHECKING, Any

from unihome.platforms.matter_bridge import EntitySnapshot, map_entity_to_matter

from ..._util import safe_int as _safe_int

if TYPE_CHECKING:
    from .engine import EntityRecord
_load_split_part('_mapping_rules_part_1', globals())
_load_split_part('_mapping_rules_part_2', globals())


def resolve_google_mapping(rec: EntityRecord) -> dict[str, Any]:
    """Resolve Google Assistant / Gemini Home device type, supported traits, and class fixes."""
    dom = rec.domain
    dc = rec.device_class
    attrs = _merged_attrs(rec)
    sf_present = "supported_features" in attrs and attrs.get("supported_features") is not None
    sf = _safe_int(attrs.get("supported_features"), 0)
    supported = dom in _GOOGLE_DOMAIN_TYPES or (dom == "event" and dc == "doorbell")
    unsupported_reason = "" if supported else f"unsupported_google_domain:{dom}"
    gtype = _GOOGLE_DEVICE_CLASS_TYPES.get((dom, dc)) or _GOOGLE_DOMAIN_TYPES.get(dom, "")
    traits: list[str] = []
    device_class_fix = ""

    if dom == "event":
        if dc == "doorbell":
            gtype = "DOORBELL"
            traits = ["ObjectDetection"]
        else:
            supported = False
            unsupported_reason = f"unsupported_google_event_class:{dc or 'none'}"
    elif dom == "sensor":
        if dc not in GOOGLE_SUPPORTED_SENSOR_CLASSES:
            supported = False
            unsupported_reason = f"unsupported_google_sensor_class:{dc or 'none'}"
        elif dc == "temperature":
            traits = ["TemperatureControl"]
        elif dc == "humidity":
            traits = ["HumiditySetting"]
        else:
            traits = ["SensorState"]
    elif dom == "binary_sensor":
        if dc not in GOOGLE_SUPPORTED_BINARY_CLASSES:
            supported = False
            unsupported_reason = f"unsupported_google_binary_class:{dc or 'none'}"
        else:
            if dc in ("door", "window", "opening", "garage_door", "lock"):
                traits.append("OpenClose")
            if dc in ("smoke", "carbon_monoxide", "co", "moisture"):
                traits.append("SensorState")
    elif dom == "switch":
        traits = ["OnOff"]
        if PLUG_HINT_RE.search(_text_blob(rec)):
            gtype = "OUTLET"
            if dc != "outlet":
                device_class_fix = "outlet"
    elif dom == "light":
        traits = ["OnOff"]
        modes = {str(m).lower() for m in (attrs.get("supported_color_modes") or ()) if m is not None}
        if modes - {"onoff"}:
            traits.append("Brightness")
        if modes & {"color_temp", "hs", "rgb", "rgbw", "rgbww", "xy"}:
            traits.append("ColorSetting")
    elif dom == "climate":
        traits = ["OnOff", "TemperatureSetting"]
        if attrs.get("fan_modes"):
            traits.append("FanSpeed")
    elif dom == "fan":
        traits = ["OnOff", "FanSpeed"]
    elif dom == "humidifier":
        traits = ["OnOff", "HumiditySetting", "Modes"]
        if dc != "dehumidifier" and _DEHUMIDIFIER_HINT_RE.search(_text_blob(rec)):
            device_class_fix = "dehumidifier"
    elif dom in ("cover", "valve"):
        traits = ["OpenClose", "StartStop"] if dom == "cover" else ["OpenClose"]
        if dom == "cover" and not dc:
            txt = _text_blob(rec)
            if _CURTAIN_HINT_RE.search(txt):
                device_class_fix = "curtain"
            elif _GARAGE_HINT_RE.search(txt):
                device_class_fix = "garage"
            elif _GATE_HINT_RE.search(txt):
                device_class_fix = "gate"
    elif dom == "water_heater":
        traits = ["OnOff", "TemperatureControl", "Modes"]
    elif dom == "vacuum":
        traits = ["StartStop", "Dock"]
        if sf & 512:  # VacuumEntityFeature.LOCATE
            traits.append("Locator")
    elif dom == "lock":
        traits = ["LockUnlock"]
    elif dom == "alarm_control_panel":
        traits = ["ArmDisArm"]
    elif dom == "camera":
        if sf_present and not (sf & 2):  # CameraEntityFeature.STREAM
            supported = False
            unsupported_reason = "camera_missing_stream_feature"
        else:
            traits = ["CameraStream"]
    elif dom == "media_player":
        traits = ["OnOff", "Volume", "TransportControl", "MediaState"]
        if not dc:
            txt = _text_blob(rec)
            if _SPEAKER_HINT_RE.search(txt):
                device_class_fix = "speaker"
            elif _TV_HINT_RE.search(txt):
                device_class_fix = "tv"
    elif dom in _ACTIVATE_ONLY_DOMAINS:
        traits = ["Scene"]
    elif dom in ("select", "input_select"):
        traits = ["Modes"]

    requires_pin_2fa = dom in ("lock", "alarm_control_panel")
    display = gtype if supported else unsupported_reason
    return {
        "supported": supported,
        "unsupported_reason": unsupported_reason,
        "google_type": gtype,
        "traits": traits,
        "requires_pin_2fa": requires_pin_2fa,
        "display_label": display,
        "device_class_fix": device_class_fix,
        "semantic_profile": resolve_semantic_profile(rec),
    }


def resolve_matter_mapping(rec: EntityRecord) -> dict[str, Any]:
    """Resolve Matter 1.4 device type & clusters via ``unihome.platforms.matter_bridge``."""
    dc = rec.device_class
    attrs = _merged_attrs(rec)
    device_class_fix = ""
    if rec.domain == "switch" and PLUG_HINT_RE.search(_text_blob(rec)) and dc != "outlet":
        device_class_fix = "outlet"
    elif rec.domain == "media_player" and not dc and _TV_HINT_RE.search(_text_blob(rec)):
        device_class_fix = "tv"

    snap = EntitySnapshot.from_mapping({
        "entity_id": rec.entity_id,
        "domain": rec.domain,
        "name": rec.clean_name or rec.name,
        "state": "on",
        "device_class": dc,
        "device_id": rec.device_id,
        "area_id": rec.area_id,
        "attributes": attrs,
    })
    spec = map_entity_to_matter(snap)
    profile = resolve_semantic_profile(rec)
    if spec is None:
        return {
            "supported": False,
            "unsupported_reason": f"unsupported_matter:{rec.domain}:{dc or 'none'}",
            "device_type_hex": "",
            "device_type_name": "",
            "clusters": [],
            "google_trait_hint": "",
            "display_label": f"unsupported_matter:{rec.domain}",
            "device_class_fix": device_class_fix,
            "semantic_profile": profile,
        }
    hex_id = f"0x{spec.device_type:04X}"
    return {
        "supported": True,
        "unsupported_reason": "",
        "device_type_hex": hex_id,
        "device_type_name": spec.device_type_name,
        "clusters": list(spec.clusters),
        "google_trait_hint": spec.google_trait_hint,
        "display_label": f"{hex_id} {spec.device_type_name}",
        "device_class_fix": device_class_fix,
        "semantic_profile": profile,
    }


def resolve_ecosystem_mapping(
    rec: EntityRecord,
    cluster_members: Iterable[EntityRecord],
    target: str,
) -> dict[str, Any]:
    """Dispatch authoritative mapping rule resolution for *target*."""
    tkey = str(target or "homekit").strip().lower()
    if tkey == "google_assistant":
        return resolve_google_mapping(rec)
    if tkey == "matter_bridge":
        return resolve_matter_mapping(rec)
    return resolve_homekit_mapping(rec, cluster_members)


def apply_user_overrides(
    base_eids: Iterable[str],
    records: Mapping[str, EntityRecord],
    overrides: Mapping[str, Any] | None,
) -> tuple[list[str], list[dict[str, str]]]:
    """Merge per-entity user overrides while rejecting unknown or registry-blocked entities."""
    selected = set(base_eids)
    rejected: list[dict[str, str]] = []
    if not isinstance(overrides, Mapping):
        return sorted(selected), rejected
    from .engine import is_blocked_by_registry

    for eid, raw_val in overrides.items():
        seid = str(eid or "").strip()
        if not seid:
            continue
        want = bool(raw_val.get("include") if isinstance(raw_val, Mapping) else raw_val)
        if not want:
            selected.discard(seid)
            continue
        rec = records.get(seid)
        if rec is None:
            rejected.append({"entity_id": seid, "reason": "unknown_entity"})
            continue
        blk = is_blocked_by_registry(rec)
        if blk is not None:
            rejected.append({"entity_id": seid, "reason": blk})
            continue
        selected.add(seid)
    return sorted(selected), rejected
