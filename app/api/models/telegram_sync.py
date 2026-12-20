from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.db.database import Base


class TelegramSyncQueue(Base):
    """Постоянная очередь записи в Telegram-канал."""

    __tablename__ = "telegram_sync_queue"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_type = Column(String(32), nullable=False)
    coalesce_key = Column(String(128), nullable=False)
    priority = Column(Integer, nullable=False, default=50)
    status = Column(String(16), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    last_error_kind = Column(String(32), nullable=True)
    state_version = Column(Integer, nullable=False, default=1)
    payload = Column(Text, nullable=True)
    checksum = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TelegramPostSyncState(Base):
    """Последняя успешная синхронизация поста товара с каналом."""

    __tablename__ = "telegram_post_sync_state"

    product_id = Column(Integer, primary_key=True)
    checksum = Column(String(64), nullable=True)
    synced_status = Column(String(32), nullable=True)
    synced_price = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TelegramMessageSyncState(Base):
    """Последний успешно отправленный текст сообщения канала (каталог/прайс)."""

    __tablename__ = "telegram_message_sync_state"

    chat_id = Column(String(64), primary_key=True)
    message_id = Column(Integer, primary_key=True)
    checksum = Column(String(64), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
