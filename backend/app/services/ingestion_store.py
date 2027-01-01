"""Persist pending-review calls, documents, cited fields and chunks."""

from __future__ import annotations

import json
from typing import Any

from backend.app.core.database import db_ctx, db_exec, ph
from backend.app.services.catalog import source_id_for_url, utc_now_iso


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def insert_pending_call(
    *,
    call_id: str,
    title: str,
    url: str,
    source_url: str,
    call_type: str,
    fields: dict[str, Any],
    description: str,
) -> None:
    checked = utc_now_iso()
    deadline = (fields.get("deadline") or {}).get("value")
    budget = (fields.get("budget") or {}).get("value")
    eligibility = (fields.get("eligibility") or {}).get("value")
    payload = {
        "id": call_id,
        "title": title,
        "description": description,
        "url": url,
        "status": "needs_review",
        "deadline": deadline,
        "budget": budget,
        "eligibility": eligibility,
        "verified_score": 0,
        "source_priority": 50,
        "regions": ["BiH"],
        "beneficiary_types": ["SME"],
        "category": "pending_review",
    }
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO calls (
                id, title, description, category, call_type, verification_status,
                lifecycle_status, legacy_status, budget, deadline, last_checked_at,
                url, verified_score, source_priority, regions, beneficiary_types,
                sectors, payload
            ) VALUES (
                {ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()},
                {ph()}, {ph()}, {ph()}, {ph()}, {ph()},
                {ph()}, {ph()}, {ph()}, {ph()}, {ph()},
                {ph()}, {ph()}
            )
            """,
            (
                call_id,
                title,
                description,
                "pending_review",
                call_type,
                "pending_review",
                "unknown",
                "needs_review",
                budget,
                deadline,
                checked,
                url,
                0,
                50,
                _json_dump(["BiH"]),
                _json_dump(["SME"]),
                _json_dump([]),
                _json_dump(payload),
            ),
        )
        _attach_source(conn, cursor_factory, call_id, url, checked)
        if source_url and source_url != url:
            _attach_source(conn, cursor_factory, call_id, source_url, checked)


def attach_source_to_call(call_id: str, source_url: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        _attach_source(conn, cursor_factory, call_id, source_url, utc_now_iso())


def _attach_source(conn, cursor_factory, call_id: str, source_url: str, checked: str) -> None:
    source_id = source_id_for_url(source_url)
    existing = db_exec(
        conn,
        cursor_factory,
        f"SELECT id FROM sources WHERE id = {ph()}",
        (source_id,),
    ).fetchone()
    if not existing:
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO sources (id, name, homepage_url, listing_url, source_kind, last_checked_at)
            VALUES ({ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()})
            """,
            (source_id, source_id, source_url, source_url, "monitor", checked),
        )
    from backend.app.core import config

    if config.DATABASE_URL:
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO call_sources (call_id, source_id, source_url)
            VALUES ({ph()}, {ph()}, {ph()})
            ON CONFLICT (call_id, source_url) DO NOTHING
            """,
            (call_id, source_id, source_url),
        )
    else:
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT OR IGNORE INTO call_sources (call_id, source_id, source_url)
            VALUES ({ph()}, {ph()}, {ph()})
            """,
            (call_id, source_id, source_url),
        )


def insert_document(record: dict[str, Any]) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO documents (
                id, call_id, source_id, url, filename, content_type,
                storage_backend, storage_path, content_hash, extracted_text, page_count
            ) VALUES (
                {ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()},
                {ph()}, {ph()}, {ph()}, {ph()}, {ph()}
            )
            """,
            (
                record["id"],
                record.get("call_id"),
                record.get("source_id"),
                record.get("url"),
                record.get("filename"),
                record.get("content_type"),
                record.get("storage_backend"),
                record.get("storage_path"),
                record.get("content_hash"),
                record.get("extracted_text"),
                record.get("page_count"),
            ),
        )


def insert_extracted_fields(call_id: str, fields: dict[str, Any]) -> None:
    with db_ctx() as (conn, cursor_factory):
        for name, field in fields.items():
            db_exec(
                conn,
                cursor_factory,
                f"""
                INSERT INTO extracted_fields (
                    call_id, field_name, field_value, document_id,
                    page_number, quoted_text, confidence
                ) VALUES ({ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()})
                """,
                (
                    call_id,
                    name,
                    field.get("value"),
                    field.get("document_id"),
                    field.get("page"),
                    field.get("quote"),
                    field.get("confidence"),
                ),
            )


def insert_chunk(
    *,
    chunk_id: str,
    document_id: str,
    call_id: str,
    page_number: int,
    chunk_index: int,
    chunk_text: str,
) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO document_chunks (
                id, document_id, call_id, page_number, chunk_index, chunk_text
            ) VALUES ({ph()}, {ph()}, {ph()}, {ph()}, {ph()}, {ph()})
            """,
            (chunk_id, document_id, call_id, page_number, chunk_index, chunk_text),
        )


def list_approved_chunks(call_id: str) -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            f"""
            SELECT c.chunk_text, c.page_number, d.url, calls.verification_status
            FROM document_chunks c
            JOIN calls ON calls.id = c.call_id
            LEFT JOIN documents d ON d.id = c.document_id
            WHERE c.call_id = {ph()}
              AND calls.verification_status = {ph()}
            ORDER BY c.page_number, c.chunk_index
            """,
            (call_id, "approved"),
        ).fetchall()
    result = []
    for row in rows:
        data = dict(row) if isinstance(row, dict) else {key: row[key] for key in row.keys()}
        result.append(data)
    return result


def list_call_embeddings() -> list[tuple[str, list[float]]]:
    from ai_core.vector_store.grant_store import decode_embedding

    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT call_id, embedding FROM call_embeddings",
        ).fetchall()
    items = []
    for row in rows:
        data = dict(row) if isinstance(row, dict) else {key: row[key] for key in row.keys()}
        items.append((str(data["call_id"]), decode_embedding(data.get("embedding"))))
    return items


def call_exists(call_id: str) -> bool:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            f"SELECT id FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
    return row is not None
