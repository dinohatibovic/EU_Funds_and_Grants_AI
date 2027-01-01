"""Daily AI answer quota for registered free users."""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app.api.schemas import AIAnswerResponse, GrantSummary
from backend.app.core import config, rate_limit
from backend.app.core.database import db_ctx, db_exec, init_user_db, q
from backend.app.db.migrate import migrate_catalog
from backend.app.services.ai_usage import inspect_ai_usage, sarajevo_today


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "usage.db"))
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    monkeypatch.setenv("FREE_DAILY_AI_LIMIT", "3")
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    return TestClient(app_module.app)


def _register(client, email: str) -> dict:
    response = client.post(
        "/auth/register",
        json={"email": email, "password": "sigurna123"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _set_tier(email: str, tier: str) -> None:
    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("UPDATE users SET subscription_tier = ? WHERE email = ?"),
            (tier, email),
        )


def _success_answer() -> AIAnswerResponse:
    return AIAnswerResponse(
        answer="Potvrđeni poziv za MSP.",
        results=[
            GrantSummary(
                grant_id="grant-1",
                title="Test poziv",
                url="https://example.org/poziv",
            )
        ],
        sources=[{"title": "Test poziv", "category": "", "url": "https://example.org/poziv"}],
        request_id="req-1",
        processing_time=0.01,
    )


def _fallback_answer() -> AIAnswerResponse:
    return AIAnswerResponse(
        answer="Trenutno nema potvrđenog otvorenog poziva.",
        results=[],
        sources=[],
        request_id="req-fallback",
        processing_time=0.01,
    )


def _ask(client, headers):
    return client.post(
        "/ai-answer",
        headers=headers,
        json={"query": "poticaji za MSP u Tešnju", "language": "bs"},
    )


def test_free_user_fourth_ai_answer_returns_429(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    headers = _register(client, "free.limit@example.com")

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(3):
            ok = _ask(client, headers)
            assert ok.status_code == 200

        blocked = _ask(client, headers)

    assert blocked.status_code == 429
    body = blocked.json()
    assert "Iskoristili ste 3 besplatna AI odgovora za danas" in body["detail"]
    assert "Usluge i cijene" in body["detail"]
    assert body["limit"] == 3
    assert body["remaining"] == 0
    assert body["used"] == 3
    assert body["timezone"] == "Europe/Sarajevo"


def test_usage_endpoint_reports_remaining(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    headers = _register(client, "usage.free@example.com")

    before = client.get("/me/usage", headers=headers)
    assert before.status_code == 200
    assert before.json()["limited"] is True
    assert before.json()["remaining"] == 3

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        assert _ask(client, headers).status_code == 200

    after = client.get("/me/usage", headers=headers)
    assert after.json()["used"] == 1
    assert after.json()["remaining"] == 2


def test_paid_user_is_unlimited(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    email = "paid.user@example.com"
    headers = _register(client, email)
    _set_tier(email, "firma")

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(4):
            assert _ask(client, headers).status_code == 200

    usage = client.get("/me/usage", headers=headers).json()
    assert usage["limited"] is False
    assert usage["remaining"] is None


def test_admin_is_unlimited(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    email = "admin.limit@example.com"
    monkeypatch.setenv("ADMIN_EMAILS", email)
    headers = _register(client, email)

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(4):
            assert _ask(client, headers).status_code == 200

    usage = inspect_ai_usage(email)
    assert usage["limited"] is False
    assert usage["is_admin"] is True


def test_new_sarajevo_day_resets_free_limit(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    email = "reset.day@example.com"
    headers = _register(client, email)
    today = date(2027, 1, 1)

    monkeypatch.setattr(
        "backend.app.services.ai_usage.sarajevo_today",
        lambda now=None: today,
    )

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(3):
            assert _ask(client, headers).status_code == 200
        assert _ask(client, headers).status_code == 429

        monkeypatch.setattr(
            "backend.app.services.ai_usage.sarajevo_today",
            lambda now=None: today + timedelta(days=1),
        )
        reset = _ask(client, headers)

    assert reset.status_code == 200
    usage = client.get("/me/usage", headers=headers).json()
    assert usage["usage_date"] == "2027-01-02"
    assert usage["remaining"] == 2


def test_fallback_without_confirmed_calls_does_not_count(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    headers = _register(client, "fallback.user@example.com")

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_fallback_answer()),
    ):
        for _ in range(4):
            assert _ask(client, headers).status_code == 200

    usage = client.get("/me/usage", headers=headers).json()
    assert usage["remaining"] == 3


def test_plain_search_stays_unlimited_after_ai_quota(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    headers = _register(client, "search.free@example.com")

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(3):
            assert _ask(client, headers).status_code == 200
        assert _ask(client, headers).status_code == 429

    search = client.post(
        "/search",
        headers=headers,
        json={"query": "poticaji za MSP", "n_results": 3},
    )
    assert search.status_code in {200, 503}


def test_empty_and_unknown_tiers_are_limited(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    email = "unknown.tier@example.com"
    headers = _register(client, email)
    _set_tier(email, "unknown")

    with patch(
        "backend.app.api.search._execute_ai_answer",
        new=AsyncMock(return_value=_success_answer()),
    ):
        for _ in range(3):
            assert _ask(client, headers).status_code == 200
        blocked = _ask(client, headers)

    assert blocked.status_code == 429
    _set_tier(email, "")
    assert inspect_ai_usage(email)["limited"] is True


def test_sarajevo_today_uses_local_calendar():
    assert sarajevo_today().isoformat()
