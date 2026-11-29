"""Кэш статистики объявлений Авито (7 дней + ставка + ошибки цены)."""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Index, Integer, String

from app.db.database import Base


class AvitoItemStats(Base):
    __tablename__ = "avito_item_stats"

    avito_item_id = Column(BigInteger, primary_key=True)
    views_7d = Column(Integer, nullable=True)
    favorites_7d = Column(Integer, nullable=True)
    contacts_7d = Column(Integer, nullable=True)
    spending_7d_kop = Column(Integer, nullable=True)
    bid_penny = Column(Integer, nullable=True)
    avito_status = Column(String(32), nullable=True)
    last_price_error = Column(String(255), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (Index("ix_avito_item_stats_updated_at", "updated_at"),)
