"""Экраны после создания поста: черновик готов и пост в очереди."""
from __future__ import annotations

import html
from typing import Any, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.keyboards.post_avito_keyboard import AVITO_BODY_LABELS, AVITO_SCREEN_LABELS, _label_for_level
from app.bot.utils.button_styles import ikb
from app.integrations.avito.condition_maps import clamp_avito_level
from app.services.settings_service import SettingsService, get_settings_service
from app.utils.post_publication_preflight import check_post_preflight, format_preflight_html

_SOCIAL_PLATFORMS = (
    ("vk", "VK"),
    ("telegram", "TG"),
    ("instagram", "IG"),
    ("max", "Max"),
)

_ALL_PLATFORMS = _SOCIAL_PLATFORMS + (("avito", "Авито"),)


def _media_line(photo_count: int, video_count: int) -> str:
    parts = []
    if photo_count > 0:
        parts.append(f"📷 {photo_count}")
    if video_count > 0:
        parts.append(f"📹 {video_count}")
    return " · ".join(parts) if parts else "без медиа"


def _ordinal_ru(n: int) -> str:
    return f"{n}-й"


def _enabled_social(service: SettingsService) -> list[tuple[str, str]]:
    return [(k, label) for k, label in _SOCIAL_PLATFORMS if service.is_platform_enabled(k)]


def _queue_position(stats: dict, service: SettingsService) -> int:
    enabled = _enabled_social(service)
    if not enabled:
        return max(int(stats.get("total", 0) or 0), 1)
    return max(int(stats.get(key, 0) or 0) for key, _ in enabled)


def format_publication_intervals_line(service: Optional[SettingsService] = None) -> str:
    service = service or get_settings_service()
    parts: list[str] = []
    for key, label in _ALL_PLATFORMS:
        if key == "avito":
            if service.is_platform_enabled("avito") and service.is_avito_queue_allowed():
                parts.append(f"{label} — фид")
            else:
                parts.append(f"{label} выкл")
            continue
        if service.is_platform_enabled(key):
            mins = service.get_platform_interval_minutes(key)
            parts.append(f"{label} {mins} мин")
        else:
            parts.append(f"{label} выкл")
    return "📡 " + " · ".join(parts)


def format_publication_eta_line(stats: dict, service: Optional[SettingsService] = None) -> str:
    service = service or get_settings_service()
    parts: list[str] = []
    for key, label in _SOCIAL_PLATFORMS:
        if not service.is_platform_enabled(key):
            continue
        count = int(stats.get(key, 0) or 0)
        if count <= 0:
            continue
        interval = service.get_platform_interval_minutes(key)
        eta = max(0, (count - 1) * interval)
        if eta == 0:
            parts.append(f"{label} скоро")
        else:
            parts.append(f"{label} ~{eta} мин")
    if not parts:
        return ""
    return "⏱ Примерно: " + " · ".join(parts)


def format_avito_draft_line(avito_draft: Optional[dict], service: Optional[SettingsService] = None) -> str:
    service = service or get_settings_service()
    if not service.is_platform_enabled("avito") or not service.is_avito_queue_allowed():
        return ""
    if not isinstance(avito_draft, dict):
        return ""
    sl = clamp_avito_level(avito_draft.get("screen_level", 1))
    bl = clamp_avito_level(avito_draft.get("body_level", 1))
    screen = html.escape(_label_for_level(sl, AVITO_SCREEN_LABELS))
    body = html.escape(_label_for_level(bl, AVITO_BODY_LABELS))
    return f"🛒 Авито: экран «{screen}», корпус «{body}»"


def build_post_ready_text(
    post_name: str,
    photo_count: int,
    video_count: int,
    *,
    post: dict | None = None,
) -> str:
    name = html.escape(post_name or "Без названия")
    media = _media_line(photo_count, video_count)
    lines = [
        "✅ <b>Пост готов</b>",
        "",
        f"📝 {name}",
        media,
        "",
        "Статус: 📝 черновик",
    ]
    if post is not None:
        preflight = format_preflight_html(check_post_preflight(post))
        if preflight:
            lines.extend(["", preflight])
    lines.extend(["", "👉 Следующий шаг — «В очередь» или «Запланировать»"])
    return "\n".join(lines)


def build_post_ready_keyboard(
    post_id: str,
    *,
    media_fill_remaining: int = 0,
) -> InlineKeyboardMarkup:
    """Две целевые кнопки в ряд (меньше промахов), черновики — отдельно на всю ширину."""
    rows: list[list[InlineKeyboardButton]] = [
        [
            ikb("📅 Запланировать", f"schedule_post_{post_id}"),
            ikb("📋 В очередь", f"add_to_queue_{post_id}"),
        ],
    ]
    if media_fill_remaining > 0:
        rows.append(
            [
                ikb(
                    f"➡️ Следующий без медиа ({media_fill_remaining})",
                    "media_fill_next",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="📝 В черновики", callback_data="pending_posts")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_to_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_media_fill_prompt_text(
    post_name: str,
    *,
    current: int,
    total: int,
) -> str:
    name = html.escape(post_name or "Без названия")
    return "\n".join(
        [
            f"📷 <b>Конвейер медиа</b> ({current}/{total})",
            "",
            f"📝 {name}",
            "",
            "Отправьте фото/видео альбомом в этот чат.",
            "После загрузки можно сразу «В очередь» или «Запланировать».",
        ]
    )


def build_media_fill_prompt_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                ikb("⏭ Пропустить", "media_fill_skip"),
                ikb("⏹ Стоп", "media_fill_stop"),
            ],
            [InlineKeyboardButton(text="📝 К черновикам", callback_data="pending_posts")],
        ]
    )


def build_media_fill_done_text(
    post_name: str,
    photo_count: int,
    video_count: int,
    *,
    current: int,
    total: int,
    remaining: int,
) -> str:
    name = html.escape(post_name or "Без названия")
    media = _media_line(photo_count, video_count)
    lines = [
        f"✅ <b>Медиа добавлено</b> ({current}/{total})",
        "",
        f"📝 {name}",
        media,
        "",
        "👉 «В очередь» / «Запланировать» — или следующий черновик.",
    ]
    if remaining > 0:
        lines.append(f"Осталось без медиа: {remaining}")
    else:
        lines.append("Это был последний черновик без медиа.")
    return "\n".join(lines)


def build_media_fill_done_keyboard(
    post_id: str,
    *,
    remaining: int = 0,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            ikb("📅 Запланировать", f"schedule_post_{post_id}"),
            ikb("📋 В очередь", f"add_to_queue_{post_id}"),
        ],
    ]
    if remaining > 0:
        rows.append(
            [ikb(f"➡️ Следующий ({remaining})", "media_fill_next")]
        )
    rows.append([InlineKeyboardButton(text="📝 К черновикам", callback_data="pending_posts")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_to_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def media_fill_resume_row(remaining: int) -> list[InlineKeyboardButton]:
    if remaining <= 0:
        return []
    return [
        ikb(
            f"➡️ Следующий без медиа ({remaining})",
            "media_fill_resume",
        )
    ]


def build_queue_confirm_text(
    post_name: str,
    photo_count: int,
    video_count: int,
    queue_stats: Optional[dict] = None,
    avito_draft: Optional[dict] = None,
    service: Optional[SettingsService] = None,
) -> str:
    """Текст подтверждения перед необратимым «В очередь»."""
    service = service or get_settings_service()
    name = html.escape(post_name or "Без названия")
    media = _media_line(photo_count, video_count)

    enabled = _enabled_social(service)
    avito_on = service.is_platform_enabled("avito") and service.is_avito_queue_allowed()
    if enabled:
        plats = " · ".join(label for _, label in enabled)
    else:
        plats = "нет включённых соцсетей"
    if avito_on:
        plats = f"{plats} · Авито" if enabled else "Авито"

    lines = [
        "📋 <b>Отправить в очередь?</b>",
        "",
        f"📝 {name}",
        media,
        "",
        "Пост встанет в общую очередь и начнёт публиковаться "
        "<b>автоматически</b> по интервалам площадок — без выбора точного времени.",
        f"Площадки: <b>{html.escape(plats)}</b>",
    ]

    stats = dict(queue_stats or {})
    # Оценка «как будто уже встали» — ближе к тому, что увидит пользователь после confirm.
    preview = {k: int(stats.get(k, 0) or 0) + 1 for k, _ in enabled}
    eta = format_publication_eta_line(preview, service)
    if eta:
        lines.append(eta)
    lines.append(format_publication_intervals_line(service))

    avito_line = format_avito_draft_line(avito_draft, service)
    if avito_line:
        lines.append(avito_line)

    lines.extend(
        [
            "",
            "Нужна дата и время — лучше «Запланировать».",
        ]
    )
    return "\n".join(lines)


def build_queue_confirm_keyboard(post_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [ikb("✅ Да, в очередь", f"confirm_add_to_queue_{post_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"post_ready_{post_id}")],
        ]
    )


def build_post_queued_text(
    post_name: str,
    photo_count: int,
    video_count: int,
    queue_stats: dict,
    avito_draft: Optional[dict] = None,
    service: Optional[SettingsService] = None,
) -> str:
    service = service or get_settings_service()
    name = html.escape(post_name or "Без названия")
    media = _media_line(photo_count, video_count)
    position = _queue_position(queue_stats, service)

    lines = [
        f"✅ <b>Пост в очереди ({_ordinal_ru(position)})</b>",
        "",
        f"📝 {name}",
        media,
        "",
        "⏳ Публикация начнётся автоматически",
    ]

    eta = format_publication_eta_line(queue_stats, service)
    if eta:
        lines.append(eta)

    lines.append(format_publication_intervals_line(service))

    avito_line = format_avito_draft_line(avito_draft, service)
    if avito_line:
        lines.append(avito_line)

    lines.extend(["", "<b>Что дальше?</b>"])
    return "\n".join(lines)


def build_post_queued_keyboard(
    post_id: str,
    *,
    media_fill_remaining: int = 0,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    resume = media_fill_resume_row(media_fill_remaining)
    if resume:
        rows.append(resume)
    rows.append([ikb("🆕 Создать ещё один", f"create_another_post_{post_id}")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_to_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def post_media_counts(post: dict[str, Any]) -> tuple[int, int]:
    photos = post.get("photos") or []
    videos = post.get("videos") or []
    photo_count = len(photos) if isinstance(photos, list) else 0
    video_count = len(videos) if isinstance(videos, list) else 0
    return photo_count, video_count
