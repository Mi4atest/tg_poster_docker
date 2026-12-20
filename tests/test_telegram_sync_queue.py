"""Очередь синхронизации Telegram: Flood, объединение, пропуск текста, рестарт."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from app.bot.utils.telegram_channel_client import (
    ChannelWriteResult,
    classify_telegram_error,
    is_not_modified_error,
)
from app.services.telegram_sync_service import (
    JOB_PRODUCT_POST,
    PRIORITY_PRICE,
    PRIORITY_UNAVAILABLE,
    STATUS_DONE,
    STATUS_PENDING,
    STATUS_WAITING,
    MemoryTelegramSyncStore,
    TelegramSyncService,
)
from app.utils.telegram_post_renderer import (
    apply_price_to_text,
    render_product_source_text,
    text_checksum,
)
from app.utils.text_formatter import format_for_telegram


class _DummySettingsService:
    def get_all(self):
        return {
            "signatures": {
                "telegram_used_catalog_button_enabled": False,
                "telegram_used_catalog_url": "",
            }
        }

    def get_telegram_channel_id(self):
        return -1001


def test_message_is_not_modified_is_success():
    err = Exception("Bad Request: message is not modified")
    assert is_not_modified_error(err)
    kind, permanent = classify_telegram_error(err)
    assert kind == "not_modified"
    assert permanent is False


def test_render_uses_current_price_and_unavailable_mark():
    source = render_product_source_text(
        "iPhone 13\nЦена: 40000₽",
        price="35000₽",
        status="unavailable",
    )
    assert source.startswith("#неактуально")
    assert "35000₽" in source or "35 000₽" in source
    restored = render_product_source_text(source, price="35000₽", status="active")
    assert not restored.startswith("#неактуально")
    assert "35 000₽" in restored or "35000₽" in restored


def test_apply_price_replaces_existing_amount():
    assert "41 000₽" in apply_price_to_text("Цена: 40 000₽", "41000")


def test_coalesce_price_and_unavailable_keeps_one_job():
    store = MemoryTelegramSyncStore()
    first = store.enqueue(
        job_type=JOB_PRODUCT_POST,
        coalesce_key="product:4486",
        priority=PRIORITY_PRICE,
        payload={"product_id": 4486, "reason": "price"},
    )
    second = store.enqueue(
        job_type=JOB_PRODUCT_POST,
        coalesce_key="product:4486",
        priority=PRIORITY_UNAVAILABLE,
        payload={"product_id": 4486, "reason": "unavailable"},
    )
    assert first.id == second.id
    assert second.priority == PRIORITY_UNAVAILABLE
    assert second.state_version == 2
    claimed = store.claim_next()
    assert claimed is not None
    assert claimed.id == first.id
    assert store.claim_next() is None


def test_flood_marks_job_waiting_not_failed():
    async def _run():
        store = MemoryTelegramSyncStore()
        service = TelegramSyncService(store=store)
        service._poll_interval = 0.05

        async def _flood(_job):
            return ChannelWriteResult(
                ok=False,
                flood=True,
                retry_after=7,
                error_kind="flood",
                error="Flood control: retry after 7",
            )

        service._process_product_post = _flood  # type: ignore[method-assign]
        service.start()
        job = await service.enqueue_product_post(4486, reason="unavailable")
        for _ in range(40):
            current = store.get(job.id)
            if current and current.status == STATUS_WAITING:
                break
            await asyncio.sleep(0.05)
        await service.stop()
        current = store.get(job.id)
        assert current is not None
        assert current.status == STATUS_WAITING
        assert current.last_error_kind == "flood"
        assert current.next_attempt_at is not None
        assert current.next_attempt_at > datetime.utcnow() - timedelta(seconds=1)

    asyncio.run(_run())


def test_unchanged_checksum_skips_telegram_edit(monkeypatch):
    async def _run():
        store = MemoryTelegramSyncStore()
        snapshot = {
            "id": 4486,
            "price": "35000₽",
            "status": "unavailable",
            "telegram_link": "https://t.me/c/1/10",
            "post_id": "p1",
            "text": "iPhone\nЦена: 40000₽",
            "photos": ["file"],
            "videos": [],
        }
        monkeypatch.setattr(
            "app.utils.text_formatter.get_settings_service",
            lambda: _DummySettingsService(),
        )
        monkeypatch.setattr(
            "app.services.settings_service.get_settings_service",
            lambda: _DummySettingsService(),
        )
        source = render_product_source_text(
            snapshot["text"], price=snapshot["price"], status=snapshot["status"]
        )
        formatted = format_for_telegram(source, signature_enabled=True)
        store.save_post_state(
            4486,
            checksum=text_checksum(formatted),
            status="unavailable",
            price="35000₽",
        )
        called = {"n": 0}

        async def _no_edit(**kwargs):
            called["n"] += 1
            return ChannelWriteResult(ok=True)

        monkeypatch.setattr(
            "app.services.telegram_sync_service.edit_channel_caption",
            _no_edit,
        )
        service = TelegramSyncService(
            store=store,
            snapshot_loader=lambda _pid: snapshot,
        )
        job = store.enqueue(
            job_type=JOB_PRODUCT_POST,
            coalesce_key="product:4486",
            priority=PRIORITY_UNAVAILABLE,
            payload={"product_id": 4486},
        )
        claimed = store.claim_next()
        result = await service._process_product_post(claimed)
        assert result.ok
        assert result.skipped
        assert called["n"] == 0
        store.mark_done(job.id, checksum=text_checksum(formatted))
        assert store.get(job.id).status == STATUS_DONE

    asyncio.run(_run())


def test_stale_running_job_rerenders_latest_state(monkeypatch):
    async def _run():
        store = MemoryTelegramSyncStore()
        state = {
            "id": 7,
            "price": "10000₽",
            "status": "active",
            "telegram_link": "https://t.me/c/1/77",
            "text": "Товар\nЦена: 10000₽",
            "photos": [],
            "videos": [],
        }
        monkeypatch.setattr(
            "app.utils.text_formatter.get_settings_service",
            lambda: _DummySettingsService(),
        )
        monkeypatch.setattr(
            "app.services.settings_service.get_settings_service",
            lambda: _DummySettingsService(),
        )
        sent = []

        async def _capture_edit(**kwargs):
            sent.append(kwargs.get("text") or kwargs.get("caption") or "")
            return ChannelWriteResult(ok=True)

        monkeypatch.setattr("app.services.telegram_sync_service.edit_channel_text", _capture_edit)
        monkeypatch.setattr("app.services.telegram_sync_service.edit_channel_caption", _capture_edit)
        service = TelegramSyncService(store=store, snapshot_loader=lambda _pid: dict(state))
        store.enqueue(
            job_type=JOB_PRODUCT_POST,
            coalesce_key="product:7",
            priority=PRIORITY_PRICE,
            payload={"product_id": 7, "reason": "price"},
        )
        claimed = store.claim_next()
        store.enqueue(
            job_type=JOB_PRODUCT_POST,
            coalesce_key="product:7",
            priority=PRIORITY_UNAVAILABLE,
            payload={"product_id": 7, "reason": "unavailable"},
        )
        state["price"] = "9000₽"
        state["status"] = "unavailable"
        result = await service._process_product_post(claimed)
        assert result.ok
        assert sent
        assert "неактуально" in sent[0]
        finished = store.mark_done(claimed.id, checksum=claimed.payload.get("_checksum"))
        assert finished.status == STATUS_PENDING

    asyncio.run(_run())


def test_catalog_chunk_skips_same_text(monkeypatch):
    async def _run():
        store = MemoryTelegramSyncStore()
        store.save_message_checksum("-1001", 11729, text_checksum("—"))
        called = {"n": 0}

        async def _no_edit(**kwargs):
            called["n"] += 1
            return ChannelWriteResult(ok=True)

        monkeypatch.setattr("app.services.telegram_sync_service.edit_channel_text", _no_edit)
        service = TelegramSyncService(store=store)
        result = await service._edit_catalog_chunk(chat_id="-1001", message_id=11729, text="—")
        assert result.ok and result.skipped
        assert called["n"] == 0

    asyncio.run(_run())


def test_startup_reconcile_skips_unknown_unavailable_posts():
    async def _run():
        store = MemoryTelegramSyncStore()
        rows = [
            {"id": 4486, "status": "unavailable", "synced_status": None},
            {"id": 10, "status": "active", "synced_status": "unavailable"},
            {"id": 11, "status": "unavailable", "synced_status": "active"},
        ]
        service = TelegramSyncService(store=store, reconcile_loader=lambda: rows)
        queued = await service.reconcile_used_posts(include_unknown=False)
        assert queued == 2
        keys = {job.coalesce_key for job in store._jobs.values() if job.job_type == JOB_PRODUCT_POST}
        assert keys == {"product:10", "product:11"}
        queued_all = await service.reconcile_used_posts(include_unknown=True)
        assert queued_all == 3
        keys_all = {job.coalesce_key for job in store._jobs.values() if job.job_type == JOB_PRODUCT_POST}
        assert "product:4486" in keys_all

    asyncio.run(_run())


def test_queue_recovers_running_jobs_after_restart():
    store = MemoryTelegramSyncStore()
    job = store.enqueue(
        job_type=JOB_PRODUCT_POST,
        coalesce_key="product:1",
        priority=PRIORITY_PRICE,
        payload={"product_id": 1},
    )
    claimed = store.claim_next()
    assert claimed.status == "running"
    recovered = store.recover_running()
    assert recovered == 1
    restored = store.get(job.id)
    assert restored.status == STATUS_PENDING
    again = store.claim_next()
    assert again is not None
    assert again.id == job.id
