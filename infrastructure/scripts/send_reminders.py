#!/usr/bin/env python3
"""Send 7-day and 2-day deadline reminders for approved open calls."""

from backend.app.db.migrate import migrate_catalog
from backend.app.services.notifications import send_deadline_reminders


def main() -> int:
    migrate_catalog()
    sent = send_deadline_reminders()
    print(f"reminders={sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
