import logging
import asyncio
from typing import Optional
from datetime import datetime, timezone

from app.scheduler.queue_manager import QueueManager
from app.workers.vk.publisher import publish_post_to_vk
from app.workers.telegram.publisher import publish_post_to_telegram
from app.workers.instagram.publisher import publish_post_to_instagram
from app.workers.max.publisher import publish_post_to_max
from app.workers.avito.publisher import (
    publish_autoload_batch,
    publish_post_to_avito,
)
from app.integrations.avito.autoload_coordinator import get_coordinator
from app.integrations.avito.errors import AvitoAutoCreateUnavailableError
from app.scheduler.publish_stagger import PublishStagger
from app.services.settings_service import get_settings_service

logger = logging.getLogger(__name__)


class PlatformWorker:
    """Worker для публикации постов на конкретной платформе."""

    # Интервалы публикации в секундах
    INTERVALS = {
        "vk": 3 * 60,  # 3 минуты
        "telegram": 3 * 60,  # 3 минуты
        "instagram": 30 * 60,  # 30 минут
        "max": 3 * 60,  # 3 минуты
        "avito": 60 * 60,
    }
    # Сколько раз автоматически возвращать задачу в очередь после сбоя.
    INSTAGRAM_QUEUE_MAX_RETRIES = 5
    VK_QUEUE_MAX_RETRIES = 5
    QUEUE_AUTO_RETRY_MAX = {
        "instagram": INSTAGRAM_QUEUE_MAX_RETRIES,
        "vk": VK_QUEUE_MAX_RETRIES,
    }
    VK_RETRY_DELAY_MIN_SECONDS = 120
    VK_RETRY_DELAY_MAX_SECONDS = 180

    def __init__(self, platform: str, queue_manager: QueueManager, signature_enabled: bool = True, orchestrator=None):
        """Инициализация worker.
        
        Args:
            platform: Платформа ("vk", "telegram", "instagram", "max", "avito")
            queue_manager: Менеджер очереди
            signature_enabled: Включена ли подпись
            orchestrator: Ссылка на оркестратор (для проверки глобальной паузы)
        """
        self.platform = platform
        self.queue_manager = queue_manager
        self.signature_enabled = signature_enabled
        self.orchestrator = orchestrator
        self.is_running = False
        self.is_paused = False
        self.last_published_at: Optional[datetime] = None
        # Часы антифлуда: двигаем после ЛЮБОЙ попытки (успех/фейл),
        # иначе после первого IG fail очередь «прошивает» все pending за секунды.
        self.last_attempt_at: Optional[datetime] = None
        self.current_task: Optional[asyncio.Task] = None
        self._vk_flood_logged = False

    def _is_effectively_paused(self) -> bool:
        global_paused = bool(self.orchestrator and self.orchestrator.global_pause)
        return self.is_paused or global_paused

    def _platform_interval_seconds(self) -> int:
        try:
            return get_settings_service().get_platform_interval_minutes(self.platform) * 60
        except Exception:
            return self.INTERVALS.get(self.platform, 3 * 60)

    def _retry_delay_seconds(self) -> int:
        """Пауза перед requeue конкретного failed-элемента.

        Остальная очередь не блокируется: следующий pending берётся после
        пользовательского интервала (last_attempt_at). Точный слот не критичен —
        важна последовательная выгрузка; при URI/rate-limit даём этому посту
        чуть дольше остыть, без растягивания на десятки минут сверх нужды.
        """
        interval = self._platform_interval_seconds()
        if self.platform == "vk":
            return max(
                self.VK_RETRY_DELAY_MIN_SECONDS,
                min(self.VK_RETRY_DELAY_MAX_SECONDS, interval),
            )
        if self.platform == "instagram":
            try:
                from app.workers.instagram.publisher import last_instagram_publish_error

                err = (last_instagram_publish_error() or "").lower()
            except Exception:
                err = ""
            # Meta не скачала URI / application request limit — не долбить сразу.
            if any(
                marker in err
                for marker in (
                    "uri",
                    "media type",
                    "9004",
                    "2207052",
                    "извлечь медиафайл",
                    "rate limit",
                    "request limit",
                )
            ):
                # 2× интервал пользователя, в коридоре 5–12 мин.
                return max(5 * 60, min(12 * 60, interval * 2))
            # Прочий fail — тот же интервал, что задал пользователь.
            return max(30, interval)
        return interval

    def _pacing_anchor(self) -> Optional[datetime]:
        """Якорь интервала между попытками в очереди: last attempt, иначе last success."""
        return self.last_attempt_at or self.last_published_at

    def _instagram_already_published(self, post_id: str) -> bool:
        """Быстрая проверка флага — не requeue, если Meta-пост уже зафиксирован."""
        try:
            from sqlalchemy import text

            from app.db.database import SessionLocal

            db = SessionLocal()
            try:
                row = db.execute(
                    text(
                        "SELECT is_published_instagram FROM posts WHERE id = :id LIMIT 1"
                    ),
                    {"id": post_id},
                ).first()
                return bool(row and row[0])
            finally:
                db.close()
        except Exception as exc:
            logger.warning("IG published-flag check failed for %s: %s", post_id, exc)
            return False

    def _handle_publish_failure(self, queue_item_id: int, post_id: str, error_msg: str) -> None:
        """Для VK и Instagram — авто-ретрай с паузой; иначе сразу failed."""
        if self.platform == "instagram" and self._instagram_already_published(post_id):
            logger.warning(
                "IG publish reported fail for %s but is_published_instagram=true; "
                "marking queue completed (no requeue)",
                post_id,
            )
            self.queue_manager.mark_as_completed(queue_item_id)
            return

        if self.platform == "vk":
            from app.utils.vk_video_limit import is_vk_video_upload_limit_error
            from app.workers.vk.publisher import last_vk_publish_error

            vk_err = last_vk_publish_error() or error_msg
            if is_vk_video_upload_limit_error(vk_err):
                logger.error(
                    "VK publish failed for %s with video limit 807; skipping queue retries",
                    post_id,
                )
                self.queue_manager.mark_as_failed(queue_item_id, error_msg)
                return

        max_attempts = self.QUEUE_AUTO_RETRY_MAX.get(self.platform)
        if max_attempts:
            delay = self._retry_delay_seconds()
            requeued = self.queue_manager.requeue_for_retry(
                queue_item_id,
                error_msg,
                delay_seconds=delay,
                max_attempts=max_attempts,
            )
            if requeued:
                logger.warning(
                    "%s publish failed for %s; auto-retry in %ss (queue id=%s)",
                    self.platform,
                    post_id,
                    delay,
                    queue_item_id,
                )
                return
            logger.error(
                "%s retries exhausted for %s (queue id=%s); marking failed",
                self.platform,
                post_id,
                queue_item_id,
            )
        self.queue_manager.mark_as_failed(queue_item_id, error_msg)

    async def publish_post(self, queue_item_id: int, post_id: str) -> bool:
        """Опубликовать пост на платформе.
        
        Args:
            queue_item_id: ID записи очереди
            post_id: ID поста
            
        Returns:
            True если успешно, False иначе
        """
        try:
            logger.info(f"Publishing post {post_id} to {self.platform}")

            # Вызываем соответствующий publisher
            if self.platform == "vk":
                success = await publish_post_to_vk(post_id, signature_enabled=self.signature_enabled)
            elif self.platform == "telegram":
                success = await publish_post_to_telegram(
                    post_id, signature_enabled=self.signature_enabled, force=False
                )
            elif self.platform == "instagram":
                success = await publish_post_to_instagram(post_id)
            elif self.platform == "max":
                success = await publish_post_to_max(post_id, signature_enabled=self.signature_enabled)
            elif self.platform == "avito":
                success = await publish_post_to_avito(
                    post_id, signature_enabled=self.signature_enabled
                )
            else:
                logger.error(f"Unknown platform: {self.platform}")
                return False

            now = datetime.now(timezone.utc)
            # Двигаем pacing после любой попытки: иначе после fail очередь
            # прошивается без интервала (шторм Meta URI fetch).
            self.last_attempt_at = now
            if success:
                self.queue_manager.mark_as_completed(queue_item_id)
                self.last_published_at = now
                logger.info(f"Successfully published post {post_id} to {self.platform}")
            else:
                error_msg = f"Failed to publish post {post_id} to {self.platform}"
                logger.error(error_msg)
                self._handle_publish_failure(queue_item_id, post_id, error_msg)

            return success

        except Exception as e:
            error_msg = f"Error publishing post {post_id} to {self.platform}: {str(e) or type(e).__name__}"
            logger.error(error_msg)
            self.last_attempt_at = datetime.now(timezone.utc)
            self._handle_publish_failure(queue_item_id, post_id, error_msg)
            return False

    async def wait_for_interval(self) -> bool:
        """Ожидание интервала между попытками публикации (успех или fail).

        Returns:
            True если интервал истёк и можно публиковать, False если пауза прервала ожидание.
        """
        anchor = self._pacing_anchor()
        if anchor is None:
            return not self._is_effectively_paused()

        interval = self._platform_interval_seconds()
        while True:
            if self._is_effectively_paused():
                logger.info("Interval wait for %s aborted by pause", self.platform)
                return False
            elapsed = (datetime.now(timezone.utc) - anchor).total_seconds()
            remaining = interval - elapsed
            if remaining <= 0:
                return not self._is_effectively_paused()
            await asyncio.sleep(min(1.0, remaining))

    async def _run_avito_batch_cycle(self) -> None:
        """Авито: накопление в очереди; выгрузка — через AvitoFeedDispatcher (worker archive)."""
        from app.integrations.avito.avito_feed_dispatcher import is_manual_feed_upload

        pending = self.queue_manager.get_pending_items("avito")
        if not pending and is_manual_feed_upload():
            await asyncio.sleep(8)
            return
        if is_manual_feed_upload():
            await asyncio.sleep(8)
            return
        await asyncio.sleep(5)

    async def run(self):
        """Основной цикл worker."""
        self.is_running = True
        logger.info(f"Platform worker for {self.platform} started")

        while self.is_running:
            try:
                if self._is_effectively_paused():
                    await asyncio.sleep(1)
                    continue

                if self.platform == "vk":
                    from app.utils.vk_flood_gate import flood_until

                    vk_until = flood_until()
                    if vk_until:
                        if not self._vk_flood_logged:
                            logger.warning(
                                "VK worker idle: flood cooldown until %s", vk_until.isoformat()
                            )
                            self._vk_flood_logged = True
                        await asyncio.sleep(30)
                        continue
                    self._vk_flood_logged = False

                try:
                    disabled_in_settings = not get_settings_service().is_platform_enabled(self.platform)
                except Exception:
                    disabled_in_settings = False

                if self.platform == "avito":
                    if disabled_in_settings and not self.queue_manager.get_pending_items("avito"):
                        await asyncio.sleep(5)
                        continue
                    await self._run_avito_batch_cycle()
                    continue

                if disabled_in_settings:
                    queue_item = self.queue_manager.get_next_post(self.platform)
                    if not queue_item:
                        await asyncio.sleep(1)
                        continue
                else:
                    queue_item = self.queue_manager.get_next_post(self.platform)

                if queue_item:
                    waited = await self.wait_for_interval()
                    if not waited or self._is_effectively_paused():
                        continue
                    stagger = (
                        getattr(self.orchestrator, "publish_stagger", None)
                        if self.orchestrator
                        else None
                    )
                    if isinstance(stagger, PublishStagger):
                        claimed = await stagger.wait_turn(
                            self.platform,
                            should_abort=self._is_effectively_paused,
                        )
                        if not claimed or self._is_effectively_paused():
                            continue
                    claimed_ok = self.queue_manager.mark_as_publishing(queue_item.id)
                    if not claimed_ok:
                        continue
                    await self.publish_post(queue_item.id, queue_item.post_id)
                else:
                    await asyncio.sleep(5)

            except Exception as e:
                logger.error(f"Error in platform worker {self.platform}: {str(e)}")
                await asyncio.sleep(5)

        logger.info(f"Platform worker for {self.platform} stopped")

    def pause(self):
        """Приостановить worker."""
        self.is_paused = True
        logger.info(f"Platform worker for {self.platform} paused")

    def resume(self):
        """Возобновить worker."""
        self.is_paused = False
        logger.info(f"Platform worker for {self.platform} resumed")

    def stop(self):
        """Остановить worker."""
        self.is_running = False
        logger.info(f"Platform worker for {self.platform} stopping")

