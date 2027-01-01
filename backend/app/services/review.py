"""Admin review: list pending calls, edit, approve or reject."""

from __future__ import annotations

import json
from typing import Any

from backend.app.core.database import db_ctx, db_exec, q
from backend.app.services.catalog import call_to_grant_record, utc_now_iso

EDITABLE_CALL_COLUMNS = (
    "title",
    "description",
    "budget",
    "deadline",
    "url",
    "call_type",
    "category",
)
EDITABLE_LIST_COLUMNS = (
    "regions",
    "beneficiary_types",
    "sectors",
)
PENDING_VERIFICATION_STATUSES = ("pending", "pending_review")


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
            WHERE verification_status IN ('pending', 'pending_review')
            ORDER BY updated_at DESC, id
            """,
        ).fetchall()
        pending = []
        for raw in rows:
            call = call_to_grant_record(_row(raw))
            fields = db_exec(
                conn,
                cursor_factory,
                q("""
                SELECT field_name, field_value, document_id, page_number,
                       quoted_text, confidence
                FROM extracted_fields
                WHERE call_id = ?
                ORDER BY id
                """),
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
            q("""
            INSERT INTO review_decisions (
                call_id, reviewer_email, decision, notes, edited_fields
            ) VALUES (?, ?, ?, ?, ?)
            """),
            (
                call_id,
                reviewer,
                decision,
                notes,
                json.dumps(edited or {}, ensure_ascii=False),
            ),
        )


def _quoted_edit_column(column: str) -> str:
    if column not in EDITABLE_CALL_COLUMNS:
        raise ValueError("Nedozvoljena kolona za izmjenu.")
    return column


def _edit_update_sql(columns: list[str]) -> str:
    assignments = ", ".join(
        _quoted_edit_column(column) + " = ?"
        for column in columns
    )
    # Identifiers come only from EDITABLE_CALL_COLUMNS; values stay bound.
    sql = "UPDATE calls SET " + assignments + ", updated_at = ? WHERE id = ?"  # nosec B608
    return q(sql)


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).replace(";", ",").split(",") if item.strip()]


def edit_call(call_id: str, reviewer: str, updates: dict[str, Any], notes: str = "") -> dict[str, Any]:
    cleaned = {
        key: value
        for key, value in updates.items()
        if key in EDITABLE_CALL_COLUMNS
    }
    list_updates = {
        key: _as_list(updates.get(key))
        for key in EDITABLE_LIST_COLUMNS
        if key in updates
    }
    institution = updates.get("institution")
    if not cleaned and not list_updates and institution is None:
        raise ValueError("Nema polja za izmjenu.")

    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
        if not existing:
            raise KeyError(call_id)
        current = _row(existing)
        payload = current.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        if cleaned:
            values = list(cleaned.values()) + [utc_now_iso(), call_id]
            db_exec(
                conn,
                cursor_factory,
                _edit_update_sql(list(cleaned)),
                tuple(values),
            )
            payload.update(cleaned)
        for column, items in list_updates.items():
            if column not in EDITABLE_LIST_COLUMNS:
                raise ValueError("Nedozvoljena kolona za izmjenu.")
            sql = "UPDATE calls SET " + column + " = ?, updated_at = ? WHERE id = ?"  # nosec B608
            db_exec(
                conn,
                cursor_factory,
                q(sql),
                (json.dumps(items, ensure_ascii=False), utc_now_iso(), call_id),
            )
            payload[column] = items
        if institution is not None:
            payload["institution"] = str(institution)
            db_exec(
                conn,
                cursor_factory,
                q("UPDATE calls SET payload = ?, updated_at = ? WHERE id = ?"),
                (json.dumps(payload, ensure_ascii=False), utc_now_iso(), call_id),
            )
        elif list_updates or cleaned:
            db_exec(
                conn,
                cursor_factory,
                q("UPDATE calls SET payload = ?, updated_at = ? WHERE id = ?"),
                (json.dumps(payload, ensure_ascii=False), utc_now_iso(), call_id),
            )
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
    recorded = dict(cleaned)
    recorded.update(list_updates)
    if institution is not None:
        recorded["institution"] = institution
    _record_decision(call_id, reviewer, "edit", notes, recorded)
    return call_to_grant_record(_row(row))


def approve_call(call_id: str, reviewer: str, notes: str = "") -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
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
        upcoming = str(current.get("lifecycle_status") or "").strip().lower() == "upcoming"
        payload["status"] = "u_pripremi" if upcoming else "otvoren"
        payload["verified_score"] = max(int(current.get("verified_score") or 0), 80)
        category = str(current.get("category") or "")
        if category.strip().lower() in {"", "draft"}:
            category = str(payload.get("institution") or payload.get("category") or "Javni poziv")
        payload["category"] = category
        db_exec(
            conn,
            cursor_factory,
            q("""
            UPDATE calls
            SET verification_status = ?,
                lifecycle_status = ?,
                legacy_status = ?,
                verified_score = ?,
                category = ?,
                payload = ?,
                last_checked_at = ?,
                updated_at = ?
            WHERE id = ?
            """),
            (
                "approved",
                "upcoming" if upcoming else "open",
                "u_pripremi" if upcoming else "otvoren",
                payload["verified_score"],
                category,
                json.dumps(payload, ensure_ascii=False),
                utc_now_iso(),
                utc_now_iso(),
                call_id,
            ),
        )
        updated = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
    _record_decision(call_id, reviewer, "approve", notes, None)
    return call_to_grant_record(_row(updated))


def bulk_review(call_ids: list[str], reviewer: str, decision: str, notes: str = "") -> dict[str, Any]:
    if decision not in {"approve", "reject"}:
        raise ValueError("Odluka mora biti approve ili reject.")
    updated = []
    missing = []
    for call_id in call_ids:
        cleaned = str(call_id or "").strip()
        if not cleaned:
            continue
        try:
            if decision == "approve":
                updated.append(approve_call(cleaned, reviewer, notes))
            else:
                updated.append(reject_call(cleaned, reviewer, notes))
        except KeyError:
            missing.append(cleaned)
    return {"updated": updated, "missing": missing, "count": len(updated)}


def reject_call(call_id: str, reviewer: str, notes: str = "") -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
        if not row:
            raise KeyError(call_id)
        db_exec(
            conn,
            cursor_factory,
            q("""
            UPDATE calls
            SET verification_status = ?,
                legacy_status = ?,
                updated_at = ?
            WHERE id = ?
            """),
            ("rejected", "neprovjereno", utc_now_iso(), call_id),
        )
        updated = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calls WHERE id = ?"),
            (call_id,),
        ).fetchone()
    _record_decision(call_id, reviewer, "reject", notes, None)
    return call_to_grant_record(_row(updated))
