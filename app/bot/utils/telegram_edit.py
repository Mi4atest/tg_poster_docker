"""Правки сообщений Telegram с учётом flood control и общего лимитера."""
from __future__ import annotations

import logging
from typing import Optional

from aiogram import Bot
from aiogram.enums import ParseMode

from app.bot.utils.telegram_channel_client import (
    CHANNEL_WRITE_MIN_INTERVAL,
    edit_channel_caption,
    edit_channel_text,
    is_flood_error,
    is_not_modified_error,
    parse_retry_seconds,
    wait_channel_slot,
)

logger = logging.getLogger(__name__)

# Совместимость со старым именем интервала.
_CHANNEL_EDIT_MIN_INTERVAL = CHANNEL_WRITE_MIN_INTERVAL


def _is_flood(err: Exception) -> bool:
    return is_flood_error(err)


def _is_not_modified(err: Exception) -> bool:
    return is_not_modified_error(err)


async def _wait_channel_slot() -> None:
    await wait_channel_slot()


async def edit_message_text_safe(
    bot: Bot,
    *,
    chat_id: int | str,
    message_id: int,
    text: str,
    parse_mode: Optional[str | ParseMode] = None,
    link_preview_disabled: bool = False,
    max_attempts: int = 4,
    apply_rate_limit: bool = True,
) -> bool:
    """edit_message_text с паузой между правками и повтором при flood."""
    result = await edit_channel_text(
        chat_id=chat_id,
        message_id=message_id,
        text=text,
        parse_mode=parse_mode,
        link_preview_disabled=link_preview_disabled,
        bot=bot,
        apply_rate_limit=apply_rate_limit,
        defer_flood=False,
        max_attempts=max_attempts,
    )
    if not result.ok:
        logger.warning("edit_message_text failed msg=%s: %s", message_id, result.error)
    return result.ok


async def edit_message_caption_safe(
    bot: Bot,
    *,
    chat_id: int | str,
    message_id: int,
    caption: str,
    parse_mode: Optional[str | ParseMode] = None,
    max_attempts: int = 4,
) -> bool:
    """edit_message_caption с паузой и повтором при flood."""
    result = await edit_channel_caption(
        chat_id=chat_id,
        message_id=message_id,
        caption=caption,
        parse_mode=parse_mode,
        bot=bot,
        defer_flood=False,
        max_attempts=max_attempts,
    )
    if not result.ok:
        logger.warning("edit_message_caption failed msg=%s: %s", message_id, result.error)
    return result.ok
