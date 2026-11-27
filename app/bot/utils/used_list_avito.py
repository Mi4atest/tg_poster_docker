"""Компактные сводки рынка Avito для уровней 2–4 «Списка б/у товаров»."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence

from app.db.avito_market_watchlist_queries import used_catalog_config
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
) -> list[AvitoConfigQuote]:
    """Собирает AvitoConfigQuote в заданном порядке конфигов."""
    result: list[AvitoConfigQuote] = []
    for cfg in configs:
        payload = raw_summaries.get(cfg)
        if not payload:
            continue
        snap = payload.get("snapshot") or {}
        try:
            snap_id = int(snap["id"])
            q25 = int(snap["q25_rub"])
            q75 = int(snap["q75_rub"])
        except (KeyError, TypeError, ValueError):
            continue
        median_raw = snap.get("median_rub")
        median_rub: Optional[int] = None
        if median_raw is not None:
            try:
                median_rub = int(median_raw)
            except (TypeError, ValueError):
                median_rub = None
        as_of = snap.get("quote_as_of") or snap.get("fetched_at")
        if not isinstance(as_of, datetime):
            as_of = None

        trend = summarize_market_trend(payload.get("daily_points") or [])
        trend_pct: Optional[int] = None
        trend_delta_rub: Optional[int] = None
        if trend is not None and trend.quoted_days >= 2 and trend.delta_window_rub is not None:
            trend_delta_rub = trend.delta_window_rub
            if trend.delta_window_pct is not None:
                trend_pct = int(round(trend.delta_window_pct))

        result.append(
            AvitoConfigQuote(
                model=cfg[0],
                memory_gb=cfg[1],
                snapshot_id=snap_id,
                median_rub=median_rub,
                q25_rub=q25,
                q75_rub=q75,
                as_of=as_of,
                trend_pct=trend_pct,
                trend_delta_rub=trend_delta_rub,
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
        price_main = (
            f"<b>{_rub(q.median_rub)}</b> ({_range_compact(q.q25_rub, q.q75_rub)})"
            if q.median_rub
            else f"<b>{_rub(q.q25_rub)}–{_rub(q.q75_rub)}</b>"
        )
        badge = _trend_badge(q.trend_pct, q.trend_delta_rub)
        suffix = f" {badge}" if badge else ""
        label = html.escape(f"{q.short_model} {q.memory_label}")
        lines.append(f"{label} · {price_main}{suffix}")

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
) -> str:
    """Усиленная 1-строчная сводка рынка Avito для карточки б/у-товара (уровень 4)."""
    if not snapshot:
        return ""
    try:
        q25 = int(snapshot["q25_rub"])
        q75 = int(snapshot["q75_rub"])
    except (KeyError, TypeError, ValueError):
        return ""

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
        badge = _trend_badge(int(round(trend.delta_window_pct)), trend.delta_window_rub)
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

    return "📊 Avito: " + " · ".join(parts) + "\n"
