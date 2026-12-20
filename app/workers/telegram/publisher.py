import logging
from datetime import datetime, timezone
from typing import Optional, Tuple

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.types import InputMediaPhoto, InputMediaVideo
from sqlalchemy import text

from app.bot.utils.telegram_channel_client import (
    classify_telegram_error,
    get_channel_bot,
    send_channel_media_group,
    send_channel_message,
)
from app.db.database import SessionLocal
from app.db.post_queries import fetch_post, insert_publication_log
from app.services.settings_service import get_settings_service
from app.utils.text_formatter import format_for_telegram

logger = logging.getLogger(__name__)


class TelegramPublisher:
    """Class for publishing posts to Telegram channel."""

    def __init__(self, bot: Optional[Bot] = None):
        self.bot = get_channel_bot(bot)

    async def publish_post(self, post_id, signature_enabled: bool = True, force: bool = False):
        """Publish a post to Telegram channel."""
        ok, _detail, _kind = await publish_post_now(
            post_id,
            signature_enabled=signature_enabled,
            force=force,
            bot=self.bot,
        )
        return ok


async def _resolve_channel_username(bot: Bot, channel_id) -> Tuple[Optional[str], bool]:
    channel_username = None
    is_numeric_id = False
    try:
        chat = await bot.get_chat(channel_id)
        channel_username = chat.username
        if not channel_username:
            is_numeric_id = True
            channel_id_str = str(chat.id).replace("-100", "")
            channel_username = channel_id_str
    except Exception as e:
        logger.warning("Could not get channel info: %s, using channel ID", e)
        channel_id_str = str(channel_id).replace("@", "").replace("-100", "")
        if channel_id_str.lstrip("-").isdigit():
            is_numeric_id = True
            channel_username = channel_id_str.lstrip("-")
        else:
            channel_username = channel_id_str
    return channel_username, is_numeric_id


async def publish_post_now(
    post_id,
    *,
    signature_enabled: bool = True,
    force: bool = False,
    bot: Optional[Bot] = None,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Фактическая публикация поста в канал через общий лимитер.

    Если telegram_link уже сохранён и force=False, повторная отправка не выполняется.
    """
    client = get_channel_bot(bot)
    TELEGRAM_CHANNEL_ID = get_settings_service().get_telegram_channel_id()
    db = SessionLocal()
    try:
        post = fetch_post(db, post_id)
        if not post:
            logger.error("Post %s not found", post_id)
            return False, "пост не найден", "other"

        existing_link = getattr(post, "telegram_link", None)
        if existing_link and not force:
            logger.info(
                "Post %s already has telegram_link, skip republish to avoid duplicate",
                post_id,
            )
            return True, None, None

        if post.is_published_telegram and force:
            logger.info("Post %s already published to Telegram, republishing", post_id)

        formatted_text = format_for_telegram(post.text, signature_enabled=signature_enabled)
        channel_username, is_numeric_id = await _resolve_channel_username(client, TELEGRAM_CHANNEL_ID)

        message_id = None
        if post.photos or post.videos:
            media = []
            photos = post.photos or []
            videos = post.videos or []
            logger.info("Original photos order: %s", photos)
            logger.info("Original videos order: %s", videos)

            if len(photos) > 0 or len(videos) > 0:
                if len(photos) > 0:
                    media.append(
                        InputMediaPhoto(
                            media=photos[0],
                            caption=formatted_text,
                            parse_mode=ParseMode.MARKDOWN_V2,
                        )
                    )
                    for file_id in photos[1:]:
                        media.append(InputMediaPhoto(media=file_id))
                    for file_id in videos:
                        media.append(InputMediaVideo(media=file_id))
                else:
                    media.append(
                        InputMediaVideo(
                            media=videos[0],
                            caption=formatted_text,
                            parse_mode=ParseMode.MARKDOWN_V2,
                        )
                    )
                    for file_id in videos[1:]:
                        media.append(InputMediaVideo(media=file_id))

            if media:
                first_batch = media[: min(10, len(media))]
                logger.info("Sending first batch of %s media items", len(first_batch))
                result = await send_channel_media_group(
                    chat_id=TELEGRAM_CHANNEL_ID,
                    media=first_batch,
                    bot=client,
                    defer_flood=True,
                )
                if not result.ok:
                    return False, result.error, result.error_kind
                messages = result.value or []
                if messages:
                    message_id = messages[0].message_id
                if message_id and len(media) > 10:
                    for i in range(10, len(media), 10):
                        batch = media[i : min(i + 10, len(media))]
                        if not batch:
                            continue
                        logger.info("Sending additional batch of %s media items", len(batch))
                        extra = await send_channel_media_group(
                            chat_id=TELEGRAM_CHANNEL_ID,
                            media=batch,
                            bot=client,
                            defer_flood=True,
                        )
                        if extra.flood:
                            return False, extra.error, extra.error_kind
                        if not extra.ok:
                            logger.warning("Additional media batch failed: %s", extra.error)
        else:
            result = await send_channel_message(
                chat_id=TELEGRAM_CHANNEL_ID,
                text=formatted_text,
                parse_mode=ParseMode.MARKDOWN_V2,
                disable_web_page_preview=True,
                bot=client,
                defer_flood=True,
            )
            if not result.ok:
                if result.error_kind == "markup":
                    result = await send_channel_message(
                        chat_id=TELEGRAM_CHANNEL_ID,
                        text=formatted_text,
                        disable_web_page_preview=True,
                        bot=client,
                        defer_flood=True,
                    )
                if not result.ok:
                    return False, result.error, result.error_kind
            message = result.value
            message_id = getattr(message, "message_id", None)

        now = datetime.now(timezone.utc)
        telegram_link = None
        if message_id and channel_username:
            if is_numeric_id:
                telegram_link = f"https://t.me/c/{channel_username}/{message_id}"
            else:
                telegram_link = f"https://t.me/{channel_username}/{message_id}"
            logger.info("Saved Telegram link for post %s: %s", post_id, telegram_link)
        else:
            logger.warning(
                "Could not generate Telegram link for post %s: message_id=%s, channel_username=%s",
                post_id,
                message_id,
                channel_username,
            )

        db.execute(
            text(
                "UPDATE posts SET is_published_telegram = true, published_telegram_at = :now, "
                "telegram_link = COALESCE(:link, telegram_link), updated_at = NOW() "
                "WHERE id = :id"
            ),
            {"id": post_id, "now": now, "link": telegram_link},
        )
        db.commit()

        if telegram_link:
            try:
                db.execute(
                    text("UPDATE products SET telegram_link = :link WHERE post_id = :post_id"),
                    {"link": telegram_link, "post_id": post_id},
                )
                db.commit()
            except Exception as sync_err:
                logger.warning(
                    "Failed to sync telegram_link to products for post %s: %s",
                    post_id,
                    sync_err,
                )
                db.rollback()

        insert_publication_log(db, post_id, "telegram", "success", "Published to Telegram")
        db.commit()
        logger.info("Post %s published to Telegram successfully", post_id)
        try:
            from app.bot.utils.used_products_max_channel_updater import (
                update_used_products_list_in_max_channel,
            )

            await update_used_products_list_in_max_channel()
        except Exception as upd_err:
            logger.warning("Failed to update used products list in Max channel: %s", upd_err)
        return True, None, None
    except Exception as e:
        logger.error("Error publishing post %s to Telegram: %s", post_id, e)
        kind, _permanent = classify_telegram_error(e)
        insert_publication_log(db, post_id, "telegram", "error", str(e))
        db.commit()
        return False, str(e), kind
    finally:
        db.close()


async def publish_post_to_telegram(post_id, signature_enabled: bool = True, force: bool = False):
    """Поставить публикацию в очередь Telegram и дождаться результата."""
    from app.services.telegram_sync_service import get_telegram_sync_service

    service = get_telegram_sync_service()
    service.start()
    job = await service.enqueue_publish_post(
        str(post_id),
        signature_enabled=signature_enabled,
        force=force,
    )
    finished = await service.wait_job(job.id)
    return bool(finished.ok)
