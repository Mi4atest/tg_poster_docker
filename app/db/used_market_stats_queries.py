"""Архив продаж и текущее наличие б/у по конфигурации (model, memory_gb)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.avito_market_watchlist_queries import used_catalog_config
from app.db.database import SessionLocal
from app.db.product_queries import USED_EXCLUDED_COLLECTIONS
from app.utils.archive_kind import is_transfer_archive
from app.utils.buyback_estimator import (
    SALES_WINDOW_DAYS,
    UsedSalesSummary,
    UsedStockSummary,
    summarize_sale_prices,
    summarize_stock_prices,
)
from app.utils.price_change import price_string_to_int_rub
from app.utils.stale_price_utils import (
    days_in_sale,
    parse_product_datetime,
    resolve_sale_start,
)
from app.utils.time_msk import to_msk


def _archive_sale_price_rub(product: dict[str, Any]) -> Optional[int]:
    for key in ("final_price", "price"):
        rub = price_string_to_int_rub(product.get(key))
        if rub is not None:
            return rub
    return None


def _archive_end_dt(product: dict[str, Any]) -> Optional[datetime]:
    return parse_product_datetime(product.get("archived_at")) or parse_product_datetime(
        product.get("updated_at")
    )


def _days_listed(product: dict[str, Any]) -> Optional[int]:
    start = resolve_sale_start(product)
    end = _archive_end_dt(product)
    if not start or not end:
        return None
    d0 = to_msk(start).date()
    d1 = to_msk(end).date()
    return max(1, (d1 - d0).days + 1)


def _collection_params() -> dict[str, str]:
    return {
        "c1": USED_EXCLUDED_COLLECTIONS[0],
        "c2": USED_EXCLUDED_COLLECTIONS[1],
        "c3": USED_EXCLUDED_COLLECTIONS[2],
        "c4": USED_EXCLUDED_COLLECTIONS[3],
        "c5": USED_EXCLUDED_COLLECTIONS[4],
    }


_ARCHIVE_SELECT = """
SELECT
    p.id,
    p.name,
    p.collection_name,
    p.price,
    p.final_price,
    p.archive_kind,
    p.archived_at,
    p.updated_at,
    p.created_at,
    po.published_telegram_at,
    po.published_vk_at
FROM products p
LEFT JOIN posts po ON po.id = p.post_id
WHERE p.status = 'unavailable'
  AND (p.collection_name IS NULL OR p.collection_name NOT IN (:c1, :c2, :c3, :c4, :c5))
  AND COALESCE(p.archive_kind, 'sale') <> 'transfer'
  AND COALESCE(p.archived_at, p.updated_at) >= NOW() - make_interval(days => :days)
ORDER BY COALESCE(p.archived_at, p.updated_at) DESC, p.id DESC
"""

_STOCK_SELECT = """
SELECT
    p.id,
    p.name,
    p.collection_name,
    p.price,
    p.created_at,
    po.published_telegram_at,
    po.published_vk_at,
    po.published_max_at,
    po.published_instagram_at
FROM products p
LEFT JOIN posts po ON po.id = p.post_id
WHERE p.status = 'active'
  AND (p.collection_name IS NULL OR p.collection_name NOT IN (:c1, :c2, :c3, :c4, :c5))
ORDER BY p.id ASC
"""


def _archive_row_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "collection_name": row.get("collection_name"),
        "price": row.get("price"),
        "final_price": row.get("final_price"),
        "archive_kind": row.get("archive_kind"),
        "archived_at": row.get("archived_at"),
        "updated_at": row.get("updated_at"),
        "created_at": row.get("created_at"),
        "published_telegram_at": row.get("published_telegram_at"),
        "published_vk_at": row.get("published_vk_at"),
    }


def _stock_row_dict(row: Any) -> dict[str, Any]:
    published_candidates = [
        row.get("published_telegram_at"),
        row.get("published_vk_at"),
        row.get("published_max_at"),
        row.get("published_instagram_at"),
        row.get("created_at"),
    ]
    published_at = None
    for value in published_candidates:
        if isinstance(value, datetime):
            published_at = value if published_at is None else min(published_at, value)
    return {
        "id": row["id"],
        "name": row["name"],
        "collection_name": row.get("collection_name"),
        "price": row.get("price"),
        "created_at": row.get("created_at"),
        "published_telegram_at": row.get("published_telegram_at"),
        "published_vk_at": row.get("published_vk_at"),
        "published_at": published_at,
    }


def _build_sales_by_config(
    rows: list[dict[str, Any]],
    wanted: Optional[set[tuple[str, int]]] = None,
) -> dict[tuple[str, int], UsedSalesSummary]:
    buckets: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for product in rows:
        matched = used_catalog_config(
            product.get("name") or "",
            product.get("collection_name"),
        )
        if matched is None:
            continue
        if wanted is not None and matched not in wanted:
            continue
        buckets.setdefault(matched, []).append(product)

    result: dict[tuple[str, int], UsedSalesSummary] = {}
    for cfg, items in buckets.items():
        # Уже отсортированы DESC по дате архивации — первая = последняя продажа.
        prices: list[int] = []
        days_vals: list[int] = []
        last_sold_at: Optional[datetime] = None
        last_sale_rub: Optional[int] = None
        for idx, product in enumerate(items):
            if is_transfer_archive(product):
                continue
            rub = _archive_sale_price_rub(product)
            if rub is None:
                continue
            prices.append(rub)
            days = _days_listed(product)
            if days is not None:
                days_vals.append(days)
            if idx == 0 or last_sold_at is None:
                end = product.get("archived_at") or product.get("updated_at")
                if isinstance(end, datetime):
                    last_sold_at = end
                last_sale_rub = rub
        if not prices:
            continue
        result[cfg] = summarize_sale_prices(
            prices,
            days_vals,
            last_sold_at=last_sold_at,
            last_sale_rub=last_sale_rub,
        )
    return result


def _build_stock_by_config(
    rows: list[dict[str, Any]],
    wanted: Optional[set[tuple[str, int]]] = None,
) -> dict[tuple[str, int], UsedStockSummary]:
    buckets: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for product in rows:
        matched = used_catalog_config(
            product.get("name") or "",
            product.get("collection_name"),
        )
        if matched is None:
            continue
        if wanted is not None and matched not in wanted:
            continue
        buckets.setdefault(matched, []).append(product)

    result: dict[tuple[str, int], UsedStockSummary] = {}
    for cfg, items in buckets.items():
        prices: list[int] = []
        days_on_shelf: list[int] = []
        for product in items:
            rub = price_string_to_int_rub(product.get("price"))
            if rub is None:
                continue
            prices.append(rub)
            days_on_shelf.append(days_in_sale(product))
        if not prices:
            continue
        result[cfg] = summarize_stock_prices(
            prices,
            max_days_on_shelf=max(days_on_shelf) if days_on_shelf else None,
        )
    return result


def _fetch_archive_rows(db: Session, *, days: int) -> list[dict[str, Any]]:
    params = _collection_params()
    params["days"] = max(1, int(days))
    rows = db.execute(text(_ARCHIVE_SELECT), params).mappings().all()
    return [_archive_row_dict(row) for row in rows]


def _fetch_stock_rows(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(text(_STOCK_SELECT), _collection_params()).mappings().all()
    return [_stock_row_dict(row) for row in rows]


def get_used_market_contexts_for_configs(
    configs: list[tuple[str, int]],
    *,
    days: int = SALES_WINDOW_DAYS,
) -> dict[tuple[str, int], dict[str, Any]]:
    """Батч: продажи за `days` и текущее наличие для списка конфигураций."""
    wanted = {(str(model), int(memory_gb)) for model, memory_gb in configs}
    if not wanted:
        return {}
    db = SessionLocal()
    try:
        sales_map = _build_sales_by_config(_fetch_archive_rows(db, days=days), wanted)
        stock_map = _build_stock_by_config(_fetch_stock_rows(db), wanted)
        return {
            cfg: {
                "sales": sales_map.get(cfg, UsedSalesSummary()),
                "stock": stock_map.get(cfg, UsedStockSummary()),
            }
            for cfg in wanted
        }
    finally:
        db.close()


def get_used_market_context(
    model: str,
    memory_gb: int,
    *,
    days: int = SALES_WINDOW_DAYS,
) -> dict[str, Any]:
    """Контекст продаж и наличия для одной конфигурации."""
    cfg = (str(model), int(memory_gb))
    payload = get_used_market_contexts_for_configs([cfg], days=days).get(cfg)
    if payload:
        return payload
    return {"sales": UsedSalesSummary(), "stock": UsedStockSummary()}
