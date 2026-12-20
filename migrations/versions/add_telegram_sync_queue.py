"""Очередь синхронизации Telegram-канала.

Revision ID: add_telegram_sync_queue
Revises: add_avito_market_daily
Create Date: 2026-12-20
"""
from alembic import op


revision = "add_telegram_sync_queue"
down_revision = "add_avito_market_daily"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS telegram_sync_queue (
            id SERIAL PRIMARY KEY,
            job_type VARCHAR(32) NOT NULL,
            coalesce_key VARCHAR(128) NOT NULL,
            priority INTEGER NOT NULL DEFAULT 50,
            status VARCHAR(16) NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TIMESTAMP,
            last_error TEXT,
            last_error_kind VARCHAR(32),
            state_version INTEGER NOT NULL DEFAULT 1,
            payload TEXT,
            checksum VARCHAR(64),
            created_at TIMESTAMP,
            updated_at TIMESTAMP
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_telegram_sync_queue_ready
        ON telegram_sync_queue (status, next_attempt_at, priority, id)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_telegram_sync_queue_coalesce
        ON telegram_sync_queue (coalesce_key, status)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS telegram_post_sync_state (
            product_id INTEGER PRIMARY KEY,
            checksum VARCHAR(64),
            synced_status VARCHAR(32),
            synced_price VARCHAR,
            updated_at TIMESTAMP
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS telegram_message_sync_state (
            chat_id VARCHAR(64) NOT NULL,
            message_id INTEGER NOT NULL,
            checksum VARCHAR(64),
            updated_at TIMESTAMP,
            PRIMARY KEY (chat_id, message_id)
        )
        """
    )


def downgrade():
    op.execute("DROP TABLE IF EXISTS telegram_message_sync_state")
    op.execute("DROP TABLE IF EXISTS telegram_post_sync_state")
    op.execute("DROP INDEX IF EXISTS ix_telegram_sync_queue_coalesce")
    op.execute("DROP INDEX IF EXISTS ix_telegram_sync_queue_ready")
    op.execute("DROP TABLE IF EXISTS telegram_sync_queue")
