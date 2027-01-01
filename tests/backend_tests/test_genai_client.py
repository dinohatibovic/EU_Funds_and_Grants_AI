"""GenAI client configuration, graceful init and response handling."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from google.genai import types

from ai_core.agent.genai_client import (
    DEFAULT_GENERATION_MODEL,
    DEFAULT_MAX_OUTPUT_TOKENS,
    GenAIClient,
)


def test_missing_key_does_not_raise_and_generate_returns_empty(
    monkeypatch,
    caplog,
):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with caplog.at_level("WARNING"):
        client = GenAIClient(temperature=0.7)
        answer = client.generate("Koliki je grant?")

    assert client.client is None
    assert answer == ""
    assert "GEMINI_API_KEY" in caplog.text


def test_generate_sends_system_instruction_and_max_tokens(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    sdk = MagicMock()
    sdk.models.generate_content.return_value = SimpleNamespace(
        text="Odgovor o grantu."
    )

    with patch(
        "ai_core.agent.genai_client.genai.Client",
        return_value=sdk,
    ):
        client = GenAIClient(temperature=0.7)
        result = client.generate(
            "Pitanje",
            system_prompt="Pravila asistenta",
        )

    assert result == "Odgovor o grantu."
    kwargs = sdk.models.generate_content.call_args.kwargs
    assert kwargs["model"] == DEFAULT_GENERATION_MODEL
    assert kwargs["contents"] == "Pitanje"
    config = kwargs["config"]
    assert isinstance(config, types.GenerateContentConfig)
    assert config.system_instruction == "Pravila asistenta"
    assert config.max_output_tokens == DEFAULT_MAX_OUTPUT_TOKENS
    assert config.temperature is None


def test_generate_treats_none_response_text_as_empty(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    sdk = MagicMock()
    sdk.models.generate_content.return_value = SimpleNamespace(text=None)

    with patch(
        "ai_core.agent.genai_client.genai.Client",
        return_value=sdk,
    ):
        client = GenAIClient()
        assert client.generate("Pitanje") == ""


def test_client_is_created_with_timeout(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_TIMEOUT_MS", raising=False)
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return MagicMock()

    with patch(
        "ai_core.agent.genai_client.genai.Client",
        side_effect=fake_client,
    ):
        client = GenAIClient(temperature=0.7)

    assert client.temperature == 0.7
    assert captured["http_options"].timeout == 60_000
    info = client.get_model_info()
    assert info["max_tokens"] == DEFAULT_MAX_OUTPUT_TOKENS
    assert info["temperature"] == 0.7
