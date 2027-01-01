"""Web Push subscription storage, mocked delivery and idempotent reminders."""

from datetime import date, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.core import config, rate_limit
from backend.app.core.database import init_user_db
from backend.app.core.security import create_jwt
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import import_grant_record
from backend.app.services.notifications import (
    notify_new_approved_call,
    send_deadline_reminders,
    upsert_profile,
)
from backend.app.services.push import save_subscription
from backend.app.services.saved_calls import save_call


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "push.db"))
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public-test-key")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private-test-key")
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:test@example.com")
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    return TestClient(app_module.app)


def _open_call(call_id: str, days: int):
    import_grant_record(
        {
            "id": call_id,
            "title": "Poziv sačuvan za push",
            "description": "Digitalizacija za MSP.",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": (date.today() + timedelta(days=days)).isoformat(),
            "url": "https://tra.ba/poziv",
            "verified_score": 90,
            "sectors": ["digitalization"],
            "regions": ["BiH"],
        }
    )


def test_vapid_public_key_disabled_without_env(monkeypatch, tmp_path):
    monkeypatch.delenv("VAPID_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("VAPID_SUBJECT", raising=False)
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "push-off.db"))
    init_user_db()
    migrate_catalog()
    from backend.app import main as app_module

    client = TestClient(app_module.app)
    response = client.get("/push/vapid-public-key")
    assert response.status_code == 200
    assert response.json()["enabled"] is False


def test_push_subscription_requires_login_and_https_endpoint(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    payload = {
        "endpoint": "https://push.example/sub/1",
        "keys": {"p256dh": "abc", "auth": "def"},
    }
    denied = client.post("/me/push/subscribe", json=payload)
    assert denied.status_code == 401

    headers = {"Authorization": f"Bearer {create_jwt('push@example.com')}"}
    bad = client.post(
        "/me/push/subscribe",
        headers=headers,
        json={"endpoint": "http://push.example/sub/1", "keys": {"p256dh": "abc", "auth": "def"}},
    )
    assert bad.status_code == 400
    saved = client.post("/me/push/subscribe", headers=headers, json=payload)
    assert saved.status_code == 200
    assert saved.json()["saved"] is True


def test_deadline_push_for_saved_calls_is_idempotent(monkeypatch, tmp_path):
    _client(monkeypatch, tmp_path)
    _open_call("push_deadline_1", 7)
    upsert_profile("push@example.com", "digitalizacija", "Tešanj", "malo")
    save_call("push@example.com", "push_deadline_1")
    save_subscription(
        "push@example.com",
        "https://push.example/sub/deadline",
        "p256dh-key",
        "auth-key",
    )

    with patch("backend.app.services.push.send_web_push", return_value="sent") as send_mock:
        first = send_deadline_reminders(today=date.today())
        second = send_deadline_reminders(today=date.today())

    assert first >= 1
    assert second == 0
    assert send_mock.call_count == 1
    payload = send_mock.call_args[0][1]
    assert "Poziv sačuvan za push" in payload["title"]
    assert "tra.ba" in payload["body"]
    assert "nije povezan" in payload["body"]


def test_new_call_push_matches_profile_and_skips_unverified(monkeypatch, tmp_path):
    _client(monkeypatch, tmp_path)
    upsert_profile("push@example.com", "digitalizacija", "Tešanj", "malo")
    save_subscription(
        "push@example.com",
        "https://push.example/sub/new",
        "p256dh-key",
        "auth-key",
    )
    approved = {
        "id": "push_new_1",
        "title": "Novi digitalni poziv",
        "description": "Digitalizacija MSP",
        "category": "Lokalni (Tešanj)",
        "status": "otvoren",
        "deadline": (date.today() + timedelta(days=15)).isoformat(),
        "url": "https://tra.ba/novi",
        "verified_score": 90,
        "verification_status": "approved",
        "lifecycle_status": "open",
        "sectors": ["digitalization"],
        "regions": ["BiH"],
    }
    unverified = dict(approved)
    unverified["id"] = "push_hidden"
    unverified["status"] = "neprovjereno"
    unverified["verified_score"] = 10
    unverified["verification_status"] = "unverified"

    with patch("backend.app.services.notifications.send_push_to_user", return_value="sent") as send_mock:
        hidden = notify_new_approved_call(unverified)
        first = notify_new_approved_call(approved)
        second = notify_new_approved_call(approved)

    assert hidden == 0
    assert first >= 1
    assert second == 0
    assert send_mock.call_count == 1
