"""Фоновый опрос кабинета Авито: быстрый (15 мин) и медленный (3 ч) циклы."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

FAST_INTERVAL_SEC = 15 * 60
SLOW_INTERVAL_SEC = 3 * 60 * 60
STARTUP_DELAY_SEC = 45


class AvitoCabinetWorker:
    def __init__(self) -> None:
        self._stop = False
        self._fast_task: Optional[asyncio.Task] = None
        self._slow_task: Optional[asyncio.Task] = None
        self._manual_fast_event = asyncio.Event()
        self._manual_slow_event = asyncio.Event()
        self._last_slow_at: float = 0.0

    def stop(self) -> None:
        self._stop = True
        self._manual_fast_event.set()
        self._manual_slow_event.set()

    def request_fast_refresh(self) -> None:
        self._manual_fast_event.set()

    def request_slow_refresh(self) -> None:
        self._manual_slow_event.set()

    async def run(self) -> None:
        """Один entrypoint: параллельно fast/slow циклы."""
        self._stop = False
        await asyncio.sleep(STARTUP_DELAY_SEC)
        self._fast_task = asyncio.create_task(self._fast_loop(), name="avito_cabinet_fast")
        self._slow_task = asyncio.create_task(self._slow_loop(), name="avito_cabinet_slow")
        try:
            await asyncio.gather(self._fast_task, self._slow_task)
        except asyncio.CancelledError:
            raise
        finally:
            for t in (self._fast_task, self._slow_task):
                if t and not t.done():
                    t.cancel()

    async def _fast_loop(self) -> None:
        from app.services.avito_cabinet_service import (
            maybe_send_low_balance_alert,
            refresh_fast_cycle,
        )
        from app.services.settings_service import get_settings_service

        while not self._stop:
            try:
                if get_settings_service().is_avito_cabinet_enabled():
                    payload = await refresh_fast_cycle()
                    await maybe_send_low_balance_alert(payload)
                    logger.info(
                        "Avito cabinet fast refresh ok issues=%s balance=%s",
                        payload.get("issues_count"),
                        payload.get("balance_rub"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Avito cabinet fast cycle failed")
            try:
                await asyncio.wait_for(
                    self._manual_fast_event.wait(), timeout=FAST_INTERVAL_SEC
                )
                self._manual_fast_event.clear()
            except asyncio.TimeoutError:
                pass

    async def _slow_loop(self) -> None:
        from app.services.avito_cabinet_service import (
            maybe_send_low_balance_alert,
            refresh_slow_cycle,
        )
        from app.services.settings_service import get_settings_service

        # Первый slow через пару минут после старта, чтобы не пересечься с fast
        await asyncio.sleep(120)
        while not self._stop:
            try:
                if get_settings_service().is_avito_cabinet_enabled():
                    payload = await refresh_slow_cycle()
                    self._last_slow_at = time.monotonic()
                    await maybe_send_low_balance_alert(payload)
                    logger.info(
                        "Avito cabinet slow refresh ok avg_daily=%s forecast=%s",
                        payload.get("avg_daily_rub"),
                        payload.get("forecast_days"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Avito cabinet slow cycle failed")
            try:
                await asyncio.wait_for(
                    self._manual_slow_event.wait(), timeout=SLOW_INTERVAL_SEC
                )
                self._manual_slow_event.clear()
            except asyncio.TimeoutError:
                pass

    def can_request_slow_now(self) -> bool:
        """Медленный цикл не чаще чем раз в 65 сек (rate-gate stats/v2)."""
        if self._last_slow_at <= 0:
            return True
        return (time.monotonic() - self._last_slow_at) >= 65.0


_worker_singleton: Optional[AvitoCabinetWorker] = None


def get_avito_cabinet_worker() -> AvitoCabinetWorker:
    global _worker_singleton
    if _worker_singleton is None:
        _worker_singleton = AvitoCabinetWorker()
    return _worker_singleton
