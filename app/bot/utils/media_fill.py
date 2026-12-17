"""Конвейер «заполнить без медиа»: состояние в bot.user_data между мастерами."""
from __future__ import annotations

from typing import Any, Optional

MEDIA_FILL_REMAINING_KEY = "media_fill_remaining_ids"
MEDIA_FILL_LAST_DONE_KEY = "media_fill_last_done_id"
MEDIA_FILL_TOTAL_KEY = "media_fill_total"


def media_fill_user_data(bot, user_id: int) -> dict:
    if not hasattr(bot, "user_data") or bot.user_data is None:
        bot.user_data = {}
    if user_id not in bot.user_data or not isinstance(bot.user_data[user_id], dict):
        bot.user_data[user_id] = {}
    return bot.user_data[user_id]


def get_media_fill_remaining(bot, user_id: int) -> list[str]:
    ud = media_fill_user_data(bot, user_id)
    raw = ud.get(MEDIA_FILL_REMAINING_KEY) or []
    if not isinstance(raw, list):
        return []
    return [str(x) for x in raw if x]


def set_media_fill_remaining(
    bot,
    user_id: int,
    ids: list[str],
    *,
    total: Optional[int] = None,
) -> None:
    ud = media_fill_user_data(bot, user_id)
    cleaned = [str(x) for x in ids if x]
    ud[MEDIA_FILL_REMAINING_KEY] = cleaned
    if total is not None:
        ud[MEDIA_FILL_TOTAL_KEY] = int(total)
    elif MEDIA_FILL_TOTAL_KEY not in ud:
        ud[MEDIA_FILL_TOTAL_KEY] = len(cleaned)


def get_media_fill_total(bot, user_id: int) -> int:
    ud = media_fill_user_data(bot, user_id)
    try:
        return max(int(ud.get(MEDIA_FILL_TOTAL_KEY) or 0), 0)
    except (TypeError, ValueError):
        return 0


def mark_media_fill_done(bot, user_id: int, post_id: str) -> list[str]:
    """Убрать заполненный пост из очереди конвейера, вернуть оставшиеся id."""
    remaining = [pid for pid in get_media_fill_remaining(bot, user_id) if pid != str(post_id)]
    ud = media_fill_user_data(bot, user_id)
    ud[MEDIA_FILL_REMAINING_KEY] = remaining
    ud[MEDIA_FILL_LAST_DONE_KEY] = str(post_id)
    return remaining


def peek_media_fill_last_done(bot, user_id: int) -> Optional[str]:
    ud = media_fill_user_data(bot, user_id)
    val = ud.get(MEDIA_FILL_LAST_DONE_KEY)
    return str(val) if val else None


def clear_media_fill(bot, user_id: int) -> None:
    ud = media_fill_user_data(bot, user_id)
    ud.pop(MEDIA_FILL_REMAINING_KEY, None)
    ud.pop(MEDIA_FILL_LAST_DONE_KEY, None)
    ud.pop(MEDIA_FILL_TOTAL_KEY, None)


def media_fill_progress(bot, user_id: int, remaining: Optional[list[str]] = None) -> tuple[int, int]:
    """Вернуть (текущий_номер_1based, всего) для подсказки в UI."""
    rem = remaining if remaining is not None else get_media_fill_remaining(bot, user_id)
    total = get_media_fill_total(bot, user_id)
    if total <= 0:
        total = len(rem)
    done = max(total - len(rem), 0)
    current = min(done + 1, total) if total else 0
    return current, total
