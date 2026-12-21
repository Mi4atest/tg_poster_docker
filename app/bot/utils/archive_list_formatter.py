"""Компактный список архива постов: страница, HTML, custom emoji площадок."""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any, Optional

from app.bot.utils.post_edit_flow import (
    ARCHIVE_PLATFORM_CUSTOM_EMOJI,
    ARCHIVE_PLATFORM_SHORT_LABELS,
    tg_custom_emoji_html,
)
from app.utils.time_msk import MSK_MONTH_GENITIVE, MSK_MONTH_NAMES, to_msk

ARCHIVE_DAY_PER_PAGE = 8
TELEGRAM_MESSAGE_LIMIT = 4096
_LIST_PLATFORMS = (
    ("vk", "is_published_vk", "published_vk_at"),
    ("telegram", "is_published_telegram", "published_telegram_at"),
    ("instagram", "is_published_instagram", "published_instagram_at"),
    ("max", "is_published_max", "published_max_at"),
    ("avito", "is_published_avito", "published_avito_at"),
)
_STAMP_RE = re.compile(r"\s*\[\d{6,}\]\s*$")
_EMOJI_RE = re.compile(r"[🔥👍⭐️📱📲💯🎁🎄🎀]+")
_PRICE_TAIL_RE = re.compile(r"\s*(?:💵.*|цена\s*:.*)$", re.IGNORECASE)
_CONDITION_TAIL_RE = re.compile(r"\s*\((?:б/у|бу|нов\w*|оригинал|актив).*$", re.IGNORECASE)
_DOTS_RE = re.compile(r"\.{2,}$")
_PLAIN_PLATFORM_EMOJI = {
    "vk": "🅥",
    "telegram": "✈️",
    "instagram": "📸",
    "max": "💬",
    "avito": "🛒",
}


def telegram_utf16_len(text: str) -> int:
    return len((text or "").encode("utf-16-le")) // 2


def clamp_archive_page(page: int, total_items: int, per_page: int = ARCHIVE_DAY_PER_PAGE) -> int:
    if total_items <= 0:
        return 0
    last_page = (total_items - 1) // per_page
    return min(max(0, int(page or 0)), last_page)


def compact_archive_post_name(name: Optional[str]) -> str:
    raw = (name or "").strip() or "Без названия"
    raw = _STAMP_RE.sub("", raw)
    raw = _EMOJI_RE.sub("", raw)
    raw = _PRICE_TAIL_RE.sub("", raw)
    raw = _CONDITION_TAIL_RE.sub("", raw)
    raw = _DOTS_RE.sub("", raw)
    raw = " ".join(raw.split())
    if raw.lower().startswith("iphone "):
        raw = raw[7:].strip()
    return raw or "Без названия"


def _parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def _media_counts(post: dict) -> tuple[int, int]:
    photos = post.get("photos") or []
    videos = post.get("videos") or []
    photo_count = len(photos) if isinstance(photos, list) else 0
    video_count = len(videos) if isinstance(videos, list) else 0
    return photo_count, video_count


def _platform_published(post: dict, flag_key: str, at_key: str) -> bool:
    if post.get(flag_key):
        return True
    return bool(post.get(at_key))


def _platform_mark(key: str, published: bool, *, custom_emoji: bool) -> str:
    mark = "✅" if published else "❌"
    label = html.escape(ARCHIVE_PLATFORM_SHORT_LABELS[key])
    if custom_emoji:
        eid, alt = ARCHIVE_PLATFORM_CUSTOM_EMOJI[key]
        icon = tg_custom_emoji_html(eid, alt)
    else:
        icon = _PLAIN_PLATFORM_EMOJI[key]
    return f"{icon} {label} {mark}"


def format_archive_post_list_row(
    post: dict,
    index: int,
    *,
    custom_emoji: bool = True,
) -> str:
    created = _parse_dt(post.get("created_at"))
    time_s = to_msk(created).strftime("%H:%M") if created else "—"
    name = html.escape(compact_archive_post_name(post.get("name")))
    photos, videos = _media_counts(post)
    marks = [
        _platform_mark(
            key,
            _platform_published(post, flag_key, at_key),
            custom_emoji=custom_emoji,
        )
        for key, flag_key, at_key in _LIST_PLATFORMS
    ]
    return (
        f"<b>{index}.</b> {time_s} · {name} · {photos}📷 {videos}📹\n"
        f"{'   '.join(marks[:3])}\n"
        f"{'   '.join(marks[3:])}"
    )


def _page_slice(posts: list[dict], page: int, per_page: int) -> tuple[int, list[dict], int, int]:
    page = clamp_archive_page(page, len(posts), per_page)
    start = page * per_page
    chunk = posts[start : start + per_page]
    total_pages = max(1, (len(posts) - 1) // per_page + 1) if posts else 1
    return page, chunk, start, total_pages


def _fit_rows(
    header: str,
    posts: list[dict],
    start_index: int,
    *,
    custom_emoji: bool,
) -> str:
    rows: list[str] = []
    for offset, post in enumerate(posts):
        row = format_archive_post_list_row(
            post, start_index + offset + 1, custom_emoji=custom_emoji
        )
        candidate_rows = rows + [row]
        body = header + "\n\n" + "\n\n".join(candidate_rows)
        if telegram_utf16_len(body) > TELEGRAM_MESSAGE_LIMIT and rows:
            break
        rows.append(row)
    if not rows:
        return header
    return header + "\n\n" + "\n\n".join(rows)


def format_archive_day_html(
    posts: list[dict],
    *,
    day: int,
    month: int,
    year: int,
    page: int = 0,
    per_page: int = ARCHIVE_DAY_PER_PAGE,
    custom_emoji: bool = True,
) -> str:
    page, chunk, start, total_pages = _page_slice(posts, page, per_page)
    month_gen = MSK_MONTH_GENITIVE[month] if 1 <= month <= 12 else str(month)
    header = f"📁 {day} {month_gen} {year} · {len(posts)}"
    if total_pages > 1:
        header += f" · стр. {page + 1}/{total_pages}"
    if not posts:
        return header + "\n\nПостов за этот день нет."
    return _fit_rows(header, chunk, start, custom_emoji=custom_emoji)


def format_archive_today_html(
    posts: list[dict],
    *,
    today_label: str,
    page: int = 0,
    per_page: int = ARCHIVE_DAY_PER_PAGE,
    custom_emoji: bool = True,
    years_follow: bool = True,
) -> str:
    page, chunk, start, total_pages = _page_slice(posts, page, per_page)
    header = f"📁 Архив постов\n\n📅 Сегодня ({html.escape(today_label)}) · {len(posts)}"
    if total_pages > 1:
        header += f" · стр. {page + 1}/{total_pages}"
    text = _fit_rows(header, chunk, start, custom_emoji=custom_emoji) if posts else header
    if years_follow:
        text += "\n\n📂 Архив по годам"
    return text


def archive_post_button_label(post: dict, index: int) -> str:
    name = compact_archive_post_name(post.get("name"))
    prefix = f"{index}. "
    limit = max(8, 64 - len(prefix))
    if len(name) > limit:
        name = name[: limit - 1] + "…"
    return prefix + name


def archive_nav_row(
    *,
    page: int,
    total_items: int,
    prev_cb: str,
    next_cb: str,
    per_page: int = ARCHIVE_DAY_PER_PAGE,
) -> list[tuple[str, str]]:
    page = clamp_archive_page(page, total_items, per_page)
    start = page * per_page
    end = min(start + per_page, total_items)
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("⬅️ Назад", prev_cb))
    if end < total_items:
        nav.append(("Вперед ➡️", next_cb))
    return nav


def day_page_callback(year: int, month: int, day: int, page: int) -> str:
    if page <= 0:
        return f"archive_day_{year}_{month}_{day}"
    return f"archive_day_{year}_{month}_{day}_{page}"


def today_page_callback(page: int) -> str:
    if page <= 0:
        return "archive_root"
    return f"archive_today_{page}"


def month_title(month: int) -> str:
    if 1 <= month <= 12:
        return MSK_MONTH_NAMES[month]
    return str(month)


def month_genitive(month: int) -> str:
    if 1 <= month <= 12:
        return MSK_MONTH_GENITIVE[month]
    return str(month)
