"""Форматирование дневной динамики и подписи графика Avito для Telegram HTML."""
from __future__ import annotations

import html
from datetime import date
from typing import Any, Optional

from app.utils.market_daily import (
    AggregatedMarketSeries,
    CHART_PERIOD_1Y,
    CHART_PERIOD_ALL,
    CHART_PERIOD_LABELS,
    QUALITY_OK,
    QUALITY_SOFT,
    summarize_market_trend,
)

_CARD_DAILY_MAX_LINES = 10
_TG_CAPTION_LIMIT = 1024


def _rub(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " ₽"


def _rub_k(value: int) -> str:
    if value >= 10_000 and value % 1_000 == 0:
        return f"{value // 1_000}к"
    if value >= 10_000:
        return f"{value / 1_000:.1f}к".replace(".0к", "к")
    return f"{value:,}".replace(",", " ")


def _delta_suffix(current: Optional[int], previous: Optional[int]) -> str:
    if current is None or previous is None:
        return ""
    delta = current - previous
    if delta == 0:
        return ""
    sign = "+" if delta > 0 else "−"
    return f" {sign}{_rub(abs(delta)).replace(' ₽', '')}"


def _signed_rub(delta: int) -> str:
    if delta == 0:
        return "0 ₽"
    sign = "+" if delta > 0 else "−"
    return f"{sign}{_rub(abs(delta))}"


def _signed_pct(pct: Optional[float]) -> str:
    if pct is None:
        return ""
    rounded = int(round(pct))
    if rounded == 0:
        return "0%"
    sign = "+" if rounded > 0 else "−"
    return f"{sign}{abs(rounded)}%"


def _quoted_median(point: dict[str, Any]) -> Optional[int]:
    quality = str(point.get("quality") or "")
    if quality not in {QUALITY_OK, QUALITY_SOFT}:
        return None
    try:
        return int(point["median_rub"])
    except (KeyError, TypeError, ValueError):
        return None


def format_market_trend_line(points: list[dict[str, Any]]) -> str:
    """Компактная строка тренда для шапки карточки (нужно >= 2 точек ok/soft)."""
    trend = summarize_market_trend(points)
    if trend is None or trend.quoted_days < 2 or trend.delta_window_rub is None:
        return ""

    delta = trend.delta_window_rub
    days = trend.window_days or 1
    pct_part = _signed_pct(trend.delta_window_pct)
    if delta > 0:
        icon = "📈"
        main = f"<b>{_signed_rub(delta)} ({pct_part})</b>" if pct_part else f"<b>{_signed_rub(delta)}</b>"
    elif delta < 0:
        icon = "📉"
        main = f"<b>{_signed_rub(delta)} ({pct_part})</b>" if pct_part else f"<b>{_signed_rub(delta)}</b>"
    else:
        icon = "➡️"
        main = "<b>без изменений</b>"

    line = f"{icon} Тренд: {main} за {days} дн"

    if (
        trend.quoted_days >= 3
        and trend.delta_prev_rub is not None
        and trend.delta_prev_rub != 0
        and trend.prev_date is not None
        and trend.prev_date != trend.window_start_date
    ):
        prev_label = (
            "ко вчера"
            if trend.delta_prev_days == 1
            else f"к {trend.prev_date.strftime('%d.%m')}"
        )
        line += f" · {prev_label} {_signed_rub(trend.delta_prev_rub)}"

    return line


def format_market_daily_line(
    point: dict[str, Any],
    *,
    previous_median: Optional[int] = None,
) -> str:
    observed = point.get("observed_on")
    if isinstance(observed, date):
        day = observed.strftime("%d.%m")
    else:
        day = "—"
    quality = str(point.get("quality") or "")
    used = int(point.get("used_count") or 0)
    if quality in {QUALITY_OK, QUALITY_SOFT}:
        try:
            median = int(point["median_rub"])
            q25 = int(point["q25_rub"])
            q75 = int(point["q75_rub"])
        except (KeyError, TypeError, ValueError):
            return f"{day}  —"
        mark = " ≈" if quality == QUALITY_SOFT else ""
        delta = _delta_suffix(median, previous_median)
        return (
            f"{day}  {_rub(median)} · {_rub(q25)}–{_rub(q75)}  ({used}){mark}{delta}"
        )
    return f"{day}  —"


def format_market_daily_html(
    points: list[dict[str, Any]],
    *,
    max_lines: int = _CARD_DAILY_MAX_LINES,
    has_chart_button: bool = False,
) -> str:
    """Только дни ok/soft (последние max_lines). Пустые gap/thin — счётчиком пропусков."""
    if not points:
        return ""
    chronological = sorted(points, key=lambda row: row.get("observed_on") or date.min)
    quoted = [
        point
        for point in chronological
        if str(point.get("quality") or "") in {QUALITY_OK, QUALITY_SOFT}
        and _quoted_median(point) is not None
    ]
    skipped = len(chronological) - len(quoted)
    if not quoted:
        if skipped:
            return (
                "\n📈 Динамика по дням:\n"
                f"<i>Пропущено дней без выборки: {skipped} "
                "(Avito недоступен или выборка слишком тонкая)</i>"
            )
        return ""
    prev_for_day: dict[Any, Optional[int]] = {}
    last_quoted: Optional[int] = None
    for point in quoted:
        prev_for_day[point.get("observed_on")] = last_quoted
        median = _quoted_median(point)
        if median is not None:
            last_quoted = median

    newest_first = list(reversed(quoted))
    limit = max(1, int(max_lines))
    visible = newest_first[:limit]
    hidden_count = max(0, len(newest_first) - len(visible))

    lines = [
        html.escape(
            format_market_daily_line(
                point,
                previous_median=prev_for_day.get(point.get("observed_on")),
            )
        )
        for point in visible
    ]
    if hidden_count > 0:
        hint = " — полная история в «График и архив»" if has_chart_button else ""
        lines.append(html.escape(f"… ещё {hidden_count} дн.{hint}"))

    footer = ""
    if skipped:
        footer = (
            f"\n<i>Пропущено дней без выборки: {skipped} "
            "(Avito недоступен)</i>"
        )
    return (
        "\n📈 Динамика по дням:\n"
        "<blockquote expandable>"
        + "\n".join(lines)
        + "</blockquote>"
        + footer
    )


def format_shop_vs_market_suffix(
    shop_min_rub: int,
    shop_max_rub: int,
    market_median_rub: Optional[int],
) -> str:
    """Короткая пометка отклонения магазина от медианы рынка."""
    if not market_median_rub or market_median_rub <= 0:
        return ""
    shop_mid = (int(shop_min_rub) + int(shop_max_rub)) / 2.0
    pct = int(round((shop_mid - market_median_rub) * 100.0 / market_median_rub))
    if abs(pct) <= 2:
        return " (в рынке)"
    sign = "+" if pct > 0 else "−"
    return f" ({sign}{abs(pct)}% к медиане)"


def format_market_chart_caption(
    model_display: str,
    series: AggregatedMarketSeries,
    *,
    region: str = "Россия",
    shop_min_rub: Optional[int] = None,
    shop_max_rub: Optional[int] = None,
    shop_count: int = 0,
) -> str:
    """Подпись под PNG-графиком с жёстким контролем лимита Telegram (<= 1024)."""
    period_label = CHART_PERIOD_LABELS.get(series.period, series.period)
    trend = series.trend
    lines = [
        f"📈 <b>{html.escape(model_display)}, б/у</b> · {html.escape(period_label)}",
    ]
    if region:
        lines[0] += f" · {html.escape(region)}"

    if trend is not None:
        med_str = f"Медиана: <b>{_rub(trend.latest_median_rub)}</b>"
        if trend.delta_window_rub is not None and trend.quoted_days >= 2:
            pct = _signed_pct(trend.delta_window_pct)
            delta_txt = (
                f"{_signed_rub(trend.delta_window_rub)} ({pct})"
                if pct
                else _signed_rub(trend.delta_window_rub)
            )
            med_str += f" ({delta_txt})"
        lines.append(med_str)
        lines.append(
            f"Мин / Макс: {_rub(trend.min_rub)} ({trend.min_date.strftime('%d.%m')}) "
            f"– {_rub(trend.max_rub)} ({trend.max_date.strftime('%d.%m')})"
        )
        stat_line = f"Замеров: {trend.quoted_days} дн."
        if trend.skipped_days > 0:
            stat_line += f" · пропусков: {trend.skipped_days}"
        lines.append(stat_line)

    if shop_min_rub is not None and shop_max_rub is not None and shop_count > 0:
        if shop_count == 1 or shop_min_rub == shop_max_rub:
            shop_prices = _rub(shop_min_rub)
        else:
            shop_prices = f"{_rub(shop_min_rub)}–{_rub(shop_max_rub)}"
        suffix = format_shop_vs_market_suffix(
            shop_min_rub,
            shop_max_rub,
            trend.latest_median_rub if trend else None,
        )
        lines.append(f"Магазин ({shop_count} шт): <b>{shop_prices}</b>{suffix}")

    base = "\n".join(lines)

    show_monthly = series.period in {CHART_PERIOD_1Y, CHART_PERIOD_ALL} or len(series.monthly) >= 2
    if show_monthly and series.monthly:
        header = "\n\nПо месяцам:\n"
        month_lines: list[str] = []
        for row in series.monthly:
            entry = html.escape(
                f"{row.label}: {_rub(row.median_rub)} · "
                f"{_rub_k(row.q25_rub)}–{_rub_k(row.q75_rub)} ({row.days_count} дн)"
            )
            candidate = base + header + "\n".join(month_lines + [entry])
            if len(candidate) > _TG_CAPTION_LIMIT - 24:
                remaining = len(series.monthly) - len(month_lines)
                if remaining > 0 and month_lines:
                    more_line = f"… и ещё {remaining} мес."
                    if len(base + header + "\n".join(month_lines + [more_line])) <= _TG_CAPTION_LIMIT:
                        month_lines.append(more_line)
                break
            month_lines.append(entry)
        if month_lines:
            base = base + header + "\n".join(month_lines)

    if len(base) > _TG_CAPTION_LIMIT:
        base = base[: _TG_CAPTION_LIMIT - 1].rstrip() + "…"
    return base
