"""Apply grant-catalog migrations on PostgreSQL or local SQLite.

PostgreSQL is the production source of truth and stores embeddings in
pgvector. SQLite keeps local development and tests working without a
live Supabase project.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, q

logger = logging.getLogger("eu_grants_api")

EMBEDDING_DIMENSIONS = 3072
MIGRATION_VERSION = "001_grant_catalog"
MIGRATION_PROFILES = "002_profiles_notifications"
MIGRATION_AI_USAGE = "003_ai_daily_usage"
MIGRATION_CALENDAR_PUSH = "004_calendar_push"
MIGRATION_HARVEST_QUEUE = "005_harvest_queue"
MIGRATION_HARVEST_RLS = "006_harvest_rls"
MIGRATION_HARVEST_STATE = "007_harvest_state"


def _is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def _ensure_pgvector(conn, cursor_factory) -> None:
    if not _is_postgres():
        return
    db_exec(conn, cursor_factory, "CREATE EXTENSION IF NOT EXISTS vector")


def _migration_applied(conn, cursor_factory, version: str = MIGRATION_VERSION) -> bool:
    db_exec(
        conn,
        cursor_factory,
        (
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """
            if _is_postgres()
            else """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        ),
    )
    row = db_exec(
        conn,
        cursor_factory,
        q("SELECT version FROM schema_migrations WHERE version = ?"),
        (version,),
    ).fetchone()
    return row is not None


def _mark_applied(conn, cursor_factory, version: str = MIGRATION_VERSION) -> None:
    applied_at = datetime.now(timezone.utc).isoformat()
    db_exec(
        conn,
        cursor_factory,
        q("""
        INSERT INTO schema_migrations (version, applied_at)
        VALUES (?, ?)
        """),
        (version, applied_at),
    )


def _catalog_statements() -> list[str]:
    if _is_postgres():
        return [
            """
            CREATE TABLE IF NOT EXISTS sources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                homepage_url TEXT,
                listing_url TEXT,
                source_kind TEXT NOT NULL DEFAULT 'official',
                priority INTEGER NOT NULL DEFAULT 50,
                last_checked_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                category TEXT,
                call_type TEXT NOT NULL DEFAULT 'grant',
                verification_status TEXT NOT NULL,
                lifecycle_status TEXT NOT NULL,
                legacy_status TEXT NOT NULL,
                total_budget TEXT,
                per_beneficiary_amount TEXT,
                budget TEXT,
                deadline TEXT,
                deadline_raw TEXT,
                last_checked_at TIMESTAMPTZ,
                url TEXT,
                relevance TEXT,
                verified_score INTEGER,
                source_priority INTEGER,
                regions JSONB,
                beneficiary_types JSONB,
                sectors JSONB,
                note TEXT,
                next_expected TEXT,
                deadlines JSONB,
                deadline_validation_status TEXT,
                payload JSONB,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS call_sources (
                call_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                PRIMARY KEY (call_id, source_url)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                call_id TEXT,
                source_id TEXT,
                url TEXT,
                filename TEXT,
                content_type TEXT,
                storage_backend TEXT,
                storage_path TEXT,
                content_hash TEXT,
                extracted_text TEXT,
                page_count INTEGER,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS extracted_fields (
                id SERIAL PRIMARY KEY,
                call_id TEXT NOT NULL,
                field_name TEXT NOT NULL,
                field_value TEXT,
                document_id TEXT,
                page_number INTEGER,
                quoted_text TEXT NOT NULL,
                confidence REAL NOT NULL,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS review_decisions (
                id SERIAL PRIMARY KEY,
                call_id TEXT NOT NULL,
                reviewer_email TEXT NOT NULL,
                decision TEXT NOT NULL,
                notes TEXT,
                edited_fields JSONB,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS call_embeddings (
                call_id TEXT PRIMARY KEY,
                embedding vector(3072) NOT NULL,
                document_text TEXT NOT NULL,
                content_hash TEXT,
                metadata JSONB,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS document_chunks (
                id TEXT PRIMARY KEY,
                document_id TEXT,
                call_id TEXT NOT NULL,
                page_number INTEGER,
                chunk_index INTEGER NOT NULL DEFAULT 0,
                chunk_text TEXT NOT NULL,
                embedding vector(3072),
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ]
    return [
        """
        CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            homepage_url TEXT,
            listing_url TEXT,
            source_kind TEXT NOT NULL DEFAULT 'official',
            priority INTEGER NOT NULL DEFAULT 50,
            last_checked_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS calls (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            call_type TEXT NOT NULL DEFAULT 'grant',
            verification_status TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL,
            legacy_status TEXT NOT NULL,
            total_budget TEXT,
            per_beneficiary_amount TEXT,
            budget TEXT,
            deadline TEXT,
            deadline_raw TEXT,
            last_checked_at TEXT,
            url TEXT,
            relevance TEXT,
            verified_score INTEGER,
            source_priority INTEGER,
            regions TEXT,
            beneficiary_types TEXT,
            sectors TEXT,
            note TEXT,
            next_expected TEXT,
            deadlines TEXT,
            deadline_validation_status TEXT,
            payload TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS call_sources (
            call_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_url TEXT NOT NULL,
            PRIMARY KEY (call_id, source_url)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            call_id TEXT,
            source_id TEXT,
            url TEXT,
            filename TEXT,
            content_type TEXT,
            storage_backend TEXT,
            storage_path TEXT,
            content_hash TEXT,
            extracted_text TEXT,
            page_count INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS extracted_fields (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            field_value TEXT,
            document_id TEXT,
            page_number INTEGER,
            quoted_text TEXT NOT NULL,
            confidence REAL NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS review_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id TEXT NOT NULL,
            reviewer_email TEXT NOT NULL,
            decision TEXT NOT NULL,
            notes TEXT,
            edited_fields TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS call_embeddings (
            call_id TEXT PRIMARY KEY,
            embedding TEXT NOT NULL,
            document_text TEXT NOT NULL,
            content_hash TEXT,
            metadata TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT,
            call_id TEXT NOT NULL,
            page_number INTEGER,
            chunk_index INTEGER NOT NULL DEFAULT 0,
            chunk_text TEXT NOT NULL,
            embedding TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ]


def _create_catalog_tables(conn, cursor_factory) -> None:
    statements = _catalog_statements() + [
        "CREATE INDEX IF NOT EXISTS idx_calls_verification ON calls (verification_status)",
        "CREATE INDEX IF NOT EXISTS idx_calls_lifecycle ON calls (lifecycle_status)",
        "CREATE INDEX IF NOT EXISTS idx_calls_deadline ON calls (deadline)",
        "CREATE INDEX IF NOT EXISTS idx_extracted_fields_call ON extracted_fields (call_id)",
        "CREATE INDEX IF NOT EXISTS idx_documents_call ON documents (call_id)",
        "CREATE INDEX IF NOT EXISTS idx_chunks_call ON document_chunks (call_id)",
    ]
    for statement in statements:
        db_exec(conn, cursor_factory, statement)


def migrate_catalog() -> None:
    """Create catalog tables if they do not exist."""
    with db_ctx() as (conn, cursor_factory):
        _ensure_pgvector(conn, cursor_factory)
        already_applied = _migration_applied(conn, cursor_factory)
        _create_catalog_tables(conn, cursor_factory)
        if not already_applied:
            _mark_applied(conn, cursor_factory)
            logger.info("Catalog migration %s applied.", MIGRATION_VERSION)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_VERSION)

        profiles_applied = _migration_applied(conn, cursor_factory, MIGRATION_PROFILES)
        _create_profile_tables(conn, cursor_factory)
        if not profiles_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_PROFILES)
            logger.info("Catalog migration %s applied.", MIGRATION_PROFILES)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_PROFILES)

        usage_applied = _migration_applied(conn, cursor_factory, MIGRATION_AI_USAGE)
        _create_ai_usage_table(conn, cursor_factory)
        if not usage_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_AI_USAGE)
            logger.info("Catalog migration %s applied.", MIGRATION_AI_USAGE)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_AI_USAGE)

        calendar_applied = _migration_applied(conn, cursor_factory, MIGRATION_CALENDAR_PUSH)
        _create_calendar_push_tables(conn, cursor_factory)
        if not calendar_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_CALENDAR_PUSH)
            logger.info("Catalog migration %s applied.", MIGRATION_CALENDAR_PUSH)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_CALENDAR_PUSH)

        harvest_applied = _migration_applied(conn, cursor_factory, MIGRATION_HARVEST_QUEUE)
        _create_harvest_tables(conn, cursor_factory)
        if not harvest_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_HARVEST_QUEUE)
            logger.info("Catalog migration %s applied.", MIGRATION_HARVEST_QUEUE)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_HARVEST_QUEUE)

        rls_applied = _migration_applied(conn, cursor_factory, MIGRATION_HARVEST_RLS)
        _enable_harvest_rls(conn, cursor_factory)
        if not rls_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_HARVEST_RLS)
            logger.info("Catalog migration %s applied.", MIGRATION_HARVEST_RLS)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_HARVEST_RLS)

        state_applied = _migration_applied(conn, cursor_factory, MIGRATION_HARVEST_STATE)
        _create_harvest_tables(conn, cursor_factory)
        if not state_applied:
            _mark_applied(conn, cursor_factory, MIGRATION_HARVEST_STATE)
            logger.info("Catalog migration %s applied.", MIGRATION_HARVEST_STATE)
        else:
            logger.info("Catalog migration %s already applied.", MIGRATION_HARVEST_STATE)


def _create_profile_tables(conn, cursor_factory) -> None:
    if _is_postgres():
        statements = [
            """
            CREATE TABLE IF NOT EXISTS client_profiles (
                email TEXT PRIMARY KEY,
                activity TEXT,
                municipality TEXT,
                company_size TEXT,
                notify_new_calls BOOLEAN DEFAULT TRUE,
                notify_deadlines BOOLEAN DEFAULT TRUE,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS notification_log (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL,
                call_id TEXT,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ]
    else:
        statements = [
            """
            CREATE TABLE IF NOT EXISTS client_profiles (
                email TEXT PRIMARY KEY,
                activity TEXT,
                municipality TEXT,
                company_size TEXT,
                notify_new_calls BOOLEAN DEFAULT TRUE,
                notify_deadlines BOOLEAN DEFAULT TRUE,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS notification_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                call_id TEXT,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ]
    statements.extend(
        [
            "CREATE INDEX IF NOT EXISTS idx_notification_email ON notification_log (email)",
            "CREATE INDEX IF NOT EXISTS idx_notification_call ON notification_log (call_id, kind)",
        ]
    )
    for statement in statements:
        db_exec(conn, cursor_factory, statement)


def _create_ai_usage_table(conn, cursor_factory) -> None:
    if _is_postgres():
        statement = """
            CREATE TABLE IF NOT EXISTS ai_daily_usage (
                email TEXT NOT NULL,
                usage_date TEXT NOT NULL,
                answer_count INTEGER NOT NULL DEFAULT 0,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (email, usage_date)
            )
            """
    else:
        statement = """
            CREATE TABLE IF NOT EXISTS ai_daily_usage (
                email TEXT NOT NULL,
                usage_date TEXT NOT NULL,
                answer_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (email, usage_date)
            )
            """
    db_exec(conn, cursor_factory, statement)


def catalog_table_names() -> tuple[str, ...]:
    return (
        "schema_migrations",
        "sources",
        "calls",
        "call_sources",
        "documents",
        "extracted_fields",
        "review_decisions",
        "call_embeddings",
        "document_chunks",
        "client_profiles",
        "notification_log",
        "ai_daily_usage",
        "saved_calls",
        "calendar_tokens",
        "push_subscriptions",
        "harvest_queue",
        "job_runs",
        "harvest_state",
    )


def _existing_columns(conn, cursor_factory, table: str) -> set[str]:
    if _is_postgres():
        rows = db_exec(
            conn,
            cursor_factory,
            q("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = ?
            """),
            (table,),
        ).fetchall()
        names = set()
        for row in rows:
            if isinstance(row, dict):
                names.add(str(row.get("column_name") or ""))
            else:
                names.add(str(row[0]))
        return names
    rows = db_exec(conn, cursor_factory, f"PRAGMA table_info({table})").fetchall()
    names = set()
    for row in rows:
        if isinstance(row, dict):
            names.add(str(row.get("name") or ""))
        else:
            names.add(str(row[1]))
    return names


def _add_column_if_missing(conn, cursor_factory, table: str, column: str, definition: str) -> None:
    if column in _existing_columns(conn, cursor_factory, table):
        return
    db_exec(conn, cursor_factory, f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _create_calendar_push_tables(conn, cursor_factory) -> None:
    bool_default = "BOOLEAN DEFAULT TRUE" if _is_postgres() else "INTEGER DEFAULT 1"
    timestamp = "TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP" if _is_postgres() else "TEXT DEFAULT CURRENT_TIMESTAMP"
    serial = "SERIAL PRIMARY KEY" if _is_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"

    for column in (
        "notify_push_new_calls",
        "notify_push_deadlines",
        "notify_calendar",
    ):
        _add_column_if_missing(conn, cursor_factory, "client_profiles", column, bool_default)

    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS saved_calls (
            email TEXT NOT NULL,
            call_id TEXT NOT NULL,
            created_at {timestamp},
            PRIMARY KEY (email, call_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS calendar_tokens (
            email TEXT PRIMARY KEY,
            token TEXT NOT NULL UNIQUE,
            created_at {timestamp},
            revoked_at {"TIMESTAMPTZ" if _is_postgres() else "TEXT"}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS push_subscriptions (
            id {serial},
            email TEXT NOT NULL,
            endpoint TEXT NOT NULL UNIQUE,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            user_agent TEXT,
            created_at {timestamp},
            updated_at {timestamp}
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_saved_calls_email ON saved_calls (email)",
        "CREATE INDEX IF NOT EXISTS idx_saved_calls_call ON saved_calls (call_id)",
        "CREATE INDEX IF NOT EXISTS idx_calendar_tokens_token ON calendar_tokens (token)",
        "CREATE INDEX IF NOT EXISTS idx_push_subscriptions_email ON push_subscriptions (email)",
    ]
    for statement in statements:
        db_exec(conn, cursor_factory, statement)


def _create_harvest_tables(conn, cursor_factory) -> None:
    timestamp = "TIMESTAMPTZ" if _is_postgres() else "TEXT"
    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS harvest_queue (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            site_id TEXT,
            url TEXT NOT NULL,
            title TEXT,
            institution TEXT,
            priority INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            last_processed_at {timestamp},
            created_at {timestamp}
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS job_runs (
            job_name TEXT NOT NULL,
            run_date TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            PRIMARY KEY (job_name, run_date)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS harvest_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at {timestamp}
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_harvest_queue_status ON harvest_queue (status, priority)",
    ]
    for statement in statements:
        db_exec(conn, cursor_factory, statement)
    _enable_harvest_rls(conn, cursor_factory)


def _enable_harvest_rls(conn, cursor_factory) -> None:
    """Hide harvest tables from anon/authenticated PostgREST roles.

    The API connects with DATABASE_URL as the table owner (postgres).
    PostgreSQL owners bypass RLS unless FORCE ROW LEVEL SECURITY is set,
    so no policies are required for backend access.
    """
    if not _is_postgres():
        return
    for table in ("harvest_queue", "job_runs", "harvest_state"):
        db_exec(
            conn,
            cursor_factory,
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        )
