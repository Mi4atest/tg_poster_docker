"""Клавиатуры и текст экрана предпросмотра ценника 1С при создании поста."""
from __future__ import annotations

import html
from typing import Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.keyboards.post_avito_keyboard import (
    AVITO_BODY_LABELS,
    AVITO_SCREEN_LABELS,
    _label_for_level,
)
from app.bot.utils.button_styles import ikb
from app.integrations.avito.condition_maps import clamp_avito_level
from app.utils.price_tag_1c_parser import ConditionFlags


def _toggle_label(checked: bool, text: str) -> str:
    return f"{'✅' if checked else '⬜'} {text}"


def format_1c_preview_message(
    rendered_text: str,
    *,
    avito_enabled: bool = False,
    avito_screen_level: int = 1,
    avito_body_level: int = 1,
    custom_edited: bool = False,
) -> str:
    """Сформировать HTML-текст экрана предпросмотра распознанного ценника 1С."""
    header = (
        "📋 <b>Ценник 1С (отредактирован вручную)</b>"
        if custom_edited
        else "📋 <b>Распознан ценник 1С</b> · выберите состояние"
    )

    body = rendered_text or ""
    # Telegram ограничивает сообщение 4096 символами; оставляем запас под шапку и подвал.
    if len(body) > 3400:
        body = body[:3397] + "…"

    parts = [header, "", html.escape(body)]

    if avito_enabled:
        sl = clamp_avito_level(avito_screen_level)
        bl = clamp_avito_level(avito_body_level)
        parts.extend(
            [
                "",
                "🛒 <i>Авито: "
                f"экран «{html.escape(_label_for_level(sl, AVITO_SCREEN_LABELS))}», "
                f"корпус «{html.escape(_label_for_level(bl, AVITO_BODY_LABELS))}»</i>",
            ]
        )

    return "\n".join(parts)


def get_1c_preview_keyboard(
    conditions: Optional[ConditionFlags] = None,
    *,
    avito_enabled: bool = False,
    avito_screen_level: int = 1,
    avito_body_level: int = 1,
    custom_edited: bool = False,
) -> InlineKeyboardMarkup:
    """Клавиатура предпросмотра 1С: состояния, Авито и действия конвейера."""
    cond = conditions or ConditionFlags()
    rows: list[list[InlineKeyboardButton]] = []

    if not custom_edited:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_toggle_label(cond.excellent, "✨ Отличное"),
                    callback_data="pc1c_toggle_excellent",
                ),
                InlineKeyboardButton(
                    text=_toggle_label(cond.good, "👍 Хорошее"),
                    callback_data="pc1c_toggle_good",
                ),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=_toggle_label(cond.not_activated, "📅 Не активирован"),
                    callback_data="pc1c_toggle_not_activated",
                ),
                InlineKeyboardButton(
                    text=_toggle_label(cond.new_condition, "🆕 Как новый"),
                    callback_data="pc1c_toggle_new_condition",
                ),
            ]
        )

    if avito_enabled:
        sl = clamp_avito_level(avito_screen_level)
        bl = clamp_avito_level(avito_body_level)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📱 {_label_for_level(sl, AVITO_SCREEN_LABELS)}"[:64],
                    callback_data="pc1c_avito_cycle_scr",
                ),
                InlineKeyboardButton(
                    text=f"📦 {_label_for_level(bl, AVITO_BODY_LABELS)}"[:64],
                    callback_data="pc1c_avito_cycle_bod",
                ),
            ]
        )

    rows.append([ikb("💾 В черновик (+ ещё 1С)", "pc1c_save_draft_next")])
    rows.append(
        [
            ikb("📷 Добавить фото сейчас", "pc1c_add_photos_now"),
            InlineKeyboardButton(text="✏️ Поправить", callback_data="pc1c_edit_text"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="📄 Как есть", callback_data="pc1c_use_raw"),
            InlineKeyboardButton(text="⬅️ В меню", callback_data="back_to_main"),
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_1c_edit_text_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад к предпросмотру", callback_data="pc1c_back_preview")]
        ]
    )


def get_1c_saved_next_keyboard(*, show_fill_media: bool = True) -> InlineKeyboardMarkup:
    """Клавиатура после сохранения черновика 1С в конвейере."""
    rows: list[list[InlineKeyboardButton]] = []
    if show_fill_media:
        rows.append(
            [ikb("📷 Заполнить фото у черновиков", "media_fill_start")]
        )
    rows.append(
        [
            InlineKeyboardButton(text="📝 Открыть черновики", callback_data="pending_posts"),
            InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_to_main"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)
