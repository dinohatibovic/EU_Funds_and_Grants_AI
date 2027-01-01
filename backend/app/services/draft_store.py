"""Store monitor-extracted calls as unpublished drafts."""

from __future__ import annotations

import json
import uuid
from typing import Any

from backend.app.core.database import db_ctx, db_exec, q
from backend.app.services.catalog import utc_now_iso
from backend.app.services.ingestion_store import insert_extracted_fields
from backend.app.services.ingestion_store import _attach_source

DRAFT_VERIFICATION = "pending"
DRAFT_LIFECYCLE = "draft"
PENDING_STATUSES = ("pending", "pending_review")


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _split_list(value: str) -> list[str]:
    parts = [item.strip() for item in (value or "").replace(";", ",").split(",")]
    return [item for item in parts if item]


def list_calls_for_dedup() -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT id, title, url, verification_status FROM calls",
        ).fetchall()
    result = []
    for row in rows:
        data = dict(row) if isinstance(row, dict) else {key: row[key] for key in row.keys()}
        result.append(data)
    return result


def insert_draft_call(
    *,
    title: str,
    url: str,
    source_url: str,
    institution: str = "",
    deadline: str = "",
    amount: str = "",
    beneficiaries: str = "",
    sectors: str = "",
    region: str = "",
    fields: dict[str, Any] | None = None,
    description: str = "",
    lifecycle_status: str = DRAFT_LIFECYCLE,
    opening_date: str = "",
) -> str:
    if not (url or "").strip():
        raise ValueError("Službeni URL izvora je obavezan.")
    call_id = "draft_" + uuid.uuid4().hex[:12]
    checked = utc_now_iso()
    payload = {
        "id": call_id,
        "title": title,
        "institution": institution,
        "description": description,
        "url": url,
        "status": "needs_review",
        "deadline": deadline or None,
        "budget": amount or None,
        "verified_score": 0,
        "source_priority": 50,
        "regions": _split_list(region),
        "beneficiary_types": _split_list(beneficiaries),
        "sectors": _split_list(sectors),
        "category": institution or "draft",
        "opening_date": opening_date or None,
        "next_expected": opening_date or None,
    }
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO calls (
                id, title, description, category, call_type, verification_status,
                lifecycle_status, legacy_status, budget, deadline, last_checked_at,
                url, verified_score, source_priority, regions, beneficiary_types,
                sectors, payload
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?
            )
            """),
            (
                call_id,
                title or url,
                description,
                institution or "draft",
                "grant",
                DRAFT_VERIFICATION,
                lifecycle_status or DRAFT_LIFECYCLE,
                "needs_review",
                amount or None,
                deadline or None,
                checked,
                url,
                0,
                50,
                _json_dump(payload["regions"]),
                _json_dump(payload["beneficiary_types"]),
                _json_dump(payload["sectors"]),
                _json_dump(payload),
            ),
        )
        _attach_source(conn, cursor_factory, call_id, url, checked)
        if source_url and source_url != url:
            _attach_source(conn, cursor_factory, call_id, source_url, checked)

    cited = {}
    for name, field in (fields or {}).items():
        value = str((field or {}).get("value") or "").strip()
        quote = str((field or {}).get("quote") or "").strip()
        if not value or not quote:
            continue
        cited[name] = {
            "value": value,
            "document_id": source_url or url,
            "page": 1,
            "quote": quote,
            "confidence": field.get("confidence") or 0,
        }
    if cited:
        insert_extracted_fields(call_id, cited)
    return call_id
