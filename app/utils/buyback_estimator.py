"""Единый расчёт цены выкупа б/у iPhone по рынку Avito, архиву продаж и наличию."""
from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Literal, Optional

BuybackSignal = Literal["green", "yellow", "red"]

DEFAULT_MARGIN_PCT = 13
DEFAULT_MIN_MARGIN_RUB = 3000
BUYBACK_ROUND_STEP = 500
SALES_WINDOW_DAYS = 60


@dataclass(frozen=True)
class UsedSalesSummary:
    sold_count: int = 0
    median_sale_rub: Optional[int] = None
    min_sale_rub: Optional[int] = None
    max_sale_rub: Optional[int] = None
    median_days: Optional[int] = None
    last_sold_at: Optional[datetime] = None
    last_sale_rub: Optional[int] = None


@dataclass(frozen=True)
class UsedStockSummary:
    count: int = 0
    min_rub: Optional[int] = None
    max_rub: Optional[int] = None
    median_rub: Optional[int] = None
    max_days_on_shelf: Optional[int] = None


@dataclass(frozen=True)
class BuybackVerdict:
    buyback_max_rub: int
    expected_sale_rub: int
    signal: BuybackSignal
    signal_reason: str
    margin_pct_applied: int
    margin_rub_applied: int
    source: str


def summarize_sale_prices(
    prices: list[int],
    days_vals: list[int],
    *,
    last_sold_at: Optional[datetime] = None,
    last_sale_rub: Optional[int] = None,
) -> UsedSalesSummary:
    if not prices:
        return UsedSalesSummary()
    return UsedSalesSummary(
        sold_count=len(prices),
        median_sale_rub=int(median(prices)),
        min_sale_rub=min(prices),
        max_sale_rub=max(prices),
        median_days=int(median(days_vals)) if days_vals else None,
        last_sold_at=last_sold_at,
        last_sale_rub=last_sale_rub,
    )


def summarize_stock_prices(
    prices: list[int],
    *,
    max_days_on_shelf: Optional[int] = None,
) -> UsedStockSummary:
    if not prices:
        return UsedStockSummary(count=0, max_days_on_shelf=max_days_on_shelf)
    return UsedStockSummary(
        count=len(prices),
        min_rub=min(prices),
        max_rub=max(prices),
        median_rub=int(median(prices)),
        max_days_on_shelf=max_days_on_shelf,
    )


def _resolve_expected_sale_rub(
    *,
    market_median_rub: Optional[int],
    sales: UsedSalesSummary,
    stock: UsedStockSummary,
) -> tuple[Optional[int], str]:
    market = int(market_median_rub) if market_median_rub and market_median_rub > 0 else None
    sale_med = (
        int(sales.median_sale_rub)
        if sales.median_sale_rub and sales.median_sale_rub > 0
        else None
    )
    stock_med = (
        int(stock.median_rub) if stock.median_rub and stock.median_rub > 0 else None
    )

    if sale_med is not None and market is not None and sales.sold_count >= 2:
        blended = round(0.6 * sale_med + 0.4 * market)
        capped = min(blended, round(market * 1.12))
        return max(1, capped), "sales+avito"
    if sale_med is not None and market is not None and sales.sold_count == 1:
        blended = round(0.35 * sale_med + 0.65 * market)
        return max(1, blended), "sale+avito"
    if market is not None:
        return market, "avito"
    if sale_med is not None:
        return sale_med, "sales"
    if stock_med is not None:
        return stock_med, "stock"
    return None, "none"


def _classify_signal(
    *,
    sales: UsedSalesSummary,
    stock: UsedStockSummary,
    market_trend_pct: Optional[float],
) -> tuple[BuybackSignal, str, int]:
    """Возвращает (signal, reason, extra_margin_pct)."""
    stock_count = max(0, int(stock.count or 0))
    sold = max(0, int(sales.sold_count or 0))
    median_days = sales.median_days
    trend = float(market_trend_pct) if market_trend_pct is not None else None

    if stock_count >= 3:
        return "red", "много в наличии", 4
    if stock_count >= 2 and sold == 0:
        return "red", "много в наличии, продаж нет", 4
    if sold >= 2 and median_days is not None and median_days > 21:
        return "red", "долго продаётся", 4
    if trend is not None and trend <= -7:
        return "red", "рынок падает", 4

    green_ok = (
        stock_count <= 1
        and (trend is None or trend > -5)
        and (
            (sold >= 2 and median_days is not None and median_days <= 14)
            or (stock_count == 0 and sold >= 1)
        )
    )
    if green_ok:
        reason = "ходовая" if sold >= 2 else "дефицит на витрине"
        return "green", reason, 0

    if stock_count >= 2 or (trend is not None and trend <= -4):
        reason = "много в наличии" if stock_count >= 2 else "рынок мягкий"
        return "yellow", reason, 2
    if sold == 0:
        return "yellow", "продаж за 60д нет", 0
    return "yellow", "средняя ликвидность", 0


def estimate_buyback(
    *,
    market_median_rub: Optional[int] = None,
    market_trend_pct: Optional[float] = None,
    sales: Optional[UsedSalesSummary] = None,
    stock: Optional[UsedStockSummary] = None,
    margin_pct: int = DEFAULT_MARGIN_PCT,
    min_margin_rub: int = DEFAULT_MIN_MARGIN_RUB,
) -> Optional[BuybackVerdict]:
    sales = sales or UsedSalesSummary()
    stock = stock or UsedStockSummary()
    expected, source = _resolve_expected_sale_rub(
        market_median_rub=market_median_rub,
        sales=sales,
        stock=stock,
    )
    if expected is None or expected <= 0:
        return None

    signal, reason, extra_pct = _classify_signal(
        sales=sales,
        stock=stock,
        market_trend_pct=market_trend_pct,
    )
    base_pct = max(5, min(35, int(margin_pct)))
    effective_pct = max(5, min(45, base_pct + extra_pct))
    floor_rub = max(1000, min(30_000, int(min_margin_rub)))
    margin_rub = max(floor_rub, round(expected * effective_pct / 100.0))
    raw_buyback = expected - margin_rub
    if raw_buyback <= 0:
        return None
    buyback = (raw_buyback // BUYBACK_ROUND_STEP) * BUYBACK_ROUND_STEP
    if buyback <= 0:
        return None
    return BuybackVerdict(
        buyback_max_rub=int(buyback),
        expected_sale_rub=int(expected),
        signal=signal,
        signal_reason=reason,
        margin_pct_applied=int(effective_pct),
        margin_rub_applied=int(margin_rub),
        source=source,
    )


def _rub(value: int) -> str:
    return f"{int(value):,}".replace(",", " ") + " ₽"


def _rub_k(value: int) -> str:
    val = int(value)
    if val >= 10_000:
        if val % 1_000 == 0:
            return f"{val // 1_000}к"
        return f"{val / 1_000:.1f}к".replace(".0к", "к")
    return f"{val:,}".replace(",", " ")


def _signal_icon(signal: BuybackSignal) -> str:
    return {"green": "🟢", "yellow": "🟡", "red": "🔴"}.get(signal, "🟡")


def _sales_compact(sales: UsedSalesSummary) -> str:
    if sales.sold_count <= 0:
        return "продаж за 60д нет"
    bits = [f"{sales.sold_count} прод./60д"]
    if sales.median_sale_rub:
        bits.append(f"~{_rub_k(sales.median_sale_rub)}")
    if sales.median_days is not None:
        bits.append(f"~{sales.median_days} дн")
    return " · ".join(bits)


def _stock_compact(stock: UsedStockSummary) -> str:
    if stock.count <= 0:
        return "в наличии 0"
    if stock.min_rub is not None and stock.max_rub is not None:
        if stock.min_rub == stock.max_rub:
            prices = _rub_k(stock.min_rub)
        else:
            prices = f"{_rub_k(stock.min_rub)}–{_rub_k(stock.max_rub)}"
        return f"в наличии {stock.count} ({prices})"
    return f"в наличии {stock.count}"


def format_buyback_header_html(
    verdict: BuybackVerdict,
    sales: Optional[UsedSalesSummary] = None,
    stock: Optional[UsedStockSummary] = None,
) -> str:
    """Две строки для шапки отчёта «Оценка рынка Avito»."""
    sales = sales or UsedSalesSummary()
    stock = stock or UsedStockSummary()
    icon = _signal_icon(verdict.signal)
    reason = ""
    if verdict.signal_reason and verdict.signal in {"green", "red"}:
        reason = f" · {html.escape(verdict.signal_reason)}"
    line1 = (
        f"{icon} Выкуп до <b>{html.escape(_rub(verdict.buyback_max_rub))}</b>"
        f" · продажа ~{html.escape(_rub(verdict.expected_sale_rub))}{reason}"
    )
    sales_bit = (
        f"За 60д: {sales.sold_count} прод."
        if sales.sold_count > 0
        else "За 60д: продаж не было"
    )
    if sales.sold_count > 0:
        detail: list[str] = []
        if sales.median_sale_rub:
            detail.append(f"~{_rub(sales.median_sale_rub)}")
        if sales.median_days is not None:
            detail.append(f"~{sales.median_days} дн")
        if detail:
            sales_bit += f" ({', '.join(detail)})"
    stock_bit = f"В наличии: {stock.count} шт"
    if stock.count > 0 and stock.min_rub is not None and stock.max_rub is not None:
        if stock.min_rub == stock.max_rub:
            stock_bit += f" ({_rub(stock.min_rub)})"
        else:
            stock_bit += f" ({_rub(stock.min_rub)}–{_rub(stock.max_rub)})"
    line2 = f"{html.escape(sales_bit)} · {html.escape(stock_bit)}"
    return f"{line1}\n{line2}"


def format_buyback_compact_line(
    verdict: BuybackVerdict,
    sales: Optional[UsedSalesSummary] = None,
    stock: Optional[UsedStockSummary] = None,
    *,
    include_stock: bool = True,
) -> str:
    """Одна строка для карточки товара / уровня модели."""
    sales = sales or UsedSalesSummary()
    stock = stock or UsedStockSummary()
    icon = _signal_icon(verdict.signal)
    parts = [
        f"{icon} Выкуп до {_rub(verdict.buyback_max_rub)}",
        f"продажа ~{_rub_k(verdict.expected_sale_rub)}",
        _sales_compact(sales),
    ]
    if include_stock:
        parts.append(_stock_compact(stock))
    return " · ".join(parts)


def format_buyback_suffix_short(verdict: BuybackVerdict) -> str:
    """Короткий суффикс для уровня серии: · 🟢 выкуп до 68к."""
    icon = _signal_icon(verdict.signal)
    return f"{icon} выкуп до {_rub_k(verdict.buyback_max_rub)}"
