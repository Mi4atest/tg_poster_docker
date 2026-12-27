"""Очередь догрузки видео на стену и в товар VK после ошибки 807."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text

from app.db.database import Base


class VkVideoBackfill(Base):
    __tablename__ = "vk_video_backfill"

    id = Column(Integer, primary_key=True, autoincrement=True)
    post_id = Column(String, nullable=False, index=True)
    status = Column(String(32), nullable=False, default="pending", index=True)
    video_id = Column(Integer, nullable=True)
    video_owner_id = Column(Integer, nullable=True)
    wall_done = Column(Boolean, nullable=False, default=False)
    market_done = Column(Boolean, nullable=False, default=False)
    attempts = Column(Integer, nullable=False, default=0)
    next_retry_at = Column(DateTime, nullable=True, index=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
