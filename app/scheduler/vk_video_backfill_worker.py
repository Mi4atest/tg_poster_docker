"""Фоновый worker: догрузка видео на стену и в товары VK после 807."""
from __future__ import annotations

import asyncio
import logging

from app.utils.vk_video_backfill import process_due_backfill, recover_stale_backfill_jobs

logger = logging.getLogger(__name__)

POLL_SEC = 60


class VkVideoBackfillWorker:
    def __init__(self) -> None:
        self.is_running = False

    def stop(self) -> None:
        self.is_running = False

    async def run(self) -> None:
        self.is_running = True
        recovered = recover_stale_backfill_jobs()
        if recovered:
            logger.warning("Recovered %s stale VK video backfill job(s)", recovered)
        logger.info("VK video backfill worker started")
        while self.is_running:
            try:
                result = await process_due_backfill()
                if result:
                    logger.info("VK video backfill worker: %s", result)
            except Exception:
                logger.exception("VK video backfill worker tick failed")
            await asyncio.sleep(POLL_SEC)
