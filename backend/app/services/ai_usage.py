"""Persistent daily AI-answer quota for registered users.

Counts successful grounded AI answers per Europe/Sarajevo calendar day.
The deterministic "no confirmed open calls" fallback is not counted.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, init_user_db, q

SARAJEVO_TZ = ZoneInfo("Europe/Sarajevo")
LIMITED_TIERS = frozenset({"", "free", "unknown", "none", "null"})
DEFAULT_FREE_DAILY_AI_LIMIT = 3


def get_free_daily_ai_limit() -> int:
    """Return the configurable free-tier daily AI answer limit."""
    raw = os.getenv("FREE_DAILY_AI_LIMIT", str(DEFAULT_FREE_DAILY_AI_LIMIT))
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        value = DEFAULT_FREE_DAILY_AI_LIMIT
    return max(0, value)


def sarajevo_today(*, now: datetime | None = None) -> date:
    """Calendar day in Europe/Sarajevo."""
    current = now or datetime.now(SARAJEVO_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SARAJEVO_TZ)
    return current.astimezone(SARAJEVO_TZ).date()


def next_sarajevo_midnight_iso(*, today: date | None = None) -> str:
    """ISO timestamp of the next Europe/Sarajevo midnight."""
    usage_day = today or sarajevo_today()
    midnight = datetime(
        usage_day.year,
        usage_day.month,
        usage_day.day,
        tzinfo=SARAJEVO_TZ,
    ) + timedelta(days=1)
    return midnight.isoformat()


def is_limited_tier(tier: str | None) -> bool:
    """Free, empty and unknown subscription tiers share the daily cap."""
    return str(tier or "").strip().lower() in LIMITED_TIERS


def _row_value(row: Any, key: str) -> Any:
    if row is None:
        return None
    if isinstance(row, dict):
        return row.get(key)
    return row[key]


def ensure_ai_usage_table() -> None:
    """Create the usage table if startup migration has not run yet."""
    init_user_db()
    create_sql = (
        """
        CREATE TABLE IF NOT EXISTS ai_daily_usage (
            email TEXT NOT NULL,
            usage_date TEXT NOT NULL,
            answer_count INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (email, usage_date)
        )
        """
        if config.DATABASE_URL
        else """
        CREATE TABLE IF NOT EXISTS ai_daily_usage (
            email TEXT NOT NULL,
            usage_date TEXT NOT NULL,
            answer_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (email, usage_date)
        )
        """
    )
    with db_ctx() as (conn, cursor_factory):
        db_exec(conn, cursor_factory, create_sql)


def get_user_tier(email: str) -> str:
    """Return the stored subscription tier, or free when the user is missing."""
    ensure_ai_usage_table()
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT subscription_tier FROM users WHERE email = ?"),
            (email,),
        ).fetchone()
    if not row:
        return "free"
    return str(_row_value(row, "subscription_tier") or "")


def get_used_count(email: str, usage_date: date | None = None) -> int:
    """Return how many counted AI answers the user already used today."""
    ensure_ai_usage_table()
    day = (usage_date or sarajevo_today()).isoformat()
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("""
            SELECT answer_count FROM ai_daily_usage
            WHERE email = ? AND usage_date = ?
            """),
            (email, day),
        ).fetchone()
    if not row:
        return 0
    try:
        return max(0, int(_row_value(row, "answer_count") or 0))
    except (TypeError, ValueError):
        return 0


def inspect_ai_usage(email: str, *, today: date | None = None) -> dict[str, Any]:
    """Return the current daily AI quota snapshot for a registered user."""
    usage_day = today or sarajevo_today()
    limit = get_free_daily_ai_limit()
    admin = config.is_admin_email(email)
    tier = get_user_tier(email)
    limited = (not admin) and is_limited_tier(tier)
    used = get_used_count(email, usage_day) if limited else 0
    remaining = max(0, limit - used) if limited else None
    return {
        "email": email,
        "plan": tier or "free",
        "limited": limited,
        "limit": limit if limited else None,
        "used": used if limited else None,
        "remaining": remaining,
        "usage_date": usage_day.isoformat(),
        "timezone": "Europe/Sarajevo",
        "reset_at": next_sarajevo_midnight_iso(today=usage_day),
        "is_admin": admin,
    }


def record_ai_answer(email: str, *, today: date | None = None) -> dict[str, Any]:
    """Persist one successful counted AI answer for a limited user."""
    snapshot = inspect_ai_usage(email, today=today)
    if not snapshot["limited"]:
        return snapshot

    usage_day = today or sarajevo_today()
    day = usage_day.isoformat()
    updated_at = datetime.now(SARAJEVO_TZ).isoformat()
    ensure_ai_usage_table()
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO ai_daily_usage (email, usage_date, answer_count, updated_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT (email, usage_date)
            DO UPDATE SET
                answer_count = ai_daily_usage.answer_count + 1,
                updated_at = ?
            """),
            (email, day, updated_at, updated_at),
        )
    return inspect_ai_usage(email, today=usage_day)


def daily_limit_message(limit: int | None = None) -> str:
    """Bosnian 429 message shown when the free daily quota is exhausted."""
    effective = get_free_daily_ai_limit() if limit is None else limit
    return (
        f"Iskoristili ste {effective} besplatna AI odgovora za danas. "
        "Pokušajte sutra ili pogledajte pakete na stranici Usluge i cijene."
    )


def should_count_ai_answer(result: Any) -> bool:
    """Count only grounded answers that include at least one confirmed call.

    The deterministic fallback used when retrieval finds no confirmed open
    call does not consume quota, because Gemini is not asked to generate.
    """
    results = getattr(result, "results", None)
    if results is None and isinstance(result, dict):
        results = result.get("results")
    return bool(results)
