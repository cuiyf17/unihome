# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'spec' == '__init__' else _il.import_module('.spec', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _parse_property(siid: int, sname: str, d: dict[str, Any], *, dev_urn_raw: str = "") -> SpecProperty:
    d = _obj(d, "property")
    piid = _int(d.get("iid"), "piid")
    fmt = sys.intern(str(d.get("format") or "string"))
    vr = d.get("value-range")
    rng: ValueRange | None = None
    if isinstance(vr, (list, tuple)) and len(vr) >= 2:
        try:
            lo, hi = float(vr[0]), float(vr[1])
            step = float(vr[2]) if len(vr) > 2 and vr[2] not in (None, 0) else None
        except (TypeError, ValueError, OverflowError):
            raise SpecError(f"bad value-range for {siid}.{piid}") from None
        if not (math.isfinite(lo) and math.isfinite(hi) and (step is None or math.isfinite(step))):
            raise SpecError(f"bad value-range for {siid}.{piid}: not finite")
        if lo > hi:
            lo, hi = hi, lo
        vr_key = (lo, hi, step)
        with _POOL_LOCK:
            rng = _VALUE_RANGE_POOL.get(vr_key)
            if rng is None:
                rng = ValueRange(lo, hi, step)
                if len(_VALUE_RANGE_POOL) >= _MAX_VALUE_RANGE_POOL:
                    _VALUE_RANGE_POOL.pop(next(iter(_VALUE_RANGE_POOL)), None)
                _VALUE_RANGE_POOL[vr_key] = rng
    raw_vl = _seq(d.get("value-list"), "value-list")
    vl = (
        tuple(
            ValueListItem(
                item.get("value"),
                _norm_desc(
                    item.get("description"),
                    "" if item.get("value") is None else str(item.get("value")),
                ),
            )
            for item in raw_vl
            if isinstance(item, dict) and (item.get("value") is None or isinstance(item.get("value"), _SCALAR))
        )
        if raw_vl
        else ()
    )
    unit = d.get("unit")
    unit = None if unit in ("none", "") or not isinstance(unit, str) else sys.intern(unit)
    raw_icon = d.get("x-unihome-icon")
    icon = sys.intern(raw_icon.strip()) if isinstance(raw_icon, str) and raw_icon.strip() else None
    raw_cat = d.get("x-unihome-entity-category")
    ent_cat: str | None = None
    if isinstance(raw_cat, str):
        cat_clean = raw_cat.strip().lower()
        if cat_clean in ("config", "diagnostic"):
            ent_cat = sys.intern(cat_clean)
    raw_access = _seq(d.get("access"), "access")
    if raw_access:
        access_tup = tuple(sys.intern(a) if type(a) is str else str(a) for a in raw_access)
        with _POOL_LOCK:
            access = _ACCESS_POOL.get(access_tup)
            if access is None:
                if len(_ACCESS_POOL) >= _MAX_ACCESS_POOL:
                    _ACCESS_POOL.pop(next(iter(_ACCESS_POOL)), None)
                _ACCESS_POOL[access_tup] = access_tup
                access = access_tup
    else:
        access = ()
    raw_transform = d.get("x-unihome-transform")
    urn = Urn.parse(str(d.get("type") or ""))
    _record_centiwatt_hint(dev_urn_raw, siid, piid, d.get("comment"))
    return SpecProperty(
        siid=siid,
        piid=piid,
        urn=urn,
        description=_norm_desc(d.get("description"), urn.name),
        format=fmt,
        access=access,
        unit=unit,
        value_range=rng,
        value_list=vl,
        service_name=sname,
        transform=dict(raw_transform) if isinstance(raw_transform, dict) else None,
        icon=icon,
        entity_category=ent_cat,
    )
