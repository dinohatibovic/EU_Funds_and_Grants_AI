"""Apply grant-catalog migrations on PostgreSQL or local SQLite.

PostgreSQL is the production source of truth and stores embeddings in
pgvector. SQLite keeps local development and tests working without a
live Supabase project.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, ph

logger = logging.getLogger("eu_grants_api")

EMBEDDING_DIMENSIONS = 3072
MIGRATION_VERSION = "001_grant_catalog"
MIGRATION_PROFILES = "002_profiles_notifications"


def _is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def _timestamp_type() -> str:
    return "TIMESTAMPTZ" if _is_postgres() else "TEXT"


def _json_type() -> str:
    return "JSONB" if _is_postgres() else "TEXT"


def _serial_pk() -> str:
    return "SERIAL PRIMARY KEY" if _is_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"


def _embedding_type() -> str:
    return f"vector({EMBEDDING_DIMENSIONS})" if _is_postgres() else "TEXT"


def _now_sql() -> str:
    return "CURRENT_TIMESTAMP"


def _ensure_pgvector(conn, cursor_factory) -> None:
    if not _is_postgres():
        return
    db_exec(conn, cursor_factory, "CREATE EXTENSION IF NOT EXISTS vector")


def _migration_applied(conn, cursor_factory, version: str = MIGRATION_VERSION) -> bool:
    db_exec(
        conn,
        cursor_factory,
        f"""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at {_timestamp_type()} DEFAULT {_now_sql()}
        )
        """,
    )
    row = db_exec(
        conn,
        cursor_factory,
        f"SELECT version FROM schema_migrations WHERE version = {ph()}",
        (version,),
    ).fetchone()
    return row is not None


def _mark_applied(conn, cursor_factory, version: str = MIGRATION_VERSION) -> None:
    applied_at = datetime.now(timezone.utc).isoformat()
    db_exec(
        conn,
        cursor_factory,
        f"""
        INSERT INTO schema_migrations (version, applied_at)
        VALUES ({ph()}, {ph()})
        """,
        (version, applied_at),
    )


def _create_catalog_tables(conn, cursor_factory) -> None:
    ts = _timestamp_type()
    json_t = _json_type()
    serial = _serial_pk()
    embedding_t = _embedding_type()

    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            homepage_url TEXT,
            listing_url TEXT,
            source_kind TEXT NOT NULL DEFAULT 'official',
            priority INTEGER NOT NULL DEFAULT 50,
            last_checked_at {ts},
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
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
            last_checked_at {ts},
            url TEXT,
            relevance TEXT,
            verified_score INTEGER,
            source_priority INTEGER,
            regions {json_t},
            beneficiary_types {json_t},
            sectors {json_t},
            note TEXT,
            next_expected TEXT,
            deadlines {json_t},
            deadline_validation_status TEXT,
            payload {json_t},
            created_at {ts} DEFAULT {_now_sql()},
            updated_at {ts} DEFAULT {_now_sql()}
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
        f"""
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
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS extracted_fields (
            id {serial},
            call_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            field_value TEXT,
            document_id TEXT,
            page_number INTEGER,
            quoted_text TEXT NOT NULL,
            confidence REAL NOT NULL,
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS review_decisions (
            id {serial},
            call_id TEXT NOT NULL,
            reviewer_email TEXT NOT NULL,
            decision TEXT NOT NULL,
            notes TEXT,
            edited_fields {json_t},
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS call_embeddings (
            call_id TEXT PRIMARY KEY,
            embedding {embedding_t} NOT NULL,
            document_text TEXT NOT NULL,
            content_hash TEXT,
            metadata {json_t},
            updated_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS document_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT,
            call_id TEXT NOT NULL,
            page_number INTEGER,
            chunk_index INTEGER NOT NULL DEFAULT 0,
            chunk_text TEXT NOT NULL,
            embedding {embedding_t},
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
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


def _create_profile_tables(conn, cursor_factory) -> None:
    ts = _timestamp_type()
    serial = _serial_pk()
    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS client_profiles (
            email TEXT PRIMARY KEY,
            activity TEXT,
            municipality TEXT,
            company_size TEXT,
            notify_new_calls BOOLEAN DEFAULT TRUE,
            notify_deadlines BOOLEAN DEFAULT TRUE,
            updated_at {ts} DEFAULT {_now_sql()}
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS notification_log (
            id {serial},
            email TEXT NOT NULL,
            call_id TEXT,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            detail TEXT,
            created_at {ts} DEFAULT {_now_sql()}
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_notification_email ON notification_log (email)",
        "CREATE INDEX IF NOT EXISTS idx_notification_call ON notification_log (call_id, kind)",
    ]
    for statement in statements:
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
    )
