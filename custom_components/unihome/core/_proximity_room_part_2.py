from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'proximity_room' == '__init__' else _il.import_module('.proximity_room', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def resolve_nearest_ble_mesh_room(rt: Any, info: Any) -> tuple[str, str, str] | None:
    """Infer ``(room_name, home_name, reason)`` for a roomless BLE/BLE Mesh device, else None."""
    if not is_ble_or_mesh_device(info):
        return None
    hass = getattr(rt, "hass", None)
    did = str(getattr(info, "did", "") or "")
    mac = str(getattr(info, "mac", "") or "")
    dev_reg = area_reg = None
    if hass is not None:
        with contextlib.suppress(Exception):
            from homeassistant.helpers import area_registry as ar, device_registry as dr

            dev_reg = dr.async_get(hass)
            area_reg = ar.async_get(hass)

    proxy_scores = _collect_proxy_rssi(rt, mac, did)
    best_remote = max(
        ((k, v) for k, v in proxy_scores.items() if k != "local"),
        key=lambda kv: kv[1],
        default=None,
    )

    proxy_room = ""
    proxy_rssi = -999.0
    proxy_why = ""
    if best_remote is not None:
        best_p, proxy_rssi = best_remote
        proxy_room = _esphome_proxy_room(rt, best_p, dev_reg, area_reg)
        if proxy_room:
            proxy_why = f"proxy:{best_p} ({proxy_rssi:.0f} dBm)"
        else:
            proxy_room = _nearby_device_vote(
                rt,
                target_did=did,
                receiver_key=best_p,
                target_rssi=proxy_rssi,
                dev_reg=dev_reg,
                area_reg=area_reg,
            )
            if proxy_room:
                proxy_why = f"nearby@{best_p} ({proxy_rssi:.0f} dBm)"

    gw_room = ""
    gw_rssi = -999.0
    gw_why = ""
    gw_hit = _best_gateway_receiver(rt, info)
    if gw_hit is not None:
        gw_did, gw_rssi = gw_hit
        gw_info = rt.hub.device(gw_did) if getattr(rt, "hub", None) is not None else None
        gw_room = _device_room_by_did(rt, dev_reg, area_reg, gw_did, gw_info)
        if gw_room:
            gw_why = f"gateway:{gw_did} ({gw_rssi:.0f} dBm)"
        else:
            gw_room = _nearby_device_vote(
                rt,
                target_did=did,
                receiver_key=gw_did,
                target_rssi=gw_rssi,
                dev_reg=dev_reg,
                area_reg=area_reg,
                is_gateway=True,
            )
            if gw_room:
                gw_why = f"siblings@{gw_did}"

    chosen_room = ""
    chosen_why = ""
    if proxy_room and gw_room:
        if proxy_rssi >= gw_rssi:
            chosen_room, chosen_why = proxy_room, proxy_why
        else:
            chosen_room, chosen_why = gw_room, gw_why
    elif proxy_room:
        chosen_room, chosen_why = proxy_room, proxy_why
    elif gw_room:
        chosen_room, chosen_why = gw_room, gw_why
    elif "local" in proxy_scores:
        local_rssi = proxy_scores["local"]
        local_room = _nearby_device_vote(
            rt,
            target_did=did,
            receiver_key="local",
            target_rssi=local_rssi,
            dev_reg=dev_reg,
            area_reg=area_reg,
        )
        if local_room:
            chosen_room, chosen_why = local_room, f"nearby@local ({local_rssi:.0f} dBm)"

    if not chosen_room:
        return None
    extra = getattr(info, "extra", None)
    pref_home = str(extra.get("home") or "").strip() if isinstance(extra, Mapping) else ""
    xm_room, xm_home = canonicalize_xiaomi_room(
        chosen_room, getattr(rt, "account", None), hass, preferred_home=pref_home
    )
    if not xm_room:
        return None
    return (xm_room, xm_home, chosen_why)
