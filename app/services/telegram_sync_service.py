"""Постоянная очередь записи в Telegram-канал: объединение, приоритеты, повтор после Flood."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Protocol

from aiogram import Bot
from aiogram.enums import ParseMode

from app.bot.utils.telegram_channel_client import (
    FLOOD_EXTRA_SECONDS,
    ChannelWriteResult,
    channel_pause_remaining,
    edit_channel_caption,
    edit_channel_text,
    get_channel_bot,
    pause_channel,
    set_process_bot,
)
from app.utils.telegram_post_renderer import (
    extract_message_id,
    render_product_source_text,
    text_checksum,
)

logger = logging.getLogger(__name__)

JOB_PRODUCT_POST = "product_post"
JOB_USED_CATALOG = "used_catalog"
JOB_AVAILABILITY = "availability"
JOB_PUBLISH_POST = "publish_post"
JOB_STORY = "story"
JOB_DASHBOARD = "dashboard"

PRIORITY_UNAVAILABLE = 10
PRIORITY_PRICE = 20
PRIORITY_PUBLISH = 30
PRIORITY_CATALOG = 40
PRIORITY_DASHBOARD = 50

STATUS_PENDING = "pending"
STATUS_WAITING = "waiting"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

ACTIVE_STATUSES = (STATUS_PENDING, STATUS_WAITING, STATUS_RUNNING)
MAX_TRANSIENT_ATTEMPTS = 8

ERROR_KIND_LABELS = {
    "flood": "Flood",
    "message_deleted": "сообщение удалено",
    "no_link": "нет ссылки",
    "markup": "разметка",
    "network": "сеть",
    "bad_request": "ошибка Telegram",
    "other": "ошибка Telegram",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def error_kind_label(kind: Optional[str]) -> str:
    if not kind:
        return "ошибка Telegram"
    return ERROR_KIND_LABELS.get(kind, kind)


@dataclass
class TelegramSyncJob:
    id: int
    job_type: str
    coalesce_key: str
    priority: int
    status: str
    attempts: int = 0
    next_attempt_at: Optional[datetime] = None
    last_error: Optional[str] = None
    last_error_kind: Optional[str] = None
    state_version: int = 1
    payload: Dict[str, Any] = field(default_factory=dict)
    checksum: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @property
    def ok(self) -> bool:
        return self.status == STATUS_DONE


class TelegramSyncStore(Protocol):
    def ensure_ready(self) -> None: ...
    def enqueue(
        self,
        *,
        job_type: str,
        coalesce_key: str,
        priority: int,
        payload: Optional[Dict[str, Any]] = None,
    ) -> TelegramSyncJob: ...
    def claim_next(self) -> Optional[TelegramSyncJob]: ...
    def get(self, job_id: int) -> Optional[TelegramSyncJob]: ...
    def mark_done(self, job_id: int, *, checksum: Optional[str] = None) -> TelegramSyncJob: ...
    def mark_failed(
        self, job_id: int, *, error: str, error_kind: str
    ) -> TelegramSyncJob: ...
    def mark_waiting(
        self,
        job_id: int,
        *,
        retry_after: float,
        error: str,
        error_kind: str,
    ) -> TelegramSyncJob: ...
    def recover_running(self) -> int: ...
    def retry_failed(self) -> int: ...
    def queue_stats(self) -> Dict[str, Any]: ...
    def get_post_state(self, product_id: int) -> Optional[Dict[str, Any]]: ...
    def save_post_state(
        self,
        product_id: int,
        *,
        checksum: str,
        status: Optional[str],
        price: Optional[str],
    ) -> None: ...
    def get_message_checksum(self, chat_id: str, message_id: int) -> Optional[str]: ...
    def save_message_checksum(self, chat_id: str, message_id: int, checksum: str) -> None: ...
    def list_failed(self, limit: int = 20) -> List[TelegramSyncJob]: ...


def _merge_payload(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(old or {})
    merged.update({k: v for k, v in (new or {}).items() if k != "notify"})
    notices = list(merged.get("notify") or [])
    for item in list((new or {}).get("notify") or []):
        if item not in notices:
            notices.append(item)
    if notices:
        merged["notify"] = notices
    if (new or {}).get("needs_rerun") or (old or {}).get("needs_rerun"):
        merged["needs_rerun"] = True
    if (new or {}).get("force"):
        merged["force"] = True
    return merged


class MemoryTelegramSyncStore:
    """Хранилище очереди в памяти — для тестов и восстановления воркера."""

    def __init__(self) -> None:
        self._jobs: Dict[int, TelegramSyncJob] = {}
        self._next_id = 1
        self._post_state: Dict[int, Dict[str, Any]] = {}
        self._message_state: Dict[tuple[str, int], str] = {}
        self.now: Callable[[], datetime] = utcnow

    def ensure_ready(self) -> None:
        return None

    def enqueue(
        self,
        *,
        job_type: str,
        coalesce_key: str,
        priority: int,
        payload: Optional[Dict[str, Any]] = None,
    ) -> TelegramSyncJob:
        payload = dict(payload or {})
        existing = None
        for job in self._jobs.values():
            if job.coalesce_key == coalesce_key and job.status in ACTIVE_STATUSES:
                existing = job
                break
        now = self.now()
        if existing is not None:
            existing.payload = _merge_payload(existing.payload, payload)
            existing.priority = min(existing.priority, int(priority))
            existing.state_version += 1
            existing.updated_at = now
            if existing.status == STATUS_RUNNING:
                existing.payload["needs_rerun"] = True
            elif existing.status == STATUS_WAITING:
                existing.status = STATUS_PENDING
                existing.next_attempt_at = None
            return existing
        job = TelegramSyncJob(
            id=self._next_id,
            job_type=job_type,
            coalesce_key=coalesce_key,
            priority=int(priority),
            status=STATUS_PENDING,
            payload=payload,
            created_at=now,
            updated_at=now,
        )
        self._jobs[job.id] = job
        self._next_id += 1
        return job

    def claim_next(self) -> Optional[TelegramSyncJob]:
        now = self.now()
        ready = [
            job
            for job in self._jobs.values()
            if job.status in (STATUS_PENDING, STATUS_WAITING)
            and (job.next_attempt_at is None or job.next_attempt_at <= now)
        ]
        if not ready:
            return None
        ready.sort(key=lambda j: (j.priority, j.id))
        job = ready[0]
        job.status = STATUS_RUNNING
        job.attempts += 1
        job.updated_at = now
        job.payload.pop("needs_rerun", None)
        return job

    def get(self, job_id: int) -> Optional[TelegramSyncJob]:
        return self._jobs.get(int(job_id))

    def _finish_or_rerun(self, job: TelegramSyncJob) -> TelegramSyncJob:
        if job.payload.get("needs_rerun"):
            job.payload.pop("needs_rerun", None)
            job.status = STATUS_PENDING
            job.next_attempt_at = None
            job.updated_at = self.now()
            return job
        return job

    def mark_done(self, job_id: int, *, checksum: Optional[str] = None) -> TelegramSyncJob:
        job = self._jobs[int(job_id)]
        job.checksum = checksum
        job.last_error = None
        job.last_error_kind = None
        job.status = STATUS_DONE
        job.updated_at = self.now()
        return self._finish_or_rerun(job)

    def mark_failed(self, job_id: int, *, error: str, error_kind: str) -> TelegramSyncJob:
        job = self._jobs[int(job_id)]
        job.status = STATUS_FAILED
        job.last_error = error
        job.last_error_kind = error_kind
        job.updated_at = self.now()
        return self._finish_or_rerun(job)

    def mark_waiting(
        self,
        job_id: int,
        *,
        retry_after: float,
        error: str,
        error_kind: str,
    ) -> TelegramSyncJob:
        job = self._jobs[int(job_id)]
        job.status = STATUS_WAITING
        job.last_error = error
        job.last_error_kind = error_kind
        job.next_attempt_at = self.now() + timedelta(seconds=max(0.0, float(retry_after)))
        job.updated_at = self.now()
        return job

    def recover_running(self) -> int:
        n = 0
        for job in self._jobs.values():
            if job.status == STATUS_RUNNING:
                job.status = STATUS_PENDING
                job.next_attempt_at = None
                n += 1
        return n

    def retry_failed(self) -> int:
        n = 0
        for job in self._jobs.values():
            if job.status == STATUS_FAILED:
                job.status = STATUS_PENDING
                job.next_attempt_at = None
                job.last_error = None
                n += 1
        return n

    def queue_stats(self) -> Dict[str, Any]:
        pending = sum(1 for j in self._jobs.values() if j.status == STATUS_PENDING)
        waiting = [j for j in self._jobs.values() if j.status == STATUS_WAITING]
        running = sum(1 for j in self._jobs.values() if j.status == STATUS_RUNNING)
        failed = [j for j in self._jobs.values() if j.status == STATUS_FAILED]
        next_at = None
        if waiting:
            times = [j.next_attempt_at for j in waiting if j.next_attempt_at]
            next_at = min(times) if times else None
        catalogs = {
            JOB_USED_CATALOG: any(
                j.job_type == JOB_USED_CATALOG and j.status in ACTIVE_STATUSES
                for j in self._jobs.values()
            ),
            JOB_AVAILABILITY: any(
                j.job_type == JOB_AVAILABILITY and j.status in ACTIVE_STATUSES
                for j in self._jobs.values()
            ),
        }
        return {
            "pending": pending,
            "waiting": len(waiting),
            "running": running,
            "failed": len(failed),
            "next_attempt_at": next_at,
            "used_catalog_pending": catalogs[JOB_USED_CATALOG],
            "availability_pending": catalogs[JOB_AVAILABILITY],
            "failed_jobs": failed[-10:],
        }

    def get_post_state(self, product_id: int) -> Optional[Dict[str, Any]]:
        return self._post_state.get(int(product_id))

    def save_post_state(
        self,
        product_id: int,
        *,
        checksum: str,
        status: Optional[str],
        price: Optional[str],
    ) -> None:
        self._post_state[int(product_id)] = {
            "checksum": checksum,
            "synced_status": status,
            "synced_price": price,
        }

    def get_message_checksum(self, chat_id: str, message_id: int) -> Optional[str]:
        return self._message_state.get((str(chat_id), int(message_id)))

    def save_message_checksum(self, chat_id: str, message_id: int, checksum: str) -> None:
        self._message_state[(str(chat_id), int(message_id))] = checksum

    def list_failed(self, limit: int = 20) -> List[TelegramSyncJob]:
        failed = [j for j in self._jobs.values() if j.status == STATUS_FAILED]
        return failed[-limit:]


class SqlTelegramSyncStore:
    """PostgreSQL-хранилище очереди."""

    def ensure_ready(self) -> None:
        from app.db.migrate import ensure_telegram_sync_tables

        ensure_telegram_sync_tables()

    def _row_to_job(self, row: Any) -> TelegramSyncJob:
        payload_raw = row.get("payload") if hasattr(row, "get") else row["payload"]
        try:
            payload = json.loads(payload_raw) if payload_raw else {}
        except (TypeError, ValueError, json.JSONDecodeError):
            payload = {}
        return TelegramSyncJob(
            id=int(row["id"]),
            job_type=row["job_type"],
            coalesce_key=row["coalesce_key"],
            priority=int(row["priority"]),
            status=row["status"],
            attempts=int(row["attempts"] or 0),
            next_attempt_at=row["next_attempt_at"],
            last_error=row["last_error"],
            last_error_kind=row["last_error_kind"],
            state_version=int(row["state_version"] or 1),
            payload=payload if isinstance(payload, dict) else {},
            checksum=row["checksum"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def enqueue(
        self,
        *,
        job_type: str,
        coalesce_key: str,
        priority: int,
        payload: Optional[Dict[str, Any]] = None,
    ) -> TelegramSyncJob:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        payload = dict(payload or {})
        db = SessionLocal()
        try:
            row = (
                db.execute(
                    text(
                        """
                        SELECT * FROM telegram_sync_queue
                        WHERE coalesce_key = :key
                          AND status IN ('pending', 'waiting', 'running')
                        ORDER BY id DESC
                        LIMIT 1
                        FOR UPDATE
                        """
                    ),
                    {"key": coalesce_key},
                )
                .mappings()
                .first()
            )
            now = utcnow()
            if row:
                job = self._row_to_job(row)
                merged = _merge_payload(job.payload, payload)
                new_priority = min(job.priority, int(priority))
                new_status = job.status
                next_at = job.next_attempt_at
                if job.status == STATUS_RUNNING:
                    merged["needs_rerun"] = True
                elif job.status == STATUS_WAITING:
                    new_status = STATUS_PENDING
                    next_at = None
                db.execute(
                    text(
                        """
                        UPDATE telegram_sync_queue
                        SET payload = :payload,
                            priority = :priority,
                            state_version = state_version + 1,
                            status = :status,
                            next_attempt_at = :next_at,
                            updated_at = :now
                        WHERE id = :id
                        """
                    ),
                    {
                        "payload": json.dumps(merged, ensure_ascii=False),
                        "priority": new_priority,
                        "status": new_status,
                        "next_at": next_at,
                        "now": now,
                        "id": job.id,
                    },
                )
                db.commit()
                job.payload = merged
                job.priority = new_priority
                job.state_version += 1
                job.status = new_status
                job.next_attempt_at = next_at
                return job
            inserted = (
                db.execute(
                    text(
                        """
                        INSERT INTO telegram_sync_queue (
                            job_type, coalesce_key, priority, status, attempts,
                            state_version, payload, created_at, updated_at
                        ) VALUES (
                            :job_type, :coalesce_key, :priority, 'pending', 0,
                            1, :payload, :now, :now
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "job_type": job_type,
                        "coalesce_key": coalesce_key,
                        "priority": int(priority),
                        "payload": json.dumps(payload, ensure_ascii=False),
                        "now": now,
                    },
                )
                .mappings()
                .first()
            )
            db.commit()
            return self._row_to_job(inserted)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def claim_next(self) -> Optional[TelegramSyncJob]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            row = (
                db.execute(
                    text(
                        """
                        UPDATE telegram_sync_queue
                        SET status = 'running',
                            attempts = attempts + 1,
                            updated_at = :now,
                            payload = CASE
                                WHEN payload IS NULL THEN payload
                                ELSE payload
                            END
                        WHERE id = (
                            SELECT id FROM telegram_sync_queue
                            WHERE status IN ('pending', 'waiting')
                              AND (next_attempt_at IS NULL OR next_attempt_at <= :now)
                            ORDER BY priority ASC, id ASC
                            FOR UPDATE SKIP LOCKED
                            LIMIT 1
                        )
                        RETURNING *
                        """
                    ),
                    {"now": utcnow()},
                )
                .mappings()
                .first()
            )
            db.commit()
            if not row:
                return None
            job = self._row_to_job(row)
            if job.payload.get("needs_rerun"):
                job.payload.pop("needs_rerun", None)
                db.execute(
                    text("UPDATE telegram_sync_queue SET payload = :payload WHERE id = :id"),
                    {"payload": json.dumps(job.payload, ensure_ascii=False), "id": job.id},
                )
                db.commit()
            return job
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, job_id: int) -> Optional[TelegramSyncJob]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            row = (
                db.execute(
                    text("SELECT * FROM telegram_sync_queue WHERE id = :id"),
                    {"id": int(job_id)},
                )
                .mappings()
                .first()
            )
            return self._row_to_job(row) if row else None
        finally:
            db.close()

    def _update_status(
        self,
        job_id: int,
        *,
        status: str,
        error: Optional[str] = None,
        error_kind: Optional[str] = None,
        checksum: Optional[str] = None,
        next_attempt_at: Optional[datetime] = None,
    ) -> TelegramSyncJob:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            row = (
                db.execute(
                    text("SELECT * FROM telegram_sync_queue WHERE id = :id FOR UPDATE"),
                    {"id": int(job_id)},
                )
                .mappings()
                .first()
            )
            if not row:
                raise KeyError(job_id)
            job = self._row_to_job(row)
            payload = dict(job.payload)
            final_status = status
            rerun = bool(payload.get("needs_rerun")) and status in (STATUS_DONE, STATUS_FAILED)
            if rerun:
                payload.pop("needs_rerun", None)
                final_status = STATUS_PENDING
                next_attempt_at = None
            db.execute(
                text(
                    """
                    UPDATE telegram_sync_queue
                    SET status = :status,
                        last_error = :error,
                        last_error_kind = :error_kind,
                        checksum = COALESCE(:checksum, checksum),
                        next_attempt_at = :next_at,
                        payload = :payload,
                        updated_at = :now
                    WHERE id = :id
                    """
                ),
                {
                    "status": final_status,
                    "error": None if final_status == STATUS_DONE else error,
                    "error_kind": None if final_status == STATUS_DONE else error_kind,
                    "checksum": checksum,
                    "next_at": next_attempt_at,
                    "payload": json.dumps(payload, ensure_ascii=False),
                    "now": utcnow(),
                    "id": int(job_id),
                },
            )
            db.commit()
            job.status = final_status
            job.last_error = None if final_status == STATUS_DONE else error
            job.last_error_kind = None if final_status == STATUS_DONE else error_kind
            job.checksum = checksum or job.checksum
            job.next_attempt_at = next_attempt_at
            job.payload = payload
            return job
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def mark_done(self, job_id: int, *, checksum: Optional[str] = None) -> TelegramSyncJob:
        return self._update_status(job_id, status=STATUS_DONE, checksum=checksum)

    def mark_failed(self, job_id: int, *, error: str, error_kind: str) -> TelegramSyncJob:
        return self._update_status(
            job_id, status=STATUS_FAILED, error=error, error_kind=error_kind
        )

    def mark_waiting(
        self,
        job_id: int,
        *,
        retry_after: float,
        error: str,
        error_kind: str,
    ) -> TelegramSyncJob:
        return self._update_status(
            job_id,
            status=STATUS_WAITING,
            error=error,
            error_kind=error_kind,
            next_attempt_at=utcnow() + timedelta(seconds=max(0.0, float(retry_after))),
        )

    def recover_running(self) -> int:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            result = db.execute(
                text(
                    """
                    UPDATE telegram_sync_queue
                    SET status = 'pending', next_attempt_at = NULL, updated_at = :now
                    WHERE status = 'running'
                    """
                ),
                {"now": utcnow()},
            )
            db.commit()
            return int(result.rowcount or 0)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def retry_failed(self) -> int:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            result = db.execute(
                text(
                    """
                    UPDATE telegram_sync_queue
                    SET status = 'pending', next_attempt_at = NULL, updated_at = :now
                    WHERE status = 'failed'
                    """
                ),
                {"now": utcnow()},
            )
            db.commit()
            return int(result.rowcount or 0)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def queue_stats(self) -> Dict[str, Any]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            counts = {
                row["status"]: int(row["n"])
                for row in db.execute(
                    text(
                        "SELECT status, COUNT(*) AS n FROM telegram_sync_queue GROUP BY status"
                    )
                ).mappings()
            }
            next_row = db.execute(
                text(
                    """
                    SELECT MIN(next_attempt_at) AS next_at
                    FROM telegram_sync_queue
                    WHERE status = 'waiting'
                    """
                )
            ).mappings().first()
            catalog_rows = db.execute(
                text(
                    """
                    SELECT job_type FROM telegram_sync_queue
                    WHERE job_type IN ('used_catalog', 'availability')
                      AND status IN ('pending', 'waiting', 'running')
                    """
                )
            ).mappings().all()
            types = {r["job_type"] for r in catalog_rows}
            failed_jobs = [
                self._row_to_job(r)
                for r in db.execute(
                    text(
                        """
                        SELECT * FROM telegram_sync_queue
                        WHERE status = 'failed'
                        ORDER BY id DESC
                        LIMIT 10
                        """
                    )
                ).mappings()
            ]
            return {
                "pending": counts.get(STATUS_PENDING, 0),
                "waiting": counts.get(STATUS_WAITING, 0),
                "running": counts.get(STATUS_RUNNING, 0),
                "failed": counts.get(STATUS_FAILED, 0),
                "next_attempt_at": next_row["next_at"] if next_row else None,
                "used_catalog_pending": JOB_USED_CATALOG in types,
                "availability_pending": JOB_AVAILABILITY in types,
                "failed_jobs": failed_jobs,
            }
        finally:
            db.close()

    def get_post_state(self, product_id: int) -> Optional[Dict[str, Any]]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            row = (
                db.execute(
                    text(
                        "SELECT checksum, synced_status, synced_price "
                        "FROM telegram_post_sync_state WHERE product_id = :id"
                    ),
                    {"id": int(product_id)},
                )
                .mappings()
                .first()
            )
            return dict(row) if row else None
        finally:
            db.close()

    def save_post_state(
        self,
        product_id: int,
        *,
        checksum: str,
        status: Optional[str],
        price: Optional[str],
    ) -> None:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            db.execute(
                text(
                    """
                    INSERT INTO telegram_post_sync_state (
                        product_id, checksum, synced_status, synced_price, updated_at
                    ) VALUES (:id, :checksum, :status, :price, :now)
                    ON CONFLICT (product_id) DO UPDATE SET
                        checksum = EXCLUDED.checksum,
                        synced_status = EXCLUDED.synced_status,
                        synced_price = EXCLUDED.synced_price,
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "id": int(product_id),
                    "checksum": checksum,
                    "status": status,
                    "price": price,
                    "now": utcnow(),
                },
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get_message_checksum(self, chat_id: str, message_id: int) -> Optional[str]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            row = db.execute(
                text(
                    """
                    SELECT checksum FROM telegram_message_sync_state
                    WHERE chat_id = :chat_id AND message_id = :message_id
                    """
                ),
                {"chat_id": str(chat_id), "message_id": int(message_id)},
            ).first()
            return row[0] if row else None
        finally:
            db.close()

    def save_message_checksum(self, chat_id: str, message_id: int, checksum: str) -> None:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            db.execute(
                text(
                    """
                    INSERT INTO telegram_message_sync_state (
                        chat_id, message_id, checksum, updated_at
                    ) VALUES (:chat_id, :message_id, :checksum, :now)
                    ON CONFLICT (chat_id, message_id) DO UPDATE SET
                        checksum = EXCLUDED.checksum,
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "chat_id": str(chat_id),
                    "message_id": int(message_id),
                    "checksum": checksum,
                    "now": utcnow(),
                },
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_failed(self, limit: int = 20) -> List[TelegramSyncJob]:
        from sqlalchemy import text
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            rows = (
                db.execute(
                    text(
                        """
                        SELECT * FROM telegram_sync_queue
                        WHERE status = 'failed'
                        ORDER BY id DESC
                        LIMIT :limit
                        """
                    ),
                    {"limit": int(limit)},
                )
                .mappings()
                .all()
            )
            return [self._row_to_job(r) for r in rows]
        finally:
            db.close()


def load_product_post_snapshot(product_id: int) -> Optional[Dict[str, Any]]:
    from sqlalchemy import text
    from app.db.database import SessionLocal

    db = SessionLocal()
    try:
        row = (
            db.execute(
                text(
                    """
                    SELECT p.id, p.price, p.status, p.telegram_link, p.post_id,
                           po.text, po.photos, po.videos
                    FROM products p
                    LEFT JOIN posts po ON po.id = p.post_id
                    WHERE p.id = :id
                    LIMIT 1
                    """
                ),
                {"id": int(product_id)},
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None
    finally:
        db.close()


def load_product_id_by_telegram_link(telegram_link: str) -> Optional[int]:
    from sqlalchemy import text
    from app.db.database import SessionLocal

    db = SessionLocal()
    try:
        row = db.execute(
            text("SELECT id FROM products WHERE telegram_link = :link LIMIT 1"),
            {"link": telegram_link},
        ).first()
        return int(row[0]) if row else None
    finally:
        db.close()


def list_used_products_for_reconcile() -> List[Dict[str, Any]]:
    from sqlalchemy import text
    from app.db.database import SessionLocal
    from app.db.product_queries import USED_EXCLUDED_COLLECTIONS

    db = SessionLocal()
    try:
        rows = (
            db.execute(
                text(
                    """
                    SELECT p.id, p.status, p.price, p.telegram_link,
                           s.synced_status, s.checksum
                    FROM products p
                    LEFT JOIN telegram_post_sync_state s ON s.product_id = p.id
                    WHERE p.telegram_link IS NOT NULL
                      AND p.telegram_link <> ''
                      AND p.status IN ('active', 'unavailable')
                      AND (p.collection_name IS NULL OR p.collection_name NOT IN
                           (:c1, :c2, :c3, :c4, :c5))
                    """
                ),
                {
                    "c1": USED_EXCLUDED_COLLECTIONS[0],
                    "c2": USED_EXCLUDED_COLLECTIONS[1],
                    "c3": USED_EXCLUDED_COLLECTIONS[2],
                    "c4": USED_EXCLUDED_COLLECTIONS[3],
                    "c5": USED_EXCLUDED_COLLECTIONS[4],
                },
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]
    finally:
        db.close()


class TelegramSyncService:
    def __init__(
        self,
        store: Optional[TelegramSyncStore] = None,
        *,
        snapshot_loader: Optional[Callable[[int], Optional[Dict[str, Any]]]] = None,
        product_id_by_link: Optional[Callable[[str], Optional[int]]] = None,
        reconcile_loader: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    ) -> None:
        self.store: TelegramSyncStore = store or SqlTelegramSyncStore()
        self._snapshot_loader = snapshot_loader or load_product_post_snapshot
        self._product_id_by_link = product_id_by_link or load_product_id_by_telegram_link
        self._reconcile_loader = reconcile_loader or list_used_products_for_reconcile
        self._bot: Optional[Bot] = None
        self._worker_task: Optional[asyncio.Task] = None
        self._recovered = False
        self._owner_loop: Optional[asyncio.AbstractEventLoop] = None
        self._wake: Optional[asyncio.Event] = None
        self._completion_hooks: List[Callable[[TelegramSyncJob], Any]] = []
        self._poll_interval = 0.4

    def add_completion_hook(self, hook: Callable[[TelegramSyncJob], Any]) -> None:
        self._completion_hooks.append(hook)

    def start(self, bot: Optional[Bot] = None) -> None:
        if bot is not None:
            self._bot = bot
            set_process_bot(bot)
        try:
            self.store.ensure_ready()
        except Exception:
            logger.exception("Failed to ensure telegram sync tables")
        recovered = 0
        if not self._recovered:
            try:
                recovered = self.store.recover_running()
            except Exception:
                logger.exception("Failed to recover telegram sync queue")
            self._recovered = True
            if recovered:
                logger.info("Recovered %s telegram sync jobs after restart", recovered)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None and self._owner_loop is None:
            self._owner_loop = loop
            self._wake = asyncio.Event()
        if self._worker_task is None or self._worker_task.done():
            target_loop = self._owner_loop or loop
            if target_loop is None:
                logger.warning("Telegram sync worker start skipped: no running event loop")
            elif target_loop is loop:
                if self._wake is None:
                    self._wake = asyncio.Event()
                self._worker_task = target_loop.create_task(
                    self._worker_loop(), name="telegram_sync_worker"
                )
                logger.info("Telegram sync worker started")
            else:
                def _start_on_owner() -> None:
                    if self._worker_task is None or self._worker_task.done():
                        if self._wake is None:
                            self._wake = asyncio.Event()
                        self._worker_task = target_loop.create_task(
                            self._worker_loop(), name="telegram_sync_worker"
                        )
                        logger.info("Telegram sync worker started")
                    self._signal_wake()

                target_loop.call_soon_threadsafe(_start_on_owner)
        self._signal_wake()

    def _signal_wake(self) -> None:
        loop = self._owner_loop
        wake = self._wake
        if loop is None or wake is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            wake.set()
        else:
            loop.call_soon_threadsafe(wake.set)

    async def stop(self) -> None:
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
        self._worker_task = None

    def queue_stats(self) -> Dict[str, Any]:
        try:
            stats = self.store.queue_stats()
        except Exception:
            logger.exception("Failed to read telegram sync queue stats")
            stats = {
                "pending": 0,
                "waiting": 0,
                "running": 0,
                "failed": 0,
                "next_attempt_at": None,
                "used_catalog_pending": False,
                "availability_pending": False,
                "failed_jobs": [],
            }
        pause = channel_pause_remaining()
        stats["pause_seconds"] = int(pause) if pause > 0 else 0
        return stats

    async def enqueue(
        self,
        *,
        job_type: str,
        coalesce_key: str,
        priority: int,
        payload: Optional[Dict[str, Any]] = None,
        start_worker: bool = True,
    ) -> TelegramSyncJob:
        if start_worker and (self._worker_task is None or self._worker_task.done()):
            self.start(self._bot)
        job = await asyncio.to_thread(
            self.store.enqueue,
            job_type=job_type,
            coalesce_key=coalesce_key,
            priority=priority,
            payload=payload or {},
        )
        self._signal_wake()
        return job

    async def enqueue_product_post(
        self,
        product_id: int,
        *,
        reason: str = "price",
        notify: Optional[Dict[str, Any]] = None,
    ) -> TelegramSyncJob:
        priority = PRIORITY_UNAVAILABLE if reason in ("unavailable", "restore", "reconcile") else PRIORITY_PRICE
        payload: Dict[str, Any] = {"product_id": int(product_id), "reason": reason}
        if notify:
            payload["notify"] = [notify]
        return await self.enqueue(
            job_type=JOB_PRODUCT_POST,
            coalesce_key=f"product:{int(product_id)}",
            priority=priority,
            payload=payload,
        )

    async def enqueue_product_post_by_link(
        self,
        telegram_link: str,
        *,
        reason: str = "price",
        notify: Optional[Dict[str, Any]] = None,
    ) -> Optional[TelegramSyncJob]:
        product_id = await asyncio.to_thread(self._product_id_by_link, telegram_link)
        if not product_id:
            return None
        return await self.enqueue_product_post(product_id, reason=reason, notify=notify)

    async def enqueue_used_catalog(self) -> TelegramSyncJob:
        return await self.enqueue(
            job_type=JOB_USED_CATALOG,
            coalesce_key=JOB_USED_CATALOG,
            priority=PRIORITY_CATALOG,
            payload={},
        )

    async def enqueue_availability(self) -> TelegramSyncJob:
        return await self.enqueue(
            job_type=JOB_AVAILABILITY,
            coalesce_key=JOB_AVAILABILITY,
            priority=PRIORITY_CATALOG,
            payload={},
        )

    async def enqueue_publish_post(
        self,
        post_id: str,
        *,
        signature_enabled: bool = True,
        force: bool = False,
    ) -> TelegramSyncJob:
        return await self.enqueue(
            job_type=JOB_PUBLISH_POST,
            coalesce_key=f"publish:{post_id}",
            priority=PRIORITY_PUBLISH,
            payload={
                "post_id": str(post_id),
                "signature_enabled": bool(signature_enabled),
                "force": bool(force),
            },
        )

    async def enqueue_story(self, story_id) -> TelegramSyncJob:
        return await self.enqueue(
            job_type=JOB_STORY,
            coalesce_key=f"story:{story_id}",
            priority=PRIORITY_PUBLISH,
            payload={"story_id": story_id},
        )

    async def enqueue_dashboard(self, chat_id: int) -> TelegramSyncJob:
        return await self.enqueue(
            job_type=JOB_DASHBOARD,
            coalesce_key=f"dashboard:{int(chat_id)}",
            priority=PRIORITY_DASHBOARD,
            payload={"chat_id": int(chat_id)},
        )

    async def wait_job(self, job_id: int, timeout: Optional[float] = None) -> TelegramSyncJob:
        """Ждать завершения задачи опросом БД: API и бот работают в разных event loop."""
        started = time.monotonic()
        while True:
            current = await asyncio.to_thread(self.store.get, int(job_id))
            if current and current.status in (STATUS_DONE, STATUS_FAILED):
                return current
            if timeout is not None and (time.monotonic() - started) >= timeout:
                return current or TelegramSyncJob(
                    id=int(job_id),
                    job_type="",
                    coalesce_key="",
                    priority=0,
                    status=STATUS_WAITING,
                )
            await asyncio.sleep(0.35)

    async def retry_failed(self) -> int:
        n = await asyncio.to_thread(self.store.retry_failed)
        self._signal_wake()
        return n

    async def reconcile_used_posts(self, *, include_unknown: bool = False) -> int:
        """Поставить в очередь посты, у которых статус БД расходится с последней синхронизацией.

        include_unknown=False на старте: без журнала успешной правки массово не трогаем канал.
        include_unknown=True по кнопке сверки: догоняем недоступные посты без записи синхронизации.
        """
        rows = await asyncio.to_thread(self._reconcile_loader)
        queued = 0
        for row in rows:
            status = (row.get("status") or "").strip()
            synced = (row.get("synced_status") or "").strip() or None
            if status == "unavailable" and synced != "unavailable":
                if synced is None and not include_unknown:
                    continue
                await self.enqueue_product_post(int(row["id"]), reason="reconcile")
                queued += 1
            elif status == "active" and synced == "unavailable":
                await self.enqueue_product_post(int(row["id"]), reason="reconcile")
                queued += 1
        await self.enqueue_used_catalog()
        await self.enqueue_availability()
        return queued

    async def _worker_loop(self) -> None:
        while True:
            try:
                pause = channel_pause_remaining()
                if pause > 0:
                    await asyncio.sleep(min(pause, 1.0))
                    continue
                job = await asyncio.to_thread(self.store.claim_next)
                if job is None:
                    if self._wake is not None:
                        self._wake.clear()
                        try:
                            await asyncio.wait_for(self._wake.wait(), timeout=self._poll_interval)
                        except asyncio.TimeoutError:
                            pass
                    else:
                        await asyncio.sleep(self._poll_interval)
                    continue
                logger.info(
                    "Telegram sync job start id=%s type=%s key=%s",
                    job.id,
                    job.job_type,
                    job.coalesce_key,
                )
                await self._process_job(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Telegram sync worker loop error")
                await asyncio.sleep(1.0)

    async def _process_job(self, job: TelegramSyncJob) -> None:
        try:
            if job.job_type == JOB_PRODUCT_POST:
                result = await self._process_product_post(job)
            elif job.job_type == JOB_USED_CATALOG:
                result = await self._process_used_catalog(job)
            elif job.job_type == JOB_AVAILABILITY:
                result = await self._process_availability(job)
            elif job.job_type == JOB_PUBLISH_POST:
                result = await self._process_publish_post(job)
            elif job.job_type == JOB_STORY:
                result = await self._process_story(job)
            elif job.job_type == JOB_DASHBOARD:
                result = await self._process_dashboard(job)
            else:
                result = ChannelWriteResult(
                    ok=False, permanent=True, error_kind="other", error=f"unknown job {job.job_type}"
                )
        except Exception as e:
            logger.exception("Telegram sync job failed id=%s type=%s", job.id, job.job_type)
            result = ChannelWriteResult(ok=False, error_kind="other", error=str(e)[:400], permanent=False)

        finished: TelegramSyncJob
        if result.ok:
            finished = await asyncio.to_thread(
                self.store.mark_done, job.id, checksum=job.payload.get("_checksum")
            )
        elif result.flood:
            retry_after = (result.retry_after or 1) + FLOOD_EXTRA_SECONDS
            pause_channel(retry_after)
            finished = await asyncio.to_thread(
                self.store.mark_waiting,
                job.id,
                retry_after=retry_after,
                error=result.error or "Flood",
                error_kind="flood",
            )
        elif result.permanent or job.attempts >= MAX_TRANSIENT_ATTEMPTS:
            finished = await asyncio.to_thread(
                self.store.mark_failed,
                job.id,
                error=result.error or error_kind_label(result.error_kind),
                error_kind=result.error_kind or "other",
            )
        else:
            backoff = min(30.0, 2.0 * max(1, job.attempts))
            finished = await asyncio.to_thread(
                self.store.mark_waiting,
                job.id,
                retry_after=backoff,
                error=result.error or "временная ошибка",
                error_kind=result.error_kind or "network",
            )
        await self._notify_finished(finished)

    async def _notify_finished(self, job: TelegramSyncJob) -> None:
        if job.status in (STATUS_DONE, STATUS_FAILED):
            for hook in list(self._completion_hooks):
                try:
                    maybe = hook(job)
                    if asyncio.iscoroutine(maybe):
                        await maybe
                except Exception:
                    logger.exception("Telegram sync completion hook failed")
            for notice in list(job.payload.get("notify") or []):
                try:
                    from app.services.price_sync_service import get_price_sync_service

                    await get_price_sync_service().on_telegram_job_finished(job, notice)
                except Exception:
                    logger.exception("Failed to update price sync dashboard from telegram job")
        elif job.status == STATUS_WAITING:
            for notice in list(job.payload.get("notify") or []):
                try:
                    from app.services.price_sync_service import get_price_sync_service

                    await get_price_sync_service().on_telegram_job_waiting(job, notice)
                except Exception:
                    logger.exception("Failed to update price sync dashboard on telegram wait")

    async def _process_product_post(self, job: TelegramSyncJob) -> ChannelWriteResult:
        product_id = int(job.payload.get("product_id") or 0)
        snapshot = await asyncio.to_thread(self._snapshot_loader, product_id)
        if not snapshot:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="no_link", error="товар не найден"
            )
        telegram_link = snapshot.get("telegram_link")
        message_id = extract_message_id(telegram_link)
        if not message_id:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="no_link", error="нет ссылки"
            )
        from app.services.settings_service import get_settings_service
        from app.utils.text_formatter import format_for_telegram, format_for_telegram_plain

        chat_id = get_settings_service().get_telegram_channel_id()
        if not chat_id:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="other", error="не задан канал"
            )
        source = render_product_source_text(
            snapshot.get("text") or "",
            price=snapshot.get("price"),
            status=snapshot.get("status"),
        )
        formatted = format_for_telegram(source, signature_enabled=True)
        plain = format_for_telegram_plain(source, signature_enabled=True)
        checksum = text_checksum(formatted)
        state = await asyncio.to_thread(self.store.get_post_state, product_id)
        if state and state.get("checksum") == checksum:
            job.payload["_checksum"] = checksum
            return ChannelWriteResult(ok=True, skipped=True)

        has_media = bool(snapshot.get("photos") or snapshot.get("videos"))
        bot = get_channel_bot(self._bot)
        if has_media:
            result = await edit_channel_caption(
                chat_id=chat_id,
                message_id=message_id,
                caption=formatted,
                parse_mode=ParseMode.MARKDOWN_V2,
                fallback_caption=plain,
                bot=bot,
                defer_flood=True,
            )
            if (
                not result.ok
                and not result.flood
                and result.error_kind not in ("network", "message_deleted")
            ):
                result = await edit_channel_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=formatted,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    fallback_text=plain,
                    bot=bot,
                    defer_flood=True,
                )
        else:
            result = await edit_channel_text(
                chat_id=chat_id,
                message_id=message_id,
                text=formatted,
                parse_mode=ParseMode.MARKDOWN_V2,
                fallback_text=plain,
                bot=bot,
                defer_flood=True,
            )
            if (
                not result.ok
                and not result.flood
                and result.error_kind not in ("network", "message_deleted")
            ):
                result = await edit_channel_caption(
                    chat_id=chat_id,
                    message_id=message_id,
                    caption=formatted,
                    parse_mode=ParseMode.MARKDOWN_V2,
                    fallback_caption=plain,
                    bot=bot,
                    defer_flood=True,
                )
        if result.ok:
            await asyncio.to_thread(
                self.store.save_post_state,
                product_id,
                checksum=checksum,
                status=snapshot.get("status"),
                price=snapshot.get("price"),
            )
            job.payload["_checksum"] = checksum
        return result

    async def _edit_catalog_chunk(
        self,
        *,
        chat_id: int | str,
        message_id: int,
        text: str,
        parse_mode: Optional[str] = "HTML",
        caption: bool = False,
    ) -> ChannelWriteResult:
        checksum = text_checksum(text)
        prev = await asyncio.to_thread(self.store.get_message_checksum, str(chat_id), int(message_id))
        if prev == checksum:
            return ChannelWriteResult(ok=True, skipped=True)
        bot = get_channel_bot(self._bot)
        if caption:
            result = await edit_channel_caption(
                chat_id=chat_id,
                message_id=message_id,
                caption=text,
                parse_mode=parse_mode,
                bot=bot,
                defer_flood=True,
            )
        else:
            result = await edit_channel_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                parse_mode=parse_mode,
                link_preview_disabled=True,
                bot=bot,
                defer_flood=True,
            )
        if result.ok:
            await asyncio.to_thread(
                self.store.save_message_checksum, str(chat_id), int(message_id), checksum
            )
        return result

    async def _process_used_catalog(self, job: TelegramSyncJob) -> ChannelWriteResult:
        from app.bot.utils.used_products_channel_updater import build_used_products_channel_chunks
        from app.bot.utils.used_products_lists import RESERVED_SLOT_TEXT
        from app.services.settings_service import get_settings_service

        chat_id = get_settings_service().get_telegram_channel_id()
        message_ids = get_settings_service().get_used_products_list_message_ids()
        if not chat_id or not message_ids:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="other", error="нет ID каталога"
            )
        chunks = await build_used_products_channel_chunks()
        if not chunks:
            chunks = [RESERVED_SLOT_TEXT]
        edited_ok = True
        last_error: Optional[ChannelWriteResult] = None
        for i, mid in enumerate(message_ids):
            chunk = chunks[i] if i < len(chunks) else RESERVED_SLOT_TEXT
            result = await self._edit_catalog_chunk(chat_id=chat_id, message_id=int(mid), text=chunk)
            if result.flood:
                return result
            if not result.ok:
                edited_ok = False
                last_error = result
        if edited_ok:
            return ChannelWriteResult(ok=True)
        return last_error or ChannelWriteResult(ok=False, error_kind="other", error="каталог не обновлён")

    async def _process_availability(self, job: TelegramSyncJob) -> ChannelWriteResult:
        from app.bot.utils.channel_updater import build_availability_channel_chunks
        from app.config.settings import AVAILABILITY_USE_CAPTION
        from app.services.settings_service import get_settings_service

        chat_id = get_settings_service().get_telegram_channel_id()
        if not chat_id:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="other", error="не задан канал"
            )
        message_ids, parts = await asyncio.to_thread(build_availability_channel_chunks)
        if not message_ids:
            return ChannelWriteResult(
                ok=False, permanent=True, error_kind="other", error="нет ID прайса"
            )
        edited_ok = True
        last_error: Optional[ChannelWriteResult] = None
        for i, mid in enumerate(message_ids):
            chunk = parts[i] if i < len(parts) else "—"
            result = await self._edit_catalog_chunk(
                chat_id=chat_id,
                message_id=int(mid),
                text=chunk,
                parse_mode="HTML",
                caption=bool(AVAILABILITY_USE_CAPTION),
            )
            if result.flood:
                return result
            if not result.ok:
                edited_ok = False
                last_error = result
        if edited_ok:
            return ChannelWriteResult(ok=True)
        return last_error or ChannelWriteResult(ok=False, error_kind="other", error="прайс не обновлён")

    async def _process_publish_post(self, job: TelegramSyncJob) -> ChannelWriteResult:
        from app.workers.telegram.publisher import publish_post_now

        post_id = str(job.payload.get("post_id") or "")
        force = bool(job.payload.get("force"))
        signature_enabled = bool(job.payload.get("signature_enabled", True))
        ok, detail, kind = await publish_post_now(
            post_id,
            signature_enabled=signature_enabled,
            force=force,
            bot=get_channel_bot(self._bot),
        )
        if ok:
            await self.enqueue_used_catalog()
            return ChannelWriteResult(ok=True)
        permanent = kind in ("message_deleted", "no_link", "bad_request", "other")
        flood = kind == "flood"
        retry_after = 0
        if flood and detail:
            from app.bot.utils.telegram_channel_client import parse_retry_seconds

            class _E(Exception):
                pass

            retry_after = parse_retry_seconds(_E(detail))
        return ChannelWriteResult(
            ok=False,
            flood=flood,
            retry_after=retry_after,
            permanent=permanent and not flood,
            error_kind=kind,
            error=detail,
        )

    async def _process_story(self, job: TelegramSyncJob) -> ChannelWriteResult:
        from app.workers.telegram.story_publisher import publish_story_now

        story_id = job.payload.get("story_id")
        ok, detail, kind = await publish_story_now(story_id, bot=get_channel_bot(self._bot))
        if ok:
            return ChannelWriteResult(ok=True)
        return ChannelWriteResult(
            ok=False,
            flood=kind == "flood",
            permanent=kind not in ("flood", "network"),
            error_kind=kind,
            error=detail,
        )

    async def _process_dashboard(self, job: TelegramSyncJob) -> ChannelWriteResult:
        from app.services.price_sync_service import get_price_sync_service

        chat_id = int(job.payload.get("chat_id") or 0)
        bot = get_channel_bot(self._bot)
        ok, detail, kind = await get_price_sync_service().apply_dashboard_text(bot, chat_id)
        if ok:
            return ChannelWriteResult(ok=True)
        return ChannelWriteResult(
            ok=False,
            flood=kind == "flood",
            permanent=kind not in ("flood", "network", "markup"),
            error_kind=kind,
            error=detail,
        )


_telegram_sync_service: Optional[TelegramSyncService] = None


def get_telegram_sync_service() -> TelegramSyncService:
    global _telegram_sync_service
    if _telegram_sync_service is None:
        _telegram_sync_service = TelegramSyncService()
    return _telegram_sync_service


def set_telegram_sync_service(service: Optional[TelegramSyncService]) -> None:
    global _telegram_sync_service
    _telegram_sync_service = service
