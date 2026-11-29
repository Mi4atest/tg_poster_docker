"""Единый кэш сводки кабинета Авито (1 строка)."""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, JSON

from app.db.database import Base


class AvitoCabinetSnapshot(Base):
    __tablename__ = "avito_cabinet_snapshot"

    id = Column(Integer, primary_key=True, default=1)
    payload = Column(JSON, nullable=False, default=dict)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    fast_updated_at = Column(DateTime, nullable=True)
    slow_updated_at = Column(DateTime, nullable=True)
