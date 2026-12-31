"""POST /ingest is restricted to ADMIN_EMAILS."""

from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from backend.app.core.security import create_jwt


def _client_with_ai(monkeypatch):
    from backend.app import main as app_module
    from backend.app.services import ai as ai_services

    mock_chroma = MagicMock()
    mock_chroma.collection.count.return_value = 3
    monkeypatch.setattr(ai_services, "embedding_client", MagicMock())
    monkeypatch.setattr(ai_services, "chroma_client", mock_chroma)
    monkeypatch.setattr(ai_services, "load_grants_cache", lambda: None)
    monkeypatch.setattr(
        ai_services,
        "auto_ingest_grants",
        AsyncMock(),
    )
    monkeypatch.setattr(ai_services, "_grants_cache", [{"id": "g1"}])
    return TestClient(app_module.app)


def test_ingest_requires_authentication(monkeypatch):
    client = _client_with_ai(monkeypatch)
    response = client.post("/ingest")
    assert response.status_code in (401, 403)


def test_ingest_rejects_non_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    client = _client_with_ai(monkeypatch)
    token = create_jwt("user@example.com")
    response = client.post(
        "/ingest",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_ingest_rejects_when_admin_list_empty(monkeypatch):
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    client = _client_with_ai(monkeypatch)
    token = create_jwt("admin@example.com")
    response = client.post(
        "/ingest",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_ingest_allows_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "Admin@Example.com, other@example.com")
    client = _client_with_ai(monkeypatch)
    token = create_jwt("admin@example.com")
    response = client.post(
        "/ingest",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["triggered_by"] == "admin@example.com"
