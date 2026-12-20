"""Кнопки дашборда синхронизации Telegram: повтор ошибок и сверка с БД."""
from aiogram import F, Router
from aiogram.types import CallbackQuery

from app.services.price_sync_service import get_price_sync_service
from app.services.telegram_sync_service import get_telegram_sync_service

router = Router()


@router.callback_query(F.data == "tg_sync_retry_failed")
async def retry_failed_telegram_jobs(callback: CallbackQuery):
    service = get_telegram_sync_service()
    service.start(callback.bot)
    count = await service.retry_failed()
    await callback.answer(f"Повтор: {count}")
    if callback.message:
        get_price_sync_service().start(callback.bot)
        get_price_sync_service()._schedule_dashboard_refresh(
            callback.bot, callback.message.chat.id
        )


@router.callback_query(F.data == "tg_sync_refresh_dashboard")
async def refresh_sync_dashboard(callback: CallbackQuery):
    await callback.answer("Обновляю")
    if callback.message:
        service = get_price_sync_service()
        service.start(callback.bot)
        service._schedule_dashboard_refresh(callback.bot, callback.message.chat.id)


@router.callback_query(F.data == "tg_sync_reconcile")
async def reconcile_telegram_channel(callback: CallbackQuery):
    service = get_telegram_sync_service()
    service.start(callback.bot)
    queued = await service.reconcile_used_posts(include_unknown=True)
    await callback.answer(f"Сверка: {queued} постов")
    if callback.message:
        get_price_sync_service().start(callback.bot)
        get_price_sync_service()._schedule_dashboard_refresh(
            callback.bot, callback.message.chat.id
        )
