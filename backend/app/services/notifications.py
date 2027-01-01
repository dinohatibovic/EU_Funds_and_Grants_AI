"""Match approved calls to client profiles and send deadline reminders."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from ai_core.rag_pipeline.grant_visibility import (
    is_user_visible_grant,
    parse_deadline,
)
from backend.app.core.database import db_ctx, db_exec, q
from backend.app.services.catalog import list_catalog_grants
from backend.app.services.emailer import send_email
from backend.app.services.push import (
    list_subscription_emails,
    send_push_to_user,
)
from backend.app.services.saved_calls import (
    list_emails_with_any_saved_calls,
    list_emails_with_saved_call,
    list_saved_call_ids,
)

SARAJEVO_TZ = ZoneInfo("Europe/Sarajevo")
DISCLAIMER = "FinAssistBH nije povezan s EU ni s organima vlasti."


def _row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def profile_flag(profile: dict[str, Any] | None, key: str, default: bool = True) -> bool:
    if not profile or key not in profile or profile.get(key) is None:
        return default
    value = profile.get(key)
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


def _has_source_url(call: dict[str, Any]) -> bool:
    url = str(call.get("url") or "").strip()
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_notifiable_call(call: dict[str, Any] | None, *, today: date | None = None) -> bool:
    """Notify only approved open calls that include an official source link."""
    if not call or not is_user_visible_grant(call, today=today):
        return False
    return _has_source_url(call)


def upsert_profile(
    email: str,
    activity: str,
    municipality: str,
    company_size: str,
    *,
    notify_new_calls: bool | None = None,
    notify_deadlines: bool | None = None,
    notify_push_new_calls: bool | None = None,
    notify_push_deadlines: bool | None = None,
    notify_calendar: bool | None = None,
) -> dict[str, Any]:
    current = get_profile(email) or {}
    flags = {
        "notify_new_calls": (
            profile_flag(current, "notify_new_calls", True)
            if notify_new_calls is None
            else bool(notify_new_calls)
        ),
        "notify_deadlines": (
            profile_flag(current, "notify_deadlines", True)
            if notify_deadlines is None
            else bool(notify_deadlines)
        ),
        "notify_push_new_calls": (
            profile_flag(current, "notify_push_new_calls", True)
            if notify_push_new_calls is None
            else bool(notify_push_new_calls)
        ),
        "notify_push_deadlines": (
            profile_flag(current, "notify_push_deadlines", True)
            if notify_push_deadlines is None
            else bool(notify_push_deadlines)
        ),
        "notify_calendar": (
            profile_flag(current, "notify_calendar", True)
            if notify_calendar is None
            else bool(notify_calendar)
        ),
    }
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT email FROM client_profiles WHERE email = ?"),
            (email,),
        ).fetchone()
        now = datetime.now(timezone.utc).isoformat()
        if existing:
            db_exec(
                conn,
                cursor_factory,
                q("""
                UPDATE client_profiles
                SET activity = ?, municipality = ?, company_size = ?,
                    notify_new_calls = ?, notify_deadlines = ?,
                    notify_push_new_calls = ?, notify_push_deadlines = ?,
                    notify_calendar = ?, updated_at = ?
                WHERE email = ?
                """),
                (
                    activity,
                    municipality,
                    company_size,
                    flags["notify_new_calls"],
                    flags["notify_deadlines"],
                    flags["notify_push_new_calls"],
                    flags["notify_push_deadlines"],
                    flags["notify_calendar"],
                    now,
                    email,
                ),
            )
        else:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO client_profiles (
                    email, activity, municipality, company_size,
                    notify_new_calls, notify_deadlines,
                    notify_push_new_calls, notify_push_deadlines,
                    notify_calendar
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """),
                (
                    email,
                    activity,
                    municipality,
                    company_size,
                    flags["notify_new_calls"],
                    flags["notify_deadlines"],
                    flags["notify_push_new_calls"],
                    flags["notify_push_deadlines"],
                    flags["notify_calendar"],
                ),
            )
    return get_profile(email) or {"email": email}


def get_profile(email: str) -> dict[str, Any] | None:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM client_profiles WHERE email = ?"),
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
            q("""
            SELECT id FROM notification_log
            WHERE email = ? AND call_id = ? AND kind = ?
            """),
            (email, call_id, kind),
        ).fetchone()
    return row is not None


def _log_notification(email: str, call_id: str, kind: str, status: str, detail: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("""
            INSERT INTO notification_log (email, call_id, kind, status, detail)
            VALUES (?, ?, ?, ?, ?)
            """),
            (email, call_id, kind, status, detail),
        )


def profile_matches_call(profile: dict[str, Any], call: dict[str, Any]) -> bool:
    sectors = call.get("sectors") or []
    if isinstance(sectors, str):
        sectors = [sectors]
    haystack = " ".join(
        str(call.get(key) or "")
        for key in ("title", "description", "category", "eligibility")
    ).lower()
    haystack = f"{haystack} {' '.join(str(item) for item in sectors)}".lower()
    activity = str(profile.get("activity") or "").strip().lower()
    municipality = str(profile.get("municipality") or "").strip().lower()
    size = str(profile.get("company_size") or "").strip().lower()
    if activity and activity not in haystack and activity not in {"msp", "sme", "sve"}:
        tokens = [part for part in activity.replace("/", " ").replace("-", " ").split() if len(part) > 2]
        if tokens and not any(token in haystack for token in tokens):
            return False
    if municipality and municipality not in haystack and municipality not in {"bih", "fbih"}:
        regions = " ".join(call.get("regions") or []).lower()
        if municipality not in regions and "bih" not in regions:
            return False
    if size and size in {"obrt", "mikro"} and "obrt" not in haystack and "mikro" not in haystack:
        return True
    return True


def _profile_or_default(email: str) -> dict[str, Any]:
    return get_profile(email) or {
        "email": email,
        "activity": "",
        "municipality": "",
        "company_size": "",
        "notify_new_calls": True,
        "notify_deadlines": True,
        "notify_push_new_calls": True,
        "notify_push_deadlines": True,
        "notify_calendar": True,
    }


def _push_payload(call: dict[str, Any], title: str, body: str) -> dict[str, Any]:
    from backend.app.core import config

    return {
        "title": title,
        "body": body,
        "url": str(call.get("url") or f"{config.public_site_url()}/pozivi.html"),
        "call_id": call.get("id"),
    }


def notify_new_approved_call(call: dict[str, Any]) -> int:
    if not is_notifiable_call(call):
        return 0
    sent = 0
    notified_push: set[str] = set()
    for profile in list_profiles():
        if not profile_matches_call(profile, call):
            continue
        email = profile["email"]
        if profile_flag(profile, "notify_new_calls", True) and not _already_sent(
            email, call["id"], "new_call"
        ):
            status = send_email(
                email,
                f"Novi odobreni poziv: {call.get('title')}",
                (
                    f"Odobren je poziv {call.get('title')}.\n"
                    f"Rok: {call.get('deadline') or 'nije naveden'}\n"
                    f"Izvor: {call.get('url')}\n"
                    f"{DISCLAIMER}"
                ),
            )
            _log_notification(email, call["id"], "new_call", status, call.get("title") or "")
            sent += 1
        if profile_flag(profile, "notify_push_new_calls", True):
            sent += _send_new_call_push(email, call)
            notified_push.add(email)

    favorite_emails = set(list_emails_with_saved_call(str(call.get("id") or "")))
    for email in favorite_emails | set(list_subscription_emails()):
        if email in notified_push:
            continue
        profile = _profile_or_default(email)
        matches = email in favorite_emails or (
            bool(profile.get("activity") or profile.get("municipality"))
            and profile_matches_call(profile, call)
        )
        if not matches:
            continue
        if not profile_flag(profile, "notify_push_new_calls", True):
            continue
        sent += _send_new_call_push(email, call)
        notified_push.add(email)
    return sent


def _send_new_call_push(email: str, call: dict[str, Any]) -> int:
    kind = "push_new_call"
    if _already_sent(email, call["id"], kind):
        return 0
    status = send_push_to_user(
        email,
        _push_payload(
            call,
            f"Novi poziv: {call.get('title')}",
            (
                f"Rok: {call.get('deadline') or 'nije naveden'}. "
                f"Izvor: {call.get('url')}. {DISCLAIMER}"
            ),
        ),
    )
    if status in {"skipped", "no_subscription"}:
        return 0
    _log_notification(email, call["id"], kind, status, call.get("title") or "")
    return 1 if status == "sent" else 0


def send_deadline_reminders(*, today: date | None = None) -> int:
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    sent = 0
    visible = [
        call
        for call in list_catalog_grants()
        if is_notifiable_call(call, today=as_of)
    ]
    profiles = {profile["email"]: profile for profile in list_profiles()}
    saved_emails = set(list_emails_with_any_saved_calls())
    for call in visible:
        deadline = parse_deadline(call.get("deadline"))
        if deadline is None:
            continue
        days_left = (deadline - as_of).days
        if days_left not in {7, 2}:
            continue
        kind = f"deadline_{days_left}d"
        push_kind = f"push_deadline_{days_left}d"
        for email, profile in profiles.items():
            if not profile_flag(profile, "notify_deadlines", True):
                continue
            if _already_sent(email, call["id"], kind):
                continue
            status = send_email(
                email,
                f"Podsjetnik: rok za {call.get('title')} za {days_left} dana",
                (
                    f"Rok za prijavu ističe {deadline.isoformat()} ({days_left} dana).\n"
                    f"Izvor: {call.get('url')}\n"
                    "Provjerite službeni poziv prije prijave.\n"
                    f"{DISCLAIMER}"
                ),
            )
            _log_notification(email, call["id"], kind, status, str(days_left))
            sent += 1
        for email in saved_emails:
            saved_ids = set(list_saved_call_ids(email))
            if str(call.get("id") or "") not in saved_ids:
                continue
            profile = profiles.get(email) or _profile_or_default(email)
            if not profile_flag(profile, "notify_push_deadlines", True):
                continue
            if _already_sent(email, call["id"], push_kind):
                continue
            status = send_push_to_user(
                email,
                _push_payload(
                    call,
                    f"Rok za {days_left} dana: {call.get('title')}",
                    (
                        f"Rok za prijavu ističe {deadline.isoformat()} "
                        f"({days_left} dana). Izvor: {call.get('url')}. {DISCLAIMER}"
                    ),
                ),
            )
            if status in {"skipped", "no_subscription"}:
                continue
            _log_notification(email, call["id"], push_kind, status, str(days_left))
            if status == "sent":
                sent += 1
    return sent
