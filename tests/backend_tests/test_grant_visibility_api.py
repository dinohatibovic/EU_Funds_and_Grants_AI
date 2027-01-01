"""API and AI exclusion of expired, closed and unverified calls."""

import asyncio
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.app.api import grants as grants_api
from backend.app.api.schemas import AIAnswerRequest
from backend.app.api.search import (
    _build_grounded_context,
    _execute_ai_answer,
)
from backend.app.services import ai as ai_services

FRONTEND_APP = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "app.html"
)


def _open_grant(**overrides):
    record = {
        "id": "open-1",
        "title": "TRA EXPERTNET",
        "category": "Lokalni (Tešanj)",
        "description": "Otvoreni lokalni poziv.",
        "status": "otvoren",
        "deadline": (date.today() + timedelta(days=20)).isoformat(),
        "url": "https://tra.ba/poziv",
        "verified_score": 90,
        "relevance": "High",
        "budget": "do 7.214,28 KM",
    }
    record.update(overrides)
    return record


def test_list_endpoints_hide_stale_closed_and_unverified(
    monkeypatch,
):
    cache = [
        _open_grant(),
        _open_grant(
            id="expired-1",
            title="Istekli poziv",
            deadline="2020-01-01",
        ),
        _open_grant(
            id="closed-1",
            title="Zatvoreni poziv",
            status="zatvoren",
        ),
        _open_grant(
            id="unverified-1",
            title="Neprovjereni poziv",
            status="neprovjereno",
            verified_score=40,
        ),
    ]
    monkeypatch.setattr(
        grants_api.ai_services,
        "_grants_cache",
        cache,
    )
    monkeypatch.setattr(
        grants_api.ai_services,
        "ensure_grants_cache",
        lambda: None,
    )

    listed = grants_api.list_grants()
    local = grants_api.list_local_grants()
    urgent = grants_api.list_urgent_grants(days=60)

    assert listed["total"] == 1
    assert listed["grants"][0]["id"] == "open-1"
    assert local["total"] == 1
    assert urgent["total"] == 1
    assert grants_api.get_grant_by_id("open-1")["id"] == "open-1"

    for hidden_id in ("expired-1", "closed-1", "unverified-1"):
        with pytest.raises(HTTPException) as exc_info:
            grants_api.get_grant_by_id(hidden_id)
        assert exc_info.value.status_code == 404


def test_grounded_context_omits_facts_without_source_url():
    context, sources = _build_grounded_context(
        ["Opis bez izvora."],
        [{
            "grant_id": "no-url",
            "title": "Poziv bez izvora",
            "deadline": "2027-01-28",
            "budget": "7.214,28 KM",
            "url": "",
        }],
    )

    assert "URL: NOT_AVAILABLE" in context
    assert "DEADLINE: NOT_AVAILABLE" in context
    assert "BUDGET: NOT_AVAILABLE" in context
    assert "7.214,28 KM" not in context
    assert sources == []


class _DummyCollection:
    def count(self):
        return 4


class _DummyEmbeddingClient:
    def generate_embeddings(self, texts):
        return [[0.1, 0.2, 0.3]]


class _MixedChromaClient:
    def __init__(self):
        self.collection = _DummyCollection()

    def query_hybrid(self, **_kwargs):
        return {
            "documents": [[
                "TRA EXPERTNET sufinansiranje digitalizacije.",
                "FMRPO Grant 27.400.000 KM rok 11.03.2026.",
                "Istekli poziv sa budžetom 50.000 KM.",
                "Neprovjereni EU program 50M EUR.",
            ]],
            "metadatas": [[
                {
                    "grant_id": "local_grant_009",
                    "title": "TRA EXPERTNET",
                    "category": "Lokalni (Tešanj)",
                    "status": "otvoren",
                    "deadline": "2099-01-28",
                    "budget": "do 7.214,28 KM",
                    "url": "https://tra.ba/poziv",
                    "verified_score": 90,
                    "source_priority": 50,
                    "relevance": "High",
                },
                {
                    "grant_id": "local_grant_001",
                    "title": "FMRPO Grant Sredstva 2026",
                    "category": "Federalni",
                    "status": "zatvoren",
                    "deadline": "2026-03-11",
                    "budget": "27.400.000 KM",
                    "url": "https://javnipozivi.fmrpo.gov.ba/",
                    "verified_score": 20,
                    "source_priority": 50,
                    "relevance": "High",
                },
                {
                    "grant_id": "expired-open",
                    "title": "Istekli otvoreni poziv",
                    "category": "Federalni",
                    "status": "otvoren",
                    "deadline": "2020-01-01",
                    "budget": "50.000 KM",
                    "url": "https://example.org/expired",
                    "verified_score": 90,
                    "source_priority": 50,
                    "relevance": "High",
                },
                {
                    "grant_id": "grant_001",
                    "title": "Horizont Evropa AI",
                    "category": "EU Grant",
                    "status": "neprovjereno",
                    "deadline": "",
                    "budget": "€50M",
                    "url": "https://example.org/unverified",
                    "verified_score": 40,
                    "source_priority": 50,
                    "relevance": "High",
                },
            ]],
        }


class _CapturingGenAI:
    def __init__(self):
        self.prompt = ""
        self.calls = 0

    def generate(self, prompt, system_prompt=None):
        self.calls += 1
        self.prompt = prompt
        self.system_prompt = system_prompt
        return (
            "Otvoren je TRA EXPERTNET. "
            "Izvor: https://tra.ba/poziv"
        )


class _StaleOnlyChromaClient(_MixedChromaClient):
    def query_hybrid(self, **kwargs):
        payload = super().query_hybrid(**kwargs)
        payload["documents"][0] = payload["documents"][0][1:]
        payload["metadatas"][0] = payload["metadatas"][0][1:]
        return payload


def test_ai_context_excludes_stale_closed_and_unverified(
    monkeypatch,
):
    genai = _CapturingGenAI()
    monkeypatch.setattr(
        ai_services,
        "embedding_client",
        _DummyEmbeddingClient(),
    )
    monkeypatch.setattr(
        ai_services,
        "chroma_client",
        _MixedChromaClient(),
    )
    monkeypatch.setattr(
        ai_services,
        "genai_client",
        genai,
    )

    response = asyncio.run(
        _execute_ai_answer(
            AIAnswerRequest(
                query="digitalizacija Tešanj",
                language="bs",
            )
        )
    )

    assert genai.calls == 1
    assert "TRA EXPERTNET" in genai.prompt
    assert "https://tra.ba/poziv" in genai.prompt
    assert "27.400.000 KM" not in genai.prompt
    assert "FMRPO Grant Sredstva 2026" not in genai.prompt
    assert "50.000 KM" not in genai.prompt
    assert "€50M" not in genai.prompt
    assert [item.grant_id for item in response.results] == [
        "local_grant_009"
    ]
    assert response.sources[0]["url"] == "https://tra.ba/poziv"


def test_ai_says_so_when_no_confirmed_open_call_matches(
    monkeypatch,
):
    genai = _CapturingGenAI()
    monkeypatch.setattr(
        ai_services,
        "embedding_client",
        _DummyEmbeddingClient(),
    )
    monkeypatch.setattr(
        ai_services,
        "chroma_client",
        _StaleOnlyChromaClient(),
    )
    monkeypatch.setattr(
        ai_services,
        "genai_client",
        genai,
    )

    response = asyncio.run(
        _execute_ai_answer(
            AIAnswerRequest(
                query="FMRPO grant sredstva",
                language="bs",
            )
        )
    )

    assert genai.calls == 0
    assert response.results == []
    assert response.sources == []
    assert "nema potvrđenog otvorenog poziva" in response.answer
    assert "27.400.000" not in response.answer


def test_frontend_empty_state_is_in_bosnian():
    html = FRONTEND_APP.read_text(encoding="utf-8")
    assert "Trenutno nema potvrđenih otvorenih poziva" in html
    assert "noOpenCallsNotice" in html
    assert "refreshOpenCallsNotice" in html
