# ruff: noqa: E402, F401, F811, F821, F822
"""Value converters for the entity kinds that need more than a 1:1 property mapping.

A converter wraps one primary :class:`EntityDesc` (plus its spec) and speaks two directions:

* ``decode(values)``  raw MIoT values ``{(siid, piid): value}`` -> front end state dict
* ``set_*`` / ``turn_*`` / ``open`` ... -> a list of :class:`Write` / :class:`Call` commands

No I/O and no Home Assistant imports, so HA, the daemon and the panel share the same logic
and it is unit testable. Behaviour follows what real devices need (reverse curtains, airers,
AC that must be switched on before the mode is accepted, fans that only have levels, ...).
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
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, ClassVar

from unihome.core.customizes.names import fmt
from unihome.core.entities import ActionRef, EntityDesc, Platform, PropRef
from unihome.core.spec import DeviceSpec, SpecProperty, _norm
from unihome.core.values import safe_bool, safe_float
_load_split_part('_converters_part_1', globals())
_load_split_part('_converters_part_2', globals())


@lru_cache(maxsize=256)
def _media_state_from_text(text: str) -> str | None:
    return _first_pattern(text, _MEDIA_STATES)


class MediaPlayerConverter(Converter):
    __slots__ = ("volume_range", "volume_step")
    platform = Platform.MEDIA_PLAYER

    def __init__(self, ent: EntityDesc, spec: DeviceSpec) -> None:
        super().__init__(ent, spec)
        vol = self.prop("volume")
        self.volume_range = (vol.value_range.min, vol.value_range.max) if vol and vol.value_range else (0, 100)
        self.volume_step = (vol.value_range.step if vol and vol.value_range else None) or 1

    def decode(self, values: Values) -> dict[str, Any]:
        desc = describe(self.prop("playing_state"), self.raw(values, "playing_state"))
        state = _media_state_from_text(desc) if desc else None
        vol = safe_float(self.raw(values, "volume"))
        level = None
        if vol is not None:
            level = round(scale(vol, self.volume_range, (0.0, 1.0)), 4)
        mute = self.raw(values, "mute")
        return {"state": state, "volume_level": level, "is_muted": safe_bool(mute)}

    def set_volume(self, level: float) -> list[Command]:
        level = min(1.0, max(0.0, float(level)))
        raw = scale(level, (0.0, 1.0), self.volume_range)
        raw = clamp_step(raw, self.volume_range[0], self.volume_range[1], self.volume_step)
        return self.write("volume", int(raw) if float(raw).is_integer() else raw)

    def mute(self, muted: bool) -> list[Command]:
        return self.write("mute", bool(muted))

    def play(self) -> list[Command]:
        return self.call("play")

    def pause(self) -> list[Command]:
        return self.call("pause")

    def next_track(self) -> list[Command]:
        return self.call("next")

    def previous_track(self) -> list[Command]:
        return self.call("previous")

    def turn_on(self) -> list[Command]:
        return self.call("power_on")

    def turn_off(self) -> list[Command]:
        return self.call("power_off")


# ------------------------------------------------------------------- humidifier


class HumidifierConverter(Converter):
    """Humidifiers and dehumidifiers, with ``target_humidity_ratio`` for odd scales."""

    __slots__ = ("max_humidity", "min_humidity", "modes", "ratio", "raw_range")
    platform = Platform.HUMIDIFIER

    def __init__(self, ent: EntityDesc, spec: DeviceSpec) -> None:
        super().__init__(ent, spec)
        r = ent.options.get("target_humidity_ratio")
        self.ratio = float(r) if isinstance(r, (int, float)) and r else 1.0
        rng = ent.options.get("humidity_range")
        self.raw_range = (rng[0], rng[1]) if rng else (0, 100)
        self.min_humidity = round(self.raw_range[0] * self.ratio)
        self.max_humidity = round(self.raw_range[1] * self.ratio)
        mode = self.prop("mode")
        self.modes = [i.description for i in mode.value_list] if mode and mode.value_list else []

    def decode(self, values: Values) -> dict[str, Any]:
        tgt = safe_float(self.raw(values, "target_humidity"))
        on = self.raw(values, "on")
        return {
            "is_on": safe_bool(on),
            "target_humidity": round(tgt * self.ratio) if tgt is not None else None,
            "current_humidity": safe_float(self.raw(values, "current_humidity")),
            "mode": describe(self.prop("mode"), self.raw(values, "mode")),
        }

    def set_humidity(self, humidity: int) -> list[Command]:
        humidity = min(self.max_humidity, max(self.min_humidity, humidity))
        raw = round(humidity / self.ratio) if self.ratio else humidity
        prop = self.prop("target_humidity")
        if prop and prop.value_range and prop.value_range.step:
            raw = clamp_step(raw, prop.value_range.min, prop.value_range.max, prop.value_range.step)
        return self.write("target_humidity", int(raw))

    def set_mode(self, mode: str) -> list[Command]:
        val = list_find(self.prop("mode"), mode)
        return self.write("mode", val) if val is not None else []

    def turn_on(self) -> list[Command]:
        return self.write("on", True)

    def turn_off(self) -> list[Command]:
        return self.write("on", False)


# ------------------------------------------------------------------- registry


_CONVERTERS: dict[Platform, type[Converter]] = {
    Platform.CLIMATE: ClimateConverter,
    Platform.FAN: FanConverter,
    Platform.COVER: CoverConverter,
    Platform.VACUUM: VacuumConverter,
    Platform.MEDIA_PLAYER: MediaPlayerConverter,
    Platform.HUMIDIFIER: HumidifierConverter,
}


def converter_for(ent: EntityDesc, spec: DeviceSpec) -> Converter | None:
    """The converter for a primary entity, or ``None`` for platforms that map 1:1."""
    cls = _CONVERTERS.get(ent.platform)
    return cls(ent, spec) if cls and ent.primary else None


# ------------------------------------------------------------------- water purifier


@dataclass(slots=True)
class PurifierSummary:
    status: str | None = None
    fault: str | None = None
    tds_in: float | None = None
    tds_out: float | None = None
    filters: dict[str, float] = field(default_factory=dict)  # filter name -> life percent / hours


def water_purifier_summary(spec: DeviceSpec, values: Values) -> PurifierSummary:
    """Status, fault, TDS in/out and filter life of a water purifier, from raw values."""
    out = PurifierSummary()
    for svc in spec.services.values():
        for p in svc.properties.values():
            v = values.get((p.siid, p.piid))
            if v is None:
                continue
            n = fmt(p.name)
            if svc.name in ("water-purifier", "tds-sensor") or n.startswith("tds") or n in ("status", "fault"):
                if n == "status" and svc.name == "water-purifier":
                    out.status = describe(p, v) or str(v)
                elif n == "fault":
                    out.fault = describe(p, v) or str(v)
                elif n == "tds_in":
                    out.tds_in = safe_float(v)
                elif n == "tds_out":
                    out.tds_out = safe_float(v)
            if (
                (svc.name in ("filter", "filter-life") or "filter" in n)
                and (n.startswith("filter_life") or n.endswith("life_level") or n == "filter_left_time")
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
            ):
                out.filters[f"{svc.name}-{svc.siid}.{n}"] = float(v)
    return out


# ------------------------------------------------------------------- camera basics


@dataclass(slots=True)
class CameraInfo:
    """What a camera / video doorbell spec offers. Streaming is out of scope here."""

    siid: int
    switch: PropRef | None = None            # camera-control.on
    image_rollover: PropRef | None = None
    night_shot: PropRef | None = None
    motion_detection: PropRef | None = None
    wdr_mode: PropRef | None = None
    full_color: PropRef | None = None
    recording_mode: PropRef | None = None
    battery: PropRef | None = None
    actions: dict[str, ActionRef] = field(default_factory=dict)  # e.g. start-p2p, snapshot


_CAMERA_PROPS = {
    "switch": ("on",),
    "image_rollover": ("image-rollover",),
    "night_shot": ("night-shot",),
    "motion_detection": ("motion-detection",),
    "wdr_mode": ("wdr-mode",),
    "full_color": ("glimmer-full-color",),
    "recording_mode": ("recording-mode",),
}


def camera_info(spec: DeviceSpec) -> CameraInfo | None:
    """Basic camera description, or ``None`` when the spec has no camera service."""
    svc = next(iter(spec.services_named("camera-control") or spec.services_named("video-doorbell")), None)
    if svc is None:
        return None
    info = CameraInfo(siid=svc.siid)
    for field_name, names in _CAMERA_PROPS.items():
        for n in names:
            p = svc.prop(n)
            if p is not None:
                setattr(info, field_name, PropRef(p.siid, p.piid))
                break
    for b in spec.services_named("battery"):
        p = b.prop("battery-level")
        if p is not None:
            info.battery = PropRef(p.siid, p.piid)
    for a in svc.actions.values():
        info.actions[a.name] = ActionRef(a.siid, a.aiid)
    return info
