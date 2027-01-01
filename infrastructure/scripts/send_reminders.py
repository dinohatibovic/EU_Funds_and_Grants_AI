#!/usr/bin/env python3
"""Send 7-day and 2-day deadline reminders for approved open calls."""

from __future__ import annotations

import os

from backend.app.core import config
from backend.app.db.migrate import migrate_catalog
from backend.app.services.notifications import send_deadline_reminders


def missing_database_secret() -> list[str]:
    if not (os.getenv("DATABASE_URL") or "").strip():
        return ["DATABASE_URL"]
    return []


def missing_email_secrets() -> list[str]:
    """Return email secrets that are not configured."""
    missing: list[str] = []
    provider = (os.getenv("EMAIL_PROVIDER") or "").strip().lower()
    if provider == "brevo":
        if not (os.getenv("BREVO_API_KEY") or "").strip():
            missing.append("BREVO_API_KEY")
        if not (os.getenv("EMAIL_FROM_ADDRESS") or "").strip():
            missing.append("EMAIL_FROM_ADDRESS")
        return missing

    if provider != "smtp":
        missing.append("EMAIL_PROVIDER")
        return missing

    if not (os.getenv("SMTP_HOST") or "").strip():
        missing.append("SMTP_HOST")
    if not (os.getenv("SMTP_USERNAME") or "").strip():
        missing.append("SMTP_USERNAME")
    if not (os.getenv("SMTP_PASSWORD") or "").strip():
        missing.append("SMTP_PASSWORD")
    from_email = (
        os.getenv("SMTP_FROM")
        or os.getenv("EMAIL_FROM_ADDRESS")
        or os.getenv("SMTP_USERNAME")
        or ""
    ).strip()
    if not from_email:
        missing.append("SMTP_FROM")
    return missing


def missing_reminder_secrets() -> list[str]:
    """Return required production secrets that are not configured.

    DATABASE_URL is always required. Email secrets are required only when
    Web Push is also unavailable, so a VAPID-only setup can still send
    device reminders.
    """
    missing = missing_database_secret()
    email_missing = missing_email_secrets()
    if email_missing and not config.vapid_configured():
        missing.extend(email_missing)
    return missing


def main() -> int:
    missing = missing_reminder_secrets()
    if missing:
        print(
            "Preskačem slanje podsjetnika: nedostaju tajne/env varijable: "
            + ", ".join(missing)
        )
        return 0

    email_missing = missing_email_secrets()
    if email_missing:
        print(
            "Email podsjetnici se preskaču: nedostaju tajne/env varijable: "
            + ", ".join(email_missing)
        )
    if not config.vapid_configured():
        print("Web Push se preskače: nedostaju VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY ili VAPID_SUBJECT.")

    migrate_catalog()
    sent = send_deadline_reminders()
    print(f"reminders={sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
