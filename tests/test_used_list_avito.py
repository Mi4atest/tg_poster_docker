import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.models.avito_market_daily import AvitoMarketDaily
from app.api.models.avito_market_snapshot import AvitoMarketSnapshot
from app.bot.handlers import iphone_market_price as market_handler
from app.bot.keyboards.product_keyboard import (
    get_iphone_model_products_keyboard,
    get_product_detail_keyboard,
)
from app.bot.utils.used_list_avito import (
    AvitoConfigQuote,
    build_avito_config_quotes,
    extract_used_configs_from_products,
    format_model_avito_block_html,
    format_product_avito_hint_rich,
    format_series_avito_block_html,
    merge_used_market_configs,
    models_for_used_version,
    parse_product_price_rub,
)
from app.db import avito_market_queries as qmod
from app.services.iphone_market_price_service import MarketPriceEstimate
from app.utils.buyback_estimator import (
    BuybackVerdict,
    UsedSalesSummary,
    UsedStockSummary,
    estimate_buyback,
)
from app.utils.iphone_market_query import parse_iphone_market_query
from app.utils.market_daily import QUALITY_OK
from app.utils.price_stats import PriceSummary


def _make_quote(
    model: str = "iPhone 15 Pro Max",
    memory_gb: int = 256,
    snapshot_id: int = 10,
    median_rub: int = 44_000,
    q25_rub: int = 42_990,
    q75_rub: int = 47_490,
    trend_pct: int | None = -12,
    trend_delta_rub: int | None = -6_000,
    with_buyback: bool = False,
) -> AvitoConfigQuote:
    sales = UsedSalesSummary(sold_count=3, median_sale_rub=43_000, median_days=7)
    stock = UsedStockSummary(count=1, min_rub=45_000, max_rub=45_000, median_rub=45_000)
    verdict = None
    if with_buyback:
        verdict = estimate_buyback(
            market_median_rub=median_rub,
            market_trend_pct=float(trend_pct) if trend_pct is not None else None,
            sales=sales,
            stock=stock,
        )
    return AvitoConfigQuote(
        model=model,
        memory_gb=memory_gb,
        snapshot_id=snapshot_id,
        median_rub=median_rub,
        q25_rub=q25_rub,
        q75_rub=q75_rub,
        as_of=datetime(2026, 11, 27, 9, 32, tzinfo=timezone.utc),
        trend_pct=trend_pct,
        trend_delta_rub=trend_delta_rub,
        buyback_verdict=verdict,
        sales_summary=sales if with_buyback else None,
        stock_summary=stock if with_buyback else None,
    )


def test_parse_product_price_and_extract_configs():
    assert parse_product_price_rub("53 900₽") == 53_900
    assert parse_product_price_rub("44000 ₽") == 44_000
    assert parse_product_price_rub(39_900) == 39_900
    assert parse_product_price_rub("") is None

    products = [
        {"name": "iPhone 15 Pro Max 512Gb синий 8080", "collection_name": "iPhone б/у"},
        {"name": "iPhone 15 Pro Max 256Gb чёрный 8889", "collection_name": "iPhone б/у"},
        {"name": "iPhone 15 Pro 128Gb синий 4804", "collection_name": "iPhone б/у"},
        {"name": "iPhone 15 Pro Max 256Gb синий 8877", "collection_name": "iPhone б/у"},
        {"name": "AirPods Max USB-C", "collection_name": "Другие"},
    ]
    configs = extract_used_configs_from_products(products)
    assert configs == [
        ("iPhone 15 Pro", 128),
        ("iPhone 15 Pro Max", 256),
        ("iPhone 15 Pro Max", 512),
    ]


def test_merge_stock_and_tracked_configs_and_version_models():
    stock = [("iPhone 15 Pro Max", 256)]
    tracked = [("iPhone 15 Pro Max", 512), ("iPhone 15", 128), ("iPhone 14", 128)]
    assert merge_used_market_configs(stock, tracked) == [
        ("iPhone 14", 128),
        ("iPhone 15", 128),
        ("iPhone 15 Pro Max", 256),
        ("iPhone 15 Pro Max", 512),
    ]
    assert models_for_used_version("15", tracked) == {"iPhone 15", "iPhone 15 Pro Max"}


def test_series_block_open_under_limit_and_collapsible_above():
    short = [
        _make_quote("iPhone 15 Pro", 128, 1, 41_000, 39_000, 43_000, -4, -1_500),
        _make_quote("iPhone 15 Pro Max", 256, 2, 44_000, 42_990, 47_490, -12, -6_000),
    ]
    html_open = format_series_avito_block_html(short)
    assert "Выкуп и рынок (б/у):" in html_open
    assert "<blockquote>" in html_open
    assert "15 Pro Max" in html_open
    assert "256 ГБ" in html_open
    assert "Avito ~44 000 ₽" in html_open

    many = [
        _make_quote("iPhone 15", 128, 1),
        _make_quote("iPhone 15", 256, 2),
        _make_quote("iPhone 15 Pro", 128, 3),
        _make_quote("iPhone 15 Pro", 256, 4),
        _make_quote("iPhone 15 Pro Max", 256, 5),
        _make_quote("iPhone 15 Pro Max", 512, 6),
    ]
    html_collapsed = format_series_avito_block_html(many)
    assert "<blockquote expandable>" in html_collapsed
    assert "(6 конфиг.)" in html_collapsed


def test_model_block_and_rich_product_card_hint():
    quotes = [
        _make_quote("iPhone 15 Pro Max", 256, 2, 44_000, 42_990, 47_490, -12, -6_000),
        _make_quote("iPhone 15 Pro Max", 512, 3, 52_000, 49_000, 55_000, 0, 0),
    ]
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    block = format_model_avito_block_html(quotes, now=now)
    assert "<blockquote>" in block
    assert "<b>256 ГБ</b>" in block
    assert "Avito: ~44 000 ₽ (42 990 ₽–47 490 ₽), за месяц −12%" in block
    assert "<b>512 ГБ</b>" in block
    assert "Avito: ~52 000 ₽ (49 000 ₽–55 000 ₽), за месяц без изменений" in block
    stale = format_model_avito_block_html(quotes, now=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc))
    assert "данные от 27.11" in stale

    with_buyback = [
        _make_quote(
            "iPhone 15 Pro Max",
            256,
            2,
            44_000,
            42_990,
            47_490,
            -12,
            -6_000,
            with_buyback=True,
        )
    ]
    block_bb = format_model_avito_block_html(with_buyback, now=now)
    assert "Выкупать до" in block_bb
    assert "Мы продали:" in block_bb
    assert "В наличии:" in block_bb
    assert "Avito:" in block_bb
    assert "Что значат цвета выкупа" in block_bb
    assert "продажа ~" not in block_bb

    series_bb = format_series_avito_block_html(with_buyback)
    assert "выкуп до" in series_bb
    assert "Что значат цвета выкупа" in series_bb

    snapshot = {
        "id": 77,
        "median_rub": 44_000,
        "q25_rub": 42_990,
        "q75_rub": 47_490,
        "fetched_at": datetime(2026, 11, 27, 9, 32, tzinfo=timezone.utc),
    }
    daily = [
        {"observed_on": date(2026, 11, 17), "quality": QUALITY_OK, "median_rub": 50_000, "q25_rub": 49_000, "q75_rub": 52_000, "used_count": 12},
        {"observed_on": date(2026, 11, 27), "quality": QUALITY_OK, "median_rub": 44_000, "q25_rub": 42_990, "q75_rub": 47_490, "used_count": 16},
    ]
    hint = format_product_avito_hint_rich(snapshot, daily_points=daily, product_price_raw="54 500₽")
    assert hint == "📊 Avito: <b>44 000 ₽</b> (43к–47.5к) · 📉 −12% · ваш +24% · 27.11\n"

    in_market = format_product_avito_hint_rich(snapshot, daily_points=[], product_price_raw="44 500₽")
    assert "в рынке" in in_market

    verdict = BuybackVerdict(
        buyback_max_rub=38_000,
        expected_sale_rub=44_000,
        signal="yellow",
        signal_reason="средняя ликвидность",
        margin_pct_applied=13,
        margin_rub_applied=5720,
        source="avito",
    )
    hint_bb = format_product_avito_hint_rich(
        snapshot,
        daily_points=daily,
        product_price_raw="54 500₽",
        buyback_verdict=verdict,
        sales_summary=UsedSalesSummary(sold_count=2, median_sale_rub=43_000, median_days=8),
        stock_summary=UsedStockSummary(count=1, min_rub=45_000, max_rub=45_000),
    )
    assert "📊 Avito:" in hint_bb
    assert "Выкуп до" in hint_bb
    assert "прод./60д" in hint_bb


def test_model_products_keyboard_avito_rows():
    products = [{"id": 1, "name": "15 Pro Max 256Gb чёрный"}]

    kb_none = get_iphone_model_products_keyboard(products, "iPhone 15 Pro Max", version="15")
    cbs_none = [b.callback_data for row in kb_none.inline_keyboard for b in row]
    assert not any((cb or "").startswith("avito_market_") for cb in cbs_none)

    kb_one = get_iphone_model_products_keyboard(
        products,
        "iPhone 15 Pro Max",
        version="15",
        avito_quotes=[_make_quote(memory_gb=256, snapshot_id=77)],
    )
    pairs_one = [(b.text, b.callback_data) for row in kb_one.inline_keyboard for b in row]
    assert ("📊 Отчёт 256ГБ", "avito_market_open:77:u") in pairs_one
    assert ("📈 График 256ГБ", "avito_market_chart:77:30d") in pairs_one

    kb_zero = get_iphone_model_products_keyboard(
        products,
        "iPhone 15 Pro Max",
        version="15",
        avito_quotes=[_make_quote(memory_gb=256, snapshot_id=0)],
    )
    cbs_zero = [b.callback_data for row in kb_zero.inline_keyboard for b in row]
    assert not any((cb or "").startswith("avito_market_") for cb in cbs_zero)

    kb_two = get_iphone_model_products_keyboard(
        products,
        "iPhone 15 Pro Max",
        version="15",
        avito_quotes=[
            _make_quote(memory_gb=256, snapshot_id=77),
            _make_quote(memory_gb=512, snapshot_id=88),
        ],
    )
    pairs_two = [(b.text, b.callback_data) for row in kb_two.inline_keyboard for b in row]
    assert ("📊 Avito 256ГБ", "avito_market_open:77:u") in pairs_two
    assert ("📊 Avito 512ГБ", "avito_market_open:88:u") in pairs_two
    assert all(len((cb or "").encode("utf-8")) <= 64 for _, cb in pairs_two)


def test_product_detail_keyboard_avito_buttons_admin_and_viewer():
    kb_admin = get_product_detail_keyboard(42, "active", "iphone_model_iPhone 15 Pro Max", avito_snapshot_id=77)
    pairs = [(b.text, b.callback_data) for row in kb_admin.inline_keyboard for b in row]
    assert ("📊 Отчёт Avito", "avito_market_open:77:p:42") in pairs
    assert ("📈 График", "avito_market_chart:77:30d") in pairs
    price_idx = next(i for i, (_, cb) in enumerate(pairs) if cb == "product_price_42")
    avito_idx = next(i for i, (_, cb) in enumerate(pairs) if cb == "avito_market_open:77:p:42")
    assert price_idx < avito_idx

    kb_viewer = get_product_detail_keyboard(42, "active", "products_list", readonly=True, avito_snapshot_id=77)
    viewer_pairs = [(b.text, b.callback_data) for row in kb_viewer.inline_keyboard for b in row]
    assert ("📊 Отчёт Avito", "avito_market_open:77:p:42") in viewer_pairs
    assert ("📈 График", "avito_market_chart:77:30d") in viewer_pairs
    assert not any(cb == "product_price_42" for _, cb in viewer_pairs)


def test_get_market_summaries_for_configs_batch(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    AvitoMarketSnapshot.__table__.create(bind=engine)
    AvitoMarketDaily.__table__.create(bind=engine)
    TestSession = sessionmaker(bind=engine)
    monkeypatch.setattr(qmod, "SessionLocal", TestSession)

    today = qmod.observed_on_msk(qmod._utcnow())
    db = TestSession()
    try:
        s1 = AvitoMarketSnapshot(
            cache_key="k1",
            model="iPhone 15 Pro Max",
            memory_gb=256,
            region="Россия",
            status="success",
            median_rub=44_000,
            q25_rub=42_990,
            q75_rub=47_490,
            fetched_at=datetime(2026, 11, 27, 9, 0),
        )
        s2 = AvitoMarketSnapshot(
            cache_key="k2",
            model="iPhone 15 Pro Max",
            memory_gb=512,
            region="Россия",
            status="success",
            median_rub=52_000,
            q25_rub=49_000,
            q75_rub=55_000,
            fetched_at=datetime(2026, 11, 27, 9, 0),
        )
        db.add_all([s1, s2])
        db.flush()
        db.add_all(
            [
                AvitoMarketDaily(
                    model="iPhone 15 Pro Max",
                    memory_gb=256,
                    region="Россия",
                    observed_on=today,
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

    configs = [("iPhone 15 Pro Max", 256), ("iPhone 15 Pro Max", 512), ("iPhone 14", 128)]
    raw = qmod.get_market_summaries_for_configs(configs)
    quotes = build_avito_config_quotes(configs, raw)
    assert [(q.model, q.memory_gb, q.median_rub) for q in quotes] == [
        ("iPhone 15 Pro Max", 256, 44_000),
        ("iPhone 15 Pro Max", 512, 52_000),
    ]
    assert len(raw[("iPhone 15 Pro Max", 256)]["daily_points"]) == 1


def test_avito_market_open_from_used_catalog_preserves_state_and_back_target(monkeypatch):
    query = parse_iphone_market_query("15 pro max 256")
    estimate = MarketPriceEstimate(
        query=query,
        region="Россия",
        total_count=30,
        matched_count=18,
        used_count=16,
        outlier_count=2,
        summary=PriceSummary(16, 44_000, 42_990, 47_490),
        private_summary=None,
        business_summary=None,
        fetched_at=datetime(2026, 11, 27, 9, 32),
        snapshot_id=77,
    )

    fake_service = SimpleNamespace(get_cached_report=AsyncMock(return_value=estimate))
    monkeypatch.setattr(market_handler, "get_iphone_market_price_service", lambda: fake_service)
    monkeypatch.setattr(market_handler, "load_shop_price_range", AsyncMock(return_value=None))
    monkeypatch.setattr(market_handler, "load_market_daily_points", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        market_handler,
        "load_buyback_context",
        AsyncMock(return_value=(None, UsedSalesSummary(), UsedStockSummary())),
    )

    # 1. Из карточки товара (p:42)
    state_p = SimpleNamespace(
        set_state=AsyncMock(),
        get_data=AsyncMock(return_value={}),
    )
    msg_p = SimpleNamespace(edit_text=AsyncMock())
    cb_p = SimpleNamespace(
        data="avito_market_open:77:p:42",
        message=msg_p,
        answer=AsyncMock(),
    )
    asyncio.run(market_handler.avito_market_open(cb_p, state_p))
    state_p.set_state.assert_not_called()
    markup_p = msg_p.edit_text.call_args.kwargs["reply_markup"]
    pairs_p = [(b.text, b.callback_data) for row in markup_p.inline_keyboard for b in row]
    assert pairs_p == [
        ("📈 График и архив", "avito_market_chart:77:30d"),
        ("⬅️ Назад", "product_42"),
    ]

    # 2. Из списка модели (u -> products_back из state)
    state_u = SimpleNamespace(
        set_state=AsyncMock(),
        get_data=AsyncMock(return_value={"products_back": "iphone_model_iPhone 15 Pro Max"}),
    )
    msg_u = SimpleNamespace(edit_text=AsyncMock())
    cb_u = SimpleNamespace(
        data="avito_market_open:77:u",
        message=msg_u,
        answer=AsyncMock(),
    )
    asyncio.run(market_handler.avito_market_open(cb_u, state_u))
    state_u.set_state.assert_not_called()
    markup_u = msg_u.edit_text.call_args.kwargs["reply_markup"]
    pairs_u = [(b.text, b.callback_data) for row in markup_u.inline_keyboard for b in row]
    assert pairs_u == [
        ("📈 График и архив", "avito_market_chart:77:30d"),
        ("⬅️ Назад", "iphone_model_iPhone 15 Pro Max"),
    ]
