from fastapi import APIRouter, Depends, HTTPException, status, Body, Response, Query, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Optional
from datetime import datetime, timezone
import logging
import os
import re
import unicodedata

from pydantic import BaseModel

from app.db.database import get_db
from app.api.models.post import Post, PublicationLog
from app.api.schemas.post import PostCreate, Post as PostSchema, PostSearchList
from app.config.settings import MEDIA_DIR, MEDIA_STRUCTURE
from app.integrations.avito.errors import AvitoAutoCreateUnavailableError
from app.services.media_persist_service import persist_post_media, write_post_sidecar

router = APIRouter()
logger = logging.getLogger(__name__)


def _fetch_post_row(db: Session, post_id: str) -> Optional[dict]:
    row = (
        db.execute(text("SELECT * FROM posts WHERE id = :id LIMIT 1"), {"id": post_id})
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _vk_story_published(db: Session, post_id: str) -> bool:
    row = db.execute(
        text(
            """
            SELECT 1
            FROM stories
            WHERE post_id = :id AND platform = 'vk' AND is_published = true
            LIMIT 1
            """
        ),
        {"id": post_id},
    ).first()
    return row is not None


def _row_as_post_schema(db: Session, row: dict) -> PostSchema:
    data = dict(row)
    if data.get("photos") is None:
        data["photos"] = []
    if data.get("videos") is None:
        data["videos"] = []
    data["logs"] = []
    if "is_published_vk_story" not in data or data.get("is_published_vk_story") is None:
        data["is_published_vk_story"] = _vk_story_published(db, data["id"])
    else:
        data["is_published_vk_story"] = bool(data["is_published_vk_story"])
    return PostSchema.model_validate(data)


def _post_id_to_schema(db: Session, post_id: str) -> PostSchema:
    """Схема поста без lazy-load publication_logs (избегаем 500 и лишних запросов)."""
    row = _fetch_post_row(db, post_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return _row_as_post_schema(db, row)


class PublishPostOptions(BaseModel):
    signature_enabled: Optional[bool] = None

def generate_post_name(text: str, max_length: int = 70) -> str:
    """Generate a post name from the first words of the text with timestamp."""
    from datetime import datetime
    
    # Берем больше слов для информативности
    words = text.split()
    name = " ".join(words[:8])  # Take first 8 words instead of 5
    
    # Добавляем временную метку для уникальности
    timestamp = datetime.now().strftime("%d%m%H%M")
    
    # Обрезаем название, оставляя место для временной метки
    if len(name) > (max_length - 10):
        name = name[:(max_length - 10)] + "..."
    
    # Добавляем временную метку в конец названия
    name = f"{name} [{timestamp}]"
    
    return name

def ascii_storage_name(post_name: str) -> str:
    """Каталог на диске без emoji/кириллицы — Graph API не качает non-ASCII URI."""
    raw = (post_name or "").replace(" ", "_").replace("/", "_")
    raw = unicodedata.normalize("NFKD", raw)
    raw = raw.encode("ascii", "ignore").decode("ascii")
    raw = re.sub(r"[^A-Za-z0-9._-]+", "_", raw)
    raw = re.sub(r"_+", "_", raw).strip("._-")
    return (raw[:80] or "post")


def create_storage_path(post_name: str) -> str:
    """Create a storage path for the post based on current date and post name."""
    now = datetime.now()
    path = MEDIA_STRUCTURE.format(
        year=now.strftime("%Y"),
        month=now.strftime("%m"),
        day=now.strftime("%d"),
        post_name=ascii_storage_name(post_name),
    )
    full_path = MEDIA_DIR / path
    os.makedirs(full_path, exist_ok=True)
    return path


def _persist_created_post_media(
    storage_path: str,
    text: str,
    photos: list,
    videos: list,
    post_id: str,
) -> None:
    persist_result = persist_post_media(storage_path, photos, videos)
    write_post_sidecar(
        storage_path,
        text,
        photos=photos,
        videos=videos,
        persist_result=persist_result,
    )
    if persist_result.get("errors"):
        logger.warning(
            "Post %s created but media persist incomplete: %s",
            post_id,
            persist_result["errors"],
        )


@router.post("/", response_model=PostSchema, status_code=status.HTTP_201_CREATED)
def create_post(
    post_data: PostCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Create a new post."""
    # Generate post name from text
    post_name = generate_post_name(post_data.text)

    # Create storage path
    storage_path = create_storage_path(post_name)

    # Ensure photos and videos are lists
    photos = post_data.photos if isinstance(post_data.photos, list) else []
    videos = post_data.videos if isinstance(post_data.videos, list) else []

    # Create post object
    db_post = Post(
        text=post_data.text,
        photos=photos,
        videos=videos,
        name=post_name,
        storage_path=storage_path,
        avito_draft=post_data.avito_draft if isinstance(post_data.avito_draft, dict) else None,
    )

    # Save post to database
    db.add(db_post)
    db.flush()
    post_id = db_post.id
    created_at = db_post.created_at
    updated_at = db_post.updated_at
    db.commit()

    write_post_sidecar(storage_path, post_data.text, photos=photos, videos=videos)
    background_tasks.add_task(
        _persist_created_post_media,
        storage_path,
        post_data.text,
        list(photos),
        list(videos),
        post_id,
    )

    result = PostSchema.model_validate(
        {
            "id": post_id,
            "text": post_data.text,
            "created_at": created_at,
            "updated_at": updated_at,
            "photos": photos,
            "videos": videos,
            "is_published_vk": False,
            "is_published_telegram": False,
            "is_published_instagram": False,
            "is_published_max": False,
            "is_published_avito": False,
            "published_vk_at": None,
            "published_telegram_at": None,
            "published_instagram_at": None,
            "published_max_at": None,
            "published_avito_at": None,
            "storage_path": storage_path,
            "name": post_name,
            "telegram_link": None,
            "max_link": None,
            "max_share_url": None,
            "instagram_link": None,
            "instagram_media_id": None,
            "avito_item_id": None,
            "avito_url": None,
            "avito_draft": post_data.avito_draft if isinstance(post_data.avito_draft, dict) else None,
            "logs": [],
        }
    )
    return result

@router.get("/archive/summary")
def get_archive_summary(db: Session = Depends(get_db)):
    """Lightweight aggregate for archive tree: counts per (year, month, day) in MSK."""
    from app.services.archive_service import query_archive_summary

    return {"buckets": query_archive_summary(db)}


@router.get("/archive/day")
def get_archive_day(year: int, month: int, day: int, db: Session = Depends(get_db)):
    """Lightweight list of posts for a specific Moscow day (no logs, no full text)."""
    from app.services.archive_service import query_archive_day

    return {"posts": query_archive_day(db, year, month, day)}


def _pending_posts_filter(query):
    """Черновики: не опубликованы в основных сетях и не в очереди публикации."""
    from sqlalchemy import or_

    from app.utils.vk_market_sync import POST_ID_FOR_NEW_PRODUCTS

    return query.filter(
        Post.id != POST_ID_FOR_NEW_PRODUCTS,
        Post.is_published_vk.is_(False),
        Post.is_published_telegram.is_(False),
        Post.is_published_instagram.is_(False),
        Post.is_published_max.is_(False),
        or_(Post.in_queue.is_(False), Post.in_queue.is_(None)),
    )


@router.get("/pending/count")
def get_pending_count(db: Session = Depends(get_db)):
    """Количество черновиков (лёгкий запрос для главного меню)."""
    count = _pending_posts_filter(db.query(Post)).count()
    return {"count": count}


@router.get("/pending")
def get_pending_posts(db: Session = Depends(get_db)):
    """Список черновиков без загрузки всей таблицы posts.

    Порядок: от старых к новым (FIFO) — так же идут конвейер медиа и «в очередь».
    """
    rows = (
        _pending_posts_filter(db.query(Post))
        .order_by(Post.created_at.asc(), Post.id.asc())
        .all()
    )
    return {
        "posts": [
            {
                "id": r.id,
                "name": r.name,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "photos": r.photos or [],
                "videos": r.videos or [],
            }
            for r in rows
        ]
    }


@router.get("/", response_model=PostSearchList)
def get_posts(
    search: str = Query(..., min_length=1, max_length=200),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Search posts by text or date (lightweight response, capped limit)."""
    from app.services.archive_service import POST_SEARCH_LIMIT_MAX, query_posts_search

    posts = query_posts_search(
        db,
        search.strip(),
        skip=skip,
        limit=min(limit, POST_SEARCH_LIMIT_MAX),
    )
    return {"posts": posts}

@router.get("/{post_id}", response_model=PostSchema)
def get_post(post_id: str, db: Session = Depends(get_db)):
    """Get a specific post by ID."""
    row = _fetch_post_row(db, post_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return _row_as_post_schema(db, row)


@router.get("/{post_id}/card", response_model=PostSchema)
def get_post_card(
    post_id: str,
    truncate: int = 1200,
    db: Session = Depends(get_db),
):
    """Fast card view for UI: fetches only a truncated text snippet."""
    # #region SQL that avoids returning huge TEXT blobs
    row = (
        db.execute(
            text(
                """
                SELECT
                    id,
                    LEFT(text, :trunc) AS text,
                    created_at,
                    updated_at,
                    photos,
                    videos,
                    is_published_vk,
                    is_published_telegram,
                    is_published_instagram,
                    is_published_max,
                    is_published_avito,
                    published_vk_at,
                    published_telegram_at,
                    published_instagram_at,
                    published_max_at,
                    published_avito_at,
                    telegram_link,
                    vk_post_link,
                    instagram_link,
                    max_link,
                    max_share_url,
                    avito_url,
                    name,
                    EXISTS (
                        SELECT 1 FROM stories s
                        WHERE s.post_id = posts.id
                          AND s.platform = 'vk'
                          AND s.is_published = true
                    ) AS is_published_vk_story
                FROM posts
                WHERE id = :id
                LIMIT 1
                """
            ),
            {"id": post_id, "trunc": int(truncate)},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return _row_as_post_schema(db, dict(row))

@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_post(post_id: str, db: Session = Depends(get_db)):
    """Delete a post."""
    from app.utils.vk_market_sync import POST_ID_FOR_NEW_PRODUCTS

    if post_id == POST_ID_FOR_NEW_PRODUCTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Служебный пост синхронизации новых товаров нельзя удалить как черновик.",
        )

    post = db.query(Post).filter(Post.id == post_id).first()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    storage_path = post.storage_path

    from app.api.models.product import Product

    db.query(Product).filter(Product.post_id == post_id).delete(synchronize_session=False)
    db.delete(post)
    db.commit()

    # Delete post files
    post_dir = MEDIA_DIR / storage_path
    if os.path.exists(post_dir):
        import shutil
        shutil.rmtree(post_dir)

    return None

@router.post("/{post_id}", response_model=PostSchema)
async def update_post(
    post_id: str,
    data: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Update a post. Скачивание медиа на диск — в фоне (как при create)."""
    # Проверяем, что это запрос на обновление
    if data.get("_method") != "update":
        raise HTTPException(status_code=400, detail="Invalid request method")

    # Получаем пост из базы данных
    post = db.query(Post).filter(Post.id == post_id).first()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")

    # Обновляем поля поста
    if "text" in data:
        post.text = data["text"]
        # Обновляем имя поста на основе нового текста
        post.name = generate_post_name(data["text"])

    media_changed = False
    if "photos" in data:
        post.photos = data["photos"]
        media_changed = True

    if "videos" in data:
        post.videos = data["videos"]
        media_changed = True

    if "avito_draft" in data and isinstance(data["avito_draft"], dict):
        post.avito_draft = data["avito_draft"]

    # Обновляем время изменения
    post.updated_at = datetime.now(timezone.utc)

    # Сохраняем изменения в базе данных
    db.commit()
    db.refresh(post)

    if not post.storage_path:
        year = datetime.now().strftime("%Y")
        month = datetime.now().strftime("%m")
        day = datetime.now().strftime("%d")
        post.storage_path = f"{year}/{month}/{day}/{post.name}"
        db.commit()

    storage_path = post.storage_path
    text = post.text or ""
    photos = list(post.photos or [])
    videos = list(post.videos or [])

    # Быстрый sidecar без скачивания файлов; тяжёлый persist — в фоне.
    write_post_sidecar(storage_path, text, photos=photos, videos=videos)
    if media_changed or photos or videos:
        background_tasks.add_task(
            _persist_created_post_media,
            storage_path,
            text,
            photos,
            videos,
            post_id,
        )

    return _post_id_to_schema(db, post_id)

@router.post("/{post_id}/publish/{platform}", response_model=PostSchema)
async def publish_post(
    post_id: str,
    platform: str,
    options: Optional[PublishPostOptions] = Body(default=None),
    db: Session = Depends(get_db),
):
    """Publish a post to a specific platform."""
    post = db.query(Post).filter(Post.id == post_id).first()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")

    if platform not in ["vk", "telegram", "instagram", "max", "avito"]:
        raise HTTPException(status_code=400, detail="Invalid platform")

    # Call the appropriate worker to publish the post
    success = False
    signature_enabled = True  # По умолчанию включено
    if options and options.signature_enabled is not None:
        signature_enabled = bool(options.signature_enabled)

    try:
        if platform == "vk":
            from app.workers.vk.publisher import publish_post_to_vk
            success = await publish_post_to_vk(post_id, signature_enabled=signature_enabled)
        elif platform == "telegram":
            from app.workers.telegram.publisher import publish_post_to_telegram
            success = await publish_post_to_telegram(
                post_id, signature_enabled=signature_enabled, force=True
            )
        elif platform == "instagram":
            from app.workers.instagram.publisher import publish_post_to_instagram
            success = await publish_post_to_instagram(post_id)
        elif platform == "max":
            from app.workers.max.publisher import publish_post_to_max
            success = await publish_post_to_max(post_id, signature_enabled=signature_enabled)
        elif platform == "avito":
            from app.workers.avito.publisher import publish_post_to_avito
            success = await publish_post_to_avito(post_id, signature_enabled=signature_enabled)

        if not success:
            # If the worker failed, add an error log
            log = PublicationLog(
                post_id=post.id,
                platform=platform,
                status="error",
                message=f"Failed to publish to {platform}"
            )
            db.add(log)
            db.commit()

            raise HTTPException(status_code=500, detail=f"Failed to publish to {platform}")
    except AvitoAutoCreateUnavailableError as e:
        log = PublicationLog(
            post_id=post.id,
            platform=platform,
            status="error",
            message=e.user_message[:2000],
        )
        db.add(log)
        db.commit()
        raise HTTPException(status_code=422, detail=e.user_message)
    except HTTPException:
        raise
    except Exception as e:
        # If an exception occurred, add an error log
        log = PublicationLog(
            post_id=post.id,
            platform=platform,
            status="error",
            message=str(e)
        )
        db.add(log)
        db.commit()

        raise HTTPException(status_code=500, detail=str(e))

    return _post_id_to_schema(db, post_id)

@router.get("/export/telegram")
def export_telegram_posts(db: Session = Depends(get_db), format: str = "txt"):
    """Export published Telegram posts with links.
    
    Args:
        format: Export format - 'txt' or 'csv' (default: 'txt')
    
    Returns:
        Text file with posts in format: {post.name} - {post.telegram_link}
    """
    # Get only published posts with Telegram links
    posts = db.query(Post).filter(
        Post.is_published_telegram == True,
        Post.telegram_link.isnot(None),
        Post.telegram_link != ""
    ).order_by(Post.published_telegram_at.desc()).all()
    
    if format.lower() == "csv":
        # CSV format
        lines = ["Post Name,Telegram Link"]
        for post in posts:
            name = (post.name or "Без названия").replace(",", ";")  # Replace commas to avoid CSV issues
            link = post.telegram_link or ""
            lines.append(f"{name},{link}")
        
        content = "\n".join(lines)
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=telegram_posts_export.csv"}
        )
    else:
        # TXT format (default)
        lines = []
        for post in posts:
            name = post.name or "Без названия"
            link = post.telegram_link or ""
            if link:
                lines.append(f"{name} - {link}")
        
        content = "\n".join(lines)
        return Response(
            content=content,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=telegram_posts_export.txt"}
        )
