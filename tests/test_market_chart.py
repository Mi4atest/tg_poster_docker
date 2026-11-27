from datetime import date, timedelta
import io

from PIL import Image

from app.bot.handlers.iphone_market_price import _chart_keyboard, _result_keyboard
from app.bot.utils.market_chart_renderer import (
    CHART_HEIGHT,
    CHART_WIDTH,
    render_market_chart_png,
)
from app.bot.utils.market_daily_formatter import format_market_chart_caption
from app.utils.market_daily import (
    CHART_PERIOD_30D,
    CHART_PERIOD_ALL,
    QUALITY_GAP,
    QUALITY_OK,
    QUALITY_SOFT,
    aggregate_market_points,
)


def _assert_valid_png(raw: bytes) -> None:
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(raw)) as img:
        assert img.format == "PNG"
        assert img.size == (CHART_WIDTH, CHART_HEIGHT)


def test_render_chart_single_point_and_empty():
    empty_series = aggregate_market_points([], CHART_PERIOD_30D)
    _assert_valid_png(render_market_chart_png("iPhone 15 Pro Max 256 ГБ", empty_series))

    one_point = [
        {
            "observed_on": date(2026, 11, 27),
            "quality": QUALITY_OK,
            "median_rub": 44_000,
            "q25_rub": 42_990,
            "q75_rub": 47_490,
            "used_count": 16,
        }
    ]
    series = aggregate_market_points(one_point, CHART_PERIOD_30D)
    png = render_market_chart_png(
        "iPhone 15 Pro Max 256 ГБ",
        series,
        shop_min_rub=53_900,
        shop_max_rub=54_900,
    )
    _assert_valid_png(png)


def test_render_chart_with_gaps_soft_and_shop():
    points = [
        {"observed_on": date(2026, 11, 17), "quality": QUALITY_OK, "median_rub": 50_000, "q25_rub": 49_000, "q75_rub": 52_248, "used_count": 12},
        {"observed_on": date(2026, 11, 18), "quality": QUALITY_GAP, "used_count": 0},
        {"observed_on": date(2026, 11, 19), "quality": QUALITY_OK, "median_rub": 48_900, "q25_rub": 45_625, "q75_rub": 52_748, "used_count": 18},
        {"observed_on": date(2026, 11, 20), "quality": QUALITY_OK, "median_rub": 50_950, "q25_rub": 48_242, "q75_rub": 52_875, "used_count": 12},
        {"observed_on": date(2026, 11, 21), "quality": QUALITY_SOFT, "median_rub": 49_990, "q25_rub": 48_980, "q75_rub": 50_990, "used_count": 9},
        {"observed_on": date(2026, 11, 22), "quality": QUALITY_OK, "median_rub": 50_990, "q25_rub": 44_500, "q75_rub": 54_500, "used_count": 17},
        {"observed_on": date(2026, 11, 27), "quality": QUALITY_OK, "median_rub": 44_000, "q25_rub": 42_990, "q75_rub": 47_490, "used_count": 16},
    ]
    series = aggregate_market_points(points, CHART_PERIOD_30D)
    png = render_market_chart_png(
        "iPhone 15 Pro Max 256 ГБ",
        series,
        shop_min_rub=53_900,
        shop_max_rub=54_900,
    )
    _assert_valid_png(png)

    # без цены магазина
    png_no_shop = render_market_chart_png("iPhone 15 Pro Max 256 ГБ", series)
    _assert_valid_png(png_no_shop)


def test_render_multiyear_chart_and_caption_stays_within_telegram_limit():
    start = date(2024, 1, 1)
    # 3 года данных (~36 месяцев)
    points = [
        {
            "observed_on": start + timedelta(days=i * 3),
            "quality": QUALITY_OK,
            "median_rub": 85_000 - i * 110,
            "q25_rub": 81_000 - i * 110,
            "q75_rub": 89_000 - i * 110,
            "used_count": 15,
        }
        for i in range(365)
    ]
    series = aggregate_market_points(points, CHART_PERIOD_ALL)
    assert series.granularity == "month"
    assert len(series.monthly) >= 35

    png = render_market_chart_png(
        "iPhone 15 Pro Max 256 ГБ",
        series,
        shop_min_rub=53_900,
        shop_max_rub=54_900,
    )
    _assert_valid_png(png)

    caption = format_market_chart_caption(
        "iPhone 15 Pro Max 256 ГБ",
        series,
        shop_min_rub=53_900,
        shop_max_rub=54_900,
        shop_count=3,
    )
    assert len(caption) <= 1024
    assert "По месяцам:" in caption
    assert "Магазин (3 шт):" in caption


def test_chart_and_result_callback_data_under_64_bytes():
    for kb in (
        _chart_keyboard(999_999_999, CHART_PERIOD_30D),
        _result_keyboard(history_page="m:123", snapshot_id=999_999_999),
        _result_keyboard(offer_watchlist=True, snapshot_id=999_999_999),
    ):
        for row in kb.inline_keyboard:
            for btn in row:
                assert len((btn.callback_data or "").encode("utf-8")) <= 64
