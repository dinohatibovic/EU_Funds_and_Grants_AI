"""Default Gemini generation model and GEMINI_MODEL override."""

from unittest.mock import MagicMock, patch

from ai_core.agent.genai_client import (
    DEFAULT_GENERATION_MODEL,
    GenAIClient,
    resolve_generation_model,
)
from ai_core.embeddings.embedding_client import DEFAULT_EMBEDDING_MODEL


def test_default_generation_model_is_supported():
    assert DEFAULT_GENERATION_MODEL == "gemini-3.5-flash-lite"
    assert DEFAULT_GENERATION_MODEL != "gemini-2.5-flash"


def test_resolve_generation_model_uses_default(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert resolve_generation_model() == DEFAULT_GENERATION_MODEL


def test_resolve_generation_model_honours_override(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    assert resolve_generation_model() == "gemini-3.8-flash"


def test_blank_gemini_model_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    assert resolve_generation_model() == DEFAULT_GENERATION_MODEL


def test_genai_client_uses_resolved_model(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    with patch("ai_core.agent.genai_client.genai.Client", return_value=MagicMock()):
        client = GenAIClient()

    assert client.model == DEFAULT_GENERATION_MODEL


def test_embedding_model_remains_gemini_embedding_001():
    assert DEFAULT_EMBEDDING_MODEL == "models/gemini-embedding-001"
