"""Panel WebSocket commands for the Xiaomi cloud login (QR and OAuth)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant

from .._util import update_entry_options
from ..const import CLOUD_REGIONS, CONF_CENTRAL_CLIENT_ID, CONF_MODE, MODE_CLOUD
from .common import (
    _LOG,
    _activate_cloud_after_login,
    _fail,
    _need_cloud_flow,
    _need_cloud_rt,
    make_ws_cmd,
)


@make_ws_cmd("unihome/cloud_login_start", {
    vol.Optional("method"): vol.In(("qr", "oauth")),
    vol.Optional("region"): vol.In(CLOUD_REGIONS),
})
async def ws_cloud_login_start(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    rt = _need_cloud_rt(hass, connection, msg)
    if rt is None:
        return
    region = msg.get("region") or rt.option("cloud_region") or "cn"
    method = msg.get("method") or "qr"
    if region not in CLOUD_REGIONS or method not in ("qr", "oauth"):
        connection.send_error(msg["id"], "invalid_format", "unknown region or login method")
        return
    try:
        res = await rt.account.async_login_start(region, method)
    except Exception as e:
        if type(e).__name__ == "LoginError":
            _LOG.warning("cloud login start failed: %s", type(e).__name__)
            connection.send_error(msg["id"], "failed", str(e))
            return
        _fail(connection, msg, e, prefix="cloud login failed", log_label="cloud login start")
        return
    rt.pending_region = region if region != (rt.option("cloud_region") or "cn") else None
    if method == "oauth":
        rt.account.on_oauth_webhook_done = lambda: (
            not rt.reload_scheduled and _activate_cloud_after_login(hass, rt)
        )
    connection.send_result(msg["id"], res)


@make_ws_cmd("unihome/cloud_login_poll", {
    vol.Required("flow_id"): str,
})
async def ws_cloud_login_poll(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    found = _need_cloud_flow(hass, connection, msg)
    if found is None:
        return
    rt, flow_id = found
    try:
        res = await rt.account.async_login_poll(flow_id)
    except Exception as e:
        _fail(connection, msg, e, prefix="cloud login failed", log_label="cloud login poll")
        return
    connection.send_result(msg["id"], res)
    if res.get("state") == "done" and not rt.reload_scheduled:
        _activate_cloud_after_login(hass, rt)


@make_ws_cmd("unihome/cloud_oauth_submit", {
    vol.Required("flow_id"): str,
    vol.Required("code_or_url"): str,
    vol.Optional("state"): str,
})
async def ws_cloud_oauth_submit(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Finish an OAuth2 cloud login from a callback URL or authorization code."""
    found = _need_cloud_flow(hass, connection, msg)
    if found is None:
        return
    rt, flow_id = found
    code_or_url = msg.get("code_or_url")
    if not isinstance(code_or_url, str) or not 0 < len(code_or_url.strip()) <= 2048:
        connection.send_error(msg["id"], "invalid_format", "code_or_url is required")
        return
    fn = getattr(rt.account, "async_oauth_submit", None)
    if not callable(fn):
        connection.send_error(msg["id"], "not_supported", "OAuth submit is not available")
        return
    try:
        res = await fn(flow_id, code_or_url, state=str(msg.get("state") or ""))
    except Exception as e:
        _fail(connection, msg, e, prefix="OAuth login failed", log_label="cloud OAuth submit")
        return
    connection.send_result(msg["id"], res)
    if res.get("state") == "done" and not rt.reload_scheduled:
        _activate_cloud_after_login(hass, rt)


@make_ws_cmd("unihome/cloud_xh_accounts", {}, pass_rt=True)
async def ws_cloud_xh_accounts(
    hass: HomeAssistant, connection: Any, msg: dict, _rt: Any
) -> None:
    """List discoverable ``xiaomi_home`` accounts stored on this HA host (secret-free)."""
    from ..core.cloud import mask_user
    from ..migration.import_xh import async_discover_all_from_ha

    items = await async_discover_all_from_ha(hass)
    connection.send_result(
        msg["id"],
        {
            "accounts": [
                {
                    "user_id": item.user_id,
                    "user": mask_user(item.user_id),
                    "region": item.region,
                    "nick_name": item.nick_name,
                    "active": bool(item.active),
                }
                for item in items
            ]
        },
    )


@make_ws_cmd("unihome/cloud_logout", {})
async def ws_cloud_logout(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Sign out of the current Xiaomi cloud account and disable xiaomi_home auto-import."""
    rt = _need_cloud_rt(hass, connection, msg)
    if rt is None:
        return
    await rt.account.async_logout()
    rt.reload_scheduled = True
    if isinstance(getattr(rt, "applied_options", None), dict):
        rt.applied_options["auto_import_xh"] = False
    update_entry_options(hass, rt.entry, auto_import_xh=False)
    from .. import async_locked_reload

    rt.panel_push("cloud", rt.cloud_payload())
    hass.async_create_task(async_locked_reload(hass, rt.entry.entry_id))
    connection.send_result(msg["id"], {"logged_in": False})


@make_ws_cmd("unihome/cloud_import_xh", {
    vol.Required("user_id"): str,
    vol.Required("region"): vol.In(CLOUD_REGIONS),
})
async def ws_cloud_import_xh(hass: HomeAssistant, connection: Any, msg: dict) -> None:
    """Import a chosen ``xiaomi_home`` account and reload the entry."""
    rt = _need_cloud_rt(hass, connection, msg)
    if rt is None:
        return
    uid = str(msg.get("user_id") or "").strip()
    region = str(msg.get("region") or "").strip().lower()
    if not uid or region not in CLOUD_REGIONS:
        connection.send_error(msg["id"], "invalid_format", "valid user_id and region are required")
        return
    ok = await rt.account.async_import_xiaomi_home(user_id=uid, region=region)
    if not ok:
        connection.send_error(msg["id"], "failed", "xiaomi_home account import failed")
        return
    rt.panel_push("cloud", rt.cloud_payload())
    rt.reload_scheduled = True
    entry = rt.entry
    cur_data = dict(getattr(entry, "data", None) or {})
    new_data = {**cur_data, CONF_MODE: MODE_CLOUD}
    cur_opts = dict(getattr(entry, "options", None) or {})
    new_opts = dict(cur_opts)
    new_opts["cloud_region"] = region
    new_opts["auto_import_xh"] = True
    cid = str(getattr(rt.account, "client_id", "") or "")
    if cid:
        new_opts[CONF_CENTRAL_CLIENT_ID] = cid
    transports = cur_opts.get("transports")
    if isinstance(transports, Mapping):
        new_transports = dict(transports)
        changed_t = False
        for k in ("cloud_http", "cloud_mqtt"):
            t_cfg = new_transports.get(k)
            if isinstance(t_cfg, Mapping) and t_cfg.get("enabled") is False:
                new_transports[k] = {**t_cfg, "enabled": None}
                changed_t = True
        if changed_t:
            new_opts["transports"] = new_transports

    from .. import _canonical_stack_options, async_locked_reload

    applied_opts = getattr(rt, "applied_options", None) or {}
    applied_mode = getattr(rt, "applied_mode", cur_data.get(CONF_MODE))
    data_changed = new_data != cur_data
    opts_changed = new_opts != cur_opts
    will_reload = (
        (data_changed or opts_changed)
        and (
            new_data.get(CONF_MODE) != applied_mode
            or _canonical_stack_options(new_opts) != _canonical_stack_options(applied_opts)
        )
    )
    if data_changed or opts_changed:
        upd_kw: dict[str, Any] = {}
        if data_changed:
            upd_kw["data"] = new_data
        if opts_changed:
            upd_kw["options"] = new_opts
        hass.config_entries.async_update_entry(entry, **upd_kw)
    if not will_reload:
        hass.async_create_task(async_locked_reload(hass, entry.entry_id))
    connection.send_result(msg["id"], {"ok": True, "summary": rt.account.summary()})
