"""User-pinned Home Assistant existing entity cards for the UniHome Devices panel (Issue #112)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

HA_ENTITY_DID_PREFIX = "ha_ent:"
MAX_HA_ENTITY_CARDS = 128

SUPPORTED_HA_ENTITY_DOMAINS = frozenset({
    "cover",
    "switch",
    "light",
    "fan",
    "climate",
    "water_heater",
    "lock",
    "button",
    "vacuum",
    "humidifier",
    "media_player",
    "valve",
    "sensor",
    "binary_sensor",
    "number",
    "select",
    "input_boolean",
    "input_button",
})

_ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")

_DOMAIN_LABEL_ZH = {
    "cover": "门控 / 窗帘",
    "switch": "开关",
    "light": "灯光",
    "fan": "风扇",
    "climate": "空调 / 温控",
    "water_heater": "热水器",
    "lock": "门锁",
    "button": "按钮",
    "vacuum": "扫地机",
    "humidifier": "加湿 / 除湿",
    "media_player": "媒体播放",
    "valve": "阀门",
    "sensor": "传感器",
    "binary_sensor": "二元传感器",
    "number": "数值调节",
    "select": "选项切换",
    "input_boolean": "虚拟开关",
    "input_button": "虚拟按钮",
}


def normalize_ha_entity_id(raw: Any) -> str:
    """Return lowercase ``domain.object_id`` when valid and supported, else ``""``."""
    eid = str(raw or "").strip().lower()
    if eid.startswith(HA_ENTITY_DID_PREFIX):
        eid = eid[len(HA_ENTITY_DID_PREFIX) :].strip()
    if not eid or len(eid) > 128 or not _ENTITY_ID_RE.match(eid):
        return ""
    domain = eid.partition(".")[0]
    if domain not in SUPPORTED_HA_ENTITY_DOMAINS:
        return ""
    return eid


def normalize_ha_entity_cards(raw: Any) -> dict[str, dict[str, Any]]:
    """Normalize stored ``options['ha_entity_cards']`` mapping deterministically."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for raw_eid, cfg in raw.items():
        if len(out) >= MAX_HA_ENTITY_CARDS:
            break
        eid = normalize_ha_entity_id(
            cfg.get("entity_id") if isinstance(cfg, Mapping) and cfg.get("entity_id") else raw_eid
        )
        if not eid:
            continue
        item = cfg if isinstance(cfg, Mapping) else {}
        name = str(item.get("name") or "").strip()[:128]
        room = str(item.get("room") or "").strip()[:64]
        home = str(item.get("home") or "").strip()[:64]
        out[eid] = {
            "entity_id": eid,
            "name": name,
            "room": room,
            "home": home,
        }
    return out


def _resolve_entity_room(hass: Any, entity_id: str, cfg_room: str) -> str:
    if cfg_room:
        return cfg_room
    if hass is None:
        return ""
    try:
        from homeassistant.helpers import (
            area_registry as ar,
            device_registry as dr,
            entity_registry as er,
        )

        ent_reg = er.async_get(hass)
        area_reg = ar.async_get(hass)
        dev_reg = dr.async_get(hass)
        ent_entry = ent_reg.async_get(entity_id) if ent_reg is not None else None
        area_id = getattr(ent_entry, "area_id", None) if ent_entry is not None else None
        if not area_id and ent_entry is not None and dev_reg is not None:
            dev_id = getattr(ent_entry, "device_id", None)
            if dev_id:
                dev_entry = dev_reg.async_get(dev_id)
                area_id = getattr(dev_entry, "area_id", None) if dev_entry is not None else None
        if area_id and area_reg is not None:
            area = area_reg.async_get_area(area_id)
            name = getattr(area, "name", None) if area is not None else None
            if name:
                return str(name).strip()
    except Exception:
        return ""
    return ""


def _is_entity_disabled(hass: Any, entity_id: str) -> bool:
    if not entity_id:
        return False
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        ent_entry = ent_reg.async_get(entity_id) if ent_reg is not None else None
        return ent_entry is not None and getattr(ent_entry, "disabled_by", None) is not None
    except Exception:
        return False


def _card_category(domain: str) -> str:
    if domain in ("input_boolean", "valve"):
        return "switch"
    if domain == "input_button":
        return "button"
    return domain


def build_ha_entity_card_row(
    hass: Any,
    entity_id: str,
    cfg: Mapping[str, Any] | None = None,
    *,
    lang: str = "zh",
) -> dict[str, Any]:
    """Build a UniHome panel device row backed directly by an existing HA entity."""
    eid = normalize_ha_entity_id(entity_id)
    if not eid:
        raise ValueError(f"unsupported HA entity_id: {entity_id!r}")
    domain, _, obj_id = eid.partition(".")
    card_category = _card_category(domain)
    item = cfg if isinstance(cfg, Mapping) else {}
    cfg_name = str(item.get("name") or "").strip()[:128]
    cfg_room = str(item.get("room") or "").strip()[:64]
    cfg_home = str(item.get("home") or "").strip()[:64]

    states = getattr(hass, "states", None)
    st = states.get(eid) if states is not None and callable(getattr(states, "get", None)) else None
    raw_attrs = getattr(st, "attributes", None)
    attrs = dict(raw_attrs) if isinstance(raw_attrs, Mapping) else {}
    state_val = str(getattr(st, "state", "") or "").strip().lower() if st is not None else ""
    online = st is not None and state_val != "unavailable"

    friendly = str(attrs.get("friendly_name") or "").strip()
    display_name = cfg_name or friendly or eid
    room = _resolve_entity_room(hass, eid, cfg_room)
    is_zh = str(lang or "").lower().startswith("zh")
    type_label = _DOMAIN_LABEL_ZH.get(domain, domain) if is_zh else domain

    return {
        "did": f"{HA_ENTITY_DID_PREFIX}{eid}",
        "name": display_name,
        "model": f"ha.{domain}",
        "model_name": type_label,
        "protocol": "ha_entity",
        "type": card_category,
        "category": card_category,
        "room": room,
        "home": cfg_home,
        "online": online,
        "excluded": False,
        "external": True,
        "ha_entity_card": True,
        "ha_entity_id": eid,
        "path": "ha_entity",
        "paths": [
            {
                "name": "ha_entity",
                "kind": "local",
                "available": online,
                "p50_ms": None,
                "history": [],
            }
        ],
        "p50_ms": None,
        "p95_ms": None,
        "pinned": None,
        "fallbacks": [],
        "circuit": "closed",
        "entities": [
            {
                "entity_id": eid,
                "platform": domain,
                "domain": domain,
                "key": obj_id,
                "name": display_name,
                "primary": True,
                "device_class": attrs.get("device_class"),
                "unit": attrs.get("unit_of_measurement"),
                "assumed_state": bool(attrs.get("assumed_state")),
                "entity_category": None,
                "disabled": _is_entity_disabled(hass, eid),
            }
        ],
    }


def collect_panel_device_rows(
    hass: Any,
    raw_cards: Any,
    *,
    existing_entity_ids: Iterable[str] = (),
    lang: str = "zh",
) -> list[dict[str, Any]]:
    """Return panel rows for configured HA entity cards not already represented by UniHome."""
    cards = normalize_ha_entity_cards(raw_cards)
    if not cards:
        return []
    existing = {str(e or "").strip().lower() for e in existing_entity_ids if e}
    rows: list[dict[str, Any]] = []
    for eid, cfg in cards.items():
        if eid in existing:
            continue
        rows.append(build_ha_entity_card_row(hass, eid, cfg, lang=lang))
    return rows
