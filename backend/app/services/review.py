"""Admin review: list pending calls, edit, approve or reject."""

from __future__ import annotations

import json
from typing import Any

from backend.app.core.database import db_ctx, db_exec, ph
from backend.app.services.catalog import call_to_grant_record, utc_now_iso


def _row(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def list_pending_calls() -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            """
            SELECT * FROM calls
            WHERE verification_status = 'pending_review'
            ORDER BY updated_at DESC, id
            """,
        ).fetchall()
        pending = []
        for raw in rows:
            call = call_to_grant_record(_row(raw))
            fields = db_exec(
                conn,
                cursor_factory,
                f"""
                SELECT field_name, field_value, document_id, page_number,
                       quoted_text, confidence
                FROM extracted_fields
                WHERE call_id = {ph()}
                ORDER BY id
                """,
                (call["id"],),
            ).fetchall()
            call["extracted_fields"] = [_row(field) for field in fields]
            pending.append(call)
    return pending


def _record_decision(call_id: str, reviewer: str, decision: str, notes: str, edited: dict | None) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO review_decisions (
                call_id, reviewer_email, decision, notes, edited_fields
            ) VALUES ({ph()}, {ph()}, {ph()}, {ph()}, {ph()})
            """,
            (
                call_id,
                reviewer,
                decision,
                notes,
                json.dumps(edited or {}, ensure_ascii=False),
            ),
        )


def edit_call(call_id: str, reviewer: str, updates: dict[str, Any], notes: str = "") -> dict[str, Any]:
    allowed = {
        "title",
        "description",
        "budget",
        "deadline",
        "url",
        "call_type",
        "category",
    }
    cleaned = {key: value for key, value in updates.items() if key in allowed}
    if not cleaned:
        raise ValueError("Nema polja za izmjenu.")

    assignments = ", ".join(f"{key} = {ph()}" for key in cleaned)
    values = list(cleaned.values()) + [utc_now_iso(), call_id]
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
        if not existing:
            raise KeyError(call_id)
        db_exec(
            conn,
            cursor_factory,
            f"UPDATE calls SET {assignments}, updated_at = {ph()} WHERE id = {ph()}",
            tuple(values),
        )
        row = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
    _record_decision(call_id, reviewer, "edit", notes, cleaned)
    return call_to_grant_record(_row(row))


def approve_call(call_id: str, reviewer: str, notes: str = "") -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
        if not row:
            raise KeyError(call_id)
        current = _row(row)
        payload = current.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload["status"] = "otvoren"
        payload["verified_score"] = max(int(current.get("verified_score") or 0), 80)
        db_exec(
            conn,
            cursor_factory,
            f"""
            UPDATE calls
            SET verification_status = {ph()},
                lifecycle_status = {ph()},
                legacy_status = {ph()},
                verified_score = {ph()},
                payload = {ph()},
                last_checked_at = {ph()},
                updated_at = {ph()}
            WHERE id = {ph()}
            """,
            (
                "approved",
                "open",
                "otvoren",
                payload["verified_score"],
                json.dumps(payload, ensure_ascii=False),
                utc_now_iso(),
                utc_now_iso(),
                call_id,
            ),
        )
        updated = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
    _record_decision(call_id, reviewer, "approve", notes, None)
    return call_to_grant_record(_row(updated))


def reject_call(call_id: str, reviewer: str, notes: str = "") -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
        if not row:
            raise KeyError(call_id)
        db_exec(
            conn,
            cursor_factory,
            f"""
            UPDATE calls
            SET verification_status = {ph()},
                legacy_status = {ph()},
                updated_at = {ph()}
            WHERE id = {ph()}
            """,
            ("rejected", "neprovjereno", utc_now_iso(), call_id),
        )
        updated = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM calls WHERE id = {ph()}",
            (call_id,),
        ).fetchone()
    _record_decision(call_id, reviewer, "reject", notes, None)
    return call_to_grant_record(_row(updated))
