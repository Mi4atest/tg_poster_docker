"""Unit-тесты кабинета Авито: сверка, финансы, форматы, алерт."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.avito_cabinet_service import (
    calc_daily_avg_and_forecast,
    calc_month_summary,
    format_home_avito_line,
    format_item_stats_line,
    format_month_avito_spend_line,
    is_balance_low,
    maybe_send_low_balance_alert,
    parse_cpa_balance,
    parse_cpxpromo_bids,
    parse_reviews_summary,
    parse_stale_chats,
    parse_stats_v2_day_groupings,
    reconcile_products_with_listings,
    sync_new_product_stock,
)


def test_parse_cpa_balance_from_result():
    data = {"result": {"balance": 281944, "debt": 0, "advance": 100}}
    out = parse_cpa_balance(data)
    assert out["balance_rub"] == pytest.approx(2819.44)
    assert out["debt_rub"] == 0.0
    assert out["advance_rub"] == 1.0


def test_calc_daily_avg_and_forecast():
    points = [
        {"date": "2099-01-01", "all_spending_kop": 40000},  # future-ish ignored by < today
    ]
    # Build last 7 days before today
    from datetime import date

    today = date.today()
    points = []
    for i in range(1, 8):
        d = (today - timedelta(days=i)).isoformat()
        points.append({"date": d, "all_spending_kop": 36500, "contacts": 5})
    out = calc_daily_avg_and_forecast(points, 2819.0)
    assert out["avg_daily_rub"] == pytest.approx(365.0)
    assert out["forecast_days"] == pytest.approx(7.7, rel=0.05)
    assert out["days_sampled"] == 7


def test_calc_month_summary():
    from datetime import date

    prefix = date.today().strftime("%Y-%m")
    points = [
        {"date": f"{prefix}-01", "all_spending_kop": 10000, "contacts": 2},
        {"date": f"{prefix}-02", "all_spending_kop": 20000, "contacts": 3},
        {"date": "2020-01-01", "all_spending_kop": 99999, "contacts": 99},
    ]
    out = calc_month_summary(points)
    assert out["month_spend_rub"] == pytest.approx(300.0)
    assert out["month_contacts"] == 5
    assert out["cost_per_contact_rub"] == pytest.approx(60.0)


def test_reconcile_sold_still_active_and_missing():
    products = [
        {
            "id": 1,
            "name": "Sold phone",
            "price": "55500₽",
            "status": "unavailable",
            "collection_name": "iPhone б/у",
            "avito_item_id": "111",
        },
        {
            "id": 2,
            "name": "Active used",
            "price": "40000₽",
            "status": "active",
            "collection_name": "iPhone б/у",
            "avito_item_id": "222",
        },
        {
            "id": 3,
            "name": "New on order",
            "price": "90000₽",
            "status": "active",
            "collection_name": "iPhone новые",
            "availability_status": "on_order",
            "avito_item_id": "333",
        },
        {
            "id": 4,
            "name": "Price mismatch",
            "price": "50000₽",
            "status": "active",
            "collection_name": "iPhone б/у",
            "avito_item_id": "444",
        },
    ]
    listings = [
        {"id": 111, "price": 55500, "status": "active", "url": "https://avito.ru/111"},
        {"id": 444, "price": 49000, "status": "active", "url": "https://avito.ru/444"},
    ]
    with patch(
        "app.services.avito_cabinet_service.resolve_avito_listing_price",
        side_effect=lambda product, price_rub, **kwargs: int(price_rub),
    ):
        out = reconcile_products_with_listings(
            products, listings, price_error_ids={444}, bid_by_item={111: 400}
        )
    assert len(out["sold_still_active"]) == 1
    assert out["sold_still_active"][0]["avito_item_id"] == 111
    assert out["sold_still_active"][0]["bid_penny"] == 400
    # Active used 222 missing from active listings
    assert any(r["avito_item_id"] == 222 for r in out["missing_active"])
    # New on_order 333 must be ignored
    assert not any(r["avito_item_id"] == 333 for r in out["missing_active"])
    assert len(out["price_mismatches"]) == 1
    assert out["price_mismatches"][0]["expected_price"] == 50000
    assert len(out["broken_cards"]) == 1
    assert out["issues_count"] >= 3


def test_reconcile_new_iphone_minus_3000_price():
    products = [
        {
            "id": 10,
            "name": "iPhone 16 128Gb Black",
            "price": "70000₽",
            "status": "active",
            "collection_name": "iPhone новые",
            "availability_status": "available",
            "avito_item_id": "999",
        }
    ]
    listings = [{"id": 999, "price": 67000, "status": "active", "url": "u"}]
    with patch(
        "app.services.avito_cabinet_service.resolve_avito_listing_price",
        return_value=67000,
    ):
        out = reconcile_products_with_listings(products, listings)
    assert out["price_mismatches"] == []


def test_parse_stale_chats():
    now = datetime(2026, 11, 29, 12, 0, 0)
    old_ts = int((now - timedelta(minutes=20)).timestamp())
    fresh_ts = int((now - timedelta(minutes=5)).timestamp())
    payload = {
        "chats": [
            {
                "id": "c1",
                "context": {"type": "item", "value": {"id": 111, "title": "iPhone"}},
                "last_message": {"direction": "in", "created": old_ts},
            },
            {
                "id": "c2",
                "context": {"type": "item", "value": {"id": 222, "title": "Watch"}},
                "last_message": {"direction": "in", "created": fresh_ts},
            },
        ]
    }
    products = {111: {"id": 1, "name": "iPhone", "status": "unavailable", "price": "1"}}
    out = parse_stale_chats(payload, products, now=now)
    assert len(out) == 1
    assert out[0]["avito_item_id"] == 111
    assert out[0]["product_status"] == "unavailable"


def test_parse_reviews_and_cpxpromo():
    reviews = parse_reviews_summary(
        {
            "total": 2,
            "reviews": [
                {
                    "id": 1,
                    "score": 5,
                    "text": "ok",
                    "canAnswer": True,
                    "item": {"id": 1, "title": "A"},
                    "sender": {"name": "X"},
                },
                {
                    "id": 2,
                    "score": 2,
                    "text": "bad",
                    "canAnswer": True,
                    "answer": {"text": "reply"},
                    "item": {"id": 2, "title": "B"},
                },
            ],
        }
    )
    assert reviews["unanswered_count"] == 1
    assert reviews["low_score_count"] == 1
    bids = parse_cpxpromo_bids(
        {"items": [{"itemID": 5, "manualPromotion": {"bidPenny": 400}}]}
    )
    assert bids[5] == 400


def test_is_balance_low_and_formats():
    assert is_balance_low(500, 10, low_rub=1000, low_days=3) is True
    assert is_balance_low(5000, 2, low_rub=1000, low_days=3) is True
    assert is_balance_low(5000, 10, low_rub=1000, low_days=3) is False

    line = format_home_avito_line(
        {
            "balance_rub": 2819.44,
            "forecast_days": 7.7,
            "rating_score": 4.9,
            "issues_count": 2,
            "balance_low": True,
        }
    )
    assert "Авито:" in line
    assert "рейтинг 4.9" in line
    assert "баланс низкий" in line
    assert "2 к проверке" in line

    spend = format_month_avito_spend_line(
        {"month_spend_rub": 10850, "month_contacts": 182, "cost_per_contact_rub": 60}
    )
    assert "10 850" in spend
    assert "182 конт." in spend

    stats = format_item_stats_line(
        {
            "views_7d": 68,
            "favorites_7d": 4,
            "contacts_7d": 4,
            "spending_7d_kop": 23600,
            "bid_penny": 400,
            "avito_status": "active",
        }
    )
    assert "👁 68" in stats
    assert "📞 4" in stats
    assert "ставка 4" in stats


def test_parse_stats_v2_day_groupings():
    data = {
        "result": {
            "groupings": [
                {
                    "id": 1795651200,
                    "metrics": [
                        {"slug": "views", "value": 10},
                        {"slug": "contacts", "value": 1},
                        {"slug": "allSpending", "value": 1000},
                    ],
                }
            ]
        }
    }
    rows = parse_stats_v2_day_groupings(data)
    assert len(rows) == 1
    assert rows[0]["views"] == 10
    assert rows[0]["all_spending_kop"] == 1000


def test_sync_new_product_stock_respects_toggle():
    product = {"id": 1, "avito_item_id": "123"}

    async def _run():
        with patch(
            "app.services.settings_service.get_settings_service"
        ) as gs:
            svc = MagicMock()
            svc.is_avito_new_stock_sync_enabled.return_value = False
            gs.return_value = svc
            assert await sync_new_product_stock(product, "available") is False

        with patch(
            "app.services.settings_service.get_settings_service"
        ) as gs, patch(
            "app.integrations.avito.actions.set_stock_quantity",
            new_callable=AsyncMock,
        ) as set_stock:
            svc = MagicMock()
            svc.is_avito_new_stock_sync_enabled.return_value = True
            gs.return_value = svc
            set_stock.return_value = {}
            assert await sync_new_product_stock(product, "available") is True
            set_stock.assert_awaited_once_with(123, 1)
            assert await sync_new_product_stock(product, "on_order") is True
            set_stock.assert_awaited_with(123, 0)

    asyncio.run(_run())


def test_maybe_send_low_balance_alert_dedup():
    async def _run():
        with patch(
            "app.services.settings_service.get_settings_service"
        ) as gs, patch(
            "app.services.admin_alert_service.send_admin_alert",
            new_callable=AsyncMock,
        ) as alert:
            svc = MagicMock()
            svc.get_avito_low_balance_alert_at.return_value = ""
            svc.set_avito_low_balance_alert_at = MagicMock()
            svc.clear_avito_low_balance_alert_at = MagicMock()
            gs.return_value = svc

            assert await maybe_send_low_balance_alert({"balance_low": False}) is False
            svc.clear_avito_low_balance_alert_at.assert_not_called()

            assert (
                await maybe_send_low_balance_alert(
                    {"balance_low": True, "balance_rub": 400, "forecast_days": 1}
                )
                is True
            )
            alert.assert_awaited_once()
            svc.set_avito_low_balance_alert_at.assert_called_once()

            # Within 24h — skip
            svc.get_avito_low_balance_alert_at.return_value = datetime.now().isoformat()
            assert (
                await maybe_send_low_balance_alert(
                    {"balance_low": True, "balance_rub": 400}
                )
                is False
            )

    asyncio.run(_run())
