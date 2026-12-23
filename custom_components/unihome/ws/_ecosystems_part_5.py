from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'ecosystems' == '__init__' else _il.import_module('.ecosystems', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@make_ws_cmd("unihome/sgcc_sms_login", {
    vol.Required("phone"): str,
    vol.Required("code"): str,
    vol.Optional("code_key", default=""): str,
    vol.Optional("business_type", default=""): str,
}, pass_rt=True)
async def ws_sgcc_sms_login(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Verify 95598 native App SMS OTP and persist session token."""
    from unihome.platforms.sgcc.client import ApiError

    phone = str(msg["phone"]).strip()
    try:
        res = await rt.sgcc.async_sgcc_sms_login(
            phone,
            str(msg["code"]),
            code_key=str(msg.get("code_key") or ""),
            business_type=str(msg.get("business_type") or ""),
        )
    except ApiError as err:
        connection.send_error(msg["id"], "sgcc_auth_failed", _scrub_err_msg(err))
        return
    except Exception as err:
        _fail(connection, msg, err)
        return
    try:
        stored = dict(rt.option("sgcc") or {})
        stored["provider"] = "sgcc"
        if phone:
            stored["account"] = phone
        update_entry_options(hass, rt.entry, sgcc=stored)
        rt.sgcc.start()
        status = await rt.sgcc.async_status_payload()
    except Exception as err:
        _fail(connection, msg, err)
        return
    connection.send_result(msg["id"], {"ok": True, "sgcc": status, **res})
