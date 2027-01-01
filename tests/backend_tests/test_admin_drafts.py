"""Admin draft list, edit, approve and reject stay ADMIN_EMAILS-only."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.core import config, rate_limit
from backend.app.core.database import init_user_db
from backend.app.core.security import create_jwt
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.draft_store import insert_draft_call


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "admin-drafts.db"))
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    return TestClient(app_module.app)


def _draft():
    return insert_draft_call(
        title="Javni poziv za digitalizaciju MMSP",
        url="https://tra.ba/poziv-digital",
        source_url="https://tra.ba/category/javni-pozivi/",
        institution="TRA Tešanj",
        deadline="2027-01-28",
        amount="do 7.214,28 KM",
        beneficiaries="MMSP",
        sectors="",
        region="",
        fields={
            "deadline": {
                "value": "2027-01-28",
                "quote": "Rok: 28.01.2027.",
                "confidence": 0.9,
            }
        },
        description="Nacrt iz službene stranice.",
    )


def test_drafts_require_admin(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    call_id = _draft()
    denied = client.get("/admin/drafts", headers={"Authorization": f"Bearer {create_jwt('user@example.com')}"})
    assert denied.status_code == 403
    allowed = client.get("/admin/drafts", headers={"Authorization": f"Bearer {create_jwt('admin@example.com')}"})
    assert allowed.status_code == 200
    calls = allowed.json()["calls"]
    assert calls[0]["id"] == call_id
    assert calls[0]["verification_status"] == "pending"
    assert calls[0]["lifecycle_status"] == "draft"
    assert calls[0]["url"].startswith("https://")
    hidden = client.get(f"/grants/{call_id}")
    assert hidden.status_code == 404


def test_admin_can_edit_approve_and_reject_draft(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    call_id = _draft()
    admin = {"Authorization": f"Bearer {create_jwt('admin@example.com')}"}

    edited = client.post(
        f"/admin/calls/{call_id}/edit",
        headers=admin,
        json={
            "budget": "7.214,28 KM",
            "institution": "TRA Tešanj",
            "beneficiary_types": "MMSP, obrti",
            "regions": "Tešanj",
            "notes": "ispravka",
        },
    )
    assert edited.status_code == 200
    assert edited.json()["call"]["budget"] == "7.214,28 KM"
    assert edited.json()["call"]["institution"] == "TRA Tešanj"
    assert "obrt" in ",".join(edited.json()["call"]["beneficiary_types"])

    approved = client.post(f"/admin/calls/{call_id}/approve", headers=admin, json={"notes": "provjereno"})
    assert approved.status_code == 200
    stored = get_catalog_grant(call_id)
    assert stored["verification_status"] == "approved"
    visible = client.get(f"/grants/{call_id}")
    assert visible.status_code == 200

    rejected = client.post(f"/admin/calls/{call_id}/reject", headers=admin, json={"notes": "povučeno"})
    assert rejected.status_code == 200
    assert client.get(f"/grants/{call_id}").status_code == 404


def test_bulk_approve_and_reject_require_admin(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    first = _draft()
    second = insert_draft_call(
        title="Drugi nacrt poziva",
        url="https://zeda.ba/poziv-2",
        source_url="https://zeda.ba/javni-pozivi/",
        deadline="2027-02-01",
    )
    denied = client.post(
        "/admin/calls/bulk-approve",
        headers={"Authorization": f"Bearer {create_jwt('user@example.com')}"},
        json={"ids": [first, second]},
    )
    assert denied.status_code == 403
    admin = {"Authorization": f"Bearer {create_jwt('admin@example.com')}"}
    approved = client.post("/admin/calls/bulk-approve", headers=admin, json={"ids": [first]})
    assert approved.status_code == 200
    assert approved.json()["count"] == 1
    assert get_catalog_grant(first)["verification_status"] == "approved"
    rejected = client.post("/admin/calls/bulk-reject", headers=admin, json={"ids": [second]})
    assert rejected.status_code == 200
    assert get_catalog_grant(second)["verification_status"] == "rejected"
