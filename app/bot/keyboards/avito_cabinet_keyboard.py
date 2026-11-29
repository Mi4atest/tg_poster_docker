"""Клавиатуры раздела «Кабинет Авито»."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.utils.button_styles import ikb


def get_avito_cabinet_main_keyboard(
    *,
    issues: int = 0,
    stale_chats: int = 0,
    orders: int = 0,
    unanswered: int = 0,
    top_spend: int = 0,
) -> InlineKeyboardMarkup:
    def _badge(label: str, n: int) -> str:
        return f"{label} ({n})" if n > 0 else label

    rows = [
        [
            InlineKeyboardButton(
                text=_badge("Сверка с базой", issues),
                callback_data="avito_cab_reconcile",
            )
        ],
        [
            InlineKeyboardButton(
                text=_badge("Чаты и заказы", stale_chats + orders),
                callback_data="avito_cab_events",
            )
        ],
        [
            InlineKeyboardButton(
                text=_badge("Отзывы", unanswered),
                callback_data="avito_cab_reviews",
            )
        ],
        [
            InlineKeyboardButton(
                text=_badge("Расход без контактов", top_spend),
                callback_data="avito_cab_spend",
            )
        ],
        [ikb("🔄 Обновить", "avito_cab_refresh", style="primary")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_main")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_avito_cabinet_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ К кабинету", callback_data="avito_cab_home")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_to_main")],
        ]
    )
