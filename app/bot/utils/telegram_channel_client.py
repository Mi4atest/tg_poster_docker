"""Единый клиент записи в Telegram-канал: один бот процесса, лимитер, классификация ошибок."""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.types import LinkPreviewOptions

logger = logging.getLogger(__name__)

CHANNEL_WRITE_MIN_INTERVAL = 1.5
FLOOD_EXTRA_SECONDS = 2
TRANSIENT_BACKOFF_SECONDS = (1.0, 2.0, 4.0)
CHANNEL_WRITE_TIMEOUT = 25.0

_channel_write_lock = threading.Lock()
_last_channel_write_at = 0.0
_channel_paused_until = 0.0
_process_bot: Optional[Bot] = None
_fallback_bot: Optional[Bot] = None


@dataclass
class ChannelWriteResult:
    ok: bool
    skipped: bool = False
    flood: bool = False
    retry_after: int = 0
    permanent: bool = False
    error_kind: Optional[str] = None
    error: Optional[str] = None
    value: Any = None


def set_process_bot(bot: Optional[Bot]) -> None:
    """Запомнить бота процесса, чтобы правки канала не создавали новый Bot()."""
    global _process_bot
    _process_bot = bot


def get_process_bot() -> Optional[Bot]:
    return _process_bot


def get_channel_bot(bot: Optional[Bot] = None) -> Bot:
    """Бот для записи в канал: явный аргумент, бот процесса или один запасной экземпляр."""
    if bot is not None:
        return bot
    if _process_bot is not None:
        return _process_bot
    global _fallback_bot
    if _fallback_bot is None:
        from app.config.settings import TELEGRAM_BOT_TOKEN

        _fallback_bot = Bot(token=TELEGRAM_BOT_TOKEN)
    return _fallback_bot


def parse_retry_seconds(err: Exception) -> int:
    retry_after = getattr(err, "retry_after", None)
    if retry_after:
        try:
            return max(0, int(retry_after))
        except (TypeError, ValueError):
            pass
    s = str(err)
    m = re.search(r"[Rr]etry in (\d+) seconds", s) or re.search(r"retry after (\d+)", s, re.I)
    return int(m.group(1)) if m else 0


def is_flood_error(err: Exception) -> bool:
    if isinstance(err, TelegramRetryAfter):
        return True
    s = str(err).lower()
    return "flood control" in s or "too many requests" in s or "retry after" in s


def is_not_modified_error(err: Exception) -> bool:
    s = str(err).lower()
    return "message is not modified" in s or "message not modified" in s


def is_markup_error(err: Exception) -> bool:
    s = str(err).lower()
    return (
        "can't parse entities" in s
        or "can't parse" in s
        or "parse entities" in s
        or "unsupported start tag" in s
        or "unclosed" in s
        or "wrong file identifier" in s and "parse" in s
    )


def is_deleted_message_error(err: Exception) -> bool:
    s = str(err).lower()
    return (
        "message to edit not found" in s
        or "message can't be edited" in s
        or "message to be edited not found" in s
        or "message_id_invalid" in s
        or "message identifier is not specified" in s
        or "message not found" in s
    )


def classify_telegram_error(err: Exception) -> tuple[str, bool]:
    """Вернуть (kind, permanent)."""
    if is_not_modified_error(err):
        return "not_modified", False
    if is_flood_error(err):
        return "flood", False
    if is_deleted_message_error(err):
        return "message_deleted", True
    if is_markup_error(err):
        return "markup", False
    if isinstance(err, (TelegramNetworkError, TelegramServerError, asyncio.TimeoutError, TimeoutError)):
        return "network", False
    s = str(err).lower()
    if any(tok in s for tok in ("timeout", "temporarily", "connection", "network", "reset by peer")):
        return "network", False
    if isinstance(err, TelegramBadRequest):
        return "bad_request", True
    return "other", True


def channel_pause_remaining() -> float:
    return max(0.0, _channel_paused_until - time.monotonic())


def pause_channel(seconds: float) -> None:
    global _channel_paused_until
    until = time.monotonic() + max(0.0, float(seconds))
    if until > _channel_paused_until:
        _channel_paused_until = until


def reset_channel_client_state() -> None:
    """Сброс лимитера (тесты)."""
    global _last_channel_write_at, _channel_paused_until
    _last_channel_write_at = 0.0
    _channel_paused_until = 0.0


async def wait_channel_slot(*, apply_rate_limit: bool = True) -> None:
    """Дождаться слота записи в канал, включая паузу Flood Control.

    Лимитер общий для всех event loop процесса: API и бот живут в одном процессе.
    """
    global _last_channel_write_at
    while True:
        with _channel_write_lock:
            now = time.monotonic()
            wait_for = 0.0
            if _channel_paused_until > now:
                wait_for = max(wait_for, _channel_paused_until - now)
            if apply_rate_limit:
                elapsed = now - _last_channel_write_at
                if elapsed < CHANNEL_WRITE_MIN_INTERVAL:
                    wait_for = max(wait_for, CHANNEL_WRITE_MIN_INTERVAL - elapsed)
            if wait_for <= 0:
                _last_channel_write_at = time.monotonic()
                return
        await asyncio.sleep(wait_for)


def _result_from_error(err: Exception) -> ChannelWriteResult:
    kind, permanent = classify_telegram_error(err)
    retry_after = parse_retry_seconds(err) if kind == "flood" else 0
    return ChannelWriteResult(
        ok=False,
        flood=kind == "flood",
        retry_after=retry_after,
        permanent=permanent,
        error_kind=kind,
        error=str(err)[:400],
    )


async def execute_channel_write(
    operation: Callable[[], Awaitable[Any]],
    *,
    bot: Optional[Bot] = None,
    apply_rate_limit: bool = True,
    defer_flood: bool = False,
    max_attempts: int = 4,
    description: str = "channel write",
) -> ChannelWriteResult:
    """Выполнить запись в канал через общий лимитер.

    defer_flood=True — не ждать Flood внутри клиента, вернуть retry_after воркеру очереди.
    """
    _ = get_channel_bot(bot)
    last_error: Optional[Exception] = None
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        if attempt > 0 and last_error is not None:
            kind, permanent = classify_telegram_error(last_error)
            if permanent:
                return _result_from_error(last_error)
            if kind == "flood":
                wait_sec = parse_retry_seconds(last_error) + FLOOD_EXTRA_SECONDS
                pause_channel(wait_sec)
                if defer_flood:
                    return _result_from_error(last_error)
                logger.info("Flood control: waiting %ss before retry %s", wait_sec, description)
                await asyncio.sleep(wait_sec)
            elif kind == "network":
                backoff = TRANSIENT_BACKOFF_SECONDS[min(attempt - 1, len(TRANSIENT_BACKOFF_SECONDS) - 1)]
                logger.info("Transient Telegram error, retry in %ss: %s", backoff, description)
                await asyncio.sleep(backoff)
            elif kind != "markup":
                return _result_from_error(last_error)
        await wait_channel_slot(apply_rate_limit=apply_rate_limit)
        try:
            value = await asyncio.wait_for(operation(), timeout=CHANNEL_WRITE_TIMEOUT)
            return ChannelWriteResult(ok=True, value=value)
        except Exception as e:
            last_error = e
            if is_not_modified_error(e):
                return ChannelWriteResult(ok=True, skipped=True, error_kind="not_modified")
            kind, permanent = classify_telegram_error(e)
            if kind == "flood":
                wait_sec = parse_retry_seconds(e) + FLOOD_EXTRA_SECONDS
                pause_channel(wait_sec)
                if defer_flood or attempt >= attempts - 1:
                    return _result_from_error(e)
                continue
            if permanent or (kind not in ("network", "markup") and attempt >= attempts - 1):
                logger.warning("%s failed: %s", description, e)
                return _result_from_error(e)
            if attempt >= attempts - 1:
                logger.warning("%s failed: %s", description, e)
                return _result_from_error(e)
    if last_error is not None:
        return _result_from_error(last_error)
    return ChannelWriteResult(ok=False, error_kind="other", error="unknown", permanent=True)


async def edit_channel_text(
    *,
    chat_id: int | str,
    message_id: int,
    text: str,
    parse_mode: Optional[str | ParseMode] = None,
    fallback_text: Optional[str] = None,
    link_preview_disabled: bool = False,
    bot: Optional[Bot] = None,
    apply_rate_limit: bool = True,
    defer_flood: bool = False,
    max_attempts: int = 4,
) -> ChannelWriteResult:
    client = get_channel_bot(bot)
    kwargs: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "text": text}
    if parse_mode is not None:
        kwargs["parse_mode"] = parse_mode
    if link_preview_disabled:
        kwargs["link_preview_options"] = LinkPreviewOptions(is_disabled=True)

    result = await execute_channel_write(
        lambda: client.edit_message_text(**kwargs),
        bot=client,
        apply_rate_limit=apply_rate_limit,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description=f"edit_message_text {message_id}",
    )
    if result.ok or result.flood or result.error_kind != "markup" or fallback_text is None:
        return result
    fallback_kwargs: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": fallback_text,
    }
    if link_preview_disabled:
        fallback_kwargs["link_preview_options"] = LinkPreviewOptions(is_disabled=True)
    return await execute_channel_write(
        lambda: client.edit_message_text(**fallback_kwargs),
        bot=client,
        apply_rate_limit=apply_rate_limit,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description=f"edit_message_text plain {message_id}",
    )


async def edit_channel_caption(
    *,
    chat_id: int | str,
    message_id: int,
    caption: str,
    parse_mode: Optional[str | ParseMode] = None,
    fallback_caption: Optional[str] = None,
    bot: Optional[Bot] = None,
    apply_rate_limit: bool = True,
    defer_flood: bool = False,
    max_attempts: int = 4,
) -> ChannelWriteResult:
    client = get_channel_bot(bot)
    kwargs: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "caption": caption}
    if parse_mode is not None:
        kwargs["parse_mode"] = parse_mode

    result = await execute_channel_write(
        lambda: client.edit_message_caption(**kwargs),
        bot=client,
        apply_rate_limit=apply_rate_limit,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description=f"edit_message_caption {message_id}",
    )
    if result.ok or result.flood or result.error_kind != "markup" or fallback_caption is None:
        return result
    fallback_kwargs = {
        "chat_id": chat_id,
        "message_id": message_id,
        "caption": fallback_caption,
    }
    return await execute_channel_write(
        lambda: client.edit_message_caption(**fallback_kwargs),
        bot=client,
        apply_rate_limit=apply_rate_limit,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description=f"edit_message_caption plain {message_id}",
    )


async def send_channel_message(
    *,
    chat_id: int | str,
    text: str,
    parse_mode: Optional[str | ParseMode] = None,
    disable_web_page_preview: bool = True,
    bot: Optional[Bot] = None,
    defer_flood: bool = False,
    max_attempts: int = 4,
) -> ChannelWriteResult:
    client = get_channel_bot(bot)
    kwargs: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": disable_web_page_preview,
    }
    if parse_mode is not None:
        kwargs["parse_mode"] = parse_mode
    return await execute_channel_write(
        lambda: client.send_message(**kwargs),
        bot=client,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description="send_message",
    )


async def send_channel_media_group(
    *,
    chat_id: int | str,
    media: list,
    bot: Optional[Bot] = None,
    defer_flood: bool = False,
    max_attempts: int = 4,
) -> ChannelWriteResult:
    client = get_channel_bot(bot)
    return await execute_channel_write(
        lambda: client.send_media_group(chat_id, media=media),
        bot=client,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description="send_media_group",
    )


async def send_channel_photo(
    *,
    chat_id: int | str,
    photo: Any,
    caption: Optional[str] = None,
    bot: Optional[Bot] = None,
    defer_flood: bool = False,
    max_attempts: int = 4,
) -> ChannelWriteResult:
    client = get_channel_bot(bot)
    kwargs: dict[str, Any] = {"chat_id": chat_id, "photo": photo}
    if caption is not None:
        kwargs["caption"] = caption
    return await execute_channel_write(
        lambda: client.send_photo(**kwargs),
        bot=client,
        defer_flood=defer_flood,
        max_attempts=max_attempts,
        description="send_photo",
    )
