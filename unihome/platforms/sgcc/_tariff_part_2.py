# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'tariff' == '__init__' else _il.import_module('.tariff', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def fit_peak_valley(
    tariff: Tariff,
    daily_by_month: dict[str, list[dict[str, Any]]],
    bills: dict[str, dict[str, Any]],
    months: list[str],
) -> Tariff | None:
    if len(months) < 3:
        return None
    base = tariff.with_adjust({"peak": 0.0, "valley": 0.0, "tip": 0.0, "flat": 0.0}, "")
    lsq_samples: list[tuple[float, float, float]] = []
    for month in months:
        rows = daily_by_month[month]
        kwh = float(bills[month]["total_usage"])
        scale, scaled = _scale_month_rows(rows, kwh)
        peak = sum(float(r.get("peak_usage") or 0.0) + float(r.get("tip_usage") or 0.0) for r in rows) * scale
        valley = sum(float(r.get("valley_usage") or 0.0) for r in rows) * scale
        base_kwh = _year_base_kwh(base, month, daily_by_month, bills)
        rest = float(bills[month]["total_charge"]) - sum(d["cost"] for d in estimate_month(base, scaled, base_kwh=base_kwh))
        lsq_samples.append((peak, valley, rest))
    if _NATIVE_SOLVE_LSQ is not None:
        solved = _NATIVE_SOLVE_LSQ(lsq_samples)
        if solved is None:
            return None
        dp, dv = solved
    else:
        sxx = sum(p * p for p, _, _ in lsq_samples)
        sxy = sum(p * v for p, v, _ in lsq_samples)
        syy = sum(v * v for _, v, _ in lsq_samples)
        bx = sum(p * r for p, _, r in lsq_samples)
        by = sum(v * r for _, v, r in lsq_samples)
        det = sxx * syy - sxy * sxy
        if abs(det) < 1e-9:
            return None
        dp = (bx * syy - by * sxy) / det
        dv = (sxx * by - sxy * bx) / det
    return tariff.with_adjust(
        {"peak": round(dp, 4), "tip": round(dp, 4), "valley": round(dv, 4)},
        f"按 {months[0]}~{months[-1]} 账单拟合",
    )
