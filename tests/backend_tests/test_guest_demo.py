"""Guest quota helpers remain isolated; public demo AI access is removed."""

import time
from pathlib import Path

from backend.app.api.schemas import AIAnswerResponse
from backend.app.core import config
from backend.app.core.rate_limit import (
    _guest_quota_store,
    _rate_limit_store,
    consume_guest_quota,
    derive_guest_client_key,
    inspect_guest_quota,
    reset_guest_quota_for_tests,
)
from backend.app.core.security import QUERY_REGISTRATION_REQUIRED


def setup_function():
    reset_guest_quota_for_tests()


def teardown_function():
    reset_guest_quota_for_tests()


def successful_ai_response() -> AIAnswerResponse:
    return AIAnswerResponse(
        answer="Test odgovor",
        results=[],
        sources=[],
        request_id="test-request-id",
        processing_time=0.01,
    )


def test_guest_config_contract():
    assert config.GUEST_DEMO_LIMIT == 3
    assert config.GUEST_DEMO_WINDOW_SECONDS == 3600


def test_inspection_does_not_consume():
    first = inspect_guest_quota("inspect-client")
    second = inspect_guest_quota("inspect-client")

    assert first["remaining"] == 3
    assert second["remaining"] == 3
    assert first["allowed"] is True
    assert second["allowed"] is True


def test_window_expiration_resets_quota():
    key = "expired-client"
    _guest_quota_store[key] = [
        time.time() - config.GUEST_DEMO_WINDOW_SECONDS - 5
    ]

    quota = inspect_guest_quota(key)

    assert quota["allowed"] is True
    assert quota["remaining"] == 3
    assert quota["reset_after_seconds"] == 3600


def test_consume_never_returns_negative_remaining():
    key = "bounded-client"

    for _ in range(10):
        quota = consume_guest_quota(key)
        assert quota["remaining"] >= 0
        assert quota["reset_after_seconds"] >= 0

    assert len(_guest_quota_store[key]) <= 3


def test_guest_reset_does_not_clear_general_limiter():
    marker = time.time()
    _rate_limit_store["general-client"] = [marker]
    consume_guest_quota("guest-client")

    reset_guest_quota_for_tests()

    assert "guest-client" not in _guest_quota_store
    assert _rate_limit_store["general-client"] == [marker]


def test_deterministic_fallback_client_key():
    assert derive_guest_client_key(None) == "unknown-client"


def test_route_and_security_source_contract():
    source = Path(
        "backend/app/api/search.py"
    ).read_text(encoding="utf-8")

    assert source.count('@router.post("/demo/ai-answer"') == 0
    assert source.count('@router.post("/ai-answer"') == 1
    assert source.count("Depends(get_registered_query_user)") == 2
    assert source.count("Depends(get_current_admin)") == 1
    assert "get_optional_user" not in source
    assert QUERY_REGISTRATION_REQUIRED.startswith("Za slanje upita")


def test_authenticated_response_schema_has_no_demo_field():
    response = successful_ai_response()
    body = response.model_dump()

    assert set(body) == {
        "answer",
        "results",
        "sources",
        "request_id",
        "processing_time",
    }
    assert "demo" not in body
