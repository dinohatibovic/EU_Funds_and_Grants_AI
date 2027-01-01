"""Deadline reminder script, workflow skip path and idempotency."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from backend.app.core import config
from backend.app.core.database import init_user_db
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import import_grant_record
from backend.app.services.notifications import send_deadline_reminders, upsert_profile

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "deadline-reminders.yml"
SCRIPT = ROOT / "infrastructure" / "scripts" / "send_reminders.py"


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "reminders.db"))
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    init_user_db()
    migrate_catalog()


def test_workflow_schedules_sarajevo_morning_and_manual_run():
    source = WORKFLOW.read_text(encoding="utf-8")
    assert 'cron: "0 6,7,9,12,15 * * *"' in source
    assert "workflow_dispatch:" in source
    assert "daily_gate.py --job deadline-reminders" in source
    assert "već je odrađen" not in source or "daily_gate.py" in source
    assert "python -m pip install -r requirements.txt -c constraints.txt" in source
    assert "secrets.DATABASE_URL" in source
    assert "secrets.EMAIL_PROVIDER" in source
    assert "secrets.SMTP_HOST" in source
    assert "secrets.SMTP_PASSWORD" in source
    assert "secrets.SMTP_USERNAME" in source
    assert "secrets.SMTP_FROM" in source
    assert "secrets.SMTP_FROM_NAME" in source
    assert "secrets.BREVO_API_KEY" in source
    assert "Preskačem slanje podsjetnika: nedostaju tajne" in source
    assert "python infrastructure/scripts/send_reminders.py" in source


def test_script_skips_cleanly_without_secrets():
    env = os.environ.copy()
    for key in (
        "DATABASE_URL",
        "EMAIL_PROVIDER",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM",
        "SMTP_FROM_NAME",
        "BREVO_API_KEY",
        "EMAIL_FROM_ADDRESS",
        "EMAIL_FROM_NAME",
        "VAPID_PUBLIC_KEY",
        "VAPID_PRIVATE_KEY",
        "VAPID_SUBJECT",
    ):
        env.pop(key, None)
    env["PYTHONPATH"] = str(ROOT)

    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0
    assert "Preskačem slanje podsjetnika" in completed.stdout
    assert "DATABASE_URL" in completed.stdout
    assert "EMAIL_PROVIDER" in completed.stdout


def test_deadline_reminders_are_idempotent(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    deadline = (date.today() + timedelta(days=7)).isoformat()
    import_grant_record(
        {
            "id": "reminder_call_1",
            "title": "Poziv sa rokom za 7 dana",
            "description": "Otvoreni poziv za MSP.",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": deadline,
            "url": "https://tra.ba/poziv",
            "verified_score": 90,
            "relevance": "High",
            "budget": "7.000 KM",
        }
    )
    upsert_profile("klijent@example.com", "digitalizacija", "Tešanj", "malo")

    first = send_deadline_reminders(today=date.today())
    second = send_deadline_reminders(today=date.today())

    assert first >= 1
    assert second == 0
