"""Private tokenized calendar feeds for logged-in users."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, q
from backend.app.services.calendar_ics import build_calendar, is_calendar_eligible
from backend.app.services.catalog import list_catalog_grants
from backend.app.services.notifications import (
    get_profile,
    profile_flag,
    profile_matches_call,
)
from backend.app.services.saved_calls import list_saved_call_ids


def _row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def _feed_urls(token: str) -> dict[str, str]:
    https_url = f"{config.public_api_url()}/calendar/feed/{token}.ics"
    webcal_url = https_url.replace("https://", "webcal://").replace("http://", "webcal://")
    return {"https_url": https_url, "webcal_url": webcal_url, "token": token}


def get_calendar_token_row(email: str) -> dict[str, Any] | None:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM calendar_tokens WHERE email = ?"),
            (email,),
        ).fetchone()
    return _row(row) if row else None


def lookup_email_by_token(token: str) -> str | None:
    token = str(token or "").strip()
    if not token:
        return None
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("""
            SELECT email, revoked_at FROM calendar_tokens
            WHERE token = ?
            """),
            (token,),
        ).fetchone()
    if not row:
        return None
    data = _row(row)
    if data.get("revoked_at"):
        return None
    return str(data.get("email") or "") or None


def issue_calendar_token(email: str, *, rotate: bool = False) -> dict[str, Any]:
    existing = get_calendar_token_row(email)
    if (
        existing
        and existing.get("token")
        and not existing.get("revoked_at")
        and not rotate
    ):
        payload = _feed_urls(str(existing["token"]))
        payload["email"] = email
        payload["active"] = True
        return payload

    token = _new_token()
    now = datetime.now(timezone.utc).isoformat()
    with db_ctx() as (conn, cursor_factory):
        if existing:
            db_exec(
                conn,
                cursor_factory,
                q("""
                UPDATE calendar_tokens
                SET token = ?, created_at = ?, revoked_at = NULL
                WHERE email = ?
                """),
                (token, now, email),
            )
        else:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO calendar_tokens (email, token, created_at, revoked_at)
                VALUES (?, ?, ?, NULL)
                """),
                (email, token, now),
            )
    payload = _feed_urls(token)
    payload["email"] = email
    payload["active"] = True
    return payload


def ensure_calendar_feed(email: str) -> dict[str, Any]:
    return issue_calendar_token(email, rotate=False)


def revoke_calendar_token(email: str) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    existing = get_calendar_token_row(email)
    if existing:
        with db_ctx() as (conn, cursor_factory):
            db_exec(
                conn,
                cursor_factory,
                q("UPDATE calendar_tokens SET revoked_at = ? WHERE email = ?"),
                (now, email),
            )
    return {
        "email": email,
        "active": False,
        "https_url": None,
        "webcal_url": None,
        "token": None,
    }


def feed_calls_for_user(email: str, *, today=None) -> list[dict[str, Any]]:
    profile = get_profile(email) or {}
    if profile and not profile_flag(profile, "notify_calendar", True):
        return []
    saved_ids = set(list_saved_call_ids(email))
    selected: list[dict[str, Any]] = []
    for call in list_catalog_grants():
        if not is_calendar_eligible(call, today=today):
            continue
        call_id = str(call.get("id") or "")
        if call_id in saved_ids:
            selected.append(call)
            continue
        if profile and (profile.get("activity") or profile.get("municipality")):
            if profile_matches_call(profile, call):
                selected.append(call)
    return selected


def render_feed_ics(email: str, *, today=None) -> str:
    calls = feed_calls_for_user(email, today=today)
    return build_calendar(calls, calendar_name="FinAssistBH — moji pozivi", today=today)
