"""Компактные сводки рынка Avito для уровней 2–4 «Списка б/у товаров»."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from app.db.avito_market_watchlist_queries import used_catalog_config
from app.utils.buyback_estimator import (
    BuybackVerdict,
    UsedSalesSummary,
    UsedStockSummary,
    estimate_buyback,
    format_buyback_compact_line,
)
from app.utils.iphone_parser import (
    get_model_display_name,
    get_models_for_version,
    sort_models_for_display,
)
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


def sort_used_market_configs(
    configs: Sequence[tuple[str, int]],
) -> list[tuple[str, int]]:
    """Сортирует пары модель/память: старые модели → новые, внутри модели по памяти."""
    found = {(str(model), int(memory_gb)) for model, memory_gb in configs}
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
    return sort_used_market_configs(found)


def merge_used_market_configs(
    stock_configs: Sequence[tuple[str, int]],
    tracked_configs: Sequence[tuple[str, int]],
) -> list[tuple[str, int]]:
    """Объединяет конфиги витрины и отслеживания рынка Avito."""
    return sort_used_market_configs([*stock_configs, *tracked_configs])


def filter_configs_by_models(
    configs: Sequence[tuple[str, int]],
    models: set[str],
) -> list[tuple[str, int]]:
    wanted = {str(model) for model in models}
    return [(model, memory_gb) for model, memory_gb in configs if model in wanted]


def models_for_used_version(
    version: str,
    tracked_configs: Sequence[tuple[str, int]] = (),
) -> set[str]:
    """Модели серии из каталога отслеживания, даже если сейчас нет в наличии."""
    grouped = {model: [] for model, _ in tracked_configs}
    return set(get_models_for_version(version, grouped))


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(int(n)) % 100
    n1 = n_abs % 10
    if 11 <= n_abs <= 14:
        return many
    if n1 == 1:
        return one
    if 2 <= n1 <= 4:
        return few
    return many


def _days_word(n: int) -> str:
    return f"{int(n)} {_plural_ru(n, 'день', 'дня', 'дней')}"


def _signal_icon(signal: str) -> str:
    return {"green": "🟢", "yellow": "🟡", "red": "🔴"}.get(signal, "🟡")


def _signal_caption(verdict: BuybackVerdict) -> str:
    titles = {
        "green": "берём охотно",
        "yellow": "обычный спрос",
        "red": "осторожно",
    }
    title = titles.get(verdict.signal, "обычный спрос")
    reason = (verdict.signal_reason or "").strip()
    if reason:
        return f"{title}: {reason}"
    return title


def _sales_human(sales: UsedSalesSummary) -> str:
    if sales.sold_count <= 0:
        return "Мы продали: за 60 дней не было"
    bits = [f"{sales.sold_count} за 60 дней"]
    if sales.median_sale_rub:
        bits.append(f"~{_rub(sales.median_sale_rub)}")
    if sales.median_days is not None:
        bits.append(f"за {_days_word(sales.median_days)}")
    return "Мы продали: " + ", ".join(bits)


def _stock_human(stock: UsedStockSummary) -> str:
    if stock.count <= 0:
        return "В наличии: нет"
    price_bit = ""
    if stock.min_rub is not None and stock.max_rub is not None:
        if stock.min_rub == stock.max_rub:
            price_bit = f" ({_rub(stock.min_rub)})"
        else:
            price_bit = f" ({_rub(stock.min_rub)}–{_rub(stock.max_rub)})"
    return f"В наличии: {stock.count} шт.{price_bit}"


def _trend_human(trend_pct: Optional[int], trend_delta_rub: Optional[int]) -> str:
    badge = _trend_badge(trend_pct, trend_delta_rub)
    if not badge:
        return ""
    if trend_delta_rub == 0 or trend_pct == 0:
        return "за месяц без изменений"
    sign = "+" if (trend_delta_rub or 0) > 0 else "−"
    return f"за месяц {sign}{abs(int(trend_pct or 0))}%"


def _avito_stale_suffix(as_of: Optional[datetime], *, now: Optional[datetime] = None) -> str:
    if as_of is None:
        return ""
    moment = now or datetime.now(timezone.utc)
    local = to_msk(as_of)
    moment_local = to_msk(moment)
    if (moment_local.date() - local.date()).days > 3:
        return f", данные от {local.strftime('%d.%m')}"
    return ""


def _avito_human_line(q: AvitoConfigQuote, *, now: Optional[datetime] = None) -> str:
    if q.median_rub:
        price = f"~{_rub(q.median_rub)} ({_rub(q.q25_rub)}–{_rub(q.q75_rub)})"
    elif q.q25_rub or q.q75_rub:
        if q.q25_rub == q.q75_rub:
            price = _rub(q.q25_rub)
        else:
            price = f"{_rub(q.q25_rub)}–{_rub(q.q75_rub)}"
    else:
        return "Avito: нет свежих данных"
    bits = [price]
    trend = _trend_human(q.trend_pct, q.trend_delta_rub)
    if trend:
        bits.append(trend)
    stale = _avito_stale_suffix(q.as_of, now=now)
    return "Avito: " + ", ".join(bits) + stale


BUYBACK_LEGEND_HTML = (
    "<blockquote expandable>"
    "<b>Что значат цвета выкупа</b>\n"
    "🟢 Берём охотно: в наличии не больше одного, рынок не упал. "
    "Продажи быстрые или на витрине пусто.\n"
    "🟡 Обычный спрос: средний случай, без явного дефицита и без затоваривания.\n"
    "🔴 Осторожно: много в наличии, долго продаётся или рынок Avito падает."
    "</blockquote>"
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


def _series_config_line(q: AvitoConfigQuote) -> str:
    memory = html.escape(q.memory_spaced)
    stock = q.stock_summary or UsedStockSummary()
    stock_bit = "нет в наличии" if stock.count <= 0 else f"в наличии {stock.count}"
    if q.buyback_verdict is not None:
        icon = _signal_icon(q.buyback_verdict.signal)
        return (
            f"{icon} {memory}: выкуп до {_rub(q.buyback_verdict.buyback_max_rub)}"
            f" · {stock_bit}"
        )
    if q.median_rub:
        return f"{memory}: Avito ~{_rub(q.median_rub)} · {stock_bit}"
    return f"{memory}: {stock_bit}"


def _group_quotes_by_model(
    quotes: Sequence[AvitoConfigQuote],
) -> list[tuple[str, list[AvitoConfigQuote]]]:
    grouped: dict[str, list[AvitoConfigQuote]] = {}
    order: list[str] = []
    for q in quotes:
        if q.model not in grouped:
            grouped[q.model] = []
            order.append(q.model)
        grouped[q.model].append(q)
    return [(model, grouped[model]) for model in order]


def format_series_avito_block_html(
    quotes: Sequence[AvitoConfigQuote],
    *,
    collapse_after: int = 5,
) -> str:
    """Блок рынка Avito для уровня 2 (серия, например iPhone 15)."""
    if not quotes:
        return ""
    groups = _group_quotes_by_model(quotes)
    has_signal = any(q.buyback_verdict is not None for q in quotes)
    legend = f"\n{BUYBACK_LEGEND_HTML}" if has_signal else ""

    if len(quotes) > collapse_after:
        plain_parts: list[str] = []
        for model, items in groups:
            plain_parts.append(html.escape(get_model_display_name(model)))
            plain_parts.extend(html.escape(_series_config_line(q)) for q in items)
            plain_parts.append("")
        body = "\n".join(plain_parts).strip()
        return (
            f"\n\n📊 <b>Выкуп и рынок (б/у)</b> ({len(quotes)} конфиг.), нажмите чтобы раскрыть:\n"
            f"<blockquote expandable>{body}</blockquote>"
            f"{legend}"
        )

    blocks: list[str] = []
    for model, items in groups:
        lines = [f"<b>{html.escape(get_model_display_name(model))}</b>"]
        lines.extend(html.escape(_series_config_line(q)) for q in items)
        blocks.append("<blockquote>" + "\n".join(lines) + "</blockquote>")
    return "\n\n📊 <b>Выкуп и рынок (б/у):</b>\n" + "\n".join(blocks) + legend


def _model_quote_block_html(q: AvitoConfigQuote, *, now: Optional[datetime] = None) -> str:
    sales = q.sales_summary or UsedSalesSummary()
    stock = q.stock_summary or UsedStockSummary()
    lines: list[str] = []
    if q.buyback_verdict is not None:
        icon = _signal_icon(q.buyback_verdict.signal)
        caption = html.escape(_signal_caption(q.buyback_verdict))
        lines.append(f"<b>{html.escape(q.memory_spaced)}</b> · {icon} {caption}")
        lines.append(
            f"Выкупать до <b>{html.escape(_rub(q.buyback_verdict.buyback_max_rub))}</b>"
        )
        lines.append(html.escape(_sales_human(sales)))
        lines.append(html.escape(_stock_human(stock)))
    else:
        lines.append(f"<b>{html.escape(q.memory_spaced)}</b>")
        lines.append(html.escape(_stock_human(stock)))
    lines.append(html.escape(_avito_human_line(q, now=now)))
    return "<blockquote>" + "\n".join(lines) + "</blockquote>"


def format_model_avito_block_html(
    quotes: Sequence[AvitoConfigQuote],
    *,
    now: Optional[datetime] = None,
) -> str:
    """Блок рынка Avito для уровня 3 (конкретная модель, например iPhone 15 Pro Max)."""
    if not quotes:
        return ""
    blocks = [_model_quote_block_html(q, now=now) for q in quotes]
    legend = ""
    if any(q.buyback_verdict is not None for q in quotes):
        legend = "\n" + BUYBACK_LEGEND_HTML
    return "\n\n📊 <b>Выкуп и рынок (б/у):</b>\n" + "\n".join(blocks) + legend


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
