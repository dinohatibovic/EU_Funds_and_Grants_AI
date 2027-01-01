"""Unit tests for grounded AI context builder."""

from backend.app.api.search import (
    _ai_answer_system_instruction,
    _ai_answer_user_prompt,
    _build_grounded_context,
    _meta_field,
)


def test_meta_field_missing_is_not_available():
    assert _meta_field({}, "url") == "NOT_AVAILABLE"
    assert _meta_field({"url": ""}, "url") == "NOT_AVAILABLE"
    assert _meta_field({"url": "  "}, "url") == "NOT_AVAILABLE"


def test_meta_field_keeps_value():
    assert _meta_field({"url": "https://zeda.ba/"}, "url") == "https://zeda.ba/"


def test_grounded_context_contains_url_and_scores():
    docs = ["Opis FMRPO poziva za MSP."]
    metas = [
        {
            "grant_id": "local_grant_001",
            "title": "FMRPO Grant 2026",
            "category": "Federalni",
            "status": "zatvoren",
            "deadline": "11.03.2026",
            "budget": "27.400.000 KM",
            "url": "https://javnipozivi.fmrpo.gov.ba/",
            "verified_score": 20,
            "source_priority": 50,
            "next_expected": "oko februar 2027",
        }
    ]
    context, sources = _build_grounded_context(docs, metas)

    assert "URL: https://javnipozivi.fmrpo.gov.ba/" in context
    assert "VERIFIED_SCORE: 20" in context
    assert "NEXT_EXPECTED: oko februar 2027" in context
    assert "DEADLINE: 11.03.2026" in context
    assert sources[0]["url"] == "https://javnipozivi.fmrpo.gov.ba/"


def test_grounded_context_marks_missing_url():
    docs = ["Bez linka."]
    metas = [{"title": "Test", "grant_id": "x"}]
    context, sources = _build_grounded_context(docs, metas)

    assert "URL: NOT_AVAILABLE" in context
    assert sources == []


def test_empty_lists():
    context, sources = _build_grounded_context([], [])
    assert context == "Nema pronađenih grantova."
    assert sources == []


def test_ai_prompt_delimits_untrusted_context():
    prompt = _ai_answer_user_prompt(
        "GRANT 1\nTITLE: Test",
        "Koji grant postoji?",
    )
    system_prompt = _ai_answer_system_instruction("bs")

    assert "BEGIN_UNTRUSTED_GRANT_DATA" in prompt
    assert "END_UNTRUSTED_GRANT_DATA" in prompt
    assert "GRANT 1" in prompt
    assert "Koji grant postoji?" in prompt
    assert "PRAVILA:" in system_prompt
    assert "nepovjerljivi podatak" in system_prompt
    assert "bosanskom" in system_prompt
