# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'tariff' == '__init__' else _il.import_module('.tariff', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

PERIODS = ("valley", "flat", "peak", "tip")
PERIOD_FIELDS = {
    "valley": "valley_usage",
    "flat": "flat_usage",
    "peak": "peak_usage",
    "tip": "tip_usage",
}
PERIOD_NAMES = {"valley": "谷", "flat": "平", "peak": "峰", "tip": "尖"}
TIER_NAMES = ("第一档", "第二档", "第三档", "第四档")
@dataclass(frozen=True, slots=True)
class Tariff:
    """Monthly or annual tiered pricing plus optional TOU adders."""

    key: str
    name: str
    tier_limits: tuple[float, ...]
    tier_prices: tuple[float, ...]
    adjust: dict[str, float] = field(default_factory=dict)
    source: str = ""
    annual: bool = False

    def adj(self, period: str) -> float:
        return float(self.adjust.get(period, self.adjust.get("flat", 0.0)))

    def tier_of(self, kwh: float) -> int:
        for i, limit in enumerate(self.tier_limits):
            if kwh <= limit:
                return i
        return len(self.tier_limits)

    def price(self, tier: int, period: str) -> float:
        if not self.tier_prices:
            return round(self.adj(period), 4)
        idx = min(max(0, tier), len(self.tier_prices) - 1)
        return round(self.tier_prices[idx] + self.adj(period), 4)

    def with_adjust(self, adjust: dict[str, float], source: str) -> Tariff:
        merged = dict(self.adjust)
        merged.update(adjust)
        return Tariff(self.key, self.name, self.tier_limits, self.tier_prices, merged, source, annual=self.annual)
FUJIAN_RESIDENT_TOU = Tariff(
    key="fj_resident_tou",
    name="福建居民一户一表·峰谷阶梯",
    tier_limits=(230.0, 420.0),
    tier_prices=(0.4983, 0.5483, 0.7983),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
    source="福建居民阶梯+峰谷电价模型",
)
FUJIAN_EV_TOU = Tariff(
    key="fj_ev_tou",
    name="福建居民充电桩·峰谷(不分档)",
    tier_limits=(),
    tier_prices=(0.0,),
    adjust={"peak": 0.5583, "tip": 0.5583, "flat": 0.5583, "valley": 0.3333},
    source="福建居民充电桩峰谷电价模型",
)
GD_RESIDENT_SUMMER = Tariff(
    key="gd_resident_summer",
    name="广东居民阶梯·夏季(5-10月)",
    tier_limits=(260.0, 600.0),
    tier_prices=(0.589, 0.639, 0.889),
    adjust={},
    source="广东居民阶梯电价(夏季)",
)
GD_RESIDENT_WINTER = Tariff(
    key="gd_resident_winter",
    name="广东居民阶梯·非夏季(11-4月)",
    tier_limits=(200.0, 400.0),
    tier_prices=(0.589, 0.639, 0.889),
    adjust={},
    source="广东居民阶梯电价(非夏季)",
)
SZ_RESIDENT_SUMMER = Tariff(
    key="sz_resident_summer",
    name="深圳居民阶梯·夏季(5-10月)",
    tier_limits=(260.0, 600.0),
    tier_prices=(0.6628, 0.7128, 0.9628),
    adjust={},
    source="深圳居民阶梯电价(夏季)",
)
SZ_RESIDENT_WINTER = Tariff(
    key="sz_resident_winter",
    name="深圳居民阶梯·非夏季(11-4月)",
    tier_limits=(200.0, 400.0),
    tier_prices=(0.6628, 0.7128, 0.9628),
    adjust={},
    source="深圳居民阶梯电价(非夏季)",
)
ZJ_RESIDENT_TOU = Tariff(
    key="zj_resident_tou",
    name="浙江居民阶梯·峰谷(年)",
    tier_limits=(2760.0, 4800.0),
    tier_prices=(0.538, 0.588, 0.838),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.25},
    source="浙江居民年阶梯+峰谷电价模型",
    annual=True,
)
JS_RESIDENT_TOU = Tariff(
    key="js_resident_tou",
    name="江苏居民阶梯·峰谷(年)",
    tier_limits=(2760.0, 4800.0),
    tier_prices=(0.5283, 0.5783, 0.8283),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.17},
    source="江苏居民年阶梯+峰谷电价模型",
    annual=True,
)
SH_RESIDENT_TOU = Tariff(
    key="sh_resident_tou",
    name="上海居民阶梯·峰谷(年)",
    tier_limits=(3120.0, 4800.0),
    tier_prices=(0.617, 0.667, 0.917),
    adjust={"peak": 0.0, "tip": 0.0, "flat": 0.0, "valley": -0.31},
    source="上海居民年阶梯+峰谷电价模型",
    annual=True,
)
BJ_RESIDENT_TOU = Tariff(
    key="bj_resident_tou",
    name="北京居民阶梯·峰谷(年)",
    tier_limits=(2880.0, 4800.0),
    tier_prices=(0.4883, 0.5383, 0.7883),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
    source="北京居民年阶梯+峰谷电价模型",
    annual=True,
)
SD_RESIDENT_TOU = Tariff(
    key="sd_resident_tou",
    name="山东居民阶梯·峰谷(年)",
    tier_limits=(2520.0, 4800.0),
    tier_prices=(0.5469, 0.5969, 0.8469),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.17},
    source="山东居民年阶梯+峰谷电价模型",
    annual=True,
)
AH_RESIDENT_TOU = Tariff(
    key="ah_resident_tou",
    name="安徽居民阶梯·峰谷(年)",
    tier_limits=(2160.0, 4200.0),
    tier_prices=(0.5653, 0.6153, 0.8653),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.25},
    source="安徽居民年阶梯+峰谷电价模型",
    annual=True,
)
HB_RESIDENT_TOU = Tariff(
    key="hb_resident_tou",
    name="湖北居民阶梯·峰谷(年)",
    tier_limits=(2160.0, 4800.0),
    tier_prices=(0.558, 0.608, 0.858),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
    source="湖北居民年阶梯+峰谷电价模型",
    annual=True,
)
HN_RESIDENT_TOU = Tariff(
    key="hn_resident_tou",
    name="湖南居民阶梯·峰谷(月)",
    tier_limits=(180.0, 260.0),
    tier_prices=(0.588, 0.638, 0.888),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.18},
    source="湖南居民阶梯+峰谷电价模型",
)
SC_RESIDENT_TOU = Tariff(
    key="sc_resident_tou",
    name="四川居民阶梯·峰谷(月)",
    tier_limits=(180.0, 280.0),
    tier_prices=(0.5224, 0.5724, 0.8224),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
    source="四川居民阶梯+峰谷电价模型",
)
HE_RESIDENT_TOU = Tariff(
    key="he_resident_tou",
    name="河北居民阶梯·峰谷(年)",
    tier_limits=(2160.0, 3360.0),
    tier_prices=(0.52, 0.57, 0.82),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
    source="河北居民年阶梯+峰谷电价模型",
    annual=True,
)
HA_RESIDENT_TOU = Tariff(
    key="ha_resident_tou",
    name="河南居民阶梯·峰谷(年)",
    tier_limits=(2160.0, 3120.0),
    tier_prices=(0.56, 0.61, 0.86),
    adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.18},
    source="河南居民年阶梯+峰谷电价模型",
    annual=True,
)
_ALL_PRESETS: tuple[Tariff, ...] = (
    FUJIAN_RESIDENT_TOU,
    FUJIAN_EV_TOU,
    GD_RESIDENT_SUMMER,
    GD_RESIDENT_WINTER,
    SZ_RESIDENT_SUMMER,
    SZ_RESIDENT_WINTER,
    ZJ_RESIDENT_TOU,
    JS_RESIDENT_TOU,
    SH_RESIDENT_TOU,
    BJ_RESIDENT_TOU,
    SD_RESIDENT_TOU,
    AH_RESIDENT_TOU,
    HB_RESIDENT_TOU,
    HN_RESIDENT_TOU,
    SC_RESIDENT_TOU,
    HE_RESIDENT_TOU,
    HA_RESIDENT_TOU,
)
PRESETS = {t.key: t for t in _ALL_PRESETS}
_PROVINCE_TARIFFS: dict[str, Tariff] = {
    "13": HE_RESIDENT_TOU,
    "31": SH_RESIDENT_TOU,
    "32": JS_RESIDENT_TOU,
    "33": ZJ_RESIDENT_TOU,
    "34": AH_RESIDENT_TOU,
    "37": SD_RESIDENT_TOU,
    "41": HA_RESIDENT_TOU,
    "42": HB_RESIDENT_TOU,
    "43": HN_RESIDENT_TOU,
    "51": SC_RESIDENT_TOU,
}
_ORG_TARIFF_HINTS: tuple[tuple[str, Tariff], ...] = (
    ("福建", FUJIAN_RESIDENT_TOU),
    ("浙江", ZJ_RESIDENT_TOU),
    ("江苏", JS_RESIDENT_TOU),
    ("上海", SH_RESIDENT_TOU),
    ("北京", BJ_RESIDENT_TOU),
    ("山东", SD_RESIDENT_TOU),
    ("安徽", AH_RESIDENT_TOU),
    ("湖北", HB_RESIDENT_TOU),
    ("湖南", HN_RESIDENT_TOU),
    ("四川", SC_RESIDENT_TOU),
    ("河北", HE_RESIDENT_TOU),
    ("冀北", HE_RESIDENT_TOU),
    ("河南", HA_RESIDENT_TOU),
)
def flat_tariff(price: float, source: str) -> Tariff:
    return Tariff(
        key="flat",
        name="平均电价(不分档不分时)",
        tier_limits=(),
        tier_prices=(round(float(price), 4),),
        adjust={},
        source=source,
    )
def _latest_month_num(months: list[dict[str, Any]], daily: list[dict[str, Any]] | None) -> int:
    cands = [str(r.get("date") or "")[:7] for r in (daily or ()) if r.get("date")]
    cands.extend(str(m.get("month") or "")[:7] for m in months if m.get("month"))
    latest = max((c for c in cands if len(c) == 7 and c[5:7].isdigit()), default="")
    if latest:
        mon = int(latest[5:7])
        if 1 <= mon <= 12:
            return mon
    return dt.date.today().month
def _anchor_csg_tariff(
    base: Tariff | None,
    ladder: Any,
    *,
    is_summer: bool,
) -> Tariff | None:
    if not isinstance(ladder, dict):
        return base
    raw_p = ladder.get("tariff")
    if isinstance(raw_p, bool) or not isinstance(raw_p, (int, float)) or float(raw_p) <= 0:
        return base
    live_p = round(float(raw_p), 4)
    raw_t = ladder.get("tier")
    tier = int(raw_t) if isinstance(raw_t, int) and not isinstance(raw_t, bool) and raw_t in (1, 2, 3) else None
    step_off = (0.0, 0.05, 0.30)[tier - 1] if tier is not None else 0.0
    p1 = round(live_p - step_off, 4)
    if p1 <= 0.05:
        return flat_tariff(live_p, "南方电网实时电价") if base is None else base
    prices = (p1, round(p1 + 0.05, 4), round(p1 + 0.30, 4))
    if base is not None:
        return Tariff(
            base.key,
            base.name,
            base.tier_limits,
            prices,
            dict(base.adjust),
            "南方电网实时阶梯电价",
            annual=base.annual,
        )
    if tier is None:
        return flat_tariff(live_p, "南方电网实时电价")
    return Tariff(
        key="csg_live_ladder",
        name="南方电网居民阶梯(实时)",
        tier_limits=(260.0, 600.0) if is_summer else (200.0, 400.0),
        tier_prices=prices,
        adjust={},
        source="南方电网实时阶梯电价",
    )
def select_tariff(
    meta: dict[str, Any],
    months: list[dict[str, Any]],
    override: str = "",
    *,
    daily: list[dict[str, Any]] | None = None,
) -> Tariff:
    """Pick tariff preset by explicit override, province/sort_code/org_name, or billed average."""
    if override and override in PRESETS:
        return PRESETS[override]
    province = str(meta.get("province") or "")
    sort_code = str(meta.get("sort_code") or "")
    org_name = str(meta.get("org_name") or "")
    ladder = meta.get("csg_ladder")
    if province.startswith("35"):
        return FUJIAN_EV_TOU if sort_code == "02" else FUJIAN_RESIDENT_TOU
    if province.startswith(("csg_09",)) or "深圳" in org_name:
        mnum = _latest_month_num(months, daily)
        is_summer = 5 <= mnum <= 10
        preset = SZ_RESIDENT_SUMMER if is_summer else SZ_RESIDENT_WINTER
        return _anchor_csg_tariff(preset, ladder, is_summer=is_summer) or preset
    if province.startswith("csg_03"):
        mnum = _latest_month_num(months, daily)
        is_summer = 5 <= mnum <= 10
        preset = GD_RESIDENT_SUMMER if is_summer else GD_RESIDENT_WINTER
        return _anchor_csg_tariff(preset, ladder, is_summer=is_summer) or preset
    if province.startswith("csg_") or "南方电网" in org_name:
        mnum = _latest_month_num(months, daily)
        anchored = _anchor_csg_tariff(None, ladder, is_summer=(5 <= mnum <= 10))
        if anchored is not None:
            return anchored
    for prefix, preset in _PROVINCE_TARIFFS.items():
        if province.startswith(prefix):
            return preset
    for kw, preset in _ORG_TARIFF_HINTS:
        if kw in org_name:
            return preset
    billed = [
        m for m in months
        if (m.get("total_usage") or 0) > 0 and (m.get("total_charge") or 0) > 0
    ]
    if billed:
        last = max(billed, key=lambda m: m["month"])
        avg = float(last["total_charge"]) / float(last["total_usage"])
        has_tou = bool(
            daily
            and any((r.get("peak_usage") or 0) > 0 or (r.get("valley_usage") or 0) > 0 for r in daily)
        )
        if has_tou:
            base = round(avg, 4)
            return Tariff(
                key="auto_resident_tou",
                name="自动识别·阶梯峰谷(年)",
                tier_limits=(2400.0, 4800.0),
                tier_prices=(base, round(base + 0.05, 4), round(base + 0.30, 4)),
                adjust={"peak": 0.03, "tip": 0.03, "flat": 0.0, "valley": -0.20},
                source=f'{last["month"]} 账单自动校准',
                annual=True,
            )
        return flat_tariff(avg, f'{last["month"]} 账单均价')
    return flat_tariff(0.0, "未匹配电价模型")
_NATIVE_TARIFF_CORE = __import__("unihome.core.native", fromlist=["get_native_core"]).get_native_core()
_NATIVE_TIER_SLICE = getattr(_NATIVE_TARIFF_CORE, "tariff_tier_slice_cost", None)
_NATIVE_DAY_PARTS = getattr(_NATIVE_TARIFF_CORE, "tariff_day_cost_parts", None)
_NATIVE_SOLVE_LSQ = getattr(_NATIVE_TARIFF_CORE, "tariff_solve_peak_valley_lsq", None)
def tier_cost(tariff: Tariff, start_kwh: float, end_kwh: float) -> float:
    """Base tiered energy cost for the cumulative slice [start_kwh, end_kwh]."""
    if end_kwh <= start_kwh:
        return 0.0
    if _NATIVE_TIER_SLICE is not None:
        return float(_NATIVE_TIER_SLICE(list(tariff.tier_limits), list(tariff.tier_prices), float(start_kwh), float(end_kwh)))
    cost = 0.0
    lower = 0.0
    bounds = [*tariff.tier_limits, float("inf")]
    for price, upper in zip(tariff.tier_prices, bounds, strict=False):
        a = max(start_kwh, lower)
        b = min(end_kwh, upper)
        if b > a:
            cost += (b - a) * price
        lower = upper
    return cost
def day_cost(tariff: Tariff, row: dict[str, Any], month_kwh_before: float) -> float:
    """Estimated cost for one day given month cumulative usage before this day."""
    total = float(row.get("total_usage") or 0.0)
    if total <= 0:
        return 0.0
    cost = tier_cost(tariff, month_kwh_before, month_kwh_before + total)
    timed = 0.0
    for period in PERIODS:
        kwh = float(row.get(PERIOD_FIELDS[period]) or 0.0)
        timed += kwh
        cost += kwh * tariff.adj(period)
    untimed = total - timed
    if untimed > 1e-6:
        cost += untimed * tariff.adj("flat")
    return cost
def _day_cost_parts(
    tariff: Tariff,
    row: dict[str, Any],
    month_kwh_before: float,
) -> tuple[float, dict[str, float]]:
    total = float(row.get("total_usage") or 0.0)
    if total <= 0:
        return 0.0, dict.fromkeys(PERIODS, 0.0)
    if _NATIVE_DAY_PARTS is not None:
        adjs = (tariff.adj("tip"), tariff.adj("peak"), tariff.adj("flat"), tariff.adj("valley"))
        pkwh = (
            float(row.get("tip_usage") or 0.0),
            float(row.get("peak_usage") or 0.0),
            float(row.get("flat_usage") or 0.0),
            float(row.get("valley_usage") or 0.0),
        )
        dc, parts = _NATIVE_DAY_PARTS(
            list(tariff.tier_limits),
            list(tariff.tier_prices),
            adjs,
            total,
            pkwh,
            float(month_kwh_before),
        )
        return float(dc), {
            "tip": parts[0],
            "peak": parts[1],
            "flat": parts[2],
            "valley": parts[3],
        }
    costs = dict.fromkeys(PERIODS, 0.0)
    base_cost = tier_cost(tariff, month_kwh_before, month_kwh_before + total)
    avg = base_cost / total
    dc = base_cost
    timed = 0.0
    for period in PERIODS:
        kwh = float(row.get(PERIOD_FIELDS[period]) or 0.0)
        timed += kwh
        adj = tariff.adj(period)
        dc += kwh * adj
        costs[period] += kwh * (avg + adj)
    untimed = total - timed
    if untimed > 1e-6:
        flat_adj = tariff.adj("flat")
        dc += untimed * flat_adj
        costs["flat"] += untimed * (avg + flat_adj)
    resid = dc - sum(costs.values())
    if resid:
        key = max(PERIODS, key=lambda p: costs[p]) if any(costs.values()) else "flat"
        costs[key] += resid
    return dc, costs
def day_period_costs(tariff: Tariff, row: dict[str, Any], month_kwh_before: float) -> dict[str, float]:
    """Split a day's cost across TOU periods summing strictly to day_cost."""
    return _day_cost_parts(tariff, row, month_kwh_before)[1]
def month_key(date: str) -> str:
    return str(date)[:7]
def group_by_month(daily: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in sorted((r for r in daily if r.get("date")), key=lambda r: r["date"]):
        out.setdefault(month_key(row["date"]), []).append(row)
    return out
def estimate_month(tariff: Tariff, rows: list[dict[str, Any]], *, base_kwh: float = 0.0) -> list[dict[str, Any]]:
    out = []
    cum = max(0.0, float(base_kwh))
    for row in sorted(rows, key=lambda r: r["date"]):
        usage = float(row.get("total_usage") or 0.0)
        before = cum
        cost, periods = _day_cost_parts(tariff, row, before)
        cum += max(usage, 0.0)
        out.append({
            "date": row["date"],
            "usage": usage,
            "cost": cost,
            "periods": periods,
            "month_kwh": cum - max(0.0, float(base_kwh)),
            "year_kwh": cum,
            "tier": tariff.tier_of(cum),
        })
    return out
def _year_base_kwh(
    tariff: Tariff,
    month: str,
    daily_by_month: dict[str, list[dict[str, Any]]],
    bills: dict[str, dict[str, Any]],
) -> float:
    if not tariff.annual or len(month) < 7:
        return 0.0
    year_prefix = month[:5]
    total = 0.0
    for m in sorted(set(daily_by_month) | set(bills)):
        if not m.startswith(year_prefix) or m >= month:
            continue
        bill = bills.get(m)
        if bill and (bill.get("total_usage") or 0) > 0:
            total += float(bill["total_usage"])
        elif m in daily_by_month:
            total += sum(float(r.get("total_usage") or 0.0) for r in daily_by_month[m])
    return total
def complete_months(
    daily_by_month: dict[str, list[dict[str, Any]]],
    bills: dict[str, dict[str, Any]],
    tolerance: float = 0.03,
) -> list[str]:
    out = []
    for month, rows in daily_by_month.items():
        if len(month) != 7 or month[4] != "-":
            continue
        bill = bills.get(month) or {}
        kwh = bill.get("total_usage") or 0.0
        if not kwh or not bill.get("total_charge"):
            continue
        try:
            year, mon = int(month[:4]), int(month[5:7])
            days_in_mon = calendar.monthrange(year, mon)[1]
        except ValueError:
            continue
        if len(rows) < days_in_mon:
            continue
        total = sum(float(r.get("total_usage") or 0.0) for r in rows)
        if abs(total - kwh) <= tolerance * kwh:
            out.append(month)
    return sorted(out)
def _scale_month_rows(rows: list[dict[str, Any]], bill_kwh: float) -> tuple[float, list[dict[str, Any]]]:
    total = sum(float(r.get("total_usage") or 0.0) for r in rows) or 1.0
    scale = bill_kwh / total
    scaled = [
        {k: (v * scale if isinstance(v, (int, float)) else v) for k, v in r.items()}
        for r in rows
    ]
    return scale, scaled
def residuals(
    tariff: Tariff,
    daily_by_month: dict[str, list[dict[str, Any]]],
    bills: dict[str, dict[str, Any]],
    months: list[str],
) -> dict[str, float]:
    out = {}
    for month in months:
        rows = daily_by_month[month]
        kwh = float(bills[month]["total_usage"])
        _, scaled = _scale_month_rows(rows, kwh)
        base_kwh = _year_base_kwh(tariff, month, daily_by_month, bills)
        est = sum(d["cost"] for d in estimate_month(tariff, scaled, base_kwh=base_kwh))
        out[month] = round(est - float(bills[month]["total_charge"]), 2)
    return out
