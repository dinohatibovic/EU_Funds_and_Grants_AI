"""Embedding client batching, retry and empty-text contract."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from google.genai import errors as genai_errors

from ai_core.embeddings.embedding_client import (
    DEFAULT_EMBEDDING_MODEL,
    EMBED_BATCH_SIZE,
    EmbeddingClient,
)


def _client_with_embed(monkeypatch, embed_impl):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    sdk = MagicMock()
    sdk.models.embed_content.side_effect = embed_impl
    with patch(
        "ai_core.embeddings.embedding_client.genai.Client",
        return_value=sdk,
    ):
        client = EmbeddingClient()
    return client, sdk


def _ok_response(texts):
    embeddings = [
        SimpleNamespace(values=[float(index), 0.5])
        for index, _text in enumerate(texts, start=1)
    ]
    return SimpleNamespace(embeddings=embeddings)


def test_generate_embeddings_accepts_single_string(monkeypatch):
    def embed_impl(*, model, contents):
        assert model == DEFAULT_EMBEDDING_MODEL
        assert contents == ["Jedan grant"]
        return _ok_response(contents)

    client, sdk = _client_with_embed(monkeypatch, embed_impl)
    result = client.generate_embeddings("Jedan grant")

    assert result == [[1.0, 0.5]]
    sdk.models.embed_content.assert_called_once_with(
        model=DEFAULT_EMBEDDING_MODEL,
        contents=["Jedan grant"],
    )


def test_whitespace_cleanup_preserves_order(monkeypatch):
    def embed_impl(*, model, contents):
        assert contents == ["prvi red", "drugi red"]
        return _ok_response(contents)

    client, _sdk = _client_with_embed(monkeypatch, embed_impl)
    result = client.generate_embeddings(["  prvi\nred  ", "drugi\nred"])

    assert result == [[1.0, 0.5], [2.0, 0.5]]


def test_empty_or_whitespace_text_returns_empty_list(monkeypatch, caplog):
    client, sdk = _client_with_embed(
        monkeypatch,
        lambda **_kwargs: _ok_response(["x"]),
    )

    with caplog.at_level("WARNING"):
        result = client.generate_embeddings(["validan tekst", "   \n"])

    assert result == []
    sdk.models.embed_content.assert_not_called()
    assert "usklađeni" in caplog.text


def test_batches_at_most_100_texts(monkeypatch):
    calls = []

    def embed_impl(*, model, contents):
        calls.append(list(contents))
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[float(len(calls)), float(index)])
                for index, _text in enumerate(contents)
            ]
        )

    client, _sdk = _client_with_embed(monkeypatch, embed_impl)
    texts = [f"grant {index}" for index in range(EMBED_BATCH_SIZE + 5)]
    result = client.generate_embeddings(texts)

    assert len(calls) == 2
    assert len(calls[0]) == EMBED_BATCH_SIZE
    assert len(calls[1]) == 5
    assert len(result) == EMBED_BATCH_SIZE + 5


def test_retry_uses_exponential_backoff(monkeypatch):
    sleeps = []
    attempts = {"count": 0}

    def embed_impl(*, model, contents):
        attempts["count"] += 1
        if attempts["count"] < 4:
            raise RuntimeError("temporary network")
        return _ok_response(contents)

    monkeypatch.setattr(
        "ai_core.embeddings.embedding_client.time.sleep",
        lambda seconds: sleeps.append(seconds),
    )
    client, _sdk = _client_with_embed(monkeypatch, embed_impl)

    result = client.generate_embeddings(["grant"])

    assert result == [[1.0, 0.5]]
    assert sleeps == [1, 2, 4]


def test_client_error_is_not_retried(monkeypatch):
    sleeps = []

    def embed_impl(*, model, contents):
        raise genai_errors.ClientError(400, {"error": "bad request"})

    monkeypatch.setattr(
        "ai_core.embeddings.embedding_client.time.sleep",
        lambda seconds: sleeps.append(seconds),
    )
    client, sdk = _client_with_embed(monkeypatch, embed_impl)

    result = client.generate_embeddings(["grant"])

    assert result == []
    assert sleeps == []
    assert sdk.models.embed_content.call_count == 1


def test_whole_call_returns_empty_when_later_batch_fails(monkeypatch):
    def embed_impl(*, model, contents):
        if contents[0] == "grant 0":
            return SimpleNamespace(
                embeddings=[
                    SimpleNamespace(values=[1.0, 0.0])
                    for _ in contents
                ]
            )
        raise genai_errors.ClientError(400, {"error": "bad batch"})

    client, _sdk = _client_with_embed(monkeypatch, embed_impl)
    texts = [f"grant {index}" for index in range(EMBED_BATCH_SIZE + 1)]

    assert client.generate_embeddings(texts) == []


def test_embed_single_raises_runtime_error_instead_of_index_error(
    monkeypatch,
):
    client, _sdk = _client_with_embed(
        monkeypatch,
        lambda **_kwargs: (_ for _ in ()).throw(
            genai_errors.ClientError(400, {"error": "bad"})
        ),
    )

    with pytest.raises(RuntimeError, match="Embedding nije uspio"):
        client.embed_single("grant")


def test_missing_api_key_leaves_client_none(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = EmbeddingClient()
    assert client.client is None
    assert client.generate_embeddings(["grant"]) == []


def test_client_is_created_with_timeout(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_TIMEOUT_MS", "15000")
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return MagicMock()

    with patch(
        "ai_core.embeddings.embedding_client.genai.Client",
        side_effect=fake_client,
    ):
        EmbeddingClient()

    assert captured["api_key"] == "test-key"
    assert captured["http_options"].timeout == 15000
