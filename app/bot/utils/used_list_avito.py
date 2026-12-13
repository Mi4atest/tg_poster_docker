"""Компактные сводки рынка Avito для уровней 2–4 «Списка б/у товаров»."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence

from app.db.avito_market_watchlist_queries import used_catalog_config
from app.utils.buyback_estimator import (
    BuybackVerdict,
    UsedSalesSummary,
    UsedStockSummary,
    estimate_buyback,
    format_buyback_compact_line,
    format_buyback_suffix_short,
)
from app.utils.iphone_parser import get_model_display_name, sort_models_for_display
from app.utils.market_daily import summarize_market_trend
from app.utils.time_msk import to_msk

_DIGITS_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class AvitoConfigQuote:
    model: str
    memory_gb: int
    snapshot_id: int
    median_rub: Optional[int]
    q25_rub: int
    q75_rub: int
    as_of: Optional[datetime]
    trend_pct: Optional[int] = None
    trend_delta_rub: Optional[int] = None
    buyback_verdict: Optional[BuybackVerdict] = None
    sales_summary: Optional[UsedSalesSummary] = None
    stock_summary: Optional[UsedStockSummary] = None

    @property
    def short_model(self) -> str:
        return get_model_display_name(self.model)

    @property
    def memory_label(self) -> str:
        return "1ТБ" if self.memory_gb == 1024 else f"{self.memory_gb}ГБ"

    @property
    def memory_spaced(self) -> str:
        return "1 ТБ" if self.memory_gb == 1024 else f"{self.memory_gb} ГБ"


def _rub(value: int) -> str:
    return f"{int(value):,}".replace(",", " ") + " ₽"


def _rub_k(value: int) -> str:
    val = int(value)
    if val >= 10_000:
        if val % 1_000 == 0:
            return f"{val // 1_000}к"
        return f"{val / 1_000:.1f}к".replace(".0к", "к")
    return f"{val:,}".replace(",", " ")


def _range_compact(q25: int, q75: int) -> str:
    if q25 == q75:
        return _rub_k(q25)
    return f"{_rub_k(q25)}–{_rub_k(q75)}"


def _trend_badge(trend_pct: Optional[int], trend_delta_rub: Optional[int]) -> str:
    if trend_delta_rub is None or trend_pct is None:
        return ""
    if trend_delta_rub == 0 or trend_pct == 0:
        return "➡️ 0%"
    if trend_delta_rub > 0:
        return f"📈 +{abs(trend_pct)}%"
    return f"📉 −{abs(trend_pct)}%"


def parse_product_price_rub(raw_price: Any) -> Optional[int]:
    """Достаёт цену в рублях из поля product['price'] вроде '53 900₽' или 53900."""
    if raw_price is None:
        return None
    if isinstance(raw_price, (int, float)):
        val = int(round(raw_price))
        return val if val > 0 else None
    text = str(raw_price).strip()
    if not text:
        return None
    # Берём целую часть до разделителя копеек, если есть
    digits = "".join(_DIGITS_RE.findall(text.split(",")[0].split(".")[0]))
    if not digits:
        return None
    val = int(digits)
    return val if val > 0 else None


def extract_used_configs_from_products(
    products: Sequence[dict[str, Any]],
) -> list[tuple[str, int]]:
    """Уникальные (model, memory_gb) из списка б/у-товаров в порядке старые → новые."""
    found: set[tuple[str, int]] = set()
    for product in products:
        matched = used_catalog_config(
            product.get("name") or "",
            product.get("collection_name"),
        )
        if matched:
            found.add(matched)
    if not found:
        return []
    models_order = {
        name: idx
        for idx, name in enumerate(sort_models_for_display(list({m for m, _ in found})))
    }
    return sorted(
        found,
        key=lambda cfg: (models_order.get(cfg[0], 999), cfg[1], cfg[0]),
    )


def build_avito_config_quotes(
    configs: Sequence[tuple[str, int]],
    raw_summaries: dict[tuple[str, int], dict[str, Any]],
    *,
    market_contexts: Optional[dict[tuple[str, int], dict[str, Any]]] = None,
    margin_pct: int = 13,
    min_margin_rub: int = 3000,
) -> list[AvitoConfigQuote]:
    """Собирает AvitoConfigQuote в заданном порядке конфигов."""
    contexts = market_contexts or {}
    result: list[AvitoConfigQuote] = []
    for cfg in configs:
        payload = raw_summaries.get(cfg) or {}
        snap = payload.get("snapshot") or {}
        sales = UsedSalesSummary()
        stock = UsedStockSummary()
        ctx = contexts.get(cfg) or {}
        if isinstance(ctx.get("sales"), UsedSalesSummary):
            sales = ctx["sales"]
        if isinstance(ctx.get("stock"), UsedStockSummary):
            stock = ctx["stock"]

        snap_id: Optional[int] = None
        q25: Optional[int] = None
        q75: Optional[int] = None
        median_rub: Optional[int] = None
        as_of: Optional[datetime] = None
        trend_pct: Optional[int] = None
        trend_delta_rub: Optional[int] = None

        if snap:
            try:
                snap_id = int(snap["id"])
                q25 = int(snap["q25_rub"])
                q75 = int(snap["q75_rub"])
            except (KeyError, TypeError, ValueError):
                snap_id = None
                q25 = None
                q75 = None
            median_raw = snap.get("median_rub")
            if median_raw is not None:
                try:
                    median_rub = int(median_raw)
                except (TypeError, ValueError):
                    median_rub = None
            as_of_raw = snap.get("quote_as_of") or snap.get("fetched_at")
            if isinstance(as_of_raw, datetime):
                as_of = as_of_raw

            trend = summarize_market_trend(payload.get("daily_points") or [])
            if (
                trend is not None
                and trend.quoted_days >= 2
                and trend.delta_window_rub is not None
            ):
                trend_delta_rub = trend.delta_window_rub
                if trend.delta_window_pct is not None:
                    trend_pct = int(round(trend.delta_window_pct))

        # Без снимка Avito всё равно считаем выкуп по архиву/витрине.
        if snap_id is None or q25 is None or q75 is None:
            if sales.sold_count <= 0 and stock.count <= 0:
                continue
            # Заглушка для кнопок отчёта: без snapshot_id кнопки не строятся.
            snap_id = snap_id or 0
            q25 = q25 if q25 is not None else (median_rub or sales.median_sale_rub or stock.median_rub or 0)
            q75 = q75 if q75 is not None else q25

        trend_for_buyback = float(trend_pct) if trend_pct is not None else None
        verdict = estimate_buyback(
            market_median_rub=median_rub,
            market_trend_pct=trend_for_buyback,
            sales=sales,
            stock=stock,
            margin_pct=margin_pct,
            min_margin_rub=min_margin_rub,
        )

        result.append(
            AvitoConfigQuote(
                model=cfg[0],
                memory_gb=cfg[1],
                snapshot_id=int(snap_id),
                median_rub=median_rub,
                q25_rub=int(q25),
                q75_rub=int(q75),
                as_of=as_of,
                trend_pct=trend_pct,
                trend_delta_rub=trend_delta_rub,
                buyback_verdict=verdict,
                sales_summary=sales,
                stock_summary=stock,
            )
        )
    return result


def format_series_avito_block_html(
    quotes: Sequence[AvitoConfigQuote],
    *,
    collapse_after: int = 5,
) -> str:
    """Блок рынка Avito для уровня 2 (серия, например iPhone 15)."""
    if not quotes:
        return ""
    lines: list[str] = []
    for q in quotes:
        if q.median_rub:
            price_main = (
                f"<b>{_rub(q.median_rub)}</b> ({_range_compact(q.q25_rub, q.q75_rub)})"
            )
        elif q.q25_rub or q.q75_rub:
            price_main = f"<b>{_rub(q.q25_rub)}–{_rub(q.q75_rub)}</b>"
        else:
            price_main = "—"
        badge = _trend_badge(q.trend_pct, q.trend_delta_rub)
        suffix = f" {badge}" if badge else ""
        buyback = ""
        if q.buyback_verdict is not None:
            buyback = " · " + html.escape(format_buyback_suffix_short(q.buyback_verdict))
        label = html.escape(f"{q.short_model} {q.memory_label}")
        lines.append(f"{label} · {price_main}{suffix}{buyback}")

    body = "\n".join(lines)
    if len(quotes) > collapse_after:
        return (
            f"\n\n📊 <b>Рынок Avito (б/у)</b> ({len(quotes)} конфиг.), нажмите чтобы раскрыть:\n"
            f"<blockquote expandable>{body}</blockquote>"
        )
    return f"\n\n📊 <b>Рынок Avito (б/у):</b>\n{body}"


def format_model_avito_block_html(quotes: Sequence[AvitoConfigQuote]) -> str:
    """Блок рынка Avito для уровня 3 (конкретная модель, например iPhone 15 Pro Max)."""
    if not quotes:
        return ""
    lines: list[str] = []
    for q in quotes:
        if q.buyback_verdict is not None:
            buyback = html.escape(
                format_buyback_compact_line(
                    q.buyback_verdict,
                    q.sales_summary,
                    q.stock_summary,
                    include_stock=True,
                )
            )
            avito_bit = ""
            if q.median_rub:
                avito_bit = (
                    f" · Avito {_rub_k(q.median_rub)}"
                    f" ({_range_compact(q.q25_rub, q.q75_rub)})"
                )
            elif q.q25_rub or q.q75_rub:
                avito_bit = f" · Avito {_range_compact(q.q25_rub, q.q75_rub)}"
            badge = _trend_badge(q.trend_pct, q.trend_delta_rub)
            badge_bit = f" {badge}" if badge else ""
            lines.append(
                f"{html.escape(q.memory_spaced)}: {buyback}{html.escape(avito_bit)}{badge_bit}"
            )
            continue

        price_main = (
            f"<b>{_rub(q.median_rub)}</b> ({_range_compact(q.q25_rub, q.q75_rub)})"
            if q.median_rub
            else f"<b>{_rub(q.q25_rub)}–{_rub(q.q75_rub)}</b>"
        )
        parts = [f"{html.escape(q.memory_spaced)}: {price_main}"]
        badge = _trend_badge(q.trend_pct, q.trend_delta_rub)
        if badge:
            parts.append(badge)
        if q.as_of:
            parts.append(to_msk(q.as_of).strftime("%d.%m"))
        lines.append(" · ".join(parts))
    return "\n\n📊 <b>Рынок Avito (б/у):</b>\n" + "\n".join(lines)


def format_product_avito_hint_rich(
    snapshot: Optional[dict[str, Any]],
    *,
    daily_points: Optional[list[dict[str, Any]]] = None,
    product_price_raw: Any = None,
    buyback_verdict: Optional[BuybackVerdict] = None,
    sales_summary: Optional[UsedSalesSummary] = None,
    stock_summary: Optional[UsedStockSummary] = None,
) -> str:
    """Сводка Avito + вердикт выкупа для карточки б/у-товара (уровень 4)."""
    lines: list[str] = []

    if snapshot:
        try:
            q25 = int(snapshot["q25_rub"])
            q75 = int(snapshot["q75_rub"])
        except (KeyError, TypeError, ValueError):
            q25 = q75 = None  # type: ignore[assignment]
        else:
            median_raw = snapshot.get("median_rub")
            median_rub: Optional[int] = None
            if median_raw is not None:
                try:
                    median_rub = int(median_raw)
                except (TypeError, ValueError):
                    median_rub = None

            parts: list[str] = []
            if median_rub and median_rub > 0:
                parts.append(f"<b>{_rub(median_rub)}</b> ({_range_compact(q25, q75)})")
            elif q25 == q75:
                parts.append(f"<b>{_rub(q25)}</b>")
            else:
                parts.append(f"<b>{_rub(q25)}–{_rub(q75)}</b>")

            trend = summarize_market_trend(daily_points or [])
            if (
                trend is not None
                and trend.quoted_days >= 2
                and trend.delta_window_rub is not None
                and trend.delta_window_pct is not None
            ):
                badge = _trend_badge(
                    int(round(trend.delta_window_pct)),
                    trend.delta_window_rub,
                )
                if badge:
                    parts.append(badge)

            price_rub = parse_product_price_rub(product_price_raw)
            ref_rub = median_rub if (median_rub and median_rub > 0) else (q25 + q75) // 2
            if price_rub and ref_rub > 0:
                pct = int(round((price_rub - ref_rub) * 100.0 / ref_rub))
                if abs(pct) <= 2:
                    parts.append("в рынке")
                else:
                    sign = "+" if pct > 0 else "−"
                    parts.append(f"ваш {sign}{abs(pct)}%")

            fetched = snapshot.get("quote_as_of") or snapshot.get("fetched_at")
            if isinstance(fetched, datetime):
                parts.append(to_msk(fetched).strftime("%d.%m"))

            lines.append("📊 Avito: " + " · ".join(parts))

    if buyback_verdict is not None:
        lines.append(
            html.escape(
                format_buyback_compact_line(
                    buyback_verdict,
                    sales_summary,
                    stock_summary,
                    include_stock=True,
                )
            )
        )

    if not lines:
        return ""
    return "\n".join(lines) + "\n"
