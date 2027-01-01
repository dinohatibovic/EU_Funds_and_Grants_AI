"""Server-side saved calls (favorites) for logged-in users."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.app.core.database import db_ctx, db_exec, q


def _row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def list_saved_call_ids(email: str) -> list[str]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            q("SELECT call_id FROM saved_calls WHERE email = ? ORDER BY created_at"),
            (email,),
        ).fetchall()
    ids: list[str] = []
    for row in rows:
        data = _row(row)
        call_id = str(data.get("call_id") or "").strip()
        if call_id:
            ids.append(call_id)
    return ids


def list_emails_with_saved_call(call_id: str) -> list[str]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            q("SELECT email FROM saved_calls WHERE call_id = ?"),
            (call_id,),
        ).fetchall()
    return [str(_row(row).get("email") or "") for row in rows if _row(row).get("email")]


def list_emails_with_any_saved_calls() -> list[str]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT DISTINCT email FROM saved_calls",
        ).fetchall()
    return [str(_row(row).get("email") or "") for row in rows if _row(row).get("email")]


def save_call(email: str, call_id: str) -> list[str]:
    call_id = str(call_id or "").strip()
    if not call_id:
        return list_saved_call_ids(email)
    now = datetime.now(timezone.utc).isoformat()
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT call_id FROM saved_calls WHERE email = ? AND call_id = ?"),
            (email, call_id),
        ).fetchone()
        if not existing:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO saved_calls (email, call_id, created_at)
                VALUES (?, ?, ?)
                """),
                (email, call_id, now),
            )
    return list_saved_call_ids(email)


def unsave_call(email: str, call_id: str) -> list[str]:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("DELETE FROM saved_calls WHERE email = ? AND call_id = ?"),
            (email, str(call_id or "").strip()),
        )
    return list_saved_call_ids(email)


def replace_saved_calls(email: str, call_ids: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in call_ids:
        call_id = str(raw or "").strip()
        if not call_id or call_id in seen:
            continue
        seen.add(call_id)
        cleaned.append(call_id)
    now = datetime.now(timezone.utc).isoformat()
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("DELETE FROM saved_calls WHERE email = ?"),
            (email,),
        )
        for call_id in cleaned:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO saved_calls (email, call_id, created_at)
                VALUES (?, ?, ?)
                """),
                (email, call_id, now),
            )
    return list_saved_call_ids(email)


def merge_saved_calls(email: str, call_ids: list[str]) -> list[str]:
    for call_id in call_ids:
        save_call(email, call_id)
    return list_saved_call_ids(email)
