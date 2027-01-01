"""Admin authorization and approve/edit/reject flow."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from backend.app.core import config, rate_limit
from backend.app.core.database import init_user_db
from backend.app.core.security import create_jwt
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.ingestion_store import insert_extracted_fields, insert_pending_call
from backend.app.services.notifications import send_deadline_reminders, upsert_profile


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "admin.db"))
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    return TestClient(app_module.app)


def _pending_call():
    insert_pending_call(
        call_id="pending_review_1",
        title="Javni poziv za digitalizaciju MMSP",
        url="https://tra.ba/poziv-digital",
        source_url="https://tra.ba/category/javni-pozivi/",
        call_type="grant",
        fields={
            "deadline": {"value": (date.today() + timedelta(days=7)).isoformat()},
            "budget": {"value": "7.214,28 KM"},
        },
        description="Rok i iznos su navedeni u službenom pozivu.",
    )
    insert_extracted_fields(
        "pending_review_1",
        {
            "deadline": {
                "value": (date.today() + timedelta(days=7)).isoformat(),
                "document_id": "doc-1",
                "page": 1,
                "quote": "Rok za prijave je naveden u pozivu.",
                "confidence": 0.9,
            }
        },
    )


def test_pending_list_requires_admin(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    _pending_call()
    user_token = create_jwt("user@example.com")
    denied = client.get("/admin/pending", headers={"Authorization": f"Bearer {user_token}"})
    assert denied.status_code == 403

    admin_token = create_jwt("admin@example.com")
    allowed = client.get("/admin/pending", headers={"Authorization": f"Bearer {admin_token}"})
    assert allowed.status_code == 200
    calls = allowed.json()["calls"]
    assert calls[0]["id"] == "pending_review_1"
    assert calls[0]["extracted_fields"][0]["quoted_text"]


def test_approve_makes_call_visible_reject_hides_it(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    _pending_call()
    admin = {"Authorization": f"Bearer {create_jwt('admin@example.com')}"}

    hidden = client.get("/grants/pending_review_1")
    assert hidden.status_code == 404

    edited = client.post(
        "/admin/calls/pending_review_1/edit",
        headers=admin,
        json={"budget": "do 7.214,28 KM", "notes": "ispravka iznosa"},
    )
    assert edited.status_code == 200
    assert edited.json()["call"]["budget"] == "do 7.214,28 KM"

    approved = client.post(
        "/admin/calls/pending_review_1/approve",
        headers=admin,
        json={"notes": "izvor provjeren"},
    )
    assert approved.status_code == 200
    stored = get_catalog_grant("pending_review_1")
    assert stored["verification_status"] == "approved"
    visible = client.get("/grants/pending_review_1")
    assert visible.status_code == 200
    assert visible.json()["url"].startswith("https://")

    rejected = client.post(
        "/admin/calls/pending_review_1/reject",
        headers=admin,
        json={"notes": "povučeno"},
    )
    assert rejected.status_code == 200
    assert client.get("/grants/pending_review_1").status_code == 404


def test_profile_and_deadline_reminders_noop_without_provider(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    token = create_jwt("klijent@example.com")
    saved = client.post(
        "/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={"activity": "digitalizacija", "municipality": "Tešanj", "company_size": "malo"},
    )
    assert saved.status_code == 200
    assert saved.json()["municipality"] == "Tešanj"

    _pending_call()
    admin = {"Authorization": f"Bearer {create_jwt('admin@example.com')}"}
    client.post("/admin/calls/pending_review_1/approve", headers=admin, json={"notes": ""})
    upsert_profile("klijent@example.com", "digitalizacija", "Tešanj", "malo")
    sent = send_deadline_reminders(today=date.today())
    assert sent >= 1
    rate_limit._rate_limit_store.clear()
