"""Дашборд синхронизации: пакет, ошибки и сжатие успешных строк."""
from datetime import datetime, timezone

from app.services.price_sync_service import (
    ChatDashboard,
    JobStatus,
    PlatformResult,
    PlatformSyncJob,
    PriceSyncService,
    SyncJobKind,
)


def _job(label: str, status: JobStatus, **kwargs) -> PlatformSyncJob:
    job = PlatformSyncJob(
        job_id=label,
        chat_id=1,
        product_id=kwargs.get("product_id", 1),
        display_label=label,
        kind=kwargs.get("kind", SyncJobKind.PRICE),
        formatted_price=kwargs.get("price", "10000₽"),
        status=status,
        platforms=kwargs.get("platforms", PlatformResult()),
        finished_at=datetime.now(timezone.utc),
    )
    return job


def test_dashboard_collapses_ok_lines_and_keeps_errors():
    service = PriceSyncService()
    dash = ChatDashboard()
    dash.wave_total = 12
    dash.wave_done = 10
    dash.wave_error = 1
    dash.done_count = 10
    dash.error_count = 1
    dash.pending_count = 2
    jobs = [
        _job("Сейчас товар", JobStatus.RUNNING, platforms=PlatformResult(vk=True)),
        _job("Ждёт товар", JobStatus.QUEUED),
        _job("Сломанный", JobStatus.PARTIAL, platforms=PlatformResult(telegram=False, telegram_error="Flood", detail="Flood")),
    ]
    for i in range(8):
        jobs.append(_job(f"OK {i}", JobStatus.OK))
    dash.jobs.extend(jobs)
    service._dashboards[1] = dash

    text = service.render_dashboard_text(1)
    assert "Пакет: 10 из 12" in text
    assert "Сейчас товар" in text
    assert "ВК✓" in text
    assert "Сломанный" in text
    assert "Flood" in text
    assert text.count("✅") == 5
    assert "ещё 3 без ошибок" in text
    assert "В очереди: 2" in text


def test_dashboard_idle_without_jobs():
    service = PriceSyncService()
    service._dashboards[1] = ChatDashboard()
    text = service.render_dashboard_text(1)
    assert "Пока нет операций синхронизации" in text
    assert "Очередь Telegram:" in text
