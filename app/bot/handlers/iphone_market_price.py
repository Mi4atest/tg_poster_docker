"""Однострочная оценка рынка б/у iPhone по Avito."""
from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.enums import ChatAction, ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

from app.config.settings import (
    AVITO_MARKET_CACHE_TTL_SEC,
    AVITO_MARKET_DAILY_REQUEST_LIMIT,
    AVITO_MARKET_MIN_REQUEST_INTERVAL_SEC,
    AVITO_MARKET_REGION,
)
from app.bot.utils.market_chart_renderer import render_market_chart_png
from app.bot.utils.market_daily_formatter import (
    format_market_chart_caption,
    format_market_daily_html,
    format_market_trend_line,
    format_shop_vs_market_suffix,
)
from app.db.avito_market_watchlist_queries import ShopPriceRange, get_used_shop_price_range
from app.db.avito_market_queries import list_market_daily
from app.db.database import run_db
from app.db.used_market_stats_queries import get_used_market_context
from app.integrations.avito.market_search import MarketListing, compact_condition_label
from app.services.iphone_market_price_service import (
    MarketPriceEstimate,
    MarketTemporarilyUnavailable,
    get_iphone_market_price_service,
    user_facing_market_error,
)
from app.services.settings_service import get_settings_service
from app.integrations.avito.debug_agent_log import agent_dbg
from app.utils.buyback_estimator import (
    BuybackVerdict,
    UsedSalesSummary,
    UsedStockSummary,
    estimate_buyback,
    format_buyback_header_html,
)
from app.utils.iphone_market_query import (
    IphoneMarketQuery,
    MarketQueryError,
    parse_iphone_market_query,
)
from app.utils.iphone_parser import get_model_display_name, sort_models_for_display
from app.utils.market_daily import (
    CHART_PERIODS,
    CHART_PERIOD_ALL,
    CHART_PERIOD_BUTTONS,
    CHART_PERIOD_DAYS,
    MARKET_DAILY_DAYS,
    aggregate_market_points,
    normalize_chart_period,
    summarize_market_trend,
)
from app.utils.price_stats import PriceSummary


logger = logging.getLogger(__name__)
router = Router()

_MSK = ZoneInfo("Europe/Moscow")
_MAX_LIST_LINES = 40
_MAX_REJECTED_LINES = 8
_TG_ENTITY_BUDGET = 50
_HISTORY_RECENT = 3
_COL_MODEL = 12
_COL_MEM = 5
_COL_PRICE = 10
_AVITO_ORIGIN = "https://www.avito.ru"
_IPHONE_TITLE_PREFIX = re.compile(r"^(?:apple\s+)?iphone\s+", re.IGNORECASE)


class IphoneMarketPriceState(StatesGroup):
    waiting_for_query = State()


def _history_back_callback(history_page: int | str | None) -> str:
    """Со 2-го уровня — на объёмы модели, иначе на сетку отчётов."""
    if isinstance(history_page, str) and history_page.startswith("m:"):
        return f"avito_market_hist:{history_page}"
    return "avito_market_history"


def _result_keyboard(
    *,
    history_page: int | str | None = None,
    offer_watchlist: bool = False,
    snapshot_id: int | None = None,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    """Назад на один шаг внутри блока, не сразу в меню Товары."""
    rows: list[list[InlineKeyboardButton]] = []
    if snapshot_id is not None:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📈 График и архив",
                    callback_data=f"avito_market_chart:{int(snapshot_id)}:30d",
                )
            ]
        )
    if back_callback:
        back = back_callback
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=back,
                )
            ]
        )
    elif history_page is None:
        if offer_watchlist:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="➕ В автообновление",
                        callback_data="avito_market_wl:fromr",
                    )
                ]
            )
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text="🗂 Последние отчёты",
                        callback_data="avito_market_history",
                    )
                ],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data="avito_market_start")],
            ]
        )
        back = "avito_market_start"
    else:
        back = _history_back_callback(history_page)
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=back,
                )
            ]
        )
    # region agent log
    agent_dbg(
        "D",
        "iphone_market_price.py:_result_keyboard",
        "result keyboard back target",
        {"history_page": history_page, "back": back, "snapshot_id": snapshot_id},
        run_id="nav",
    )
    # endregion
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _chart_keyboard(snapshot_id: int, active_period: str) -> InlineKeyboardMarkup:
    """Переключатель периодов 30д / 90д / 1 год / Всё + закрытие графика."""
    period_row = [
        InlineKeyboardButton(
            text=(
                f"· {CHART_PERIOD_BUTTONS[p]} ·"
                if p == active_period
                else CHART_PERIOD_BUTTONS[p]
            ),
            callback_data=f"avito_market_chart:{int(snapshot_id)}:{p}",
        )
        for p in CHART_PERIODS
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            period_row,
            [
                InlineKeyboardButton(
                    text="✖️ Закрыть график",
                    callback_data="avito_market_chart_close",
                )
            ],
        ]
    )


def _cancel_keyboard() -> InlineKeyboardMarkup:
    """Только intro блока: выход в меню Товары."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Список автообновления",
                    callback_data="avito_market_wl",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗂 Последние отчёты",
                    callback_data="avito_market_history",
                )
            ],
            [InlineKeyboardButton(text="⬅️ В товары", callback_data="avito_market_cancel")],
        ]
    )


def _block_back_keyboard() -> InlineKeyboardMarkup:
    """Ошибка/пустая история: на intro поиска, не в Товары."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗂 Последние отчёты",
                    callback_data="avito_market_history",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="avito_market_start")],
        ]
    )


def sort_market_report_rows(rows: list[dict]) -> list[dict]:
    """Как список б/у: старые модели → новые, внутри модели — меньшая память."""
    models = [str(row.get("model") or "") for row in rows]
    order = {name: index for index, name in enumerate(sort_models_for_display(list(set(models))))}
    return sorted(
        rows,
        key=lambda row: (
            order.get(str(row.get("model") or ""), 999),
            int(row.get("memory_gb") or 0),
            str(row.get("model") or ""),
        ),
    )


def _report_row_rank(row: dict) -> tuple:
    region = str(row.get("region") or "")
    region_match = 1 if region == AVITO_MARKET_REGION else 0
    fetched = row.get("fetched_at") or datetime.min
    if isinstance(fetched, datetime) and fetched.tzinfo is not None:
        fetched = fetched.replace(tzinfo=None)
    return (region_match, fetched, int(row.get("id") or 0))


def unique_market_report_rows(rows: list[dict]) -> list[dict]:
    """Один отчёт на модель+память: текущий регион, иначе самый свежий."""
    best: dict[tuple[str, int], dict] = {}
    for row in rows:
        key = (str(row.get("model") or ""), int(row.get("memory_gb") or 0))
        current = best.get(key)
        if current is None or _report_row_rank(row) > _report_row_rank(current):
            best[key] = row
    return sort_market_report_rows(list(best.values()))


def _memory_label(memory: object) -> str:
    try:
        value = int(memory)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if value == 1024:
        return "1ТБ"
    return f"{value}ГБ"


def _fmt_msk_short(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(_MSK).strftime("%d.%m.%y %H:%M")


def _report_summary_line(row: dict) -> str:
    short = get_model_display_name(str(row.get("model") or "iPhone"))
    mem = _memory_label(row.get("memory_gb"))
    name = f"{short} {mem}".strip()
    median = row.get("median_rub")
    price = _rub(int(median)) if median is not None else "—"
    when = _fmt_msk_short(row.get("fetched_at"))
    chunks = [html.escape(name), html.escape(price)]
    if when:
        chunks.append(html.escape(when))
    return ": ".join([chunks[0], " · ".join(chunks[1:])])


def group_market_reports_by_model(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    """Сохраняет порядок старые → новые; внутри модели объёмы уже по возрастанию."""
    grouped: list[tuple[str, list[dict]]] = []
    for row in rows:
        model = str(row.get("model") or "iPhone")
        if not grouped or grouped[-1][0] != model:
            grouped.append((model, [row]))
        else:
            grouped[-1][1].append(row)
    return grouped


def _history_models_keyboard(rows: list[dict]) -> InlineKeyboardMarkup:
    groups = group_market_reports_by_model(rows)
    buttons: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for idx, (model, items) in enumerate(groups):
        short = get_model_display_name(model)
        count = len(items)
        label = f"{short} ({count})"
        if len(label) > 32:
            label = label[:31] + "…"
        if count == 1:
            callback = f"avito_market_open:{int(items[0]['id'])}:g"
        else:
            callback = f"avito_market_hist:m:{idx}"
        pair.append(InlineKeyboardButton(text=label, callback_data=callback))
        if len(pair) == 2:
            buttons.append(pair)
            pair = []
    if pair:
        buttons.append(pair)
    buttons.append(
        [InlineKeyboardButton(text="🔎 Новый поиск", callback_data="avito_market_start")]
    )
    buttons.append(
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="avito_market_start")]
    )
    # region agent log
    agent_dbg(
        "A",
        "iphone_market_price.py:_history_models_keyboard",
        "history model grid",
        {
            "models": len(groups),
            "has_products_exit": any(
                btn.callback_data == "avito_market_cancel"
                for row in buttons
                for btn in row
            ),
            "screen_back": "avito_market_start",
        },
        run_id="nav",
    )
    # endregion
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _history_skus_keyboard(rows: list[dict], *, model_idx: int) -> InlineKeyboardMarkup:
    groups = group_market_reports_by_model(rows)
    if model_idx < 0 or model_idx >= len(groups):
        return _history_models_keyboard(rows)
    _model, items = groups[model_idx]
    if len(items) <= 1:
        return _history_models_keyboard(rows)
    buttons: list[list[InlineKeyboardButton]] = []
    for row in items:
        mem = _memory_label(row.get("memory_gb"))
        median = row.get("median_rub")
        price = _rub(int(median)) if median is not None else "—"
        label = f"{mem} · {price}" if mem else price
        if len(label) > 60:
            label = label[:57] + "…"
        buttons.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"avito_market_open:{int(row['id'])}:m:{model_idx}",
                )
            ]
        )
    buttons.append(
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="avito_market_history")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _rows_by_fetched_at_desc(rows: list[dict]) -> list[dict]:
    def _ts(row: dict) -> datetime:
        value = row.get("fetched_at")
        if not isinstance(value, datetime):
            return datetime.min.replace(tzinfo=UTC)
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value

    return sorted(rows, key=_ts, reverse=True)


def _aligned_report_line(row: dict) -> str:
    short = get_model_display_name(str(row.get("model") or "iPhone"))
    mem = _memory_label(row.get("memory_gb"))
    median = row.get("median_rub")
    price = _rub(int(median)) if median is not None else "—"
    when = _fmt_msk_short(row.get("fetched_at"))
    return (
        f"{short[:_COL_MODEL].ljust(_COL_MODEL)} "
        f"{mem.rjust(_COL_MEM)} "
        f"{price.rjust(_COL_PRICE)}  "
        f"{when}"
    )


def _history_text(rows: list[dict]) -> str:
    lines = [
        "🗂 <b>Последние отчёты</b>",
        "",
        "Из памяти, без нового запроса к Avito.",
    ]
    table = html.escape("\n".join(_aligned_report_line(row) for row in rows))
    if len(rows) > _HISTORY_RECENT:
        lines.extend(["", "🕒 Свежие:"])
        for row in _rows_by_fetched_at_desc(rows)[:_HISTORY_RECENT]:
            lines.append(f"<b>{_report_summary_line(row)}</b>")
        lines.extend(
            [
                "",
                "📋 Все модели, старые → новые. Нажмите, чтобы раскрыть:",
                f"<blockquote expandable><pre>{table}</pre></blockquote>",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "От старых моделей к новым.",
                f"<pre>{table}</pre>",
            ]
        )
    return "\n".join(lines)


def _rub(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " ₽"


def _fmt_msk(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(_MSK).strftime("%d.%m.%Y %H:%M")


def _seller_label(seller_type: str | None) -> str:
    if seller_type == "private":
        return "частник"
    if seller_type == "business":
        return "магазин"
    return ""


def _seller_line(label: str, summary: PriceSummary) -> str:
    return (
        f"{label}: <b>{_rub(summary.q25_rub)}–{_rub(summary.q75_rub)}</b>, "
        f"медиана <b>{_rub(summary.median_rub)}</b> ({summary.count} шт.)"
    )


def _shop_range_line(
    shop: ShopPriceRange,
    *,
    market_median_rub: int | None = None,
) -> str:
    if shop.count == 1 or shop.min_rub == shop.max_rub:
        prices = _rub(shop.min_rub)
    else:
        prices = f"{_rub(shop.min_rub)}–{_rub(shop.max_rub)}"
    suffix = format_shop_vs_market_suffix(shop.min_rub, shop.max_rub, market_median_rub)
    return f"В магазине ({shop.count} шт): <b>{prices}</b>{suffix}"


async def load_shop_price_range(query: IphoneMarketQuery) -> ShopPriceRange | None:
    """Справка из каталога б/у; сбой БД не ломает карточку Avito."""
    try:
        return await run_db(get_used_shop_price_range, query.model, query.memory_gb)
    except Exception:
        logger.exception("Failed to load shop price range for market card")
        return None


async def load_market_daily_points(
    query: IphoneMarketQuery,
    *,
    days: int | None = MARKET_DAILY_DAYS,
) -> list[dict]:
    """Дневной ряд медианы/вилки; сбой БД не ломает отчёт."""
    try:
        return await run_db(list_market_daily, query.model, query.memory_gb, days=days)
    except Exception:
        logger.exception("Failed to load Avito daily history")
        return []


async def load_buyback_context(
    query: IphoneMarketQuery,
    *,
    market_median_rub: int | None = None,
    daily_points: list | None = None,
) -> tuple[BuybackVerdict | None, UsedSalesSummary, UsedStockSummary]:
    """Продажи/наличие + вердикт выкупа; сбой БД не ломает отчёт Avito."""
    sales = UsedSalesSummary()
    stock = UsedStockSummary()
    try:
        payload = await run_db(get_used_market_context, query.model, query.memory_gb)
        sales = payload.get("sales") or UsedSalesSummary()
        stock = payload.get("stock") or UsedStockSummary()
    except Exception:
        logger.exception("Failed to load used market context for buyback")

    trend_pct: float | None = None
    trend = summarize_market_trend(daily_points or [])
    if (
        trend is not None
        and trend.quoted_days >= 2
        and trend.delta_window_pct is not None
    ):
        trend_pct = float(trend.delta_window_pct)

    try:
        settings = get_settings_service()
        margin_pct = settings.get_avito_buyback_margin_pct()
        min_margin_rub = settings.get_avito_buyback_min_margin_rub()
    except Exception:
        margin_pct = 13
        min_margin_rub = 3000

    verdict = estimate_buyback(
        market_median_rub=market_median_rub,
        market_trend_pct=trend_pct,
        sales=sales,
        stock=stock,
        margin_pct=margin_pct,
        min_margin_rub=min_margin_rub,
    )
    return verdict, sales, stock



def _short_model_name(display_name: str) -> str:
    name = display_name.strip()
    compact = _IPHONE_TITLE_PREFIX.sub("", name, count=1).strip(" ,")
    return compact or name


def _compact_listing_title(title: str, fallback: str = "") -> str:
    """Убирает бренд iPhone из заголовка объявления — он и так в шапке отчёта."""
    raw = (title or "").strip() or fallback
    compact = _IPHONE_TITLE_PREFIX.sub("", raw, count=1).strip(" ,")
    return compact or fallback or raw


def _avito_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if value.startswith("http://") or value.startswith("https://"):
        return value
    if value.startswith("//"):
        return "https:" + value
    if not value.startswith("/"):
        value = "/" + value
    return _AVITO_ORIGIN + value


def _rejection_label(reason: str | None) -> str:
    return {
        "price": "цена вне диапазона",
        "excluded_title": "аксессуар/услуга",
        "material_defect": "существенный дефект",
        "model": "другая модель",
        "memory": "другая/не указана память",
        "new": "новый",
        "unknown_condition": "состояние не указано",
        "outlier": "ценовой выброс",
        "duplicate_price": "дубль витрины",
        "price_band": "цена вне рынка",
    }.get(reason or "", "не подошло")


def _listing_line(item: MarketListing, model_label: str, *, with_link: bool = True) -> str:
    price_bit = html.escape(_rub(item.price_rub))
    cluster = max(1, int(item.cluster_size or 1))
    if cluster > 1 and item.included is not False:
        price_bit = f"{price_bit} ×{cluster}"
    link = _avito_url(item.url) if with_link else ""
    if link:
        safe_href = html.escape(link, quote=True)
        # ссылка только на сумму, без ×N
        rub_only = html.escape(_rub(item.price_rub))
        linked = f'<a href="{safe_href}">{rub_only}</a>'
        price_bit = f"{linked} ×{cluster}" if cluster > 1 and item.included is not False else linked
    title = _compact_listing_title(item.title, model_label)
    if len(title) > 58:
        title = title[:57].rstrip() + "…"
    chunks = [price_bit]
    if title:
        chunks.append(html.escape(title))
    city = (item.city or "").strip()
    if city:
        chunks.append(html.escape(city))
    seller = _seller_label(item.seller_type)
    if seller:
        chunks.append(seller)
    cond = compact_condition_label(item.condition)
    if cond:
        chunks.append(html.escape(cond))
    line = " · ".join(chunks)
    if item.included is False:
        extra = _rejection_label(item.rejection_reason)
        # #region agent log
        if extra and extra in line:
            try:
                agent_dbg(
                    "D",
                    "iphone_market_price.py:_listing_line",
                    "duplicate rejection label",
                    {"extra": extra, "price": item.price_rub},
                )
            except Exception:
                pass
        # #endregion
        return f"{line} · {html.escape(extra)}"
    return line


def _html_entity_count(text: str) -> int:
    return (
        text.count("<a ")
        + text.count("<b>")
        + text.count("<i>")
        + text.count("<blockquote")
        + text.count("<code>")
    )


def _expandable_listings(
    title: str,
    items: list[MarketListing],
    model_label: str,
    *,
    skipped: int = 0,
    link_budget: int = 0,
) -> tuple[str, int]:
    remaining = max(0, int(link_budget))
    rows = sorted(items, key=lambda item: item.price_rub)
    lines: list[str] = []
    for item in rows:
        with_link = remaining > 0 and bool(_avito_url(item.url))
        lines.append(_listing_line(item, model_label, with_link=with_link))
        if with_link:
            remaining -= 1
    body = "\n".join(lines)
    more = f"\n… и ещё {skipped}" if skipped > 0 else ""
    html_block = (
        f"\n{title}, нажмите чтобы раскрыть:\n"
        f"<blockquote expandable>{body}{more}</blockquote>"
    )
    return html_block, remaining


def _listings_block(estimate: MarketPriceEstimate, *, max_entities: int = 40) -> str:
    """Учтённые забирают ссылки первыми; остаток лимита — в отсеянные."""
    if not estimate.listings:
        return ""
    included = [item for item in estimate.listings if item.included is not False]
    # Дубли витрины уже учтены в шапке (×N) — не засоряем отсеянные.
    rejected = [
        item
        for item in estimate.listings
        if item.included is False and item.rejection_reason != "duplicate_price"
    ]
    model_label = _short_model_name(estimate.query.display_name)
    extra_bq = (1 if included else 0) + (1 if rejected else 0)
    remaining = max(0, int(max_entities) - extra_bq)
    parts: list[str] = []
    if included:
        shown = sorted(included, key=lambda item: item.price_rub)[:_MAX_LIST_LINES]
        skipped = max(0, len(included) - len(shown))
        block, remaining = _expandable_listings(
            "📋 Учтённые объявления",
            shown,
            model_label,
            skipped=skipped,
            link_budget=remaining,
        )
        parts.append(block)
    if rejected:
        shown = sorted(rejected, key=lambda item: item.price_rub)[:_MAX_REJECTED_LINES]
        skipped = max(0, len(rejected) - len(shown))
        block, remaining = _expandable_listings(
            "📋 Отсеянные объявления",
            shown,
            model_label,
            skipped=skipped,
            link_budget=remaining,
        )
        parts.append(block)
    return "".join(parts)


def _seller_counts_line(estimate: MarketPriceEstimate) -> str:
    known = [item for item in estimate.listings if item.seller_type]
    if not known:
        return ""
    private = sum(item.seller_type == "private" for item in known)
    business = sum(item.seller_type == "business" for item in known)
    unknown = max(0, len(estimate.listings) - len(known))
    parts = [f"частники {private}", f"магазины {business}"]
    if unknown:
        parts.append(f"не указан {unknown}")
    return "Продавцы в выдаче: " + ", ".join(parts)


def format_market_estimate(
    estimate: MarketPriceEstimate,
    shop_range: ShopPriceRange | None = None,
    daily_points: list | None = None,
    *,
    buyback_verdict: BuybackVerdict | None = None,
    sales_summary: UsedSalesSummary | None = None,
    stock_summary: UsedStockSummary | None = None,
    include_listings: bool = True,
) -> str:
    lines = [
        f"📊 <b>{html.escape(estimate.query.display_name)}, б/у</b>",
        f"🗺 {html.escape(estimate.region)}",
    ]
    sales_summary = sales_summary or UsedSalesSummary()
    stock_summary = stock_summary or UsedStockSummary()
    if buyback_verdict is not None:
        lines.extend(
            [
                "",
                format_buyback_header_html(
                    buyback_verdict,
                    sales_summary,
                    stock_summary,
                ),
            ]
        )
    # Наличие уже в шапке выкупа — отдельную строку «В магазине» не дублируем.
    show_shop_line = shop_range is not None and buyback_verdict is None

    rejected = max(0, estimate.total_count - estimate.used_count)
    collapsed_dups = sum(
        1 for item in estimate.listings if item.rejection_reason == "duplicate_price"
    )
    band_cut = sum(1 for item in estimate.listings if item.rejection_reason == "price_band")
    if estimate.summary:
        title = "Ориентир по цене" if estimate.is_soft else "Типичный диапазон"
        lines.extend(
            [
                "",
                f"{title}: <b>{_rub(estimate.summary.q25_rub)}–{_rub(estimate.summary.q75_rub)}</b>",
            ]
        )
        if show_shop_line and shop_range:
            lines.append(
                _shop_range_line(
                    shop_range,
                    market_median_rub=estimate.summary.median_rub,
                )
            )
        lines.append(f"Медиана: <b>{_rub(estimate.summary.median_rub)}</b>")
        trend_line = format_market_trend_line(daily_points or [])
        if trend_line:
            lines.append(trend_line)

        sample_line = f"Выборка: {estimate.used_count} из {estimate.total_count}"
        if rejected:
            sample_line += f" · отсеяно {rejected}"
        details: list[str] = []
        if collapsed_dups:
            details.append(f"дублей {collapsed_dups}")
        if estimate.outlier_count:
            details.append(f"выбросов {estimate.outlier_count}")
        if band_cut:
            details.append(f"вне рынка {band_cut}")
        if details:
            sample_line += f" ({', '.join(details)})"
        lines.append(sample_line)
        if estimate.quote_carried:
            when = ""
            if estimate.quote_as_of:
                when = f" с {_fmt_msk_short(estimate.quote_as_of)}"
            if collapsed_dups or band_cut:
                lines.append(
                    "⚠️ Показана прошлая оценка"
                    f"{when}: свежая выдача похожа на витринный спам "
                    f"или ушла далеко от рынка."
                )
            else:
                lines.append(
                    "⚠️ Сегодня подходящих объявлений почти не было "
                    f"({estimate.used_count} из {estimate.total_count}). "
                    f"Цифры{when}, не обновлялись."
                )
        elif estimate.is_soft:
            lines.append(
                "⚠️ Мало объявлений для уверенной оценки — цифры ориентировочные."
            )
        if estimate.private_summary or estimate.business_summary:
            lines.append("")
            if estimate.private_summary:
                lines.append(_seller_line("Частные продавцы", estimate.private_summary))
            if estimate.business_summary:
                lines.append(_seller_line("Магазины", estimate.business_summary))
    else:
        lines.append("")
        if show_shop_line and shop_range:
            lines.append(_shop_range_line(shop_range))
        lines.extend(
            [
                "Пока слишком мало подходящих объявлений, чтобы назвать цену.",
                f"По фильтрам подошло: {estimate.used_count} из {estimate.total_count}.",
            ]
        )
        if rejected:
            lines.append(
                f"Отсеяно фильтром: {rejected} — что пришло в выдаче, ниже в свёрнутом списке."
            )
        else:
            lines.append("Попробуйте позже или другую модель/память.")

    lines.extend(["", f"Данные: {_fmt_msk(estimate.fetched_at)} (МСК)"])
    error_at = estimate.last_error_at
    fetched = estimate.fetched_at
    if (
        error_at
        and fetched
        and error_at > fetched
        and (estimate.last_error or "").strip()
    ):
        lines.append(
            "⚠️ Живой запрос "
            f"{_fmt_msk_short(error_at)} не дал новую выборку. "
            f"{html.escape(estimate.last_error or '')}"
        )
    elif estimate.is_stale:
        reason = html.escape(
            estimate.stale_reason
            or estimate.limit_hint
            or "обновление временно недоступно"
        )
        lines.append(f"⚠️ Показан сохранённый результат: {reason}")
    elif estimate.limit_hint:
        lines.append(f"ℹ️ {html.escape(estimate.limit_hint)}")

    text = "\n".join(lines)
    text += format_market_daily_html(
        daily_points or [],
        has_chart_button=estimate.snapshot_id is not None,
    )
    if include_listings:
        remain = max(8, _TG_ENTITY_BUDGET - _html_entity_count(text) - 4)
        text += _listings_block(estimate, max_entities=remain)
    text += "\n\nМожно отправить следующий запрос или открыть последние отчёты."
    return text


async def _format_estimate_with_buyback(
    estimate: MarketPriceEstimate,
    *,
    include_listings: bool = True,
) -> str:
    """Отчёт Avito + вердикт выкупа/продажи/наличия."""
    daily_points = await load_market_daily_points(estimate.query)
    shop_range = await load_shop_price_range(estimate.query)
    market_median = estimate.summary.median_rub if estimate.summary else None
    verdict, sales, stock = await load_buyback_context(
        estimate.query,
        market_median_rub=market_median,
        daily_points=daily_points,
    )
    return format_market_estimate(
        estimate,
        shop_range=shop_range,
        daily_points=daily_points,
        buyback_verdict=verdict,
        sales_summary=sales,
        stock_summary=stock,
        include_listings=include_listings,
    )



async def _intro_text() -> str:
    cache_hours = max(1, AVITO_MARKET_CACHE_TTL_SEC // 3600)
    from app.integrations.avito.market_account_status import load_market_account_status_html

    status = await load_market_account_status_html(detailed=False)
    status_block = f"\n\n{status}" if status else ""
    limit_line = (
        f" В сутки не больше {AVITO_MARKET_DAILY_REQUEST_LIMIT} успешных выдач."
        if AVITO_MARKET_DAILY_REQUEST_LIMIT > 0
        else " Суточного потолка нет — берём столько успешных выдач, сколько дают живые cookies."
    )
    return (
        "<b>Оценка рынка Avito</b>\n\n"
        "Напишите модель и память одной строкой.\n"
        "Например: <code>13 мини 128</code> или "
        "<code>15 pro max 256</code>.\n\n"
        f"Регион: {html.escape(AVITO_MARKET_REGION)}. Учитываются б/у телефоны.\n\n"
        f"Повтор того же запроса в течение ~{cache_hours} ч берётся из памяти "
        "(без нового обращения к Avito).\n"
        f"Между <b>новыми</b> поисками пауза {AVITO_MARKET_MIN_REQUEST_INTERVAL_SEC} сек."
        f"{limit_line}"
        f"{status_block}"
    )


@router.callback_query(F.data == "avito_market_start")
async def avito_market_start(callback: CallbackQuery, state: FSMContext):
    if not get_settings_service().is_avito_market_enabled():
        await callback.answer("Оценка рынка сейчас выключена", show_alert=True)
        return
    await state.set_state(IphoneMarketPriceState.waiting_for_query)
    # region agent log
    agent_dbg(
        "A",
        "iphone_market_price.py:avito_market_start",
        "show intro, back to products",
        {"back": "avito_market_cancel"},
        run_id="nav",
    )
    # endregion
    await callback.message.edit_text(
        await _intro_text(),
        parse_mode=ParseMode.HTML,
        reply_markup=_cancel_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_market_cancel")
async def avito_market_cancel(callback: CallbackQuery, state: FSMContext):
    from app.bot.handlers.product_management import products_menu_markup

    await state.clear()
    uid = callback.from_user.id if callback.from_user else None
    await callback.message.edit_text(
        "📦 Управление товарами\n\nВыберите действие:",
        reply_markup=await products_menu_markup(user_id=uid),
    )
    await callback.answer()


async def _show_history(callback: CallbackQuery, *, model_idx: int | None = None) -> None:
    rows = unique_market_report_rows(
        await get_iphone_market_price_service().list_recent_reports()
    )
    if not rows:
        await callback.message.edit_text(
            "🗂 Пока нет сохранённых отчётов.\nСделайте первый поиск модели.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="avito_market_start")],
                ]
            ),
        )
        await callback.answer()
        return
    if model_idx is None:
        markup = _history_models_keyboard(rows)
    else:
        markup = _history_skus_keyboard(rows, model_idx=model_idx)
    text = _history_text(rows)
    try:
        await callback.message.edit_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
    except TelegramBadRequest as exc:
        if "MESSAGE_NOT_MODIFIED" not in str(exc).upper():
            raise
        await callback.message.edit_reply_markup(reply_markup=markup)
    await callback.answer()


@router.callback_query(F.data == "avito_market_history")
async def avito_market_history(callback: CallbackQuery, state: FSMContext):
    await state.set_state(IphoneMarketPriceState.waiting_for_query)
    # region agent log
    agent_dbg(
        "C",
        "iphone_market_price.py:avito_market_history",
        "open history keep query state",
        {"state": "waiting_for_query"},
        run_id="nav",
    )
    # endregion
    await _show_history(callback)


@router.callback_query(F.data.startswith("avito_market_hist:"))
async def avito_market_history_page(callback: CallbackQuery, state: FSMContext):
    await state.set_state(IphoneMarketPriceState.waiting_for_query)
    parts = (callback.data or "").split(":")
    model_idx: int | None = None
    if len(parts) >= 3 and parts[1] == "m":
        try:
            model_idx = int(parts[2])
        except ValueError:
            model_idx = None
    await _show_history(callback, model_idx=model_idx)


@router.callback_query(F.data.startswith("avito_market_open:"))
async def avito_market_open(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    history_page: int | str | None = "g"
    back_callback: str | None = None
    from_used_catalog = False
    try:
        snapshot_id = int(parts[1])
        if len(parts) > 2 and parts[2] == "p" and len(parts) > 3:
            product_id = int(parts[3])
            back_callback = f"product_{product_id}"
            from_used_catalog = True
        elif len(parts) > 2 and parts[2] == "u":
            data = await state.get_data()
            raw_back = data.get("products_back")
            back_callback = (
                raw_back
                if isinstance(raw_back, str) and raw_back.strip()
                else "products_list"
            )
            from_used_catalog = True
        elif len(parts) > 2 and parts[2] == "m" and len(parts) > 3:
            history_page = f"m:{int(parts[3])}"
        elif len(parts) > 2:
            history_page = "g"
    except (IndexError, ValueError):
        await callback.answer("Некорректный отчёт", show_alert=True)
        return
    if not from_used_catalog:
        await state.set_state(IphoneMarketPriceState.waiting_for_query)
    # region agent log
    agent_dbg(
        "D",
        "iphone_market_price.py:avito_market_open",
        "open report from history",
        {
            "snapshot_id": snapshot_id,
            "history_page": history_page,
            "back_callback": back_callback,
        },
        run_id="nav",
    )
    # endregion
    try:
        estimate = await get_iphone_market_price_service().get_cached_report(snapshot_id)
    except MarketTemporarilyUnavailable as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return
    except Exception:
        logger.exception("Failed to open cached market report")
        await callback.answer("Не удалось открыть отчёт", show_alert=True)
        return
    text = await _format_estimate_with_buyback(estimate)
    markup = _result_keyboard(
        history_page=history_page,
        snapshot_id=estimate.snapshot_id or snapshot_id,
        back_callback=back_callback,
    )
    try:
        await callback.message.edit_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        logger.warning(
            "Avito market open failed snapshot=%s text_len=%s: %s",
            snapshot_id,
            len(text),
            exc,
        )
        lowered = str(exc).upper()
        if isinstance(exc, TelegramBadRequest) and (
            "ENTITIES_TOO_LONG" in lowered or "MESSAGE_TOO_LONG" in lowered
        ):
            fallback = await _format_estimate_with_buyback(
                estimate,
                include_listings=False,
            )
            try:
                await callback.message.edit_text(
                    fallback,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
            except Exception:
                await callback.answer("Не удалось открыть отчёт", show_alert=True)
                return
            await callback.answer()
            return
        await callback.answer("Не удалось открыть отчёт", show_alert=True)
        return
    await callback.answer()


@router.message(IphoneMarketPriceState.waiting_for_query, F.text)
async def avito_market_query(message: Message, state: FSMContext):
    try:
        query = parse_iphone_market_query(message.text or "")
    except MarketQueryError as exc:
        await message.answer(
            f"{html.escape(str(exc))}\n\nПример: <code>13 мини 128</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=_block_back_keyboard(),
        )
        return

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        estimate = await get_iphone_market_price_service().estimate(query)
    except MarketTemporarilyUnavailable as exc:
        await message.answer(
            user_facing_market_error(str(exc)),
            reply_markup=_block_back_keyboard(),
        )
        return
    except Exception:
        logger.exception("Avito market handler failed")
        await message.answer(
            "Не получилось посчитать оценку — сбой на нашей стороне. "
            "Подождите минуту и отправьте запрос ещё раз.",
            reply_markup=_block_back_keyboard(),
        )
        return

    await state.update_data(
        avito_last_model=query.model,
        avito_last_memory=query.memory_gb,
        avito_last_snapshot_id=estimate.snapshot_id,
    )
    await message.answer(
        await _format_estimate_with_buyback(estimate),
        parse_mode=ParseMode.HTML,
        reply_markup=_result_keyboard(
            offer_watchlist=True,
            snapshot_id=estimate.snapshot_id,
        ),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data.startswith("avito_market_chart:"))
async def avito_market_chart(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    try:
        snapshot_id = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректный запрос графика", show_alert=True)
        return
    requested_period = normalize_chart_period(parts[2] if len(parts) > 2 else None)

    try:
        estimate = await get_iphone_market_price_service().get_cached_report(snapshot_id)
    except MarketTemporarilyUnavailable as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return
    except Exception:
        logger.exception("Failed to open market chart snapshot=%s", snapshot_id)
        await callback.answer("Не удалось открыть график", show_alert=True)
        return

    is_photo_msg = bool(callback.message and callback.message.photo)
    actual_period = requested_period
    daily_points = await load_market_daily_points(
        estimate.query,
        days=CHART_PERIOD_DAYS[actual_period],
    )
    series = aggregate_market_points(daily_points, period=actual_period)

    if not series.points and not is_photo_msg and actual_period != CHART_PERIOD_ALL:
        all_points = await load_market_daily_points(estimate.query, days=None)
        all_series = aggregate_market_points(all_points, period=CHART_PERIOD_ALL)
        if all_series.points:
            actual_period = CHART_PERIOD_ALL
            series = all_series

    if not series.points:
        msg = (
            "За выбранный период нет подтверждённых котировок."
            if is_photo_msg
            else "Пока нет накопленных дневных котировок по этой модели."
        )
        await callback.answer(msg, show_alert=True)
        return

    shop_range = await load_shop_price_range(estimate.query)
    png_bytes = await asyncio.to_thread(
        render_market_chart_png,
        estimate.query.display_name,
        series,
        region=estimate.region,
        shop_min_rub=shop_range.min_rub if shop_range else None,
        shop_max_rub=shop_range.max_rub if shop_range else None,
    )
    caption = format_market_chart_caption(
        estimate.query.display_name,
        series,
        region=estimate.region,
        shop_min_rub=shop_range.min_rub if shop_range else None,
        shop_max_rub=shop_range.max_rub if shop_range else None,
        shop_count=shop_range.count if shop_range else 0,
    )
    markup = _chart_keyboard(snapshot_id, actual_period)
    photo = BufferedInputFile(png_bytes, filename=f"avito_{snapshot_id}_{actual_period}.png")

    try:
        if is_photo_msg:
            await callback.message.edit_media(
                InputMediaPhoto(
                    media=photo,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                ),
                reply_markup=markup,
            )
        else:
            await callback.message.answer_photo(
                photo=photo,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
    except TelegramBadRequest as exc:
        if "MESSAGE_NOT_MODIFIED" not in str(exc).upper():
            logger.warning(
                "Avito market chart send/edit failed snapshot=%s period=%s: %s",
                snapshot_id,
                actual_period,
                exc,
            )
            await callback.answer("Не удалось отобразить график", show_alert=True)
            return
    except Exception:
        logger.exception("Avito market chart send/edit error snapshot=%s", snapshot_id)
        await callback.answer("Не удалось отобразить график", show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data == "avito_market_chart_close")
async def avito_market_chart_close(callback: CallbackQuery):
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            logger.debug("Could not delete market chart message", exc_info=True)
    await callback.answer()
