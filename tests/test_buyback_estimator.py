"""Юнит-тесты формулы выкупа б/у iPhone."""
from __future__ import annotations

from app.utils.buyback_estimator import (
    UsedSalesSummary,
    UsedStockSummary,
    estimate_buyback,
    format_buyback_compact_line,
    format_buyback_header_html,
    format_buyback_suffix_short,
)


def test_expected_sale_blends_sales_and_avito_with_cap():
    sales = UsedSalesSummary(sold_count=4, median_sale_rub=90_000, median_days=7)
    stock = UsedStockSummary(count=0)
    verdict = estimate_buyback(
        market_median_rub=70_000,
        sales=sales,
        stock=stock,
        margin_pct=13,
        min_margin_rub=3000,
    )
    assert verdict is not None
    # 0.6*90k + 0.4*70k = 82k, но потолок +12% к Avito = 78400
    assert verdict.expected_sale_rub == 78_400
    assert verdict.source == "sales+avito"
    assert verdict.signal == "green"


def test_expected_sale_single_sale_weights_avito_more():
    sales = UsedSalesSummary(sold_count=1, median_sale_rub=80_000, median_days=5)
    verdict = estimate_buyback(
        market_median_rub=70_000,
        sales=sales,
        stock=UsedStockSummary(count=0),
        margin_pct=13,
        min_margin_rub=3000,
    )
    assert verdict is not None
    assert verdict.expected_sale_rub == round(0.35 * 80_000 + 0.65 * 70_000)
    assert verdict.source == "sale+avito"
    assert verdict.signal == "green"


def test_fallback_avito_only_and_sales_only_and_stock_only():
    avito_only = estimate_buyback(
        market_median_rub=50_000,
        sales=UsedSalesSummary(),
        stock=UsedStockSummary(count=0),
    )
    assert avito_only is not None
    assert avito_only.expected_sale_rub == 50_000
    assert avito_only.source == "avito"

    sales_only = estimate_buyback(
        market_median_rub=None,
        sales=UsedSalesSummary(sold_count=3, median_sale_rub=48_000, median_days=6),
        stock=UsedStockSummary(count=0),
    )
    assert sales_only is not None
    assert sales_only.expected_sale_rub == 48_000
    assert sales_only.source == "sales"

    stock_only = estimate_buyback(
        market_median_rub=None,
        sales=UsedSalesSummary(),
        stock=UsedStockSummary(count=2, median_rub=45_000, min_rub=44_000, max_rub=46_000),
    )
    assert stock_only is not None
    assert stock_only.expected_sale_rub == 45_000
    assert stock_only.source == "stock"


def test_min_margin_rub_floor_and_round_down_to_500():
    verdict = estimate_buyback(
        market_median_rub=20_000,
        sales=UsedSalesSummary(),
        stock=UsedStockSummary(count=0),
        margin_pct=10,
        min_margin_rub=3000,
    )
    assert verdict is not None
    # 10% от 20к = 2к, но пол 3к → buyback = 17000 → 17000
    assert verdict.margin_rub_applied == 3000
    assert verdict.buyback_max_rub == 17_000

    uneven = estimate_buyback(
        market_median_rub=50_700,
        sales=UsedSalesSummary(),
        stock=UsedStockSummary(count=0),
        margin_pct=13,
        min_margin_rub=3000,
    )
    assert uneven is not None
    # margin = max(3000, round(50700*0.13)=6591) = 6591 → 44109 → 44000
    assert uneven.buyback_max_rub == 44_000
    assert uneven.buyback_max_rub % 500 == 0


def test_signal_red_many_in_stock_and_slow_sales():
    red_stock = estimate_buyback(
        market_median_rub=60_000,
        sales=UsedSalesSummary(sold_count=2, median_sale_rub=58_000, median_days=8),
        stock=UsedStockSummary(count=3, median_rub=59_000),
    )
    assert red_stock is not None
    assert red_stock.signal == "red"
    assert red_stock.margin_pct_applied == 17  # 13 + 4

    red_slow = estimate_buyback(
        market_median_rub=60_000,
        sales=UsedSalesSummary(sold_count=3, median_sale_rub=58_000, median_days=25),
        stock=UsedStockSummary(count=1),
    )
    assert red_slow is not None
    assert red_slow.signal == "red"
    assert "долго" in red_slow.signal_reason

    red_trend = estimate_buyback(
        market_median_rub=60_000,
        market_trend_pct=-8.0,
        sales=UsedSalesSummary(sold_count=2, median_sale_rub=58_000, median_days=5),
        stock=UsedStockSummary(count=0),
    )
    assert red_trend is not None
    assert red_trend.signal == "red"


def test_signal_yellow_no_sales_and_green_fast():
    yellow = estimate_buyback(
        market_median_rub=55_000,
        sales=UsedSalesSummary(),
        stock=UsedStockSummary(count=1, median_rub=56_000),
    )
    assert yellow is not None
    assert yellow.signal == "yellow"
    assert yellow.margin_pct_applied == 13

    green = estimate_buyback(
        market_median_rub=55_000,
        sales=UsedSalesSummary(sold_count=3, median_sale_rub=54_000, median_days=5),
        stock=UsedStockSummary(count=1),
    )
    assert green is not None
    assert green.signal == "green"


def test_none_without_any_price_source():
    assert (
        estimate_buyback(
            market_median_rub=None,
            sales=UsedSalesSummary(),
            stock=UsedStockSummary(),
        )
        is None
    )


def test_format_helpers_contain_buyback_and_sales():
    verdict = estimate_buyback(
        market_median_rub=70_000,
        sales=UsedSalesSummary(
            sold_count=4,
            median_sale_rub=68_000,
            median_days=6,
        ),
        stock=UsedStockSummary(count=1, min_rub=72_000, max_rub=72_000, median_rub=72_000),
        margin_pct=13,
        min_margin_rub=3000,
    )
    assert verdict is not None
    header = format_buyback_header_html(
        verdict,
        UsedSalesSummary(sold_count=4, median_sale_rub=68_000, median_days=6),
        UsedStockSummary(count=1, min_rub=72_000, max_rub=72_000),
    )
    assert "Выкуп до" in header
    assert "За 60д: 4 прод." in header
    assert "В наличии: 1 шт" in header

    compact = format_buyback_compact_line(
        verdict,
        UsedSalesSummary(sold_count=4, median_sale_rub=68_000, median_days=6),
        UsedStockSummary(count=1, min_rub=72_000, max_rub=72_000),
    )
    assert "Выкуп до" in compact
    assert "прод./60д" in compact

    suffix = format_buyback_suffix_short(verdict)
    assert "выкуп до" in suffix
