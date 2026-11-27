"""Дневные точки рынка Avito: качество выборки, тренды и агрегация."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from statistics import median as _stat_median
from typing import Any, Optional

from app.utils.time_msk import to_msk

QUALITY_OK = "ok"
QUALITY_SOFT = "soft"
QUALITY_THIN = "thin"
QUALITY_GAP = "gap"

_QUALITY_RANK = {
    QUALITY_GAP: 0,
    QUALITY_THIN: 1,
    QUALITY_SOFT: 2,
    QUALITY_OK: 3,
}

MARKET_DAILY_DAYS = 30

CHART_PERIOD_30D = "30d"
CHART_PERIOD_90D = "90d"
CHART_PERIOD_1Y = "1y"
CHART_PERIOD_ALL = "all"
CHART_PERIODS = (
    CHART_PERIOD_30D,
    CHART_PERIOD_90D,
    CHART_PERIOD_1Y,
    CHART_PERIOD_ALL,
)
CHART_PERIOD_DAYS: dict[str, Optional[int]] = {
    CHART_PERIOD_30D: 30,
    CHART_PERIOD_90D: 90,
    CHART_PERIOD_1Y: 365,
    CHART_PERIOD_ALL: None,
}
CHART_PERIOD_LABELS: dict[str, str] = {
    CHART_PERIOD_30D: "30 дней",
    CHART_PERIOD_90D: "90 дней",
    CHART_PERIOD_1Y: "1 год",
    CHART_PERIOD_ALL: "Всё время",
}
CHART_PERIOD_BUTTONS: dict[str, str] = {
    CHART_PERIOD_30D: "30д",
    CHART_PERIOD_90D: "90д",
    CHART_PERIOD_1Y: "1 год",
    CHART_PERIOD_ALL: "Всё",
}

_MONTH_SHORT_RU = (
    "",
    "Янв",
    "Фев",
    "Мар",
    "Апр",
    "Май",
    "Июн",
    "Июл",
    "Авг",
    "Сен",
    "Окт",
    "Ноя",
    "Дек",
)


@dataclass(frozen=True)
class MarketTrendSummary:
    latest_date: date
    latest_median_rub: int
    prev_date: Optional[date]
    prev_median_rub: Optional[int]
    delta_prev_rub: Optional[int]
    delta_prev_days: Optional[int]
    window_start_date: Optional[date]
    window_start_median_rub: Optional[int]
    delta_window_rub: Optional[int]
    delta_window_pct: Optional[float]
    window_days: Optional[int]
    min_rub: int
    max_rub: int
    min_date: date
    max_date: date
    quoted_days: int
    total_days: int
    skipped_days: int


@dataclass(frozen=True)
class MarketSeriesPoint:
    label: str
    start_date: date
    end_date: date
    median_rub: int
    q25_rub: int
    q75_rub: int
    quality: str
    days_count: int
    used_count: int


@dataclass(frozen=True)
class MarketMonthlyRow:
    year: int
    month: int
    median_rub: int
    q25_rub: int
    q75_rub: int
    min_rub: int
    max_rub: int
    days_count: int

    @property
    def label(self) -> str:
        name = _MONTH_SHORT_RU[self.month] if 1 <= self.month <= 12 else str(self.month)
        return f"{name} {self.year}"


@dataclass(frozen=True)
class AggregatedMarketSeries:
    period: str
    granularity: str
    points: list[MarketSeriesPoint]
    monthly: list[MarketMonthlyRow]
    trend: Optional[MarketTrendSummary]


def normalize_chart_period(period: str | None) -> str:
    value = str(period or "").strip().lower()
    return value if value in CHART_PERIODS else CHART_PERIOD_30D


def format_month_short(year: int, month: int, *, two_digit_year: bool = False) -> str:
    name = _MONTH_SHORT_RU[month] if 1 <= month <= 12 else str(month)
    yr = str(year % 100).zfill(2) if two_digit_year else str(year)
    return f"{name} {yr}"


def observed_on_msk(value: datetime | None, *, fallback: Optional[datetime] = None) -> date:
    moment = value or fallback
    if moment is None:
        moment = datetime.utcnow()
    return to_msk(moment).date()


def classify_sample_quality(
    used_count: int,
    *,
    min_sample_size: int = 10,
    min_soft_sample_size: int = 3,
) -> str:
    """ok ≥ 10, soft 3…9, thin < 3. gap — только если живой запрос сорвался."""
    count = max(0, int(used_count or 0))
    if count >= max(1, min_sample_size):
        return QUALITY_OK
    if count >= max(1, min_soft_sample_size):
        return QUALITY_SOFT
    return QUALITY_THIN


def quality_rank(quality: str | None) -> int:
    return _QUALITY_RANK.get(str(quality or ""), -1)


def should_replace_daily(existing_quality: str | None, new_quality: str) -> bool:
    """Более слабая точка дня не перебивает сильную. Та же сила — берём свежее."""
    if existing_quality is None:
        return True
    return quality_rank(new_quality) >= quality_rank(existing_quality)


def quote_is_carried(
    *,
    quote_quality: str | None,
    used_count: int,
    has_summary: bool,
    quote_as_of: datetime | None = None,
    fetched_at: datetime | None = None,
) -> bool:
    """Числа на экране не от текущего замера: тонкая выборка или антискачок."""
    if not has_summary:
        return False
    if quote_as_of is not None and fetched_at is not None and quote_as_of < fetched_at:
        return True
    return classify_sample_quality(used_count) == QUALITY_THIN and quote_quality != QUALITY_THIN


def _coerce_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _coerce_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def extract_quoted_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Только ok/soft точки с валидными датой и медианой, по возрастанию даты."""
    result: list[dict[str, Any]] = []
    for raw in points or []:
        quality = str(raw.get("quality") or "")
        if quality not in {QUALITY_OK, QUALITY_SOFT}:
            continue
        obs = _coerce_date(raw.get("observed_on"))
        med = _coerce_int(raw.get("median_rub"))
        if obs is None or med is None or med <= 0:
            continue
        q25 = _coerce_int(raw.get("q25_rub"))
        q75 = _coerce_int(raw.get("q75_rub"))
        if q25 is None or q25 <= 0:
            q25 = med
        if q75 is None or q75 <= 0:
            q75 = med
        if q25 > q75:
            q25, q75 = q75, q25
        result.append(
            {
                "observed_on": obs,
                "quality": quality,
                "median_rub": med,
                "q25_rub": q25,
                "q75_rub": q75,
                "used_count": max(0, _coerce_int(raw.get("used_count")) or 0),
            }
        )
    result.sort(key=lambda item: item["observed_on"])
    return result


def summarize_market_trend(
    points: list[dict[str, Any]],
) -> Optional[MarketTrendSummary]:
    """Сводка тренда по набору дневных точек (ok/soft)."""
    if not points:
        return None
    quoted = extract_quoted_points(points)
    if not quoted:
        return None
    total_days = len(points)
    skipped_days = max(0, total_days - len(quoted))

    latest = quoted[-1]
    latest_date: date = latest["observed_on"]
    latest_median: int = latest["median_rub"]

    min_item = min(quoted, key=lambda row: (row["median_rub"], row["observed_on"]))
    max_item = max(quoted, key=lambda row: (row["median_rub"], row["observed_on"]))

    prev_date: Optional[date] = None
    prev_median: Optional[int] = None
    delta_prev_rub: Optional[int] = None
    delta_prev_days: Optional[int] = None
    window_start_date: Optional[date] = None
    window_start_median: Optional[int] = None
    delta_window_rub: Optional[int] = None
    delta_window_pct: Optional[float] = None
    window_days: Optional[int] = None

    if len(quoted) >= 2:
        prev = quoted[-2]
        prev_date = prev["observed_on"]
        prev_median = prev["median_rub"]
        delta_prev_rub = latest_median - prev_median
        delta_prev_days = max(1, (latest_date - prev_date).days)

        anchor = quoted[0]
        window_start_date = anchor["observed_on"]
        window_start_median = anchor["median_rub"]
        delta_window_rub = latest_median - window_start_median
        window_days = max(1, (latest_date - window_start_date).days)
        if window_start_median > 0:
            delta_window_pct = round(delta_window_rub * 100.0 / window_start_median, 1)

    return MarketTrendSummary(
        latest_date=latest_date,
        latest_median_rub=latest_median,
        prev_date=prev_date,
        prev_median_rub=prev_median,
        delta_prev_rub=delta_prev_rub,
        delta_prev_days=delta_prev_days,
        window_start_date=window_start_date,
        window_start_median_rub=window_start_median,
        delta_window_rub=delta_window_rub,
        delta_window_pct=delta_window_pct,
        window_days=window_days,
        min_rub=min_item["median_rub"],
        max_rub=max_item["median_rub"],
        min_date=min_item["observed_on"],
        max_date=max_item["observed_on"],
        quoted_days=len(quoted),
        total_days=total_days,
        skipped_days=skipped_days,
    )


def _median_int(values: list[int]) -> int:
    return int(round(_stat_median(values)))


def _build_monthly_rows(quoted: list[dict[str, Any]]) -> list[MarketMonthlyRow]:
    buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in quoted:
        obs: date = item["observed_on"]
        buckets.setdefault((obs.year, obs.month), []).append(item)
    rows: list[MarketMonthlyRow] = []
    for (year, month) in sorted(buckets.keys(), reverse=True):
        group = buckets[(year, month)]
        medians = [item["median_rub"] for item in group]
        q25s = [item["q25_rub"] for item in group]
        q75s = [item["q75_rub"] for item in group]
        rows.append(
            MarketMonthlyRow(
                year=year,
                month=month,
                median_rub=_median_int(medians),
                q25_rub=_median_int(q25s),
                q75_rub=_median_int(q75s),
                min_rub=min(medians),
                max_rub=max(medians),
                days_count=len(group),
            )
        )
    return rows


def aggregate_market_points(
    points: list[dict[str, Any]],
    period: str = CHART_PERIOD_30D,
) -> AggregatedMarketSeries:
    """Готовит ряд для графика (дни/недели/месяцы) и помесячную сводку."""
    norm_period = normalize_chart_period(period)
    quoted = extract_quoted_points(points)
    trend = summarize_market_trend(points)
    monthly = _build_monthly_rows(quoted)

    if not quoted:
        return AggregatedMarketSeries(
            period=norm_period,
            granularity="day",
            points=[],
            monthly=[],
            trend=trend,
        )

    span_days = (quoted[-1]["observed_on"] - quoted[0]["observed_on"]).days
    if norm_period == CHART_PERIOD_30D:
        granularity = "day"
    elif norm_period == CHART_PERIOD_90D:
        granularity = "week" if len(quoted) > 45 else "day"
    elif norm_period == CHART_PERIOD_1Y:
        if len(quoted) <= 45 and span_days <= 90:
            granularity = "day"
        elif len(quoted) <= 160 and span_days <= 240:
            granularity = "week"
        else:
            granularity = "month"
    else:
        if len(quoted) <= 45 and span_days <= 90:
            granularity = "day"
        elif len(quoted) <= 120 and span_days <= 210:
            granularity = "week"
        else:
            granularity = "month"

    if granularity == "day":
        series_points = [
            MarketSeriesPoint(
                label=item["observed_on"].strftime("%d.%m"),
                start_date=item["observed_on"],
                end_date=item["observed_on"],
                median_rub=item["median_rub"],
                q25_rub=item["q25_rub"],
                q75_rub=item["q75_rub"],
                quality=item["quality"],
                days_count=1,
                used_count=item["used_count"],
            )
            for item in quoted
        ]
    elif granularity == "week":
        week_buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for item in quoted:
            iso = item["observed_on"].isocalendar()
            week_buckets.setdefault((iso.year, iso.week), []).append(item)
        series_points = []
        for key in sorted(week_buckets.keys()):
            group = week_buckets[key]
            start_d = group[0]["observed_on"]
            end_d = group[-1]["observed_on"]
            quality = (
                QUALITY_OK
                if any(item["quality"] == QUALITY_OK for item in group)
                else QUALITY_SOFT
            )
            series_points.append(
                MarketSeriesPoint(
                    label=end_d.strftime("%d.%m"),
                    start_date=start_d,
                    end_date=end_d,
                    median_rub=_median_int([item["median_rub"] for item in group]),
                    q25_rub=_median_int([item["q25_rub"] for item in group]),
                    q75_rub=_median_int([item["q75_rub"] for item in group]),
                    quality=quality,
                    days_count=len(group),
                    used_count=sum(item["used_count"] for item in group),
                )
            )
    else:
        month_buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for item in quoted:
            obs: date = item["observed_on"]
            month_buckets.setdefault((obs.year, obs.month), []).append(item)
        series_points = []
        for (year, month) in sorted(month_buckets.keys()):
            group = month_buckets[(year, month)]
            quality = (
                QUALITY_OK
                if any(item["quality"] == QUALITY_OK for item in group)
                else QUALITY_SOFT
            )
            series_points.append(
                MarketSeriesPoint(
                    label=format_month_short(year, month, two_digit_year=True),
                    start_date=group[0]["observed_on"],
                    end_date=group[-1]["observed_on"],
                    median_rub=_median_int([item["median_rub"] for item in group]),
                    q25_rub=_median_int([item["q25_rub"] for item in group]),
                    q75_rub=_median_int([item["q75_rub"] for item in group]),
                    quality=quality,
                    days_count=len(group),
                    used_count=sum(item["used_count"] for item in group),
                )
            )

    return AggregatedMarketSeries(
        period=norm_period,
        granularity=granularity,
        points=series_points,
        monthly=monthly,
        trend=trend,
    )
