"""Unauthenticated chat queries require free e-mail registration."""

from fastapi.testclient import TestClient

from backend.app.core import config, rate_limit
from backend.app.core.database import init_user_db
from backend.app.core.security import QUERY_REGISTRATION_REQUIRED
from backend.app.db.migrate import migrate_catalog


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "register.db"))
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    return TestClient(app_module.app)


def test_search_and_ai_answer_require_registration(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)

    search = client.post("/search", json={"query": "poticaji za MSP"})
    answer = client.post(
        "/ai-answer",
        json={"query": "poticaji za MSP", "language": "bs"},
    )
    demo = client.post(
        "/demo/ai-answer",
        json={"query": "poticaji za MSP", "language": "bs"},
    )

    assert search.status_code == 401
    assert answer.status_code == 401
    assert search.json()["detail"] == QUERY_REGISTRATION_REQUIRED
    assert answer.json()["detail"] == QUERY_REGISTRATION_REQUIRED
    assert demo.status_code == 404


def test_public_grants_and_health_stay_open(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)

    assert client.get("/health").status_code == 200
    grants = client.get("/grants?page=1&page_size=5")
    assert grants.status_code == 200
    assert "grants" in grants.json()
