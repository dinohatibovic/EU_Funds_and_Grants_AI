"""Match approved calls to client profiles and send deadline reminders."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from ai_core.rag_pipeline.grant_visibility import parse_deadline
from backend.app.core.database import db_ctx, db_exec, ph
from backend.app.services.catalog import list_catalog_grants
from backend.app.services.emailer import send_email
from ai_core.rag_pipeline.grant_visibility import is_user_visible_grant


def _row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def upsert_profile(email: str, activity: str, municipality: str, company_size: str) -> dict[str, Any]:
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            f"SELECT email FROM client_profiles WHERE email = {ph()}",
            (email,),
        ).fetchone()
        if existing:
            db_exec(
                conn,
                cursor_factory,
                f"""
                UPDATE client_profiles
                SET activity = {ph()}, municipality = {ph()}, company_size = {ph()},
                    updated_at = {ph()}
                WHERE email = {ph()}
                """,
                (activity, municipality, company_size, datetime.now(timezone.utc).isoformat(), email),
            )
        else:
            db_exec(
                conn,
                cursor_factory,
                f"""
                INSERT INTO client_profiles (email, activity, municipality, company_size)
                VALUES ({ph()}, {ph()}, {ph()}, {ph()})
                """,
                (email, activity, municipality, company_size),
            )
    return get_profile(email)


def get_profile(email: str) -> dict[str, Any] | None:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            f"SELECT * FROM client_profiles WHERE email = {ph()}",
            (email,),
        ).fetchone()
    return _row(row) if row else None


def list_profiles() -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(conn, cursor_factory, "SELECT * FROM client_profiles").fetchall()
    return [_row(row) for row in rows]


def _already_sent(email: str, call_id: str, kind: str) -> bool:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            f"""
            SELECT id FROM notification_log
            WHERE email = {ph()} AND call_id = {ph()} AND kind = {ph()}
            """,
            (email, call_id, kind),
        ).fetchone()
    return row is not None


def _log_notification(email: str, call_id: str, kind: str, status: str, detail: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            f"""
            INSERT INTO notification_log (email, call_id, kind, status, detail)
            VALUES ({ph()}, {ph()}, {ph()}, {ph()}, {ph()})
            """,
            (email, call_id, kind, status, detail),
        )


def profile_matches_call(profile: dict[str, Any], call: dict[str, Any]) -> bool:
    haystack = " ".join(
        str(call.get(key) or "")
        for key in ("title", "description", "category", "eligibility")
    ).lower()
    activity = str(profile.get("activity") or "").strip().lower()
    municipality = str(profile.get("municipality") or "").strip().lower()
    size = str(profile.get("company_size") or "").strip().lower()
    if activity and activity not in haystack and activity not in {"msp", "sme", "sve"}:
        # Keep matching broad: activity is a hint, not a hard exclude unless present.
        pass
    if municipality and municipality not in haystack and municipality not in {"bih", "fbih"}:
        regions = " ".join(call.get("regions") or []).lower()
        if municipality not in regions and "bih" not in regions:
            return False
    if size and size in {"obrt", "mikro"} and "obrt" not in haystack and "mikro" not in haystack:
        return True
    return True


def notify_new_approved_call(call: dict[str, Any]) -> int:
    sent = 0
    for profile in list_profiles():
        if not profile_matches_call(profile, call):
            continue
        email = profile["email"]
        if _already_sent(email, call["id"], "new_call"):
            continue
        status = send_email(
            email,
            f"Novi odobreni poziv: {call.get('title')}",
            (
                f"Odobren je poziv {call.get('title')}.\n"
                f"Rok: {call.get('deadline') or 'nije naveden'}\n"
                f"Izvor: {call.get('url')}\n"
                "FinAssistBH nije povezan s EU ni s organima vlasti."
            ),
        )
        _log_notification(email, call["id"], "new_call", status, call.get("title") or "")
        sent += 1
    return sent


def send_deadline_reminders(*, today: date | None = None) -> int:
    as_of = today or datetime.now(timezone.utc).date()
    sent = 0
    visible = [call for call in list_catalog_grants() if is_user_visible_grant(call, today=as_of)]
    for call in visible:
        deadline = parse_deadline(call.get("deadline"))
        if deadline is None:
            continue
        days_left = (deadline - as_of).days
        if days_left not in {7, 2}:
            continue
        kind = f"deadline_{days_left}d"
        for profile in list_profiles():
            email = profile["email"]
            if _already_sent(email, call["id"], kind):
                continue
            status = send_email(
                email,
                f"Podsjetnik: rok za {call.get('title')} za {days_left} dana",
                (
                    f"Rok za prijavu ističe {deadline.isoformat()} ({days_left} dana).\n"
                    f"Izvor: {call.get('url')}\n"
                    "Provjerite službeni poziv prije prijave."
                ),
            )
            _log_notification(email, call["id"], kind, status, str(days_left))
            sent += 1
    return sent
