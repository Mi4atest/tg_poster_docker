from datetime import date, timedelta

from app.bot.utils.market_daily_formatter import (
    format_market_daily_html,
    format_market_daily_line,
    format_market_trend_line,
)
from app.utils.market_daily import (
    CHART_PERIOD_1Y,
    CHART_PERIOD_30D,
    CHART_PERIOD_90D,
    CHART_PERIOD_ALL,
    QUALITY_GAP,
    QUALITY_OK,
    QUALITY_SOFT,
    QUALITY_THIN,
    aggregate_market_points,
    classify_sample_quality,
    quote_is_carried,
    should_replace_daily,
    summarize_market_trend,
)


def test_classify_sample_quality_thresholds():
    assert classify_sample_quality(10) == QUALITY_OK
    assert classify_sample_quality(9) == QUALITY_SOFT
    assert classify_sample_quality(3) == QUALITY_SOFT
    assert classify_sample_quality(2) == QUALITY_THIN
    assert classify_sample_quality(0) == QUALITY_THIN


def test_weaker_daily_point_does_not_replace_stronger():
    assert should_replace_daily(None, QUALITY_GAP) is True
    assert should_replace_daily(QUALITY_OK, QUALITY_OK) is True
    assert should_replace_daily(QUALITY_SOFT, QUALITY_OK) is True
    assert should_replace_daily(QUALITY_OK, QUALITY_SOFT) is False
    assert should_replace_daily(QUALITY_OK, QUALITY_THIN) is False
    assert should_replace_daily(QUALITY_OK, QUALITY_GAP) is False
    assert should_replace_daily(QUALITY_THIN, QUALITY_GAP) is False
    assert should_replace_daily(QUALITY_GAP, QUALITY_THIN) is True


def test_quote_is_carried_when_today_is_thin_but_numbers_remain():
    from datetime import datetime

    assert quote_is_carried(quote_quality=QUALITY_OK, used_count=2, has_summary=True) is True
    assert quote_is_carried(quote_quality=QUALITY_OK, used_count=14, has_summary=True) is False
    assert quote_is_carried(quote_quality=QUALITY_THIN, used_count=2, has_summary=True) is False
    assert quote_is_carried(quote_quality=QUALITY_OK, used_count=2, has_summary=False) is False
    older = datetime(2026, 10, 11, 12, 0, 0)
    newer = datetime(2026, 10, 22, 12, 0, 0)
    assert (
        quote_is_carried(
            quote_quality=QUALITY_OK,
            used_count=24,
            has_summary=True,
            quote_as_of=older,
            fetched_at=newer,
        )
        is True
    )


def test_daily_line_and_html_newest_first_with_delta():
    points = [
        {
            "observed_on": date(2026, 8, 28),
            "quality": QUALITY_OK,
            "median_rub": 8_200,
            "q25_rub": 7_500,
            "q75_rub": 9_000,
            "used_count": 34,
        },
        {
            "observed_on": date(2026, 8, 29),
            "quality": QUALITY_THIN,
            "used_count": 2,
        },
        {
            "observed_on": date(2026, 8, 30),
            "quality": QUALITY_OK,
            "median_rub": 7_900,
            "q25_rub": 7_000,
            "q75_rub": 8_800,
            "used_count": 28,
        },
        {
            "observed_on": date(2026, 8, 31),
            "quality": QUALITY_GAP,
            "used_count": 0,
        },
    ]
    html = format_market_daily_html(points)
    assert "31.08" not in html
    assert "29.08" not in html
    assert html.index("30.08") < html.index("28.08")
    assert "7 900 ₽ · 7 000 ₽–8 800 ₽  (28) −300" in html
    assert "Пропущено дней без выборки: 2" in html
    assert "нет данных" not in html
    assert format_market_daily_html([]) == ""
    assert "≈" in format_market_daily_line(
        {
            "observed_on": date(2026, 8, 30),
            "quality": QUALITY_SOFT,
            "median_rub": 8_000,
            "q25_rub": 7_000,
            "q75_rub": 9_000,
            "used_count": 5,
        }
    )


def test_summarize_trend_and_format_line():
    points = [
        {"observed_on": date(2026, 11, 17), "quality": QUALITY_OK, "median_rub": 50_000, "q25_rub": 49_000, "q75_rub": 52_000, "used_count": 12},
        {"observed_on": date(2026, 11, 18), "quality": QUALITY_GAP, "used_count": 0},
        {"observed_on": date(2026, 11, 26), "quality": QUALITY_OK, "median_rub": 45_995, "q25_rub": 40_000, "q75_rub": 49_000, "used_count": 16},
        {"observed_on": date(2026, 11, 27), "quality": QUALITY_OK, "median_rub": 44_000, "q25_rub": 42_990, "q75_rub": 47_490, "used_count": 16},
    ]
    trend = summarize_market_trend(points)
    assert trend is not None
    assert trend.latest_median_rub == 44_000
    assert trend.delta_window_rub == -6_000
    assert trend.delta_window_pct == -12.0
    assert trend.window_days == 10
    assert trend.delta_prev_rub == -1_995
    assert trend.delta_prev_days == 1
    assert trend.skipped_days == 1

    line = format_market_trend_line(points)
    assert "−6 000 ₽ (−12%)" in line
    assert "ко вчера −1 995 ₽" in line
    assert format_market_trend_line(points[:1]) == ""


def test_aggregate_market_points_day_week_month():
    start = date(2025, 1, 1)
    # 400 дней истории
    many = [
        {
            "observed_on": start + timedelta(days=i),
            "quality": QUALITY_OK,
            "median_rub": 50_000 - i * 10,
            "q25_rub": 47_000 - i * 10,
            "q75_rub": 53_000 - i * 10,
            "used_count": 15,
        }
        for i in range(400)
    ]

    s30 = aggregate_market_points(many[-30:], CHART_PERIOD_30D)
    assert s30.granularity == "day"
    assert len(s30.points) == 30

    s90 = aggregate_market_points(many[-90:], CHART_PERIOD_90D)
    assert s90.granularity == "week"
    assert 12 <= len(s90.points) <= 15

    s1y = aggregate_market_points(many[-365:], CHART_PERIOD_1Y)
    assert s1y.granularity == "month"
    assert 12 <= len(s1y.points) <= 13

    sall = aggregate_market_points(many, CHART_PERIOD_ALL)
    assert sall.granularity == "month"
    assert len(sall.monthly) >= 13
    # помесячная сводка от свежих к старым
    assert (sall.monthly[0].year, sall.monthly[0].month) > (
        sall.monthly[-1].year,
        sall.monthly[-1].month,
    )


def test_list_market_daily_days_none_returns_full_history(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.api.models.avito_market_daily import AvitoMarketDaily
    from app.api.models.avito_market_snapshot import AvitoMarketSnapshot
    from app.db import avito_market_queries as qmod

    engine = create_engine("sqlite:///:memory:")
    AvitoMarketSnapshot.__table__.create(bind=engine)
    AvitoMarketDaily.__table__.create(bind=engine)
    TestSession = sessionmaker(bind=engine)
    monkeypatch.setattr(qmod, "SessionLocal", TestSession)

    db = TestSession()
    try:
        db.add_all(
            [
                AvitoMarketDaily(
                    model="iPhone 15 Pro Max",
                    memory_gb=256,
                    region="Россия",
                    observed_on=date(2024, 5, 10),
                    median_rub=80_000,
                    q25_rub=76_000,
                    q75_rub=84_000,
                    used_count=15,
                    total_count=30,
                    quality=QUALITY_OK,
                ),
                AvitoMarketDaily(
                    model="iPhone 15 Pro Max",
                    memory_gb=256,
                    region="Россия",
                    observed_on=qmod.observed_on_msk(qmod._utcnow()),
                    median_rub=44_000,
                    q25_rub=42_990,
                    q75_rub=47_490,
                    used_count=16,
                    total_count=30,
                    quality=QUALITY_OK,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    last30 = qmod.list_market_daily("iPhone 15 Pro Max", 256, days=30)
    all_rows = qmod.list_market_daily("iPhone 15 Pro Max", 256, days=None)
    assert len(last30) == 1
    assert len(all_rows) == 2
    assert all_rows[0]["observed_on"] == date(2024, 5, 10)
