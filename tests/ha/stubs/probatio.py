"""Minimal probatio stub for isolated tests without HA's full runtime wheel."""
from __future__ import annotations

from typing import Any


class Schema:
    def __init__(self, spec: dict[Any, Any]) -> None:
        self.spec = dict(spec)


def to_openapi(schema: Any, custom_serializer: Any = None) -> dict[str, Any]:
    del custom_serializer
    if isinstance(schema, dict):
        return dict(schema)
    spec = getattr(schema, "spec", None)
    if not isinstance(spec, dict):
        return {"type": "object", "properties": {}, "additionalProperties": False}
    props: dict[str, Any] = {}
    for k, v in spec.items():
        name = getattr(k, "schema", k)
        if isinstance(name, str):
            jtype = "integer" if v is int else ("number" if v is float else ("boolean" if v is bool else "string"))
            props[name] = {"type": jtype}
    return {"type": "object", "properties": props, "additionalProperties": False}
