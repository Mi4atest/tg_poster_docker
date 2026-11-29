"""Сводка кабинета Авито: сверка с БД, CPA-баланс, статистика, события."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import text

from app.db.database import SessionLocal
from app.utils.avito_listing_price import resolve_avito_listing_price
from app.utils.price_change import price_string_to_int_rub

logger = logging.getLogger(__name__)

CHAT_STALE_MINUTES = 15
MIN_CPA_BID_PENNY = 120  # минимум 1.20 ₽


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _kop_to_rub(value: Any) -> Optional[float]:
    try:
        return float(value) / 100.0
    except (TypeError, ValueError):
        return None


def parse_cpa_balance(data: dict[str, Any]) -> dict[str, Any]:
    """Разбор ответа /cpa/v2/balanceInfo → рубли."""
    raw = data.get("result") if isinstance(data.get("result"), dict) else data
    if not isinstance(raw, dict):
        raw = {}
    balance_kop = raw.get("balance")
    debt_kop = raw.get("debt")
    advance_kop = raw.get("advance")
    return {
        "balance_kop": int(balance_kop) if balance_kop is not None else None,
        "debt_kop": int(debt_kop) if debt_kop is not None else None,
        "advance_kop": int(advance_kop) if advance_kop is not None else None,
        "balance_rub": _kop_to_rub(balance_kop),
        "debt_rub": _kop_to_rub(debt_kop),
        "advance_rub": _kop_to_rub(advance_kop),
    }


def parse_wallet_balance(data: dict[str, Any]) -> dict[str, Any]:
    try:
        real = float(data.get("real") or 0)
    except (TypeError, ValueError):
        real = 0.0
    try:
        bonus = float(data.get("bonus") or 0)
    except (TypeError, ValueError):
        bonus = 0.0
    return {"real_rub": real, "bonus_rub": bonus}


def parse_stats_v2_day_groupings(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Дневные точки из stats/v2 grouping=day."""
    result = data.get("result") if isinstance(data, dict) else None
    groupings = (result or {}).get("groupings") if isinstance(result, dict) else None
    out: list[dict[str, Any]] = []
    if not isinstance(groupings, list):
        return out
    for row in groupings:
        if not isinstance(row, dict):
            continue
        metrics = {
            m.get("slug"): m.get("value")
            for m in (row.get("metrics") or [])
            if isinstance(m, dict) and m.get("slug")
        }
        ts = row.get("id")
        day: Optional[str] = None
        if isinstance(ts, (int, float)):
            try:
                day = datetime.fromtimestamp(int(ts), timezone.utc).date().isoformat()
            except (OSError, OverflowError, ValueError):
                day = None
        out.append(
            {
                "date": day,
                "views": int(metrics.get("views") or 0),
                "contacts": int(metrics.get("contacts") or 0),
                "favorites": int(metrics.get("favorites") or 0),
                "all_spending_kop": int(metrics.get("allSpending") or 0),
                "presence_spending_kop": int(metrics.get("presenceSpending") or 0),
                "promo_spending_kop": int(metrics.get("promoSpending") or 0),
            }
        )
    out.sort(key=lambda x: x.get("date") or "")
    return out


def parse_stats_v2_item_groupings(data: dict[str, Any]) -> list[dict[str, Any]]:
    result = data.get("result") if isinstance(data, dict) else None
    groupings = (result or {}).get("groupings") if isinstance(result, dict) else None
    out: list[dict[str, Any]] = []
    if not isinstance(groupings, list):
        return out
    for row in groupings:
        if not isinstance(row, dict):
            continue
        try:
            iid = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        metrics = {
            m.get("slug"): m.get("value")
            for m in (row.get("metrics") or [])
            if isinstance(m, dict) and m.get("slug")
        }
        out.append(
            {
                "avito_item_id": iid,
                "views_7d": int(metrics.get("views") or 0),
                "contacts_7d": int(metrics.get("contacts") or 0),
                "favorites_7d": int(metrics.get("favorites") or 0),
                "spending_7d_kop": int(metrics.get("allSpending") or 0),
            }
        )
    return out


def calc_daily_avg_and_forecast(
    day_points: list[dict[str, Any]],
    balance_rub: Optional[float],
    *,
    lookback_days: int = 7,
) -> dict[str, Any]:
    """Средний расход за lookback полных дней + прогноз дней по балансу."""
    today = date.today().isoformat()
    usable = [
        p
        for p in day_points
        if p.get("date") and p["date"] < today and int(p.get("all_spending_kop") or 0) >= 0
    ]
    usable = usable[-lookback_days:]
    if not usable:
        return {
            "avg_daily_rub": None,
            "forecast_days": None,
            "days_sampled": 0,
            "month_spend_rub": None,
            "month_contacts": None,
            "cost_per_contact_rub": None,
        }
    total_kop = sum(int(p.get("all_spending_kop") or 0) for p in usable)
    avg_rub = (total_kop / len(usable)) / 100.0
    forecast = None
    if balance_rub is not None and avg_rub > 0:
        forecast = round(float(balance_rub) / avg_rub, 1)
    return {
        "avg_daily_rub": round(avg_rub, 2),
        "forecast_days": forecast,
        "days_sampled": len(usable),
        "month_spend_rub": None,
        "month_contacts": None,
        "cost_per_contact_rub": None,
    }


def calc_month_summary(day_points: list[dict[str, Any]]) -> dict[str, Any]:
    """Сумма трат и контактов с 1-го числа текущего месяца."""
    month_prefix = date.today().strftime("%Y-%m")
    month_rows = [p for p in day_points if (p.get("date") or "").startswith(month_prefix)]
    spend_kop = sum(int(p.get("all_spending_kop") or 0) for p in month_rows)
    contacts = sum(int(p.get("contacts") or 0) for p in month_rows)
    spend_rub = round(spend_kop / 100.0, 2)
    cpc = round(spend_rub / contacts, 2) if contacts > 0 else None
    return {
        "month_spend_rub": spend_rub,
        "month_contacts": contacts,
        "cost_per_contact_rub": cpc,
        "month_label": date.today().strftime("%B"),
        "month_iso": month_prefix,
    }


def _is_new_product(row: dict[str, Any]) -> bool:
    coll = (row.get("collection_name") or "").strip()
    if coll in {"iPhone новые", "Airpods", "Apple Watch", "iPad"}:
        return True
    return coll == "custom" and bool(row.get("custom_button_id"))


def reconcile_products_with_listings(
    products: list[dict[str, Any]],
    active_listings: list[dict[str, Any]],
    *,
    price_error_ids: Optional[set[int]] = None,
    bid_by_item: Optional[dict[int, int]] = None,
) -> dict[str, Any]:
    """Сверка products ↔ active объявления Авито."""
    active_by_id = {
        int(r["id"]): r
        for r in active_listings
        if r.get("id") is not None
    }
    price_error_ids = price_error_ids or set()
    bid_by_item = bid_by_item or {}

    sold_still_active: list[dict[str, Any]] = []
    missing_active: list[dict[str, Any]] = []
    price_mismatches: list[dict[str, Any]] = []
    broken_cards: list[dict[str, Any]] = []
    linked_active: set[int] = set()

    for p in products:
        raw_iid = str(p.get("avito_item_id") or "").strip()
        if not raw_iid.isdigit():
            continue
        iid = int(raw_iid)
        status = (p.get("status") or "").strip()
        is_new = _is_new_product(p)
        name = p.get("name") or f"Товар #{p.get('id')}"
        url = f"https://www.avito.ru/{iid}"
        bid = bid_by_item.get(iid)

        if status in ("unavailable", "deleted") and iid in active_by_id:
            listing = active_by_id[iid]
            sold_still_active.append(
                {
                    "product_id": p.get("id"),
                    "name": name,
                    "avito_item_id": iid,
                    "avito_price": listing.get("price"),
                    "url": listing.get("url") or url,
                    "bid_penny": bid,
                    "status": status,
                }
            )
            continue

        if status != "active":
            continue

        # Активные в БД
        if iid in price_error_ids:
            broken_cards.append(
                {
                    "product_id": p.get("id"),
                    "name": name,
                    "avito_item_id": iid,
                    "url": url,
                }
            )

        if iid in active_by_id:
            linked_active.add(iid)
            listing = active_by_id[iid]
            db_rub = price_string_to_int_rub(p.get("price"))
            av_price = listing.get("price")
            if db_rub is not None and av_price is not None:
                expected = resolve_avito_listing_price(p, db_rub)
                try:
                    av_int = int(av_price)
                except (TypeError, ValueError):
                    av_int = None
                if av_int is not None and av_int != int(expected):
                    price_mismatches.append(
                        {
                            "product_id": p.get("id"),
                            "name": name,
                            "avito_item_id": iid,
                            "expected_price": int(expected),
                            "avito_price": av_int,
                            "url": listing.get("url") or url,
                        }
                    )
        else:
            # Выпали: б/у или new:available (on_order игнорируем)
            if is_new and (p.get("availability_status") or "") != "available":
                continue
            missing_active.append(
                {
                    "product_id": p.get("id"),
                    "name": name,
                    "avito_item_id": iid,
                    "url": url,
                    "is_new": is_new,
                }
            )

    issues_count = (
        len(sold_still_active)
        + len(missing_active)
        + len(price_mismatches)
        + len(broken_cards)
    )
    return {
        "sold_still_active": sold_still_active,
        "missing_active": missing_active,
        "price_mismatches": price_mismatches,
        "broken_cards": broken_cards,
        "issues_count": issues_count,
        "active_on_avito": len(active_by_id),
        "linked_active": len(linked_active),
    }


def parse_stale_chats(
    chats_payload: dict[str, Any],
    products_by_avito_id: dict[int, dict[str, Any]],
    *,
    stale_minutes: int = CHAT_STALE_MINUTES,
    now: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Непрочитанные входящие чаты старше stale_minutes."""
    now = now or _utcnow()
    chats = chats_payload.get("chats") if isinstance(chats_payload, dict) else None
    if not isinstance(chats, list):
        return []
    out: list[dict[str, Any]] = []
    threshold = timedelta(minutes=stale_minutes)
    for chat in chats:
        if not isinstance(chat, dict):
            continue
        last = chat.get("last_message") if isinstance(chat.get("last_message"), dict) else {}
        if (last.get("direction") or "").lower() not in ("in", "incoming"):
            # Avito: direction "in" = входящее от покупателя
            if last.get("direction") != "in":
                continue
        created = last.get("created")
        created_dt: Optional[datetime] = None
        if isinstance(created, (int, float)):
            try:
                created_dt = datetime.fromtimestamp(int(created), timezone.utc).replace(
                    tzinfo=None
                )
            except (OSError, OverflowError, ValueError):
                created_dt = None
        elif isinstance(created, str):
            try:
                created_dt = datetime.fromisoformat(created.replace("Z", "+00:00")).replace(
                    tzinfo=None
                )
            except ValueError:
                created_dt = None
        if created_dt is None:
            continue
        age = now - created_dt
        if age < threshold:
            continue
        ctx = chat.get("context") if isinstance(chat.get("context"), dict) else {}
        value = ctx.get("value") if isinstance(ctx.get("value"), dict) else {}
        try:
            iid = int(value.get("id"))
        except (TypeError, ValueError):
            iid = None
        product = products_by_avito_id.get(iid) if iid else None
        out.append(
            {
                "chat_id": chat.get("id"),
                "avito_item_id": iid,
                "title": value.get("title") or (product or {}).get("name"),
                "age_minutes": int(age.total_seconds() // 60),
                "product_id": (product or {}).get("id"),
                "product_status": (product or {}).get("status"),
                "product_price": (product or {}).get("price"),
            }
        )
    return out


def parse_active_orders(
    orders_payload: dict[str, Any],
    products_by_avito_id: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Заказы самовывоза, не canceled/completed."""
    orders = orders_payload.get("orders") if isinstance(orders_payload, dict) else None
    if not isinstance(orders, list):
        return []
    done = {"canceled", "cancelled", "completed", "delivered", "closed"}
    out: list[dict[str, Any]] = []
    for order in orders:
        if not isinstance(order, dict):
            continue
        status = str(order.get("status") or "").lower()
        if status in done:
            continue
        items = order.get("items") if isinstance(order.get("items"), list) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw = item.get("avitoId") or item.get("avito_id") or item.get("itemId")
            try:
                iid = int(str(raw))
            except (TypeError, ValueError):
                continue
            product = products_by_avito_id.get(iid)
            out.append(
                {
                    "order_id": order.get("id"),
                    "status": order.get("status"),
                    "created_at": order.get("createdAt"),
                    "avito_item_id": iid,
                    "product_id": (product or {}).get("id"),
                    "name": (product or {}).get("name") or item.get("title"),
                    "product_status": (product or {}).get("status"),
                    "product_price": (product or {}).get("price"),
                    "service_name": (order.get("delivery") or {}).get("serviceName")
                    if isinstance(order.get("delivery"), dict)
                    else None,
                }
            )
    return out


def parse_reviews_summary(reviews_payload: dict[str, Any]) -> dict[str, Any]:
    reviews = reviews_payload.get("reviews") if isinstance(reviews_payload, dict) else None
    if not isinstance(reviews, list):
        reviews = []
    unanswered = []
    low_score = []
    recent = []
    for rev in reviews:
        if not isinstance(rev, dict):
            continue
        item = rev.get("item") if isinstance(rev.get("item"), dict) else {}
        entry = {
            "id": rev.get("id"),
            "score": rev.get("score"),
            "text": (rev.get("text") or "")[:200],
            "can_answer": bool(rev.get("canAnswer")),
            "has_answer": bool(rev.get("answer")),
            "item_id": item.get("id"),
            "item_title": item.get("title"),
            "sender": (rev.get("sender") or {}).get("name")
            if isinstance(rev.get("sender"), dict)
            else None,
            "created_at": rev.get("createdAt"),
        }
        recent.append(entry)
        if entry["can_answer"] and not entry["has_answer"]:
            unanswered.append(entry)
        try:
            if int(entry["score"] or 5) <= 3:
                low_score.append(entry)
        except (TypeError, ValueError):
            pass
    return {
        "total": int(reviews_payload.get("total") or len(reviews)),
        "unanswered_count": len(unanswered),
        "low_score_count": len(low_score),
        "recent": recent[:20],
        "unanswered": unanswered[:20],
        "low_score": low_score[:10],
    }


def parse_cpxpromo_bids(promo_payload: dict[str, Any]) -> dict[int, int]:
    """item_id → bidPenny для ручных ставок."""
    items = promo_payload.get("items") if isinstance(promo_payload, dict) else None
    out: dict[int, int] = {}
    if not isinstance(items, list):
        return out
    for row in items:
        if not isinstance(row, dict):
            continue
        try:
            iid = int(row.get("itemID") or row.get("itemId") or 0)
        except (TypeError, ValueError):
            continue
        manual = row.get("manualPromotion") if isinstance(row.get("manualPromotion"), dict) else {}
        bid = manual.get("bidPenny")
        try:
            out[iid] = int(bid)
        except (TypeError, ValueError):
            continue
    return out


def is_balance_low(
    balance_rub: Optional[float],
    forecast_days: Optional[float],
    *,
    low_rub: float = 1000.0,
    low_days: float = 3.0,
) -> bool:
    if balance_rub is not None and balance_rub < low_rub:
        return True
    if forecast_days is not None and forecast_days < low_days:
        return True
    return False


def load_products_for_reconcile() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = (
            db.execute(
                text(
                    "SELECT id, name, price, status, collection_name, custom_button_id, "
                    "availability_status, avito_item_id, avito_url "
                    "FROM products "
                    "WHERE avito_item_id IS NOT NULL AND BTRIM(CAST(avito_item_id AS text)) <> ''"
                )
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]


def products_by_avito_id(products: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for p in products:
        raw = str(p.get("avito_item_id") or "").strip()
        if raw.isdigit():
            out[int(raw)] = p
    return out


def format_home_avito_line(payload: Optional[dict[str, Any]]) -> str:
    """Одна строка для главного экрана."""
    if not payload:
        return ""
    bal = payload.get("balance_rub")
    forecast = payload.get("forecast_days")
    rating = payload.get("rating_score")
    issues = int(payload.get("issues_count") or 0)
    low = bool(payload.get("balance_low"))
    parts: list[str] = []
    if bal is not None:
        bal_s = f"{bal:,.0f}".replace(",", " ")
        if forecast is not None:
            parts.append(f"Авито: {bal_s} ₽ (~{forecast:g} дн.)")
        else:
            parts.append(f"Авито: {bal_s} ₽")
    elif rating is not None:
        parts.append("Авито")
    if rating is not None:
        parts.append(f"рейтинг {rating}")
    if not parts:
        return ""
    line = " · ".join(parts)
    extras: list[str] = []
    if low:
        extras.append("баланс низкий")
    if issues > 0:
        extras.append(f"{issues} к проверке")
    if extras:
        line += " · " + " · ".join(extras)
    return line


def format_month_avito_spend_line(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return ""
    spend = payload.get("month_spend_rub")
    contacts = payload.get("month_contacts")
    cpc = payload.get("cost_per_contact_rub")
    if spend is None:
        return ""
    spend_s = f"{spend:,.0f}".replace(",", " ")
    bits = [f"Авито за месяц: {spend_s} ₽"]
    if contacts is not None:
        bits.append(f"{contacts} конт.")
    if cpc is not None:
        bits.append(f"(~{cpc:g} ₽/конт.)")
    return " · ".join(bits)


def format_item_stats_line(stats: Optional[dict[str, Any]]) -> str:
    """Компактная строка статистики за 7д для карточки товара."""
    if not stats:
        return ""
    views = stats.get("views_7d")
    fav = stats.get("favorites_7d")
    contacts = stats.get("contacts_7d")
    spend_kop = stats.get("spending_7d_kop")
    bid = stats.get("bid_penny")
    status = stats.get("avito_status")
    if views is None and contacts is None and spend_kop is None:
        if status and status != "active":
            return f"📈 Авито: статус {status}"
        return ""
    parts = ["📈 За 7д:"]
    if views is not None:
        parts.append(f"👁 {int(views)}")
    if fav is not None:
        parts.append(f"❤️ {int(fav)}")
    if contacts is not None:
        parts.append(f"📞 {int(contacts)}")
    if spend_kop is not None:
        rub = spend_kop / 100.0
        parts.append(f"💸 {rub:g} ₽")
    line = " · ".join(parts) if len(parts) > 1 else ""
    extras = []
    if bid is not None and int(bid) > MIN_CPA_BID_PENNY:
        extras.append(f"ставка {int(bid) / 100:g} ₽")
    if status and status != "active":
        extras.append(f"не активно ({status})")
    if extras and line:
        line += " · " + " · ".join(extras)
    elif extras:
        line = "📈 Авито: " + " · ".join(extras)
    return line


def issues_badge_count(payload: Optional[dict[str, Any]]) -> int:
    if not payload:
        return 0
    n = int(payload.get("issues_count") or 0)
    n += int(payload.get("stale_chats_count") or 0)
    n += int(payload.get("active_orders_count") or 0)
    return n


def get_cached_payload() -> Optional[dict[str, Any]]:
    from app.db.avito_cabinet_queries import load_cabinet_snapshot

    with SessionLocal() as db:
        snap = load_cabinet_snapshot(db)
    if not snap:
        return None
    return snap.get("payload") if isinstance(snap.get("payload"), dict) else None


async def refresh_fast_cycle() -> dict[str, Any]:
    """Быстрый цикл: баланс, active items, сверка, чаты, заказы, отзывы."""
    from app.db.avito_cabinet_queries import (
        fetch_price_error_item_ids,
        load_cabinet_snapshot,
        save_cabinet_snapshot,
    )
    from app.integrations.avito import actions as avito_actions
    from app.services.settings_service import get_settings_service

    products = load_products_for_reconcile()
    by_iid = products_by_avito_id(products)

    cpa_raw = await avito_actions.fetch_cpa_balance()
    cpa = parse_cpa_balance(cpa_raw)
    try:
        wallet_raw = await avito_actions.fetch_wallet_balance()
        wallet = parse_wallet_balance(wallet_raw)
    except Exception:
        logger.warning("Avito wallet balance failed", exc_info=True)
        wallet = {"real_rub": None, "bonus_rub": None}

    listings = await avito_actions.fetch_active_listings(force_refresh=True)

    with SessionLocal() as db:
        price_errors = set(fetch_price_error_item_ids(db))
        prev = load_cabinet_snapshot(db)
    prev_payload = (prev or {}).get("payload") if prev else {}
    if not isinstance(prev_payload, dict):
        prev_payload = {}

    bid_by_item = {
        int(k): int(v)
        for k, v in (prev_payload.get("bid_by_item") or {}).items()
        if str(k).isdigit()
    }

    reconcile = reconcile_products_with_listings(
        products,
        listings,
        price_error_ids=price_errors,
        bid_by_item=bid_by_item,
    )

    try:
        ratings = await avito_actions.fetch_ratings()
        rating_score = (ratings.get("rating") or {}).get("score") if isinstance(ratings, dict) else None
        rating_count = (ratings.get("rating") or {}).get("reviewsCount") if isinstance(ratings, dict) else None
    except Exception:
        logger.warning("Avito ratings failed", exc_info=True)
        rating_score = prev_payload.get("rating_score")
        rating_count = prev_payload.get("rating_count")

    try:
        reviews_raw = await avito_actions.fetch_reviews(offset=0, limit=20)
        reviews = parse_reviews_summary(reviews_raw)
    except Exception:
        logger.warning("Avito reviews failed", exc_info=True)
        reviews = prev_payload.get("reviews") or {
            "total": 0,
            "unanswered_count": 0,
            "low_score_count": 0,
            "recent": [],
            "unanswered": [],
            "low_score": [],
        }

    try:
        chats_raw = await avito_actions.fetch_chats(unread_only=True, limit=50)
        stale_chats = parse_stale_chats(chats_raw, by_iid)
    except Exception:
        logger.warning("Avito chats failed", exc_info=True)
        stale_chats = prev_payload.get("stale_chats") or []

    try:
        orders_raw = await avito_actions.fetch_orders(page=1, limit=20)
        active_orders = parse_active_orders(orders_raw, by_iid)
    except Exception:
        logger.warning("Avito orders failed", exc_info=True)
        active_orders = prev_payload.get("active_orders") or []

    svc = get_settings_service()
    low_rub = float(svc.get_avito_low_balance_rub())
    low_days = float(svc.get_avito_low_balance_days())
    forecast = prev_payload.get("forecast_days")
    avg_daily = prev_payload.get("avg_daily_rub")
    balance_low = is_balance_low(
        cpa.get("balance_rub"),
        forecast if isinstance(forecast, (int, float)) else None,
        low_rub=low_rub,
        low_days=low_days,
    )

    payload = {
        **prev_payload,
        "balance_rub": cpa.get("balance_rub"),
        "balance_kop": cpa.get("balance_kop"),
        "debt_rub": cpa.get("debt_rub"),
        "advance_rub": cpa.get("advance_rub"),
        "wallet_real_rub": wallet.get("real_rub"),
        "wallet_bonus_rub": wallet.get("bonus_rub"),
        "avg_daily_rub": avg_daily,
        "forecast_days": forecast,
        "balance_low": balance_low,
        "rating_score": rating_score,
        "rating_count": rating_count,
        "reviews": reviews,
        "stale_chats": stale_chats,
        "stale_chats_count": len(stale_chats),
        "active_orders": active_orders,
        "active_orders_count": len(active_orders),
        "sold_still_active": reconcile["sold_still_active"],
        "missing_active": reconcile["missing_active"],
        "price_mismatches": reconcile["price_mismatches"],
        "broken_cards": reconcile["broken_cards"],
        "issues_count": reconcile["issues_count"],
        "active_on_avito": reconcile["active_on_avito"],
        "fast_updated_at": _utcnow().isoformat(),
    }

    with SessionLocal() as db:
        save_cabinet_snapshot(db, payload, fast=True)

    return payload


async def refresh_slow_cycle() -> dict[str, Any]:
    """Медленный цикл: stats/v2 day + item, cpxpromo."""
    from app.db.avito_cabinet_queries import (
        load_cabinet_snapshot,
        save_cabinet_snapshot,
        upsert_item_stats_batch,
    )
    from app.integrations.avito import actions as avito_actions
    from app.services.settings_service import get_settings_service

    today = date.today()
    d_from = (today - timedelta(days=31)).isoformat()
    d_to = today.isoformat()
    d7_from = (today - timedelta(days=7)).isoformat()

    day_raw = await avito_actions.fetch_stats_v2(
        {
            "dateFrom": d_from,
            "dateTo": d_to,
            "grouping": "day",
            "limit": 40,
            "offset": 0,
            "metrics": [
                "views",
                "contacts",
                "favorites",
                "allSpending",
                "presenceSpending",
                "promoSpending",
            ],
        }
    )
    day_points = parse_stats_v2_day_groupings(day_raw)

    item_raw = await avito_actions.fetch_stats_v2(
        {
            "dateFrom": d7_from,
            "dateTo": d_to,
            "grouping": "item",
            "limit": 200,
            "offset": 0,
            "metrics": [
                "views",
                "contacts",
                "favorites",
                "allSpending",
                "presenceSpending",
                "promoSpending",
            ],
        }
    )
    item_rows = parse_stats_v2_item_groupings(item_raw)

    # Пагинация при необходимости
    total = ((item_raw.get("result") or {}).get("dataTotalCount")) if isinstance(item_raw, dict) else 0
    offset = 200
    while isinstance(total, int) and offset < total and offset < 600:
        more = await avito_actions.fetch_stats_v2(
            {
                "dateFrom": d7_from,
                "dateTo": d_to,
                "grouping": "item",
                "limit": 200,
                "offset": offset,
                "metrics": [
                    "views",
                    "contacts",
                    "favorites",
                    "allSpending",
                    "presenceSpending",
                    "promoSpending",
                ],
            }
        )
        chunk = parse_stats_v2_item_groupings(more)
        if not chunk:
            break
        item_rows.extend(chunk)
        offset += 200

    listings = await avito_actions.fetch_active_listings(force_refresh=False)
    active_ids = [int(r["id"]) for r in listings if r.get("id")]
    bid_by_item: dict[int, int] = {}
    # Батчи по 50
    for i in range(0, len(active_ids), 50):
        chunk_ids = active_ids[i : i + 50]
        try:
            promo = await avito_actions.fetch_cpxpromo_promotions(chunk_ids)
            bid_by_item.update(parse_cpxpromo_bids(promo))
        except Exception:
            logger.warning("cpxpromo batch failed", exc_info=True)

    status_by_id = {
        int(r["id"]): str(r.get("status") or "active")
        for r in listings
        if r.get("id") is not None
    }

    stats_rows = []
    for row in item_rows:
        iid = row["avito_item_id"]
        stats_rows.append(
            {
                **row,
                "bid_penny": bid_by_item.get(iid),
                "avito_status": status_by_id.get(iid),
            }
        )

    with SessionLocal() as db:
        if stats_rows:
            upsert_item_stats_batch(db, stats_rows)
        prev = load_cabinet_snapshot(db)
    prev_payload = (prev or {}).get("payload") if prev else {}
    if not isinstance(prev_payload, dict):
        prev_payload = {}

    balance_rub = prev_payload.get("balance_rub")
    finance = calc_daily_avg_and_forecast(day_points, balance_rub)
    month = calc_month_summary(day_points)

    svc = get_settings_service()
    balance_low = is_balance_low(
        balance_rub if isinstance(balance_rub, (int, float)) else None,
        finance.get("forecast_days"),
        low_rub=float(svc.get_avito_low_balance_rub()),
        low_days=float(svc.get_avito_low_balance_days()),
    )

    # Топ расхода без контактов
    top_zero = sorted(
        [r for r in item_rows if int(r.get("contacts_7d") or 0) == 0 and int(r.get("spending_7d_kop") or 0) > 0],
        key=lambda r: int(r.get("spending_7d_kop") or 0),
        reverse=True,
    )[:10]
    for row in top_zero:
        row["bid_penny"] = bid_by_item.get(row["avito_item_id"])
        row["title"] = None
        for listing in listings:
            if int(listing.get("id") or 0) == row["avito_item_id"]:
                row["title"] = listing.get("title")
                row["url"] = listing.get("url")
                break

    payload = {
        **prev_payload,
        "avg_daily_rub": finance.get("avg_daily_rub"),
        "forecast_days": finance.get("forecast_days"),
        "days_sampled": finance.get("days_sampled"),
        "month_spend_rub": month.get("month_spend_rub"),
        "month_contacts": month.get("month_contacts"),
        "cost_per_contact_rub": month.get("cost_per_contact_rub"),
        "month_iso": month.get("month_iso"),
        "day_points": day_points[-14:],
        "top_spend_zero_contacts": top_zero,
        "bid_by_item": {str(k): v for k, v in bid_by_item.items()},
        "balance_low": balance_low,
        "slow_updated_at": _utcnow().isoformat(),
    }

    # Пересчитать сверку с актуальными ставками
    products = load_products_for_reconcile()
    from app.db.avito_cabinet_queries import fetch_price_error_item_ids

    with SessionLocal() as db:
        price_errors = set(fetch_price_error_item_ids(db))
    reconcile = reconcile_products_with_listings(
        products,
        listings,
        price_error_ids=price_errors,
        bid_by_item=bid_by_item,
    )
    payload.update(
        {
            "sold_still_active": reconcile["sold_still_active"],
            "missing_active": reconcile["missing_active"],
            "price_mismatches": reconcile["price_mismatches"],
            "broken_cards": reconcile["broken_cards"],
            "issues_count": reconcile["issues_count"],
            "active_on_avito": reconcile["active_on_avito"],
        }
    )

    with SessionLocal() as db:
        save_cabinet_snapshot(db, payload, slow=True)

    return payload


async def maybe_send_low_balance_alert(payload: dict[str, Any]) -> bool:
    """Единственный push: низкий CPA-баланс, не чаще 1 раза в 24ч."""
    from app.services.admin_alert_service import send_admin_alert
    from app.services.settings_service import get_settings_service

    svc = get_settings_service()
    low = bool(payload.get("balance_low"))
    last_iso = svc.get_avito_low_balance_alert_at()
    now = _utcnow()

    if not low:
        if last_iso:
            svc.clear_avito_low_balance_alert_at()
        return False

    if last_iso:
        try:
            last = datetime.fromisoformat(str(last_iso).replace("Z", "+00:00")).replace(
                tzinfo=None
            )
            if now - last < timedelta(hours=24):
                return False
        except ValueError:
            pass

    bal = payload.get("balance_rub")
    forecast = payload.get("forecast_days")
    avg = payload.get("avg_daily_rub")
    bal_s = f"{bal:,.0f}".replace(",", " ") if isinstance(bal, (int, float)) else "—"
    bits = [f"⚠️ Авито: низкий CPA-баланс — {bal_s} ₽"]
    if forecast is not None:
        bits.append(f"хватит ~{forecast:g} дн.")
    if avg is not None:
        bits.append(f"ср. {avg:g} ₽/д")
    await send_admin_alert(" · ".join(bits))
    svc.set_avito_low_balance_alert_at(now.isoformat())
    return True


async def sync_new_product_stock(product: dict[str, Any], availability_status: str) -> bool:
    """available→1, on_order→0 через stock-management (если тумблер включён)."""
    from app.integrations.avito import actions as avito_actions
    from app.services.settings_service import get_settings_service

    if not get_settings_service().is_avito_new_stock_sync_enabled():
        return False
    raw = str(product.get("avito_item_id") or "").strip()
    if not raw.isdigit():
        return False
    qty = 1 if availability_status == "available" else 0
    try:
        await avito_actions.set_stock_quantity(int(raw), qty)
        return True
    except Exception:
        logger.warning(
            "Avito stock sync failed product_id=%s qty=%s",
            product.get("id"),
            qty,
            exc_info=True,
        )
        return False
