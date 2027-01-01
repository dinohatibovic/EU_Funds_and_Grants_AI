"""Persistent harvest queue and once-per-day job markers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.core.database import db_ctx, db_exec, q
from backend.app.services.catalog import utc_now_iso

SARAJEVO = ZoneInfo("Europe/Sarajevo")
MAX_ATTEMPTS = 3


def sarajevo_today() -> str:
    return datetime.now(SARAJEVO).date().isoformat()


def _row(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def job_already_ran(job_name: str, run_date: str | None = None) -> bool:
    day = run_date or sarajevo_today()
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT job_name FROM job_runs WHERE job_name = ? AND run_date = ?"),
            (job_name, day),
        ).fetchone()
    return row is not None


def mark_job_ran(job_name: str, run_date: str | None = None) -> None:
    day = run_date or sarajevo_today()
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT job_name FROM job_runs WHERE job_name = ? AND run_date = ?"),
            (job_name, day),
        ).fetchone()
        if existing:
            return
        db_exec(
            conn,
            cursor_factory,
            q("INSERT INTO job_runs (job_name, run_date, completed_at) VALUES (?, ?, ?)"),
            (job_name, day, utc_now_iso()),
        )


def upsert_queue_item(
    *,
    item_id: str,
    kind: str,
    url: str,
    site_id: str = "",
    title: str = "",
    institution: str = "",
    priority: int = 0,
) -> None:
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT id, status FROM harvest_queue WHERE id = ?"),
            (item_id,),
        ).fetchone()
        if existing:
            return
        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO harvest_queue (
                id, kind, site_id, url, title, institution, priority,
                status, attempts, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)
            """),
            (
                item_id,
                kind,
                site_id,
                url,
                title,
                institution,
                priority,
                utc_now_iso(),
            ),
        )


def get_queue_item(item_id: str) -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM harvest_queue WHERE id = ?"),
            (item_id,),
        ).fetchone()
    return _row(row)


def touch_queue_item(item_id: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("UPDATE harvest_queue SET last_processed_at = ? WHERE id = ?"),
            (utc_now_iso(), item_id),
        )


def next_pending(kind: str, limit: int) -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            q("""
            SELECT * FROM harvest_queue
            WHERE kind = ? AND status = 'pending'
            ORDER BY
                CASE WHEN last_processed_at IS NULL THEN 0 ELSE 1 END,
                last_processed_at ASC,
                priority DESC,
                created_at ASC,
                id ASC
            LIMIT ?
            """),
            (kind, limit),
        ).fetchall()
    return [_row(row) for row in rows]


def mark_queue_done(item_id: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("""
            UPDATE harvest_queue
            SET status = 'done', last_error = NULL, last_processed_at = ?
            WHERE id = ?
            """),
            (utc_now_iso(), item_id),
        )


def mark_queue_retry(item_id: str, error: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT attempts FROM harvest_queue WHERE id = ?"),
            (item_id,),
        ).fetchone()
        attempts = int((_row(row).get("attempts") or 0) + 1)
        status = "failed" if attempts >= MAX_ATTEMPTS else "pending"
        db_exec(
            conn,
            cursor_factory,
            q("""
            UPDATE harvest_queue
            SET attempts = ?, status = ?, last_error = ?, last_processed_at = ?
            WHERE id = ?
            """),
            (attempts, status, error[:500], utc_now_iso(), item_id),
        )


def get_harvest_state(key: str) -> str:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT value FROM harvest_state WHERE key = ?"),
            (key,),
        ).fetchone()
    return str(_row(row).get("value") or "")


def set_harvest_state(key: str, value: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT key FROM harvest_state WHERE key = ?"),
            (key,),
        ).fetchone()
        if existing:
            db_exec(
                conn,
                cursor_factory,
                q("UPDATE harvest_state SET value = ?, updated_at = ? WHERE key = ?"),
                (value, utc_now_iso(), key),
            )
            return
        db_exec(
            conn,
            cursor_factory,
            q("INSERT INTO harvest_state (key, value, updated_at) VALUES (?, ?, ?)"),
            (key, value, utc_now_iso()),
        )


def queue_counts() -> dict[str, int]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT status, COUNT(*) AS n FROM harvest_queue GROUP BY status",
        ).fetchall()
    counts = {"pending": 0, "done": 0, "failed": 0}
    for row in rows:
        data = _row(row)
        counts[str(data.get("status") or "")] = int(data.get("n") or 0)
    return counts
