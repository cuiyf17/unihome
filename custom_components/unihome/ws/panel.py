# ruff: noqa: E402, F401, F811, F821, F822
"""Panel WebSocket commands: devices, status, logs, settings, path pins, filters, display."""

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
import itertools
import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .._util import accepts_kw as _accepts_kw, run_blocking as _run_blocking
from .._util import update_entry_options
from ..const import LOG_BUFFER, fast_copy
from ..core.redact import scrub
from ..core.settings import (
    SettingsError,
    apply_flat,
    compact_stored_options,
    flat_options,
    hidden_tabs_from_options,
    schema,
)
from .common import MAX_DID, _answer, _fail, make_ws_cmd
_load_split_part('_panel_part_1', globals())
_load_split_part('_panel_part_2', globals())


@make_ws_cmd("unihome/customizes_search", {
    vol.Optional("query", default=""): str,
    vol.Optional("limit", default=60): int,
}, pass_rt=True)
async def ws_customizes_search(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Search across the full bundled MIoT market model catalog and shipped/user rules."""
    from unihome.core.customizes.catalog import search_market_models
    from unihome.core.customizes.store import get_user_customizes, shipped_summary

    query = str(msg.get("query") or "")
    limit = _clamp_int(msg.get("limit", 60), 60, 1, 200)
    opt_user = dict(rt.option("customizes") or {})
    loaded = {
        model: {"count": meta["count"], "name": meta["name"]}
        for model, meta in _device_model_counts(rt).items()
    }

    def _search() -> dict[str, Any]:
        u = get_user_customizes() or opt_user
        user_models = {k.partition(":")[0] for k in u}
        sh = shipped_summary()
        return search_market_models(
            query,
            limit=limit,
            shipped_models=sh["models"],
            user_models=user_models,
            loaded=loaded,
        )

    await _answer(connection, msg, lambda: _run_blocking(hass, _search))


@make_ws_cmd("unihome/customizes_set", {vol.Required("customizes"): dict}, pass_rt=True)
async def ws_customizes_set(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Validate and apply per-model user customizes rules live."""
    raw = msg.get("customizes")
    if not isinstance(raw, dict) or len(raw) > 512:
        connection.send_error(
            msg["id"], "invalid_settings", "customizes must be a mapping (<= 512 entries)"
        )
        return
    clean: dict[str, dict[str, Any]] = {}
    for k, v in raw.items():
        key = str(k).strip()
        if not key or len(key) > 128 or not isinstance(v, dict):
            connection.send_error(
                msg["id"], "invalid_settings", f"invalid customizes rule for {k!r}"
            )
            return
        if v:
            clean[key] = dict(v)
    from unihome.core.customizes.store import get_user_customizes

    cur_customizes = rt.option("customizes") or {}
    if clean == cur_customizes and (get_user_customizes() or {}) == clean:
        rebuilt = 0
    else:
        try:
            rebuilt = await rt.async_apply_customizes(clean)
            update_entry_options(hass, rt.entry, customizes=clean)
        except Exception as e:
            _fail(connection, msg, e)
            return
    connection.send_result(msg["id"], {"ok": True, "user": clean, "rebuilt": rebuilt})


@make_ws_cmd("unihome/device_extended_detail", {
    vol.Optional("did", default=""): str,
    vol.Optional("entity_id", default=""): str,
}, pass_rt=True)
async def ws_device_extended_detail(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Return stripped non-recorded device telemetry (RSSI matrix, proxy route, spec summary)."""
    did = str(msg.get("did") or "").strip()[:MAX_DID]
    entity_id = str(msg.get("entity_id") or "").strip()
    if not did and entity_id:
        mgr = getattr(rt, "manager", None)
        objs = getattr(mgr, "objects", None)
        if isinstance(objs, dict):
            for ent in objs.values():
                if getattr(ent, "entity_id", None) == entity_id:
                    did = str(getattr(ent, "did", "") or "")
                    break

    info = None
    if did:
        hub = getattr(rt, "hub", None)
        dev_fn = getattr(hub, "device", None)
        if callable(dev_fn):
            info = dev_fn(did)
        elif isinstance(hub_devs := getattr(hub, "devices", None), dict):
            info = hub_devs.get(did)
        if info is None:
            stack_devs = getattr(getattr(rt, "stack", None), "devices", None)
            if isinstance(stack_devs, dict):
                info = stack_devs.get(did)
    route: dict[str, Any] = {}
    proxy_rssi: dict[str, Any] = {}
    ble_stats: dict[str, Any] = {}
    ble_tr = None
    stack = getattr(rt, "stack", None)
    if stack is not None and hasattr(stack, "transports"):
        trs = stack.transports() if callable(stack.transports) else stack.transports
        for item in trs:
            if isinstance(item, tuple) and len(item) == 2:
                kind_key, tr = item
            else:
                tr = item
                kind_key = getattr(tr, "kind", None)
            if kind_key == "ble" or getattr(tr, "_rust_engine", None) is not None:
                ble_tr = tr
                break
    if did:
        route_fn = getattr(rt, "route", None)
        if callable(route_fn):
            r = route_fn(did)
            if isinstance(r, dict) and r:
                route = dict(r)
        if not route and stack is not None:
            best_fn = getattr(stack, "route_of", None)
            if callable(best_fn):
                r = best_fn(did)
                if r is not None:
                    route = {"kind": str(getattr(r, "kind", "") or ""), "ok": bool(getattr(r, "connected", False))}

    if ble_tr is not None:
        rust_stats_fn = getattr(ble_tr, "rust_engine_stats", None)
        if callable(rust_stats_fn):
            ble_stats = dict(rust_stats_fn())
        mac = str(getattr(info, "mac", "") or "").strip()
        obs_fn = getattr(ble_tr, "proxy_observations_for", None)
        if mac and callable(obs_fn):
            proxy_rssi = dict(obs_fn(mac))

    spec_summary: dict[str, Any] = {}
    if info is not None:
        spec_summary = {
            "model": str(getattr(info, "model", "") or ""),
            "urn": str(getattr(info, "urn", "") or ""),
            "protocol": str(getattr(info, "protocol", "") or ""),
        }

    connection.send_result(msg["id"], {
        "ok": True,
        "did": did,
        "entity_id": entity_id,
        "route": route,
        "proxy_rssi": proxy_rssi,
        "ble_engine": ble_stats,
        "spec_summary": spec_summary,
    })


@make_ws_cmd("unihome/ha_entity_card_save", {
    vol.Required("entity_id"): str,
    vol.Optional("name"): vol.Any(None, str),
    vol.Optional("room"): vol.Any(None, str),
    vol.Optional("home"): vol.Any(None, str),
}, pass_rt=True)
def ws_ha_entity_card_save(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Pin an existing Home Assistant entity onto the UniHome Devices panel (Issue #112)."""
    from ..core.ha_entity_cards import (
        HA_ENTITY_DID_PREFIX,
        MAX_HA_ENTITY_CARDS,
        build_ha_entity_card_row,
        normalize_ha_entity_cards,
        normalize_ha_entity_id,
    )

    eid = normalize_ha_entity_id(msg.get("entity_id"))
    if not eid:
        connection.send_error(msg["id"], "invalid_format", "invalid or unsupported HA entity_id")
        return

    mgr = getattr(rt, "manager", None)
    objs = getattr(mgr, "objects", None)
    if isinstance(objs, Mapping):
        for ent in objs.values():
            if str(getattr(ent, "entity_id", "") or "").strip().lower() == eid:
                connection.send_error(msg["id"], "invalid_format", "entity already managed natively by UniHome")
                return

    cur = normalize_ha_entity_cards(rt.option("ha_entity_cards"))
    if eid not in cur and len(cur) >= MAX_HA_ENTITY_CARDS:
        connection.send_error(msg["id"], "invalid_format", f"at most {MAX_HA_ENTITY_CARDS} HA entity cards supported")
        return

    prev = cur.get(eid) or {}
    name = (
        str(msg.get("name") or "").strip()[:128]
        if "name" in msg
        else str(prev.get("name") or "").strip()[:128]
    )
    room = (
        str(msg.get("room") or "").strip()[:64]
        if "room" in msg
        else str(prev.get("room") or "").strip()[:64]
    )
    home = (
        str(msg.get("home") or "").strip()[:64]
        if "home" in msg
        else str(prev.get("home") or "").strip()[:64]
    )

    nxt = dict(cur)
    nxt[eid] = {"entity_id": eid, "name": name, "room": room, "home": home}
    norm_next = normalize_ha_entity_cards(nxt)
    if eid not in norm_next:
        connection.send_error(msg["id"], "invalid_format", "failed to save HA entity card")
        return

    if isinstance(getattr(rt, "applied_options", None), dict):
        rt.applied_options["ha_entity_cards"] = fast_copy(norm_next)
    update_entry_options(hass, rt.entry, ha_entity_cards=norm_next)

    did = f"{HA_ENTITY_DID_PREFIX}{eid}"
    row = build_ha_entity_card_row(hass, eid, norm_next[eid], lang=str(getattr(rt, "language", "zh") or "zh"))
    if isinstance(getattr(rt, "_bridged_ha_cache", None), dict):
        rt._bridged_ha_cache[did] = row
    bump_fn = getattr(rt, "bump_devices_rev", None)
    base_rev, rev = bump_fn() if callable(bump_fn) else (0, 0)
    push_fn = getattr(rt, "panel_push", None)
    if callable(push_fn) and getattr(rt, "_panel_subs", None):
        push_fn("devices_delta", {"items": [row], "base_rev": base_rev, "rev": rev})
    connection.send_result(
        msg["id"],
        {
            "ok": True,
            "did": did,
            "card": norm_next[eid],
            "device": row,
            **({"base_rev": base_rev, "rev": rev} if rev else {}),
        },
    )


@make_ws_cmd("unihome/ha_entity_card_delete", {
    vol.Required("entity_id"): str,
}, pass_rt=True)
def ws_ha_entity_card_delete(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Remove a user-pinned HA entity card from the UniHome panel without altering HA state/registry."""
    from ..core.ha_entity_cards import HA_ENTITY_DID_PREFIX, normalize_ha_entity_cards

    raw = str(msg.get("entity_id") or "").strip().lower()
    if raw.startswith(HA_ENTITY_DID_PREFIX):
        raw = raw[len(HA_ENTITY_DID_PREFIX) :].strip()
    if not raw:
        connection.send_error(msg["id"], "invalid_format", "invalid entity_id")
        return
    cur = normalize_ha_entity_cards(rt.option("ha_entity_cards"))
    if raw not in cur:
        connection.send_error(msg["id"], "not_found", "unknown HA entity card")
        return
    nxt = {k: v for k, v in cur.items() if k != raw}
    if isinstance(getattr(rt, "applied_options", None), dict):
        rt.applied_options["ha_entity_cards"] = fast_copy(nxt)
    update_entry_options(hass, rt.entry, ha_entity_cards=nxt)
    did = f"{HA_ENTITY_DID_PREFIX}{raw}"
    if isinstance(getattr(rt, "_bridged_ha_cache", None), dict):
        rt._bridged_ha_cache.pop(did, None)
    bump_fn = getattr(rt, "bump_devices_rev", None)
    base_rev, rev = bump_fn() if callable(bump_fn) else (0, 0)
    push_fn = getattr(rt, "panel_push", None)
    if callable(push_fn) and getattr(rt, "_panel_subs", None):
        push_fn(
            "devices_delta",
            {"items": [{"did": did, "removed": True}], "base_rev": base_rev, "rev": rev},
        )
    connection.send_result(msg["id"], {"ok": True, "deleted": raw})
