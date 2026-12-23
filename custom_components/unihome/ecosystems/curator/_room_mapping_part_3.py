from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'room_mapping' == '__init__' else _il.import_module('.room_mapping', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

async def async_delete_ha_area(
    hass: Any,
    store: Any,
    area_id: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Delete an empty HA area (unless *force* is True) and prune its curator row."""
    aid = str(area_id or "").strip()
    if not aid:
        raise ValueError("area_id is required")
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

    area_reg = ar.async_get(hass)
    if area_reg.async_get_area(aid) is None:
        raise ValueError(f"Unknown area_id: {aid}")
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    if not force:
        dev_cnt = sum(1 for dev in iter_device_entries(dev_reg) if getattr(dev, "area_id", None) == aid)
        ent_cnt = sum(1 for ent in iter_entity_entries(ent_reg) if getattr(ent, "area_id", None) == aid)
        if ent_cnt > 0 or dev_cnt > 0:
            raise ValueError(f"Area '{aid}' is not empty ({dev_cnt} devices, {ent_cnt} entities)")

    # Mirror HA Core cleanup for tests/stubs that lack automatic clearing
    for dev in iter_device_entries(dev_reg):
        if getattr(dev, "area_id", None) == aid:
            dev_reg.async_update_device(dev.id, area_id=None)
    for ent in iter_entity_entries(ent_reg):
        if getattr(ent, "area_id", None) == aid:
            ent_reg.async_update_entity(ent.entity_id, area_id=None)

    area_reg.async_delete(aid)
    await store.async_remove_room_entry(aid)
    return {"deleted_area_id": aid}
