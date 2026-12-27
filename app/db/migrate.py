import logging
from sqlalchemy import inspect, text
from sqlalchemy.exc import ProgrammingError

from app.db.database import engine, SessionLocal
from app.config.settings import DATABASE_URL

logger = logging.getLogger(__name__)

def check_and_add_column_if_missing():
    """Проверяет наличие колонки telegram_link и добавляет её, если отсутствует."""
    try:
        inspector = inspect(engine)
        columns = [col['name'] for col in inspector.get_columns('posts')]
        
        if 'telegram_link' not in columns:
            logger.info("Колонка telegram_link отсутствует. Добавляю...")
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE posts ADD COLUMN telegram_link VARCHAR"))
                conn.commit()
            logger.info("Колонка telegram_link успешно добавлена")
            return True
        else:
            logger.info("Колонка telegram_link уже существует")
            return False
    except Exception as e:
        logger.error(f"Ошибка при проверке/добавлении колонки telegram_link: {e}")
        return False


def check_and_add_max_columns_if_missing():
    """Проверяет наличие Max-колонок и добавляет отсутствующие."""
    try:
        inspector = inspect(engine)
        columns = [col["name"] for col in inspector.get_columns("posts")]
        statements = []
        if "is_published_max" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN is_published_max BOOLEAN DEFAULT FALSE")
        if "published_max_at" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN published_max_at TIMESTAMP")
        if "max_link" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN max_link VARCHAR")
        product_columns = [col["name"] for col in inspector.get_columns("products")]
        if "max_link" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN max_link VARCHAR")
        if "max_share_url" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN max_share_url VARCHAR")
        if "max_share_url" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN max_share_url VARCHAR")
        if "avito_item_id" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN avito_item_id VARCHAR")
        if "avito_url" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN avito_url VARCHAR")
        if "avito_draft" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN avito_draft JSON")
        if "is_published_avito" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN is_published_avito BOOLEAN DEFAULT FALSE")
        if "published_avito_at" not in columns:
            statements.append("ALTER TABLE posts ADD COLUMN published_avito_at TIMESTAMP")
        if "avito_item_id" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN avito_item_id VARCHAR")
        if "avito_url" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN avito_url VARCHAR")
        if statements:
            with engine.connect() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
                conn.commit()
            logger.info("Max колонки добавлены: %s", ", ".join(statements))
            return True
        logger.info("Max колонки уже существуют")
        return False
    except Exception as e:
        logger.error(f"Ошибка при проверке/добавлении Max колонок: {e}")
        return False

def init_alembic_version_table():
    """Инициализирует таблицу alembic_version, если её нет."""
    try:
        with engine.connect() as conn:
            # Проверяем существование таблицы alembic_version
            result = conn.execute(text("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_name = 'alembic_version'
                )
            """))
            exists = result.scalar()
            
            if not exists:
                logger.info("Таблица alembic_version отсутствует. Создаю...")
                # Создаем таблицу alembic_version
                conn.execute(text("""
                    CREATE TABLE alembic_version (
                        version_num VARCHAR(32) NOT NULL,
                        CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
                    )
                """))
                # Устанавливаем начальную ревизию (add_instagram_fields)
                conn.execute(text("""
                    INSERT INTO alembic_version (version_num) 
                    VALUES ('add_instagram_fields')
                """))
                conn.commit()
                logger.info("Таблица alembic_version создана и инициализирована")
                return True
            else:
                logger.info("Таблица alembic_version уже существует")
                return False
    except Exception as e:
        logger.error(f"Ошибка при инициализации alembic_version: {e}")
        return False

def ensure_avito_feed_operations_table() -> bool:
    """Таблица очереди снятия / операций фида Авито."""
    try:
        inspector = inspect(engine)
        if "avito_feed_operations" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE avito_feed_operations (
                        id SERIAL PRIMARY KEY,
                        operation_type VARCHAR(32) NOT NULL DEFAULT 'archive',
                        product_id INTEGER,
                        post_id VARCHAR,
                        avito_item_id BIGINT,
                        product_name VARCHAR(255),
                        status VARCHAR(32) NOT NULL DEFAULT 'pending',
                        enqueued_at TIMESTAMP,
                        started_at TIMESTAMP,
                        completed_at TIMESTAMP,
                        failed_at TIMESTAMP,
                        error_message TEXT
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_avito_feed_ops_status "
                    "ON avito_feed_operations (status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_avito_feed_ops_product "
                    "ON avito_feed_operations (product_id)"
                )
            )
            conn.commit()
        logger.info("Таблица avito_feed_operations создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания avito_feed_operations: %s", e)
        return False


def ensure_vk_market_ops_table() -> bool:
    """Отложенные hide/price в VK Market при flood."""
    try:
        inspector = inspect(engine)
        if "vk_market_ops" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE vk_market_ops (
                        id SERIAL PRIMARY KEY,
                        product_id INTEGER NOT NULL,
                        vk_product_id INTEGER NOT NULL,
                        action VARCHAR(16) NOT NULL,
                        payload TEXT,
                        status VARCHAR(32) NOT NULL DEFAULT 'pending',
                        attempts INTEGER NOT NULL DEFAULT 0,
                        next_retry_at TIMESTAMP,
                        last_error TEXT,
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_market_ops_status "
                    "ON vk_market_ops (status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_market_ops_product "
                    "ON vk_market_ops (product_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_market_ops_retry "
                    "ON vk_market_ops (next_retry_at)"
                )
            )
            conn.commit()
        logger.info("Таблица vk_market_ops создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания vk_market_ops: %s", e)
        return False


def ensure_vk_video_backfill_table() -> bool:
    """Очередь догрузки видео на стену и в товар VK после ошибки 807."""
    try:
        inspector = inspect(engine)
        if "vk_video_backfill" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE vk_video_backfill (
                        id SERIAL PRIMARY KEY,
                        post_id VARCHAR NOT NULL,
                        status VARCHAR(32) NOT NULL DEFAULT 'pending',
                        video_id INTEGER,
                        video_owner_id INTEGER,
                        wall_done BOOLEAN NOT NULL DEFAULT FALSE,
                        market_done BOOLEAN NOT NULL DEFAULT FALSE,
                        attempts INTEGER NOT NULL DEFAULT 0,
                        next_retry_at TIMESTAMP,
                        last_error TEXT,
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_video_backfill_status "
                    "ON vk_video_backfill (status)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_video_backfill_post "
                    "ON vk_video_backfill (post_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_vk_video_backfill_retry "
                    "ON vk_video_backfill (next_retry_at)"
                )
            )
            conn.commit()
        logger.info("Таблица vk_video_backfill создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания vk_video_backfill: %s", e)
        return False


def ensure_avito_item_id_bigint() -> bool:
    """ID объявлений Авито > 2^31 — нужен BIGINT вместо INTEGER."""
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_name = 'avito_feed_operations'
                    )
                    """
                )
            ).scalar()
            if not exists:
                return False
            col_type = conn.execute(
                text(
                    """
                    SELECT data_type
                    FROM information_schema.columns
                    WHERE table_name = 'avito_feed_operations'
                      AND column_name = 'avito_item_id'
                    """
                )
            ).scalar()
            if not col_type:
                return False
            if str(col_type).lower() == "bigint":
                return False
            conn.execute(
                text(
                    "ALTER TABLE avito_feed_operations "
                    "ALTER COLUMN avito_item_id TYPE BIGINT USING avito_item_id::bigint"
                )
            )
            conn.commit()
        logger.info("avito_feed_operations.avito_item_id → BIGINT")
        return True
    except Exception as e:
        logger.error("Ошибка ALTER avito_item_id BIGINT: %s", e)
        return False


def check_and_add_instagram_link_columns_if_missing() -> bool:
    """Проверяет наличие Instagram-колонок и добавляет отсутствующие."""
    try:
        inspector = inspect(engine)
        post_columns = {col["name"] for col in inspector.get_columns("posts")}
        product_columns = {col["name"] for col in inspector.get_columns("products")}
        statements = []
        if "instagram_link" not in post_columns:
            statements.append("ALTER TABLE posts ADD COLUMN instagram_link VARCHAR")
        if "instagram_media_id" not in post_columns:
            statements.append("ALTER TABLE posts ADD COLUMN instagram_media_id VARCHAR")
        if "instagram_link" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN instagram_link VARCHAR")
        if "instagram_media_id" not in product_columns:
            statements.append("ALTER TABLE products ADD COLUMN instagram_media_id VARCHAR")
        if statements:
            with engine.connect() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
                conn.commit()
            logger.info("Instagram колонки добавлены: %s", ", ".join(statements))
            return True
        logger.info("Instagram колонки уже существуют")
        return False
    except Exception as e:
        logger.error("Ошибка при проверке/добавлении Instagram колонок: %s", e)
        return False


def ensure_post_vk_and_queue_columns_if_missing() -> bool:
    """После restore дампа в posts могут отсутствовать поля VK и очереди."""
    try:
        inspector = inspect(engine)
        columns = {col["name"] for col in inspector.get_columns("posts")}
        statements = []
        column_defs = {
            "vk_post_id": "ALTER TABLE posts ADD COLUMN vk_post_id VARCHAR",
            "vk_post_link": "ALTER TABLE posts ADD COLUMN vk_post_link VARCHAR",
            "in_queue": "ALTER TABLE posts ADD COLUMN in_queue BOOLEAN DEFAULT FALSE",
            "queue_status": "ALTER TABLE posts ADD COLUMN queue_status VARCHAR",
            "scheduled_at": "ALTER TABLE posts ADD COLUMN scheduled_at TIMESTAMP",
        }
        for name, stmt in column_defs.items():
            if name not in columns:
                statements.append(stmt)
        if statements:
            with engine.connect() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
                conn.commit()
            logger.info("VK/queue колонки posts добавлены: %s", ", ".join(statements))
            return True
        logger.info("VK/queue колонки posts уже существуют")
        return False
    except Exception as e:
        logger.error("Ошибка при проверке/добавлении VK/queue колонок posts: %s", e)
        return False


def ensure_product_archive_kind_column() -> bool:
    """sale | transfer при снятии б/у с витрины; NULL у старых = продажа."""
    try:
        inspector = inspect(engine)
        if "products" not in inspector.get_table_names():
            return False
        prod_cols = {col["name"] for col in inspector.get_columns("products")}
        if "archive_kind" in prod_cols:
            return False
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE products ADD COLUMN archive_kind VARCHAR"))
            conn.commit()
        logger.info("Колонка products.archive_kind добавлена")
        return True
    except Exception as e:
        logger.error("Ошибка ensure_product_archive_kind_column: %s", e)
        return False


def ensure_price_tag_columns() -> bool:
    """Колонки описания для печати ценников."""
    try:
        inspector = inspect(engine)
        if "products" not in inspector.get_table_names():
            return False
        prod_cols = {col["name"] for col in inspector.get_columns("products")}
        statements = []
        if "price_tag_subtitle" not in prod_cols:
            statements.append(
                "ALTER TABLE products ADD COLUMN price_tag_subtitle VARCHAR(64)"
            )
        if "price_tag_description" not in prod_cols:
            statements.append(
                "ALTER TABLE products ADD COLUMN price_tag_description VARCHAR(512)"
            )
        if statements:
            with engine.connect() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
                conn.commit()
            logger.info("Колонки ценников добавлены: %s", ", ".join(statements))
            return True
        return False
    except Exception as e:
        logger.error("Ошибка ensure_price_tag_columns: %s", e)
        return False


def ensure_new_menu_constructor_columns() -> bool:
    """Колонки конструктора меню: is_service на кнопках, display_label на товарах."""
    try:
        inspector = inspect(engine)
        statements = []
        if "new_menu_buttons" in inspector.get_table_names():
            btn_cols = {col["name"] for col in inspector.get_columns("new_menu_buttons")}
            if "is_service" not in btn_cols:
                statements.append(
                    "ALTER TABLE new_menu_buttons ADD COLUMN is_service BOOLEAN NOT NULL DEFAULT FALSE"
                )
        if "products" in inspector.get_table_names():
            prod_cols = {col["name"] for col in inspector.get_columns("products")}
            if "display_label" not in prod_cols:
                statements.append(
                    "ALTER TABLE products ADD COLUMN display_label VARCHAR(128)"
                )
        if statements:
            with engine.connect() as conn:
                for stmt in statements:
                    conn.execute(text(stmt))
                conn.commit()
            logger.info("Колонки конструктора меню добавлены: %s", ", ".join(statements))
            return True
        return False
    except Exception as e:
        logger.error("Ошибка ensure_new_menu_constructor_columns: %s", e)
        return False


def ensure_posts_created_at_index() -> bool:
    """Index for archive date filters and sorting."""
    try:
        inspector = inspect(engine)
        if "posts" not in inspector.get_table_names():
            return False
        indexes = {idx["name"] for idx in inspector.get_indexes("posts")}
        if "ix_posts_created_at" in indexes:
            return False
        with engine.connect() as conn:
            conn.execute(text("CREATE INDEX ix_posts_created_at ON posts (created_at)"))
            conn.commit()
        logger.info("Индекс ix_posts_created_at создан")
        return True
    except Exception as e:
        logger.error("Ошибка ensure_posts_created_at_index: %s", e)
        return False


def ensure_product_price_history_schema() -> bool:
    """price_changed_at, product_price_history и backfill для существующих товаров."""
    try:
        inspector = inspect(engine)
        if "products" not in inspector.get_table_names():
            return False
        statements = []
        prod_cols = {col["name"] for col in inspector.get_columns("products")}
        if "price_changed_at" not in prod_cols:
            statements.append(
                "ALTER TABLE products ADD COLUMN price_changed_at TIMESTAMP"
            )
        tables = set(inspector.get_table_names())
        if "product_price_history" not in tables:
            statements.extend([
                """
                CREATE TABLE product_price_history (
                    id SERIAL PRIMARY KEY,
                    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                    old_price VARCHAR,
                    new_price VARCHAR NOT NULL,
                    changed_at TIMESTAMP NOT NULL,
                    source VARCHAR NOT NULL DEFAULT 'manual'
                )
                """,
                """
                CREATE INDEX ix_product_price_history_product_changed
                ON product_price_history (product_id, changed_at)
                """,
            ])
        with engine.connect() as conn:
            for stmt in statements:
                conn.execute(text(stmt))
            conn.execute(
                text(
                    "UPDATE products SET price_changed_at = created_at "
                    "WHERE price_changed_at IS NULL"
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO product_price_history (product_id, old_price, new_price, changed_at, source)
                    SELECT p.id, NULL, COALESCE(p.price, ''), p.created_at, 'publication'
                    FROM products p
                    WHERE COALESCE(p.price, '') != ''
                      AND NOT EXISTS (
                          SELECT 1 FROM product_price_history h WHERE h.product_id = p.id
                      )
                    """
                )
            )
            conn.commit()
        if statements:
            logger.info("Схема истории цен добавлена/обновлена")
            return True
        logger.info("Схема истории цен актуальна (backfill выполнен)")
        return False
    except Exception as e:
        logger.error("Ошибка ensure_product_price_history_schema: %s", e)
        return False


def ensure_evening_reports_table() -> bool:
    """Таблица вечерних отчётов (один отчёт на календарный день)."""
    try:
        inspector = inspect(engine)
        if "evening_reports" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE evening_reports (
                        id SERIAL PRIMARY KEY,
                        report_date DATE NOT NULL,
                        notes_text TEXT,
                        morning_cash DOUBLE PRECISION,
                        day_cash DOUBLE PRECISION,
                        bn DOUBLE PRECISION,
                        new_advance DOUBLE PRECISION,
                        old_advance DOUBLE PRECISION,
                        surrendered DOUBLE PRECISION,
                        buybacks DOUBLE PRECISION,
                        wholesale DOUBLE PRECISION,
                        credit DOUBLE PRECISION,
                        nf_primary DOUBLE PRECISION,
                        nf_secondary DOUBLE PRECISION,
                        extra_items JSON NOT NULL DEFAULT '[]',
                        final_cash DOUBLE PRECISION,
                        report_text TEXT,
                        created_at TIMESTAMP,
                        updated_at TIMESTAMP,
                        CONSTRAINT uq_evening_reports_report_date UNIQUE (report_date)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_evening_reports_report_date "
                    "ON evening_reports (report_date)"
                )
            )
            conn.commit()
        logger.info("Таблица evening_reports создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания evening_reports: %s", e)
        return False


def ensure_evening_reports_index() -> bool:
    """Индекс report_date для существующей таблицы (идемпотентно)."""
    try:
        inspector = inspect(engine)
        if "evening_reports" not in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_evening_reports_report_date "
                    "ON evening_reports (report_date)"
                )
            )
            conn.commit()
        logger.info("Индекс ix_evening_reports_report_date проверен")
        return True
    except Exception as e:
        logger.error("Ошибка индекса evening_reports: %s", e)
        return False


def ensure_product_sales_table() -> bool:
    """Журнал продаж новых позиций (сводка месяца, SKU остаётся в каталоге)."""
    try:
        inspector = inspect(engine)
        if "product_sales" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE product_sales (
                        id SERIAL PRIMARY KEY,
                        product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
                        name VARCHAR NOT NULL,
                        collection_name VARCHAR,
                        price VARCHAR,
                        sold_at TIMESTAMP NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_product_sales_sold_at "
                    "ON product_sales (sold_at)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_product_sales_product_id "
                    "ON product_sales (product_id)"
                )
            )
            conn.commit()
        logger.info("Таблица product_sales создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания product_sales: %s", e)
        return False


def ensure_avito_market_daily_table() -> bool:
    """Дневные точки медианы/вилки Avito и поля котировки на снимке."""
    created = False
    daily_created = False
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        with engine.connect() as conn:
            if "avito_market_daily" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE avito_market_daily (
                            id SERIAL PRIMARY KEY,
                            model VARCHAR(80) NOT NULL,
                            memory_gb INTEGER NOT NULL,
                            region VARCHAR(80) NOT NULL DEFAULT 'Россия',
                            observed_on DATE NOT NULL,
                            median_rub INTEGER,
                            q25_rub INTEGER,
                            q75_rub INTEGER,
                            used_count INTEGER NOT NULL DEFAULT 0,
                            total_count INTEGER NOT NULL DEFAULT 0,
                            quality VARCHAR(8) NOT NULL DEFAULT 'thin',
                            source VARCHAR(24) NOT NULL DEFAULT 'manual',
                            snapshot_id INTEGER REFERENCES avito_market_snapshots(id)
                                ON DELETE SET NULL,
                            created_at TIMESTAMP
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        CREATE UNIQUE INDEX IF NOT EXISTS
                        uq_avito_market_daily_model_mem_region_day
                        ON avito_market_daily (model, memory_gb, region, observed_on)
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        CREATE INDEX IF NOT EXISTS ix_avito_market_daily_lookup
                        ON avito_market_daily (model, memory_gb, observed_on)
                        """
                    )
                )
                created = True
                daily_created = True
                logger.info("Таблица avito_market_daily создана")
            if "avito_market_snapshots" in inspector.get_table_names():
                columns = {
                    col["name"] for col in inspector.get_columns("avito_market_snapshots")
                }
                if "quote_as_of" not in columns:
                    conn.execute(
                        text(
                            "ALTER TABLE avito_market_snapshots "
                            "ADD COLUMN quote_as_of TIMESTAMP"
                        )
                    )
                    created = True
                if "quote_quality" not in columns:
                    conn.execute(
                        text(
                            "ALTER TABLE avito_market_snapshots "
                            "ADD COLUMN quote_quality VARCHAR(8)"
                        )
                    )
                    created = True
            daily_ready = "avito_market_daily" in tables or daily_created
            if daily_ready and "avito_market_snapshots" in inspector.get_table_names():
                conn.execute(
                    text(
                        """
                        INSERT INTO avito_market_daily (
                            model, memory_gb, region, observed_on,
                            median_rub, q25_rub, q75_rub,
                            used_count, total_count, quality, source,
                            snapshot_id, created_at
                        )
                        SELECT
                            model, memory_gb, region,
                            ((fetched_at AT TIME ZONE 'UTC')
                                AT TIME ZONE 'Europe/Moscow')::date,
                            median_rub, q25_rub, q75_rub,
                            used_count, total_count,
                            CASE
                                WHEN used_count >= 10 THEN 'ok'
                                WHEN used_count >= 3 THEN 'soft'
                                ELSE 'thin'
                            END,
                            'manual',
                            id,
                            fetched_at
                        FROM avito_market_snapshots
                        WHERE status = 'success'
                          AND fetched_at IS NOT NULL
                          AND median_rub IS NOT NULL
                        ON CONFLICT (model, memory_gb, region, observed_on)
                        DO NOTHING
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        UPDATE avito_market_snapshots
                        SET quote_as_of = COALESCE(quote_as_of, fetched_at),
                            quote_quality = COALESCE(
                                quote_quality,
                                CASE
                                    WHEN used_count >= 10 THEN 'ok'
                                    WHEN used_count >= 3 THEN 'soft'
                                    ELSE 'thin'
                                END
                            )
                        WHERE status = 'success'
                          AND median_rub IS NOT NULL
                        """
                    )
                )
            conn.commit()
        return created
    except Exception as e:
        logger.error("Ошибка ensure_avito_market_daily_table: %s", e)
        return False


def ensure_shop_notes_table() -> bool:
    """Напоминалки главного экрана."""
    try:
        inspector = inspect(engine)
        if "shop_notes" in inspector.get_table_names():
            return False
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE shop_notes (
                        id SERIAL PRIMARY KEY,
                        body TEXT NOT NULL,
                        category VARCHAR(32),
                        is_done BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMP,
                        done_at TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_shop_notes_is_done "
                    "ON shop_notes (is_done)"
                )
            )
            conn.commit()
        logger.info("Таблица shop_notes создана")
        return True
    except Exception as e:
        logger.error("Ошибка создания shop_notes: %s", e)
        return False


def ensure_avito_cabinet_tables() -> bool:
    """Кэш кабинета Авито: сводка + статистика по объявлениям."""
    created = False
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        with engine.connect() as conn:
            if "avito_cabinet_snapshot" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE avito_cabinet_snapshot (
                            id INTEGER PRIMARY KEY DEFAULT 1,
                            payload JSON NOT NULL DEFAULT '{}',
                            updated_at TIMESTAMP,
                            fast_updated_at TIMESTAMP,
                            slow_updated_at TIMESTAMP
                        )
                        """
                    )
                )
                created = True
                logger.info("Таблица avito_cabinet_snapshot создана")
            if "avito_item_stats" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE avito_item_stats (
                            avito_item_id BIGINT PRIMARY KEY,
                            views_7d INTEGER,
                            favorites_7d INTEGER,
                            contacts_7d INTEGER,
                            spending_7d_kop INTEGER,
                            bid_penny INTEGER,
                            avito_status VARCHAR(32),
                            last_price_error VARCHAR(255),
                            updated_at TIMESTAMP
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_avito_item_stats_updated_at "
                        "ON avito_item_stats (updated_at)"
                    )
                )
                created = True
                logger.info("Таблица avito_item_stats создана")
            conn.commit()
        return created
    except Exception as e:
        logger.error("Ошибка ensure_avito_cabinet_tables: %s", e)
        return False


def ensure_telegram_sync_tables() -> bool:
    """Очередь записи в Telegram-канал и журнал успешных правок."""
    created = False
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        with engine.connect() as conn:
            if "telegram_sync_queue" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE telegram_sync_queue (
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
                )
                created = True
            conn.execute(
                text(
                    """
                    CREATE INDEX IF NOT EXISTS ix_telegram_sync_queue_ready
                    ON telegram_sync_queue (status, next_attempt_at, priority, id)
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE INDEX IF NOT EXISTS ix_telegram_sync_queue_coalesce
                    ON telegram_sync_queue (coalesce_key, status)
                    """
                )
            )
            if "telegram_post_sync_state" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE telegram_post_sync_state (
                            product_id INTEGER PRIMARY KEY,
                            checksum VARCHAR(64),
                            synced_status VARCHAR(32),
                            synced_price VARCHAR,
                            updated_at TIMESTAMP
                        )
                        """
                    )
                )
                created = True
            if "telegram_message_sync_state" not in tables:
                conn.execute(
                    text(
                        """
                        CREATE TABLE telegram_message_sync_state (
                            chat_id VARCHAR(64) NOT NULL,
                            message_id INTEGER NOT NULL,
                            checksum VARCHAR(64),
                            updated_at TIMESTAMP,
                            PRIMARY KEY (chat_id, message_id)
                        )
                        """
                    )
                )
                created = True
            conn.commit()
        if created:
            logger.info("Таблицы синхронизации Telegram созданы")
        return created
    except Exception as e:
        logger.error("Ошибка ensure_telegram_sync_tables: %s", e)
        return False


def ensure_database_schema():
    """Обеспечивает актуальность схемы базы данных."""
    logger.info("Проверка схемы базы данных...")

    check_and_add_column_if_missing()
    check_and_add_max_columns_if_missing()
    check_and_add_instagram_link_columns_if_missing()
    ensure_post_vk_and_queue_columns_if_missing()

    ensure_avito_feed_operations_table()
    ensure_vk_market_ops_table()
    ensure_vk_video_backfill_table()
    ensure_avito_item_id_bigint()

    ensure_new_menu_constructor_columns()
    ensure_product_archive_kind_column()
    ensure_price_tag_columns()
    ensure_posts_created_at_index()
    ensure_product_price_history_schema()
    ensure_evening_reports_table()
    ensure_evening_reports_index()
    ensure_shop_notes_table()
    ensure_product_sales_table()
    ensure_avito_market_daily_table()
    ensure_avito_cabinet_tables()
    ensure_telegram_sync_tables()

    init_alembic_version_table()

    logger.info("Проверка схемы базы данных завершена")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ensure_database_schema()

