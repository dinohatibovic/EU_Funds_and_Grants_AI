"""Search and AI answer stay available when Gemini is not configured."""

import asyncio

import pytest
from fastapi import HTTPException

from backend.app.api.schemas import AIAnswerRequest, SearchRequest
from backend.app.api.search import ai_answer_endpoint, search_endpoint
from backend.app.api.system import health_check
from backend.app.core import config
from backend.app.core.database import init_user_db
from backend.app.db.migrate import migrate_catalog
from backend.app.services import ai as ai_services


class _UnavailableEmbedding:
    client = None

    def generate_embeddings(self, texts):
        raise AssertionError("embedding must not run when Gemini is unavailable")


class _UnavailableGenAI:
    client = None

    def generate(self, prompt, system_prompt=None):
        raise AssertionError("generation must not run when Gemini is unavailable")


class _ReadyCollection:
    def count(self):
        return 1


class _ReadyStore:
    collection = _ReadyCollection()


def test_search_returns_503_when_embedding_client_has_no_sdk(
    monkeypatch,
):
    monkeypatch.setattr(
        ai_services,
        "embedding_client",
        _UnavailableEmbedding(),
    )
    monkeypatch.setattr(ai_services, "chroma_client", _ReadyStore())

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            search_endpoint(
                request=SearchRequest(query="digitalizacija MSP"),
                current_user="qa@example.test",
            )
        )

    assert exc_info.value.status_code == 503


def test_ai_answer_returns_503_when_genai_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "ai-unavailable.db"))
    init_user_db()
    migrate_catalog()
    embedding = MagicReadyEmbedding()
    monkeypatch.setattr(ai_services, "embedding_client", embedding)
    monkeypatch.setattr(ai_services, "chroma_client", _ReadyStore())
    monkeypatch.setattr(
        ai_services,
        "genai_client",
        _UnavailableGenAI(),
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            ai_answer_endpoint(
                request=AIAnswerRequest(
                    query="digitalizacija MSP",
                    language="bs",
                ),
                current_user="qa@example.test",
            )
        )

    assert exc_info.value.status_code == 503


class MagicReadyEmbedding:
    client = object()

    def generate_embeddings(self, texts):
        raise AssertionError("AI answer must 503 before embedding")


def test_health_reports_offline_when_embedding_sdk_is_missing(
    monkeypatch,
):
    monkeypatch.setattr(
        ai_services,
        "embedding_client",
        _UnavailableEmbedding(),
    )
    monkeypatch.setattr(ai_services, "chroma_client", None)
    monkeypatch.setattr(ai_services, "vector_store", None)
    monkeypatch.setattr(ai_services, "_grants_cache", [])

    response = health_check()
    assert response["ai_engine"] == "offline"


def test_init_ai_clients_assigns_globals_without_api_key(
    monkeypatch,
    tmp_path,
):
    from backend.app.core import config
    from backend.app.db.migrate import migrate_catalog

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "startup.db"))
    migrate_catalog()

    ai_services.embedding_client = None
    ai_services.chroma_client = None
    ai_services.vector_store = None
    ai_services.genai_client = None

    ai_services.init_ai_clients()

    assert ai_services.embedding_client is not None
    assert ai_services.embedding_client.client is None
    assert ai_services.genai_client is not None
    assert ai_services.genai_client.client is None
    assert ai_services.chroma_client is not None
