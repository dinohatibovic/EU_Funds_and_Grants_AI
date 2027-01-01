"""Web Push subscriptions and delivery. Missing VAPID keys skip sending."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, q

logger = logging.getLogger("eu_grants_api")


def _row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def vapid_public_key() -> str | None:
    key = config.vapid_public_key()
    return key or None


def save_subscription(
    email: str,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: str = "",
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    endpoint = str(endpoint or "").strip()
    with db_ctx() as (conn, cursor_factory):
        existing = db_exec(
            conn,
            cursor_factory,
            q("SELECT id FROM push_subscriptions WHERE endpoint = ?"),
            (endpoint,),
        ).fetchone()
        if existing:
            db_exec(
                conn,
                cursor_factory,
                q("""
                UPDATE push_subscriptions
                SET email = ?, p256dh = ?, auth = ?, user_agent = ?, updated_at = ?
                WHERE endpoint = ?
                """),
                (email, p256dh, auth, user_agent, now, endpoint),
            )
        else:
            db_exec(
                conn,
                cursor_factory,
                q("""
                INSERT INTO push_subscriptions
                    (email, endpoint, p256dh, auth, user_agent, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """),
                (email, endpoint, p256dh, auth, user_agent, now, now),
            )
    return {"email": email, "endpoint": endpoint, "saved": True}


def delete_subscription(email: str, endpoint: str | None = None) -> int:
    with db_ctx() as (conn, cursor_factory):
        if endpoint:
            cursor = db_exec(
                conn,
                cursor_factory,
                q("DELETE FROM push_subscriptions WHERE email = ? AND endpoint = ?"),
                (email, endpoint),
            )
        else:
            cursor = db_exec(
                conn,
                cursor_factory,
                q("DELETE FROM push_subscriptions WHERE email = ?"),
                (email,),
            )
        return int(getattr(cursor, "rowcount", 0) or 0)


def list_subscriptions(email: str) -> list[dict[str, Any]]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            q("SELECT * FROM push_subscriptions WHERE email = ?"),
            (email,),
        ).fetchall()
    return [_row(row) for row in rows]


def list_subscription_emails() -> list[str]:
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT DISTINCT email FROM push_subscriptions",
        ).fetchall()
    return [str(_row(row).get("email") or "") for row in rows if _row(row).get("email")]


def _delete_endpoint(endpoint: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("DELETE FROM push_subscriptions WHERE endpoint = ?"),
            (endpoint,),
        )


def send_web_push(subscription: dict[str, Any], payload: dict[str, Any]) -> str:
    """Send one push. Returns sent, skipped, gone or error."""
    if not config.vapid_configured():
        logger.info("Web Push preskočen: VAPID ključevi nisu postavljeni.")
        return "skipped"
    try:
        from pywebpush import WebPushException, webpush
    except Exception as exc:  # pragma: no cover - import guard
        logger.warning("pywebpush nije dostupan (%s).", exc)
        return "skipped"

    subscription_info = {
        "endpoint": subscription.get("endpoint"),
        "keys": {
            "p256dh": subscription.get("p256dh"),
            "auth": subscription.get("auth"),
        },
    }
    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=config.vapid_private_key(),
            vapid_claims={"sub": config.vapid_subject()},
        )
        return "sent"
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code in {404, 410}:
            _delete_endpoint(str(subscription.get("endpoint") or ""))
            return "gone"
        logger.warning("Web Push nije poslan (%s).", exc)
        return "error"
    except Exception as exc:
        logger.warning("Web Push nije poslan (%s).", exc)
        return "error"


def send_push_to_user(email: str, payload: dict[str, Any]) -> str:
    if not config.vapid_configured():
        return "skipped"
    subscriptions = list_subscriptions(email)
    if not subscriptions:
        return "no_subscription"
    statuses = [send_web_push(item, payload) for item in subscriptions]
    if any(status == "sent" for status in statuses):
        return "sent"
    if all(status == "skipped" for status in statuses):
        return "skipped"
    return statuses[-1] if statuses else "error"
