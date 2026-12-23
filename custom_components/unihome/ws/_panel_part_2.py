from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'panel' == '__init__' else _il.import_module('.panel', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

@make_ws_cmd("unihome/customizes_get", pass_rt=True)
async def ws_customizes_get(hass: HomeAssistant, connection: Any, msg: dict, rt: Any) -> None:
    """Return shipped/market model catalogs, loaded models with spec links, and user rules."""
    from unihome.core.customizes.catalog import market_catalog_summary
    from unihome.core.customizes.store import get_user_customizes, load_customizes, shipped_summary
    from unihome.core.spec import spec_page_url

    opt_user = dict(rt.option("customizes") or {})

    def _load() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], Any]:
        u = get_user_customizes() or opt_user
        return shipped_summary(), market_catalog_summary(), u, load_customizes(u)

    try:
        summary, market, user, cz = await _run_blocking(hass, _load)
    except Exception as e:
        _fail(connection, msg, e)
        return
    shipped_models = set(summary["models"])
    user_prefixes = {k.partition(":")[0] for k in user}
    loaded_models = [
        {
            "model": model,
            "name": meta["name"],
            "count": meta["count"],
            "spec_url": (
                spec_page_url(model, meta["urn"])
                or f"https://home.miot-spec.com/spec/{model}"
            ),
            "has_shipped": model in shipped_models or cz.has_model(model),
            "has_user": model in user or model in user_prefixes,
            "effective": cz.model_options(model),
        }
        for model, meta in sorted(_device_model_counts(rt).items())
    ]
    connection.send_result(msg["id"], {
        "shipped": summary,
        "market": market,
        "user": user,
        "loaded_models": loaded_models,
    })
