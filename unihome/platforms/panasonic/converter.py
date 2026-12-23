# ruff: noqa: E402, F401, F811, F821, F822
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
import math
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
_load_split_part('_converter_part_1', globals())
_load_split_part('_converter_part_2', globals())


CONVERTERS: dict[str, PanasonicConverter] = {
    m: PanasonicConverter(m) for m, _, _, _ in ALL_PANASONIC_MODELS
}
