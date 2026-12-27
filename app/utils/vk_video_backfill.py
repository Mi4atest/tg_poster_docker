"""Догрузка одного видео на стену VK и в товар после временного 807."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import text

from app.config.settings import MEDIA_DIR
from app.db.database import SessionLocal
from app.db.post_queries import fetch_post, fetch_product_row_by_post_id, insert_publication_log
from app.utils.vk_flood_gate import flood_until
from app.utils.vk_video_limit import is_vk_video_upload_limit_error

logger = logging.getLogger(__name__)

LIMIT_RETRY_MINUTES = 20
ERROR_RETRY_MINUTES = 5
MAX_ATTEMPTS = 40


def enqueue_vk_video_backfill(post_id: str) -> bool:
    """Поставить пост в очередь догрузки видео, если такой pending ещё нет."""
    db = SessionLocal()
    try:
        existing = db.execute(
            text(
                """
                SELECT id FROM vk_video_backfill
                WHERE post_id = :post_id AND status IN ('pending', 'running')
                LIMIT 1
                """
            ),
            {"post_id": post_id},
        ).first()
        if existing:
            return True
        db.execute(
            text(
                """
                INSERT INTO vk_video_backfill (
                    post_id, status, wall_done, market_done, attempts,
                    next_retry_at, created_at, updated_at
                ) VALUES (
                    :post_id, 'pending', FALSE, FALSE, 0,
                    NOW(), NOW(), NOW()
                )
                """
            ),
            {"post_id": post_id},
        )
        db.commit()
        logger.info("Queued VK video backfill for post %s", post_id)
        return True
    except Exception as exc:
        logger.error("Failed to enqueue VK video backfill for %s: %s", post_id, exc)
        try:
            db.rollback()
        except Exception:
            pass
        return False
    finally:
        db.close()


def recover_stale_backfill_jobs() -> int:
    db = SessionLocal()
    try:
        result = db.execute(
            text(
                """
                UPDATE vk_video_backfill
                SET status = 'pending', updated_at = NOW()
                WHERE status = 'running'
                """
            )
        )
        db.commit()
        return int(result.rowcount or 0)
    except Exception as exc:
        logger.warning("VK video backfill recover failed: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
        return 0
    finally:
        db.close()


def _claim_due_job() -> Optional[dict]:
    db = SessionLocal()
    try:
        row = (
            db.execute(
                text(
                    """
                    SELECT id, post_id, video_id, video_owner_id, wall_done, market_done, attempts
                    FROM vk_video_backfill
                    WHERE status = 'pending'
                      AND (next_retry_at IS NULL OR next_retry_at <= NOW())
                    ORDER BY id
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """
                )
            )
            .mappings()
            .first()
        )
        if not row:
            db.rollback()
            return None
        db.execute(
            text(
                """
                UPDATE vk_video_backfill
                SET status = 'running', attempts = attempts + 1, updated_at = NOW()
                WHERE id = :id
                """
            ),
            {"id": row["id"]},
        )
        db.commit()
        return dict(row)
    except Exception as exc:
        logger.error("VK video backfill claim failed: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
        return None
    finally:
        db.close()


def _update_job(job_id: int, **fields: Any) -> None:
    if not fields:
        return
    assignments = ", ".join(f"{key} = :{key}" for key in fields)
    payload = dict(fields)
    payload["id"] = job_id
    db = SessionLocal()
    try:
        db.execute(
            text(
                f"UPDATE vk_video_backfill SET {assignments}, updated_at = NOW() WHERE id = :id"
            ),
            payload,
        )
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise
    finally:
        db.close()


def _postpone_pending(minutes: int, error: str) -> None:
    db = SessionLocal()
    try:
        db.execute(
            text(
                """
                UPDATE vk_video_backfill
                SET status = 'pending',
                    next_retry_at = NOW() + (:minutes * INTERVAL '1 minute'),
                    last_error = :error,
                    updated_at = NOW()
                WHERE status IN ('pending', 'running')
                """
            ),
            {"minutes": int(minutes), "error": (error or "")[:2000]},
        )
        db.commit()
    except Exception as exc:
        logger.error("VK video backfill postpone failed: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        db.close()


def _local_video_path(storage_path: Optional[str]) -> Optional[str]:
    if not storage_path:
        return None
    post_dir = MEDIA_DIR / str(storage_path)
    for name in ("video_0.mp4", "video_0.mov"):
        path = post_dir / name
        try:
            if path.is_file() and path.stat().st_size > 0:
                return str(path)
        except Exception:
            continue
    return None


def _parse_wall_post_id(vk_post_id: Optional[str]) -> Optional[tuple[int, int]]:
    raw = str(vk_post_id or "").strip()
    if "_" not in raw:
        return None
    owner_s, post_s = raw.split("_", 1)
    try:
        return int(owner_s), int(post_s)
    except ValueError:
        return None


def _attachment_string(post: dict) -> str:
    parts = []
    for att in post.get("attachments") or []:
        typ = att.get("type")
        obj = att.get(typ) or {}
        if typ and obj.get("id") is not None:
            parts.append(f"{typ}{obj.get('owner_id')}_{obj.get('id')}")
    return ",".join(parts)


def _wall_has_video(post: dict) -> bool:
    for att in post.get("attachments") or []:
        if att.get("type") == "video":
            return True
    return False


def _market_video_ids(item: dict) -> list[int]:
    ids = []
    for video in item.get("videos") or []:
        vid = video.get("id")
        if vid is not None:
            ids.append(int(vid))
    return ids


def _load_wall_post(wall_api, owner_id: int, post_id: int) -> dict:
    raw = wall_api.wall.getById(posts=f"{owner_id}_{post_id}")
    posts = raw if isinstance(raw, list) else (raw.get("items") or [])
    return posts[0] if posts else {}


def _load_market_item(market_api, group_id: int, item_id: int) -> dict:
    raw = market_api.market.getById(
        item_ids=f"-{group_id}_{item_id}",
        extended=1,
    )
    items = raw.get("items") if isinstance(raw, dict) else raw
    return items[0] if items else {}


async def process_due_backfill() -> Optional[str]:
    """Одна попытка догрузки. При 807 откладывает всю очередь, без серии повторов."""
    until = flood_until()
    if until:
        return None

    job = _claim_due_job()
    if not job:
        return None

    post_id = job["post_id"]
    job_id = int(job["id"])

    db = SessionLocal()
    try:
        post = fetch_post(db, post_id)
        product = fetch_product_row_by_post_id(db, post_id)
    finally:
        db.close()

    if not post:
        _update_job(job_id, status="failed", last_error="post not found")
        return f"failed missing post {post_id}"

    from app.services.settings_service import get_settings_service
    from app.workers.vk.product_publisher import VKProductPublisher
    from app.workers.vk.publisher import VKPublisher

    wall_pub = VKPublisher()
    market_pub = VKProductPublisher()
    market_needed = False
    try:
        market_needed = bool(get_settings_service().is_vk_market_publish_allowed())
    except Exception:
        market_needed = True
    vk_product_id = product.get("vk_product_id") if product else None
    if not vk_product_id:
        market_needed = False

    wall_ids = _parse_wall_post_id(getattr(post, "vk_post_id", None))
    wall_needed = bool(getattr(post, "is_published_vk", False) and wall_ids)
    if not wall_needed and not market_needed:
        _update_job(
            job_id,
            status="pending",
            next_retry_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=ERROR_RETRY_MINUTES),
            last_error="waiting for wall or market publication",
        )
        return f"waiting {post_id}"

    video_id = job.get("video_id")
    video_owner_id = job.get("video_owner_id") or -wall_pub.group_id
    temp_file = None
    try:
        if not video_id:
            local_path = _local_video_path(getattr(post, "storage_path", None))
            if local_path:
                temp_file = f"/tmp/vk_backfill_{job_id}.mp4"
                with open(local_path, "rb") as src, open(temp_file, "wb") as dst:
                    dst.write(src.read())
            else:
                videos = list(getattr(post, "videos", None) or [])
                if not videos:
                    _update_job(job_id, status="done", last_error="post has no videos")
                    return f"skip no videos {post_id}"
                video_data = await wall_pub._download_telegram_file_with_retry(videos[0])
                if not video_data:
                    raise RuntimeError("failed to download video for backfill")
                temp_file = f"/tmp/vk_backfill_{job_id}.mp4"
                with open(temp_file, "wb") as dst:
                    dst.write(video_data)

            upload_result = await wall_pub._upload_video_with_retry(
                temp_file,
                getattr(post, "name", None) or "VK video",
                "VK video backfill",
            )
            video_id = int(upload_result["video_id"])
            video_owner_id = int(upload_result.get("owner_id") or -wall_pub.group_id)
            _update_job(job_id, video_id=video_id, video_owner_id=video_owner_id)

        wall_done = bool(job.get("wall_done"))
        market_done = bool(job.get("market_done")) or not market_needed

        if wall_needed and not wall_done:
            owner_id, wall_post_id = wall_ids
            wall_post = _load_wall_post(wall_pub.vk, owner_id, wall_post_id)
            if _wall_has_video(wall_post):
                wall_done = True
            else:
                atts = _attachment_string(wall_post)
                video_att = f"video{video_owner_id}_{video_id}"
                if video_att not in atts:
                    atts = ",".join([part for part in (atts, video_att) if part])
                wall_pub.vk.wall.edit(
                    owner_id=owner_id,
                    post_id=wall_post_id,
                    message=wall_post.get("text") or "",
                    attachments=atts,
                )
                wall_done = True

        if market_needed and not market_done:
            item = _load_market_item(market_pub.vk, market_pub.group_id, int(vk_product_id))
            if _market_video_ids(item):
                market_done = True
            else:
                market_pub.vk.market.edit(
                    owner_id=-market_pub.group_id,
                    item_id=int(vk_product_id),
                    video_ids=str(video_id),
                )
                item = _load_market_item(market_pub.vk, market_pub.group_id, int(vk_product_id))
                market_done = int(video_id) in _market_video_ids(item)
                if not market_done:
                    raise RuntimeError("market.edit did not attach video")

        if wall_needed and not wall_ids:
            wall_done = False

        finished = (wall_done or not wall_needed) and market_done
        if finished:
            _update_job(
                job_id,
                status="done",
                wall_done=True if wall_done or not wall_needed else False,
                market_done=True,
                last_error=None,
                video_id=video_id,
                video_owner_id=video_owner_id,
            )
            db = SessionLocal()
            try:
                insert_publication_log(
                    db,
                    post_id,
                    "vk",
                    "success",
                    f"Backfilled shared video {video_id} wall={wall_done} market={market_done}",
                )
                db.commit()
            finally:
                db.close()
            return f"done {post_id} video={video_id}"

        _update_job(
            job_id,
            status="pending",
            wall_done=wall_done,
            market_done=market_done,
            video_id=video_id,
            video_owner_id=video_owner_id,
            next_retry_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=ERROR_RETRY_MINUTES),
            last_error="partial attach, will retry",
        )
        return f"partial {post_id}"
    except Exception as exc:
        err = str(exc)
        if is_vk_video_upload_limit_error(exc):
            _postpone_pending(LIMIT_RETRY_MINUTES, err)
            logger.warning(
                "VK video upload still blocked (807); backfill postponed %s min",
                LIMIT_RETRY_MINUTES,
            )
            return f"807 postponed {post_id}"
        attempts = int(job.get("attempts") or 0) + 1
        status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
        _update_job(
            job_id,
            status=status,
            last_error=err[:2000],
            next_retry_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=ERROR_RETRY_MINUTES),
        )
        logger.error("VK video backfill failed for %s: %s", post_id, err)
        return f"{status} {post_id}: {err[:120]}"
    finally:
        if temp_file and os.path.exists(temp_file):
            os.unlink(temp_file)
