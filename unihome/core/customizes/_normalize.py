"""Runtime option normalization helpers shared by customizes loader and importer."""
from __future__ import annotations

from typing import Any

# upstream keys that hold a comma separated list of names
LIST_KEYS = frozenset({
    "sensor_properties",
    "switch_properties",
    "select_properties",
    "number_properties",
    "binary_sensor_properties",
    "button_properties",
    "text_properties",
    "time_properties",
    "scanner_properties",
    "number_select_properties",
    "button_actions",
    "select_actions",
    "text_actions",
    "sensor_attributes",
    "binary_sensor_attributes",
    "select_attributes",
    "exclude_miot_services",
    "exclude_miot_properties",
    "with_properties",
    "configuration_entities",
    "diagnostic_entities",
    "open_texts",
    "close_texts",
    "target_position_props",
    "miio_properties",
})

# upstream typos / alternate spellings -> canonical key
KEY_ALIASES = {
    "slectt_properties": "select_properties",
    "select_action": "select_actions",
    "target_position_properties": "target_position_props",
}


def _split(value: Any) -> list[str]:
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    if isinstance(value, (list, tuple)):
        return [str(p).strip() for p in value if str(p).strip()]
    return []


def _norm_opts(opts: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in opts.items():
        k = KEY_ALIASES.get(k, k)
        if k in LIST_KEYS:
            names = _split(v)
            if k in out:
                names = list(dict.fromkeys([*out[k], *names]))
            out[k] = names
        elif k == "chunk_coordinators" and isinstance(v, list):
            out[k] = [
                {"interval": c.get("interval"), "props": _split(c.get("props"))}
                for c in v
                if isinstance(c, dict)
            ]
        else:
            out[k] = v
    return out
