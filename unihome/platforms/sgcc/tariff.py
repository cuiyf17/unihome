# ruff: noqa: E402, F401, F811, F821, F822
"""Tiered + TOU electricity tariff estimator and bill-calibrated daily costs."""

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


import calendar
from collections.abc import Iterable
from dataclasses import dataclass, field
import datetime as dt
from typing import Any
_load_split_part('_tariff_part_1', globals())
_load_split_part('_tariff_part_2', globals())


def fit_base_offset(
    tariff: Tariff,
    daily_by_month: dict[str, list[dict[str, Any]]],
    bills: dict[str, dict[str, Any]],
    months: list[str],
) -> Tariff | None:
    """Adjust tiered base prices by uniform per-kWh residual for non-TOU tariffs."""
    if not months or not tariff.tier_prices:
        return None
    sum_diff = 0.0
    sum_kwh = 0.0
    for month in months:
        rows = daily_by_month[month]
        kwh = float(bills[month]["total_usage"])
        if kwh <= 0:
            continue
        _, scaled = _scale_month_rows(rows, kwh)
        base_kwh = _year_base_kwh(tariff, month, daily_by_month, bills)
        est = sum(d["cost"] for d in estimate_month(tariff, scaled, base_kwh=base_kwh))
        sum_diff += float(bills[month]["total_charge"]) - est
        sum_kwh += kwh
    if sum_kwh <= 0:
        return None
    delta = round(sum_diff / sum_kwh, 4)
    if abs(delta) < 0.0001 or abs(delta) > 0.5:
        return None
    new_prices = tuple(round(p + delta, 4) for p in tariff.tier_prices)
    if any(p <= 0.05 for p in new_prices):
        return None
    return Tariff(
        tariff.key,
        tariff.name,
        tariff.tier_limits,
        new_prices,
        dict(tariff.adjust),
        f"按 {months[0]}~{months[-1]} 账单校准",
        annual=tariff.annual,
    )


def calibrate(
    tariff: Tariff,
    daily: list[dict[str, Any]],
    months: list[dict[str, Any]],
) -> tuple[Tariff, dict[str, Any]]:
    by_month = group_by_month(daily)
    bills = {m["month"]: m for m in months if m.get("month")}
    good = complete_months(by_month, bills)
    report: dict[str, Any] = {"months": good, "source": tariff.source}
    if not good:
        report["max_residual"] = None
        return tariff, report
    res = residuals(tariff, by_month, bills, good)
    worst = max(abs(v) for v in res.values())
    report.update({"residuals": res, "max_residual": worst})
    if worst > 2.0 and tariff.key != "flat":
        best_tariff, best_res, best_worst = tariff, res, worst
        fitted = fit_peak_valley(tariff, by_month, bills, good)
        if fitted is not None:
            res2 = residuals(fitted, by_month, bills, good)
            worst2 = max(abs(v) for v in res2.values())
            if worst2 < best_worst:
                best_tariff, best_res, best_worst = fitted, res2, worst2
        if best_worst > 2.0 and not any(best_tariff.adjust.values()):
            fitted_off = fit_base_offset(best_tariff, by_month, bills, good)
            if fitted_off is not None:
                res3 = residuals(fitted_off, by_month, bills, good)
                worst3 = max(abs(v) for v in res3.values())
                if worst3 < best_worst:
                    best_tariff, best_res, best_worst = fitted_off, res3, worst3
        if best_tariff is not tariff:
            report.update({"residuals": best_res, "max_residual": best_worst, "source": best_tariff.source})
            return best_tariff, report
    return tariff, report


def _periods_to(day_periods: dict[str, float], target: float) -> dict[str, float]:
    base = sum(day_periods.values())
    if base > 0:
        scale = target / base
        scaled = {p: round(day_periods.get(p, 0.0) * scale, 4) for p in PERIODS}
    else:
        scaled = dict.fromkeys(PERIODS, 0.0)
        scaled["flat"] = round(target, 4)
    resid = round(target - sum(scaled.values()), 4)
    if resid:
        key = max(PERIODS, key=lambda p: abs(scaled[p])) if any(scaled.values()) else "flat"
        scaled[key] = round(scaled[key] + resid, 4)
    return scaled


def daily_costs(
    tariff: Tariff,
    daily: list[dict[str, Any]],
    months: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute bill-calibrated daily costs, falling back to estimates for open months."""
    by_month = group_by_month(daily)
    bills = {
        m["month"]: m for m in months
        if m.get("month") and (float(m.get("total_charge") or 0.0) > 0)
    }
    out: list[dict[str, Any]] = []
    for month in sorted(set(by_month) | set(bills)):
        rows = by_month.get(month) or []
        bill = bills.get(month)
        charge = float(bill["total_charge"] or 0.0) if bill else None
        if not rows:
            if charge:
                out.append({"date": f"{month}-01", "cost": round(charge, 2), "estimated": False})
            continue
        est = estimate_month(tariff, rows, base_kwh=_year_base_kwh(tariff, month, by_month, bills))
        total = sum(d["cost"] for d in est)
        if charge is None:
            sorted_rows = sorted(rows, key=lambda r: r["date"])
            for r, d in zip(sorted_rows, est, strict=True):
                raw_c = r.get("charge")
                if isinstance(raw_c, (int, float)) and not isinstance(raw_c, bool) and float(raw_c) >= 0:
                    c = round(float(raw_c), 4)
                    out.append({"date": d["date"], "cost": c, "estimated": False, "periods": _periods_to(d["periods"], c)})
                else:
                    c = round(d["cost"], 4)
                    out.append({"date": d["date"], "cost": c, "estimated": True, "periods": _periods_to(d["periods"], c)})
            continue
        if total > 0:
            factor = charge / total
            costs = [d["cost"] * factor for d in est]
        else:
            costs = [0.0] * len(est)
            costs[-1] = charge
        rounded = [round(c, 4) for c in costs]
        rounded[-1] = round(rounded[-1] + (charge - sum(rounded)), 4)
        out.extend(
            {"date": d["date"], "cost": c, "estimated": False, "periods": _periods_to(d["periods"], c)}
            for d, c in zip(est, rounded, strict=True)
        )
    return out


def month_status(
    tariff: Tariff,
    daily: list[dict[str, Any]],
    today: dt.date | None = None,
    months: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    today = today or dt.date.today()
    month = today.strftime("%Y-%m")
    by_month = group_by_month(daily)
    rows = by_month.get(month) or []
    sorted_rows = sorted(rows, key=lambda r: r["date"])
    bills = {m["month"]: m for m in (months or ()) if m.get("month")}
    base_kwh = _year_base_kwh(tariff, month, by_month, bills)
    est = estimate_month(tariff, sorted_rows, base_kwh=base_kwh)
    usage = sum(d["usage"] for d in est)
    row_costs = [
        float(r["charge"])
        if isinstance(r.get("charge"), (int, float)) and not isinstance(r.get("charge"), bool) and float(r["charge"]) >= 0
        else d["cost"]
        for r, d in zip(sorted_rows, est, strict=True)
    ]
    cost = sum(row_costs)
    cum_usage = base_kwh + usage
    period_usage = {p: sum(float(r.get(PERIOD_FIELDS[p]) or 0.0) for r in sorted_rows) for p in PERIODS}
    period_cost = {p: sum(d["periods"].get(p, 0.0) for d in est) for p in PERIODS}
    tier = tariff.tier_of(cum_usage)
    limit = tariff.tier_limits[tier] if tier < len(tariff.tier_limits) else None
    to_next_tier = round(limit - cum_usage, 2) if limit is not None else None
    price_periods = ("peak", "flat", "valley", "tip") if tariff.adjust else ("flat",)
    prices = {PERIOD_NAMES[p]: tariff.price(tier, p) for p in price_periods}

    ladder = meta.get("csg_ladder") if isinstance(meta, dict) else None
    if isinstance(ladder, dict) and (not ladder.get("month") or str(ladder.get("month")) == month):
        raw_tc = ladder.get("total_cost")
        if isinstance(raw_tc, (int, float)) and not isinstance(raw_tc, bool) and float(raw_tc) >= 0:
            cost = float(raw_tc)
        raw_tier = ladder.get("tier")
        if isinstance(raw_tier, int) and not isinstance(raw_tier, bool) and raw_tier in (1, 2, 3):
            tier = raw_tier - 1
            limit = tariff.tier_limits[tier] if tier < len(tariff.tier_limits) else None
            prices = {PERIOD_NAMES[p]: tariff.price(tier, p) for p in price_periods}
            to_next_tier = round(limit - cum_usage, 2) if limit is not None else None
        raw_rem = ladder.get("remaining_kwh")
        if isinstance(raw_rem, (int, float)) and not isinstance(raw_rem, bool) and float(raw_rem) >= 0:
            to_next_tier = round(float(raw_rem), 2)
        raw_tf = ladder.get("tariff")
        if isinstance(raw_tf, (int, float)) and not isinstance(raw_tf, bool) and float(raw_tf) > 0:
            if not tariff.adjust:
                prices[PERIOD_NAMES["flat"]] = round(float(raw_tf), 4)

    days_in_month = calendar.monthrange(today.year, today.month)[1]
    last_date = est[-1]["date"] if est else None
    try:
        days_covered = max(0, min(days_in_month, int(str(last_date)[8:10]))) if last_date else 0
    except ValueError:
        days_covered = 0
    projected_usage = usage / days_covered * days_in_month if days_covered else 0.0
    if sorted_rows and usage > 0:
        share = {p: sum(float(r.get(PERIOD_FIELDS[p]) or 0.0) for r in sorted_rows) / usage for p in PERIODS}
    else:
        share = dict.fromkeys(PERIODS, 0.0)
    projected_cost = (
        tier_cost(tariff, base_kwh, base_kwh + projected_usage)
        + sum(projected_usage * share[p] * tariff.adj(p) for p in PERIODS)
        + projected_usage * max(0.0, 1.0 - sum(share.values())) * tariff.adj("flat")
    )
    return {
        "month": month,
        "usage": round(usage, 2),
        "cost": round(cost, 2),
        "avg_price": round(cost / usage, 4) if usage else None,
        "tier": tier,
        "tier_name": TIER_NAMES[tier] if tariff.tier_limits or (isinstance(ladder, dict) and ladder.get("tier") in (1, 2, 3)) else "不分档",
        "tier_limit": limit,
        "to_next_tier": to_next_tier,
        "annual_tier": tariff.annual,
        "year_usage": round(cum_usage, 2) if tariff.annual else None,
        "days_covered": days_covered,
        "projected_usage": round(projected_usage, 1),
        "projected_cost": round(projected_cost, 2),
        "prices": prices,
        "period_usage": {k: round(v, 2) for k, v in period_usage.items()},
        "period_cost": {k: round(v, 2) for k, v in period_cost.items()},
        "tariff": tariff.name,
    }


def price_table(tariff: Tariff) -> dict[str, Any]:
    table = {}
    price_periods = ("peak", "flat", "valley", "tip") if tariff.adjust else ("flat",)
    for i in range(len(tariff.tier_prices)):
        label = TIER_NAMES[i] if tariff.tier_limits else "全部"
        table[label] = {PERIOD_NAMES[p]: tariff.price(i, p) for p in price_periods}
    return {"tariff": tariff.name, "tier_limits": list(tariff.tier_limits), "annual": tariff.annual, "prices": table, "source": tariff.source}
