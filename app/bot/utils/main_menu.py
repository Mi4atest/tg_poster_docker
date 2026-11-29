"""Сборка главного меню: напоминалки, сводка месяца, клавиатура."""
from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import LinkPreviewOptions

from app.bot.keyboards.main_keyboard import get_main_keyboard
from app.bot.utils.home_text import format_home_html
from app.utils.monthly_sales_formatter import format_monthly_sales_html

logger = logging.getLogger(__name__)


def get_queue_count(bot) -> int:
    """Количество постов в активной очереди публикации (без будущих scheduled)."""
    try:
        if hasattr(bot, "orchestrator"):
            stats = bot.orchestrator.get_queue_stats()
            return stats.get("total", 0)
    except Exception:
        pass
    return 0


def get_scheduled_count(bot) -> int:
    """Количество запланированных постов (пользовательский schedule)."""
    try:
        if hasattr(bot, "orchestrator") and bot.orchestrator is not None:
            return int(bot.orchestrator.get_scheduled_count() or 0)
    except Exception:
        pass
    return 0


async def get_drafts_count() -> int:
    """Количество черновиков (не в очереди, не опубликованы)."""
    from app.bot.handlers.post_management import get_pending_count_api

    return await get_pending_count_api()


async def build_main_keyboard(
    bot,
    notes_count: int = 0,
    *,
    readonly: bool = False,
    user_id: int | None = None,
    avito_issues: int = 0,
    show_avito_cabinet: bool = True,
    show_avito_market: bool = True,
):
    """Главное меню с актуальными счётчиками очереди, черновиков и заметок."""
    if readonly:
        return get_main_keyboard(
            readonly=True,
            avito_issues=avito_issues,
            show_avito_cabinet=show_avito_cabinet,
            show_avito_market=show_avito_market,
        )
    queue_count = get_queue_count(bot)
    drafts_count = await get_drafts_count()
    scheduled_count = get_scheduled_count(bot)
    return get_main_keyboard(
        queue_count=queue_count,
        drafts_count=drafts_count,
        notes_count=notes_count,
        scheduled_count=scheduled_count,
        avito_issues=avito_issues,
        show_avito_cabinet=show_avito_cabinet,
    )


async def build_home_screen(bot, user_id: int | None = None) -> tuple[str, object]:
    """Текст + клавиатура главного экрана."""
    from app.bot.utils.admin_auth import is_viewer_user
    from app.db.database import run_db
    from app.db.monthly_sales_queries import load_current_month_archived
    from app.services.avito_cabinet_service import (
        format_home_avito_line,
        format_month_avito_spend_line,
        get_cached_payload,
        issues_badge_count,
    )
    from app.services.settings_service import get_settings_service
    from app.services.shop_notes_service import list_active_notes

    readonly = is_viewer_user(user_id)
    notes: list = []
    if not readonly:
        try:
            notes = await run_db(list_active_notes)
        except Exception:
            logger.exception("home: failed to load shop notes")

    products: list = []
    month_name = "Месяц"
    try:
        products, month_name = await run_db(load_current_month_archived)
    except Exception:
        logger.exception("home: failed to load monthly archive")

    avito_line = ""
    avito_spend = ""
    avito_issues = 0
    show_cabinet = False
    show_avito_market = True
    try:
        svc = get_settings_service()
        # Кабинет не зависит от тумблера публикации площадки Avito.
        show_cabinet = bool(svc.is_avito_cabinet_enabled())
        show_avito_market = bool(svc.is_avito_market_enabled())
        if show_cabinet:
            payload = get_cached_payload()
            avito_line = format_home_avito_line(payload)
            avito_spend = format_month_avito_spend_line(payload)
            avito_issues = issues_badge_count(payload)
    except Exception:
        logger.exception("home: failed to load Avito cabinet cache")

    sales_html = format_monthly_sales_html(
        products, month_name, avito_spend_line=avito_spend
    )
    text = format_home_html(notes, sales_html, avito_status_line=avito_line)
    keyboard = await build_main_keyboard(
        bot,
        notes_count=len(notes),
        readonly=readonly,
        user_id=user_id,
        avito_issues=avito_issues,
        show_avito_cabinet=show_cabinet,
        show_avito_market=show_avito_market,
    )
    return text, keyboard


async def show_home(target, bot, *, edit: bool = True, user_id: int | None = None) -> None:
    """Показать главный экран (edit сообщения или новое)."""
    if user_id is None:
        user_id = getattr(getattr(target, "from_user", None), "id", None)
    text, keyboard = await build_home_screen(bot, user_id=user_id)
    kwargs = {
        "parse_mode": "HTML",
        "reply_markup": keyboard,
        "link_preview_options": LinkPreviewOptions(is_disabled=True),
    }
    if edit:
        try:
            await target.edit_text(text, **kwargs)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e).lower():
                return
            logger.warning("home edit failed, sending new: %s", e)
    await target.answer(text, **kwargs)
