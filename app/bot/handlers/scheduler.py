import logging
from typing import Optional

import html

from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext

from app.bot.keyboards.scheduler_keyboard import (
    get_queue_menu_keyboard,
    get_platform_queue_keyboard,
    get_post_queue_actions_keyboard,
    get_avito_platform_keyboard,
)
from app.bot.keyboards.main_keyboard import get_create_post_entry_keyboard
from app.bot.keyboards.post_avito_keyboard import format_post_creation_text_prompt
from app.bot.utils.media_fill import get_media_fill_remaining, peek_media_fill_last_done
from app.bot.utils.post_success_ui import (
    build_media_fill_done_keyboard,
    build_media_fill_done_text,
    build_post_queued_keyboard,
    build_post_queued_text,
    build_post_ready_keyboard,
    build_post_ready_text,
    build_queue_confirm_keyboard,
    build_queue_confirm_text,
    post_media_counts,
)
from app.services.settings_service import get_settings_service
from app.bot.handlers.queue_avito_ui import (
    build_avito_platform_text,
    build_queue_menu_text,
)
from app.integrations.avito.archive_queue import (
    list_pending as list_archive_pending,
    reconcile_pending_with_avito,
)
from app.integrations.avito.avito_feed_dispatcher import get_queue_summary
from app.scheduler.queue_ui import PLATFORM_TITLES, format_queue_pause_status, queue_item_display_name

logger = logging.getLogger(__name__)

router = Router()

_QUEUE_PUBLISH_PREFIX = "queue_publish_now_"
_QUEUE_PUBLISH_PLATFORMS = ("instagram", "telegram", "avito", "max", "vk")


def _parse_queue_publish_now_callback(data: str) -> tuple[Optional[str], str]:
    """Возвращает (platform, post_id). platform=None — старый формат callback только с post_id."""
    if not data.startswith(_QUEUE_PUBLISH_PREFIX):
        return None, ""
    rest = data[len(_QUEUE_PUBLISH_PREFIX) :]
    for plat in sorted(_QUEUE_PUBLISH_PLATFORMS, key=len, reverse=True):
        marker = plat + "_"
        if rest.startswith(marker):
            return plat, rest[len(marker) :]
    return None, rest


def _strip_prefix(data: str, prefix: str) -> str:
    return data[len(prefix) :] if data.startswith(prefix) else ""


async def safe_edit_message(message, text, reply_markup=None, parse_mode=None):
    """Безопасно редактирует сообщение или отправляет новое."""
    edit_kw = {"reply_markup": reply_markup}
    reply_kw = {"reply_markup": reply_markup}
    if parse_mode is not None:
        edit_kw["parse_mode"] = parse_mode
        reply_kw["parse_mode"] = parse_mode
    try:
        await message.edit_text(text, **edit_kw)
        return message
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "message is not modified" in err or "message not modified" in err:
            return message
        if "message can't be edited" in err:
            return await message.reply(text, **reply_kw)
        raise e
    except Exception as e:
        logger.error(f"Error editing message: {str(e)}")
        return await message.reply(text, **reply_kw)


async def _answer_quietly(callback: CallbackQuery, text: str = "", *, show_alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=show_alert)
    except TelegramBadRequest:
        pass
    except Exception as e:
        logger.debug("callback.answer failed: %s", e)


def get_orchestrator(bot):
    """Получить оркестратор из бота."""
    if not hasattr(bot, 'orchestrator') or bot.orchestrator is None:
        from app.scheduler.orchestrator import PublicationOrchestrator
        bot.orchestrator = PublicationOrchestrator(signature_enabled=getattr(bot, 'signature_enabled', True))
        bot.orchestrator.start()
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.create_task(bot.orchestrator.start_workers())
        except Exception as e:
            logger.warning(f"Could not start workers immediately: {str(e)}")
    return bot.orchestrator


async def _render_queue_menu(callback: CallbackQuery) -> None:
    orchestrator = get_orchestrator(callback.bot)
    await reconcile_pending_with_avito()
    stats = orchestrator.get_queue_stats()
    pauses = orchestrator.get_platform_pauses()
    text = build_queue_menu_text(
        stats,
        orchestrator.queue_manager,
        global_pause=orchestrator.global_pause,
        platform_pauses=pauses,
    )
    keyboard = get_queue_menu_keyboard(stats, global_pause=orchestrator.global_pause)
    await safe_edit_message(
        callback.message, text, reply_markup=keyboard, parse_mode="HTML"
    )


async def _render_platform_queue(callback: CallbackQuery, platform: str) -> None:
    orchestrator = get_orchestrator(callback.bot)

    if platform == "avito":
        await reconcile_pending_with_avito()
        summary = get_queue_summary(orchestrator.queue_manager)
        publish_items = orchestrator.get_queue_for_platform("avito")
        archive_items = list_archive_pending()
        platform_paused = orchestrator.is_platform_paused("avito")
        text = build_avito_platform_text(
            summary,
            publish_items,
            archive_items,
            global_pause=orchestrator.global_pause,
            platform_paused=platform_paused,
        )
        keyboard = get_avito_platform_keyboard(
            can_upload=summary.can_upload_now,
            has_work=bool(publish_items or archive_items),
            platform_paused=platform_paused,
            global_pause=orchestrator.global_pause,
        )
        await safe_edit_message(callback.message, text, reply_markup=keyboard, parse_mode="HTML")
        return

    queue_items = orchestrator.get_queue_for_platform(platform)
    platform_name = PLATFORM_TITLES.get(platform, platform)
    platform_paused = orchestrator.is_platform_paused(platform)
    pauses = orchestrator.get_platform_pauses()

    text = f"📋 Очередь публикаций: {platform_name}\n\n"
    text += format_queue_pause_status(
        global_pause=orchestrator.global_pause,
        platform_pauses=pauses,
        platform=platform,
    )
    text += "\n\n"

    if not queue_items:
        text += "Очередь пуста."
    else:
        text += f"Всего постов: {len(queue_items)}\n\n"
        for i, item in enumerate(queue_items[:10], 1):
            post_name = queue_item_display_name(item)
            status_icon = "⏸" if item.status == "paused" else "⏳" if item.status == "pending" else "🔄"
            text += f"{i}. {status_icon} {post_name}\n"

        if len(queue_items) > 10:
            text += f"\n... и еще {len(queue_items) - 10} постов"

    keyboard = get_platform_queue_keyboard(
        platform, queue_items, platform_paused=platform_paused
    )
    await safe_edit_message(callback.message, text, reply_markup=keyboard)


async def _render_post_actions(callback: CallbackQuery, queue_item_id: int) -> None:
    orchestrator = get_orchestrator(callback.bot)
    queue_item = orchestrator.queue_manager.fetch_queue_item(queue_item_id)
    if not queue_item:
        await _answer_quietly(callback, "❌ Запись не найдена", show_alert=True)
        return

    platform = queue_item.platform
    platform_name = PLATFORM_TITLES.get(platform, platform)
    status_names = {
        "pending": "⏳ Ожидает",
        "publishing": "🔄 Публикуется",
        "paused": "⏸ На паузе",
        "completed": "✅ Завершено",
        "failed": "❌ Ошибка",
    }
    status_name = status_names.get(queue_item.status, queue_item.status)

    text = "📋 Пост в очереди\n\n"
    text += f"📝 {queue_item_display_name(queue_item)}\n"
    text += f"📱 Платформа: {platform_name}\n"
    text += f"📊 Статус: {status_name}\n"
    text += "\nПауза и отмена действуют только на эту платформу.\n"

    if queue_item.error_message:
        text += f"\n❌ Ошибка: {queue_item.error_message}\n"

    keyboard = get_post_queue_actions_keyboard(queue_item_id, queue_item.post_id, platform)
    await safe_edit_message(callback.message, text, reply_markup=keyboard)


@router.callback_query(F.data == "queue_menu")
async def show_queue_menu(callback: CallbackQuery):
    """Показать меню очереди."""
    try:
        await _render_queue_menu(callback)
        await _answer_quietly(callback)
    except Exception as e:
        logger.error(f"Error showing queue menu: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка при загрузке очереди", show_alert=True)


@router.callback_query(F.data.startswith("queue_platform_"))
async def show_platform_queue(callback: CallbackQuery):
    """Показать очередь для конкретной платформы."""
    try:
        platform = _strip_prefix(callback.data, "queue_platform_")
        await _render_platform_queue(callback, platform)
        await _answer_quietly(callback)
    except Exception as e:
        logger.error(f"Error showing platform queue: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка при загрузке очереди", show_alert=True)


@router.callback_query(F.data == "queue_avito_upload_feed")
async def queue_avito_upload_feed(callback: CallbackQuery):
    """Ручная отправка XML-фида на Авито (публикация + снятие)."""
    try:
        from app.db.database import SessionLocal
        from app.integrations.avito.avito_feed_dispatcher import execute_feed_upload

        orchestrator = get_orchestrator(callback.bot)
        db = SessionLocal()
        try:
            ok, msg = await execute_feed_upload(
                db, orchestrator.queue_manager, manual=True
            )
        finally:
            db.close()
        alert = ("✅ " if ok else "⚠️ ") + msg[:200]
        if ok:
            await _answer_quietly(callback, "Файл отправлен на Авито")
        else:
            await _answer_quietly(callback, alert[:200], show_alert=True)
        await reconcile_pending_with_avito()
        summary = get_queue_summary(orchestrator.queue_manager)
        publish_items = orchestrator.get_queue_for_platform("avito")
        archive_items = list_archive_pending()
        platform_paused = orchestrator.is_platform_paused("avito")
        text = build_avito_platform_text(
            summary,
            publish_items,
            archive_items,
            global_pause=orchestrator.global_pause,
            platform_paused=platform_paused,
        )
        text += f"\n\n<b>{html.escape(alert)}</b>"
        keyboard = get_avito_platform_keyboard(
            can_upload=summary.can_upload_now,
            has_work=bool(publish_items or archive_items),
            platform_paused=platform_paused,
            global_pause=orchestrator.global_pause,
        )
        await safe_edit_message(
            callback.message, text, reply_markup=keyboard, parse_mode="HTML"
        )
    except Exception as e:
        logger.error("queue_avito_upload_feed: %s", e, exc_info=True)
        await _answer_quietly(callback, "❌ Ошибка отправки файла", show_alert=True)


@router.callback_query(F.data.startswith("queue_post_"))
async def show_post_queue_actions(callback: CallbackQuery):
    """Показать действия с постом в очереди."""
    try:
        queue_item_id = int(_strip_prefix(callback.data, "queue_post_"))
        await _render_post_actions(callback, queue_item_id)
        await _answer_quietly(callback)
    except Exception as e:
        logger.error(f"Error showing post queue actions: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data == "queue_pause_global")
async def pause_global(callback: CallbackQuery):
    """Приостановить все публикации."""
    try:
        orchestrator = get_orchestrator(callback.bot)
        orchestrator.pause_global()
        await _answer_quietly(callback, "⏸ Все публикации приостановлены")
        await _render_queue_menu(callback)
    except Exception as e:
        logger.error(f"Error pausing global: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data == "queue_resume_global")
async def resume_global(callback: CallbackQuery):
    """Возобновить все публикации."""
    try:
        orchestrator = get_orchestrator(callback.bot)
        orchestrator.resume_global()
        paused = [name for name, on in orchestrator.get_platform_pauses().items() if on]
        extra = ""
        if paused:
            labels = ", ".join(PLATFORM_TITLES.get(p, p) for p in paused)
            extra = f" Платформы на паузе: {labels}."
        await _answer_quietly(callback, f"▶️ Глобальная пауза снята.{extra}".strip())
        await _render_queue_menu(callback)
    except Exception as e:
        logger.error(f"Error resuming global: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_pause_platform_"))
async def pause_platform(callback: CallbackQuery):
    """Приостановить публикации для платформы."""
    try:
        platform = _strip_prefix(callback.data, "queue_pause_platform_")
        orchestrator = get_orchestrator(callback.bot)
        orchestrator.pause_platform(platform)
        platform_name = PLATFORM_TITLES.get(platform, platform)
        await _answer_quietly(callback, f"⏸ Публикации в {platform_name} приостановлены")
        await _render_platform_queue(callback, platform)
    except Exception as e:
        logger.error(f"Error pausing platform: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_resume_platform_"))
async def resume_platform(callback: CallbackQuery):
    """Возобновить публикации для платформы."""
    try:
        platform = _strip_prefix(callback.data, "queue_resume_platform_")
        orchestrator = get_orchestrator(callback.bot)
        if orchestrator.global_pause:
            await _answer_quietly(
                callback,
                "Включена пауза всех публикаций. Сначала в меню очереди нажмите «Возобновить все» — "
                "иначе воркеры платформы не начнут работу.",
                show_alert=True,
            )
            await _render_platform_queue(callback, platform)
            return
        orchestrator.resume_platform(platform)
        platform_name = PLATFORM_TITLES.get(platform, platform)
        await _answer_quietly(callback, f"▶️ Публикации в {platform_name} возобновлены")
        await _render_platform_queue(callback, platform)
    except Exception as e:
        logger.error(f"Error resuming platform: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_pause_post_"))
async def pause_post(callback: CallbackQuery):
    """Приостановить публикацию этой записи очереди (одна платформа)."""
    try:
        queue_item_id = int(_strip_prefix(callback.data, "queue_pause_post_"))
        orchestrator = get_orchestrator(callback.bot)
        queue_item = orchestrator.queue_manager.fetch_queue_item(queue_item_id)
        if not queue_item:
            await _answer_quietly(callback, "❌ Запись не найдена", show_alert=True)
            return
        ok = orchestrator.queue_manager.pause_queue_item(queue_item_id)
        if ok:
            await _answer_quietly(callback, "⏸ Эта платформа поста на паузе")
        else:
            await _answer_quietly(
                callback,
                "Нельзя поставить на паузу: пост уже публикуется или запись не в ожидании.",
                show_alert=True,
            )
        await _render_post_actions(callback, queue_item_id)
    except Exception as e:
        logger.error(f"Error pausing post: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_resume_post_"))
async def resume_post(callback: CallbackQuery):
    """Возобновить публикацию этой записи очереди (одна платформа)."""
    try:
        queue_item_id = int(_strip_prefix(callback.data, "queue_resume_post_"))
        orchestrator = get_orchestrator(callback.bot)
        queue_item = orchestrator.queue_manager.fetch_queue_item(queue_item_id)
        if not queue_item:
            await _answer_quietly(callback, "❌ Запись не найдена", show_alert=True)
            return
        ok = orchestrator.queue_manager.resume_queue_item(queue_item_id)
        if ok:
            await _answer_quietly(callback, "▶️ Эта платформа поста возобновлена")
        else:
            await _answer_quietly(callback, "Запись не была на паузе", show_alert=True)
        await _render_post_actions(callback, queue_item_id)
    except Exception as e:
        logger.error(f"Error resuming post: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_cancel_post_"))
async def cancel_post(callback: CallbackQuery):
    """Убрать пост из очереди этой платформы."""
    try:
        queue_item_id = int(_strip_prefix(callback.data, "queue_cancel_post_"))
        orchestrator = get_orchestrator(callback.bot)
        queue_item = orchestrator.queue_manager.fetch_queue_item(queue_item_id)
        if not queue_item:
            await _answer_quietly(callback, "❌ Запись не найдена", show_alert=True)
            return
        platform = queue_item.platform
        platform_name = PLATFORM_TITLES.get(platform, platform)
        ok = orchestrator.queue_manager.remove_from_queue(queue_item_id)
        if ok:
            await _answer_quietly(callback, f"✅ Убрано из очереди {platform_name}")
        else:
            await _answer_quietly(callback, "❌ Не удалось убрать из очереди", show_alert=True)
        await _render_platform_queue(callback, platform)
    except Exception as e:
        logger.error(f"Error cancelling post: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("queue_publish_now_"))
async def publish_now(callback: CallbackQuery):
    """Опубликовать пост вне очереди."""
    try:
        platform, post_id = _parse_queue_publish_now_callback(callback.data)
        if not post_id:
            await _answer_quietly(callback, "❌ Некорректные данные кнопки", show_alert=True)
            return
        orchestrator = get_orchestrator(callback.bot)
        platforms = [platform] if platform else None
        if platforms is None:
            success = orchestrator.bump_queued_publication_priority(post_id, priority=999)
            ok_text = "⏫ Приоритет очереди обновлён"
        else:
            success = orchestrator.publish_now(post_id, platforms=platforms)
            ok_text = "🚀 Пост добавлен в очередь с высоким приоритетом"

        svc = get_settings_service()
        if success:
            if svc.is_publishing_paused(platform):
                await _answer_quietly(
                    callback,
                    f"{ok_text}. Сейчас пауза — публикация начнётся после возобновления.",
                    show_alert=True,
                )
            else:
                await _answer_quietly(callback, ok_text)
        else:
            await _answer_quietly(
                callback,
                "❌ Нет новых записей в очереди (или нечего ускорять). Откройте пост заново из меню очереди.",
                show_alert=True,
            )
        if platform:
            await _render_platform_queue(callback, platform)
    except Exception as e:
        logger.error(f"Error publishing now: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("create_another_post_"))
async def create_another_post(callback: CallbackQuery, state: FSMContext):
    """Открыть форму нового поста (текущий уже в очереди)."""
    try:
        await _answer_quietly(callback)
        from app.bot.handlers.post_creation import PostCreation

        await state.update_data(avito_screen_level=1, avito_body_level=1)
        service = get_settings_service()
        vk_market_enabled = service.is_vk_market_enabled()
        avito_enabled = service.is_platform_enabled("avito")
        from app.bot.utils.platform_status import get_platform_status_hint_text

        status_hint = get_platform_status_hint_text()
        await safe_edit_message(
            callback.message,
            format_post_creation_text_prompt(status_hint, 1, 1, avito_enabled=avito_enabled),
            reply_markup=get_create_post_entry_keyboard(
                vk_market_enabled,
                avito_enabled=avito_enabled,
                avito_screen_level=1,
                avito_body_level=1,
                vk_stories_button_text=service.stories_mode_button_label(),
            ),
            parse_mode="HTML",
        )
        await state.set_state(PostCreation.waiting_for_text)
    except Exception as e:
        logger.error(f"Error opening new post form: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("add_to_queue_and_create_"))
async def add_to_queue_and_create_legacy(callback: CallbackQuery, state: FSMContext):
    """Старые сообщения: ставим в очередь и показываем экран «что дальше»."""
    post_id = callback.data.replace("add_to_queue_and_create_", "")
    await _show_post_queued_screen(callback, state, post_id)


@router.callback_query(
    F.data.startswith("add_to_queue_")
    & ~F.data.startswith("add_to_queue_and_create_")
    & ~F.data.startswith("confirm_add_to_queue_")
)
async def add_to_queue_ask(callback: CallbackQuery, state: FSMContext):
    """Шаг подтверждения перед необратимым добавлением в очередь."""
    post_id = callback.data.replace("add_to_queue_", "", 1)
    try:
        from app.bot.handlers.post_management import get_post_api

        post = await get_post_api(post_id)
        if not post:
            await _answer_quietly(callback, "❌ Пост не найден", show_alert=True)
            return

        orchestrator = get_orchestrator(callback.bot)
        stats = orchestrator.get_queue_stats()
        photo_count, video_count = post_media_counts(post)
        avito_draft = (
            post.get("avito_draft") if isinstance(post.get("avito_draft"), dict) else None
        )
        text = build_queue_confirm_text(
            post.get("name", ""),
            photo_count,
            video_count,
            stats,
            avito_draft=avito_draft,
        )
        await _answer_quietly(callback)
        await safe_edit_message(
            callback.message,
            text,
            reply_markup=build_queue_confirm_keyboard(post_id),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"Error showing queue confirm: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


@router.callback_query(F.data.startswith("confirm_add_to_queue_"))
async def confirm_add_to_queue(callback: CallbackQuery, state: FSMContext):
    """Подтвердили — добавляем в очередь."""
    post_id = callback.data.replace("confirm_add_to_queue_", "", 1)
    await _show_post_queued_screen(callback, state, post_id)


@router.callback_query(F.data.startswith("post_ready_"))
async def back_to_post_ready(callback: CallbackQuery, state: FSMContext):
    """Назад с confirm «В очередь» на экран «Пост готов»."""
    post_id = callback.data.replace("post_ready_", "", 1)
    try:
        from app.bot.handlers.post_management import get_post_api

        post = await get_post_api(post_id)
        if not post:
            await _answer_quietly(callback, "❌ Пост не найден", show_alert=True)
            return
        photo_count, video_count = post_media_counts(post)
        remaining = get_media_fill_remaining(callback.bot, callback.from_user.id)
        last_done = peek_media_fill_last_done(callback.bot, callback.from_user.id)
        await _answer_quietly(callback)
        if last_done == post_id or remaining:
            from app.bot.utils.media_fill import media_fill_progress

            current, total = media_fill_progress(callback.bot, callback.from_user.id, remaining)
            # Уже сохранённый пост: current = total - remaining
            if last_done == post_id and total:
                current = max(total - len(remaining), 1)
            text = build_media_fill_done_text(
                post.get("name", ""),
                photo_count,
                video_count,
                current=current,
                total=total or 1,
                remaining=len(remaining),
            )
            kb = build_media_fill_done_keyboard(post_id, remaining=len(remaining))
        else:
            text = build_post_ready_text(
                post.get("name", ""),
                photo_count,
                video_count,
                post=post,
            )
            kb = build_post_ready_keyboard(post_id)
        await safe_edit_message(
            callback.message,
            text,
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"Error returning to post ready: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)


async def _show_post_queued_screen(callback: CallbackQuery, state: FSMContext, post_id: str) -> None:
    try:
        from app.bot.handlers.post_management import get_post_api

        post = await get_post_api(post_id)
        if not post:
            await _answer_quietly(callback, "❌ Пост не найден", show_alert=True)
            return

        orchestrator = get_orchestrator(callback.bot)
        success = orchestrator.add_post_to_queue(
            post_id, platforms=["vk", "telegram", "instagram", "max", "avito"]
        )

        if not success:
            await _answer_quietly(callback, "❌ Ошибка при добавлении поста в очередь", show_alert=True)
            return

        stats = orchestrator.get_queue_stats()
        photo_count, video_count = post_media_counts(post)
        avito_draft = post.get("avito_draft") if isinstance(post.get("avito_draft"), dict) else None

        text = build_post_queued_text(
            post.get("name", ""),
            photo_count,
            video_count,
            stats,
            avito_draft=avito_draft,
        )
        remaining_n = len(get_media_fill_remaining(callback.bot, callback.from_user.id))
        keyboard = build_post_queued_keyboard(
            post_id, media_fill_remaining=remaining_n
        )

        await _answer_quietly(callback, "✅ Пост добавлен в очередь")
        await safe_edit_message(
            callback.message,
            text,
            reply_markup=keyboard,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"Error adding to queue: {str(e)}")
        await _answer_quietly(callback, "❌ Ошибка", show_alert=True)
