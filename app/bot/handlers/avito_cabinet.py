"""Раздел «Кабинет Авито»: баланс, сверка, чаты/заказы, отзывы, расход."""
from __future__ import annotations

import html
import logging
from typing import Any, Optional

from aiogram import F, Router
from aiogram.enums import ParseMode
from aiogram.types import CallbackQuery, LinkPreviewOptions

from app.bot.keyboards.avito_cabinet_keyboard import (
    get_avito_cabinet_back_keyboard,
    get_avito_cabinet_main_keyboard,
)
from app.services.avito_cabinet_service import get_cached_payload

logger = logging.getLogger(__name__)
router = Router()


def _rub(value: Any) -> str:
    try:
        return f"{float(value):,.0f}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def _fmt_main(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return (
            "<b>Кабинет Авито</b>\n\n"
            "Данных пока нет — подождите фоновое обновление "
            "или нажмите «Обновить»."
        )
    lines = ["<b>Кабинет Авито</b>", ""]
    bal = payload.get("balance_rub")
    if bal is not None:
        line = f"CPA-баланс: <b>{_rub(bal)} ₽</b>"
        forecast = payload.get("forecast_days")
        avg = payload.get("avg_daily_rub")
        if forecast is not None:
            line += f" · ~{forecast:g} дн."
        if avg is not None:
            line += f" · ср. {avg:g} ₽/д"
        lines.append(line)
    bonus = payload.get("wallet_bonus_rub")
    if bonus:
        lines.append(f"Бонусы кошелька: {_rub(bonus)} ₽")
    if payload.get("balance_low"):
        lines.append("⚠️ Баланс ниже порога — пора пополнить.")

    month_spend = payload.get("month_spend_rub")
    if month_spend is not None:
        month_line = f"За месяц: <b>{_rub(month_spend)} ₽</b>"
        contacts = payload.get("month_contacts")
        cpc = payload.get("cost_per_contact_rub")
        if contacts is not None:
            month_line += f" · {contacts} конт."
        if cpc is not None:
            month_line += f" (~{cpc:g} ₽/конт.)"
        lines.append(month_line)

    rating = payload.get("rating_score")
    if rating is not None:
        rc = payload.get("rating_count")
        rline = f"Рейтинг: <b>{rating}</b>"
        if rc:
            rline += f" · {rc} отзывов"
        unanswered = (payload.get("reviews") or {}).get("unanswered_count")
        if unanswered:
            rline += f" · без ответа: {unanswered}"
        lines.append(rline)

    lines.append("")
    lines.append(
        f"Активных объявлений: {payload.get('active_on_avito') or 0}"
    )
    issues = int(payload.get("issues_count") or 0)
    stale = int(payload.get("stale_chats_count") or 0)
    orders = int(payload.get("active_orders_count") or 0)
    bits = []
    if issues:
        bits.append(f"сверка: {issues}")
    if stale:
        bits.append(f"чаты: {stale}")
    if orders:
        bits.append(f"заказы: {orders}")
    if bits:
        lines.append("К проверке: " + ", ".join(bits))
    else:
        lines.append("Замечаний нет.")

    fast_at = payload.get("fast_updated_at") or "—"
    slow_at = payload.get("slow_updated_at") or "—"
    lines.append("")
    lines.append(f"<i>Обновлено: {html.escape(str(fast_at)[:19])} · статистика: {html.escape(str(slow_at)[:19])}</i>")
    return "\n".join(lines)


def _fmt_reconcile(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return "Нет данных сверки."
    lines = ["<b>Сверка с базой</b>", ""]
    sold = payload.get("sold_still_active") or []
    missing = payload.get("missing_active") or []
    prices = payload.get("price_mismatches") or []
    broken = payload.get("broken_cards") or []

    if sold:
        lines.append(f"⚠️ Проданы, но активны на Авито ({len(sold)}):")
        for row in sold[:15]:
            name = html.escape(str(row.get("name") or ""))
            url = html.escape(str(row.get("url") or ""), quote=True)
            bid = row.get("bid_penny")
            bid_bit = f" · ставка {int(bid)/100:g}₽" if bid else ""
            lines.append(f"· <a href=\"{url}\">{name}</a>{bid_bit}")
        lines.append("")
    if missing:
        lines.append(f"📉 Выпали из активных ({len(missing)}):")
        for row in missing[:15]:
            name = html.escape(str(row.get("name") or ""))
            url = html.escape(str(row.get("url") or ""), quote=True)
            lines.append(f"· <a href=\"{url}\">{name}</a>")
        lines.append("")
    if prices:
        lines.append(f"💰 Расхождение цен ({len(prices)}):")
        for row in prices[:10]:
            name = html.escape(str(row.get("name") or ""))
            lines.append(
                f"· {name}: ожид. {row.get('expected_price')}₽, "
                f"Авито {row.get('avito_price')}₽"
            )
        lines.append("")
    if broken:
        lines.append(f"🛠 Требуют правки в ЛК ({len(broken)}):")
        for row in broken[:10]:
            name = html.escape(str(row.get("name") or ""))
            url = html.escape(str(row.get("url") or ""), quote=True)
            lines.append(f"· <a href=\"{url}\">{name}</a>")
        lines.append("")
    if not (sold or missing or prices or broken):
        lines.append("Всё совпадает с базой.")
    return "\n".join(lines)


def _fmt_events(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return "Нет данных."
    lines = ["<b>Чаты и заказы</b>", ""]
    chats = payload.get("stale_chats") or []
    orders = payload.get("active_orders") or []
    if chats:
        lines.append(f"💬 Без ответа &gt;15 мин ({len(chats)}):")
        for c in chats[:15]:
            title = html.escape(str(c.get("title") or "чат"))
            age = c.get("age_minutes")
            st = c.get("product_status") or ""
            price = c.get("product_price") or ""
            bits = [title]
            if age is not None:
                bits.append(f"{age} мин")
            if price:
                bits.append(html.escape(str(price)))
            if st:
                bits.append(html.escape(str(st)))
            lines.append("· " + " · ".join(bits))
        lines.append("")
    else:
        lines.append("Непрочитанных чатов &gt;15 мин нет.")
        lines.append("")
    if orders:
        lines.append(f"📦 Активные заказы ({len(orders)}):")
        for o in orders[:15]:
            name = html.escape(str(o.get("name") or o.get("order_id") or "заказ"))
            st = html.escape(str(o.get("status") or ""))
            svc = html.escape(str(o.get("service_name") or ""))
            lines.append(f"· {name} · {st}" + (f" · {svc}" if svc else ""))
    else:
        lines.append("Активных заказов нет.")
    return "\n".join(lines)


def _fmt_reviews(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return "Нет данных."
    reviews = payload.get("reviews") or {}
    lines = ["<b>Отзывы</b>", ""]
    rating = payload.get("rating_score")
    if rating is not None:
        lines.append(
            f"Рейтинг: <b>{rating}</b> · всего {reviews.get('total') or payload.get('rating_count') or 0}"
        )
    lines.append(f"Без ответа: {reviews.get('unanswered_count') or 0}")
    low = reviews.get("low_score") or []
    if low:
        lines.append("")
        lines.append("Низкие оценки:")
        for r in low[:5]:
            score = r.get("score")
            text = html.escape(str(r.get("text") or "")[:120])
            title = html.escape(str(r.get("item_title") or ""))
            lines.append(f"· {score}★ {title}: {text}")
    unanswered = reviews.get("unanswered") or []
    if unanswered:
        lines.append("")
        lines.append("Без ответа (последние):")
        for r in unanswered[:8]:
            score = r.get("score")
            text = html.escape(str(r.get("text") or "")[:100])
            title = html.escape(str(r.get("item_title") or ""))
            lines.append(f"· {score}★ {title}: {text}")
    if not unanswered and not low:
        lines.append("")
        lines.append("Свежих проблемных отзывов нет.")
    return "\n".join(lines)


def _fmt_spend(payload: Optional[dict[str, Any]]) -> str:
    if not payload:
        return "Нет данных."
    rows = payload.get("top_spend_zero_contacts") or []
    lines = ["<b>Расход без контактов (7 дн.)</b>", ""]
    if not rows:
        lines.append("Нет объявлений с тратами и 0 контактов.")
        return "\n".join(lines)
    for row in rows[:10]:
        title = html.escape(str(row.get("title") or f"id {row.get('avito_item_id')}"))
        spend = int(row.get("spending_7d_kop") or 0) / 100.0
        views = row.get("views_7d") or 0
        bid = row.get("bid_penny")
        bid_bit = f" · ставка {int(bid)/100:g}₽" if bid else ""
        url = row.get("url")
        if url:
            safe = html.escape(str(url), quote=True)
            lines.append(
                f"· <a href=\"{safe}\">{title}</a> — {spend:g} ₽ · 👁 {views}{bid_bit}"
            )
        else:
            lines.append(f"· {title} — {spend:g} ₽ · 👁 {views}{bid_bit}")
    return "\n".join(lines)


def _main_keyboard(payload: Optional[dict[str, Any]]):
    payload = payload or {}
    reviews = payload.get("reviews") or {}
    return get_avito_cabinet_main_keyboard(
        issues=int(payload.get("issues_count") or 0),
        stale_chats=int(payload.get("stale_chats_count") or 0),
        orders=int(payload.get("active_orders_count") or 0),
        unanswered=int(reviews.get("unanswered_count") or 0),
        top_spend=len(payload.get("top_spend_zero_contacts") or []),
    )


@router.callback_query(F.data == "avito_cab_home")
async def avito_cab_home(callback: CallbackQuery):
    payload = get_cached_payload()
    await callback.message.edit_text(
        _fmt_main(payload),
        parse_mode=ParseMode.HTML,
        reply_markup=_main_keyboard(payload),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_cab_reconcile")
async def avito_cab_reconcile(callback: CallbackQuery):
    payload = get_cached_payload()
    await callback.message.edit_text(
        _fmt_reconcile(payload),
        parse_mode=ParseMode.HTML,
        reply_markup=get_avito_cabinet_back_keyboard(),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_cab_events")
async def avito_cab_events(callback: CallbackQuery):
    payload = get_cached_payload()
    await callback.message.edit_text(
        _fmt_events(payload),
        parse_mode=ParseMode.HTML,
        reply_markup=get_avito_cabinet_back_keyboard(),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_cab_reviews")
async def avito_cab_reviews(callback: CallbackQuery):
    payload = get_cached_payload()
    await callback.message.edit_text(
        _fmt_reviews(payload),
        parse_mode=ParseMode.HTML,
        reply_markup=get_avito_cabinet_back_keyboard(),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_cab_spend")
async def avito_cab_spend(callback: CallbackQuery):
    payload = get_cached_payload()
    await callback.message.edit_text(
        _fmt_spend(payload),
        parse_mode=ParseMode.HTML,
        reply_markup=get_avito_cabinet_back_keyboard(),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    await callback.answer()


@router.callback_query(F.data == "avito_cab_refresh")
async def avito_cab_refresh(callback: CallbackQuery):
    from app.scheduler.avito_cabinet_worker import get_avito_cabinet_worker

    worker = get_avito_cabinet_worker()
    worker.request_fast_refresh()
    if worker.can_request_slow_now():
        worker.request_slow_refresh()
        await callback.answer("Обновление запущено (баланс + статистика)")
    else:
        await callback.answer("Баланс и сверка обновляются (статистика — позже)")
    # Показать текущий кэш сразу; новый придёт через несколько секунд
    payload = get_cached_payload()
    try:
        await callback.message.edit_text(
            _fmt_main(payload) + "\n\n<i>⏳ Обновление в фоне…</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=_main_keyboard(payload),
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except Exception:
        pass
