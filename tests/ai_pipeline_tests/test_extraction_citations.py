"""Extraction rejects uncited fields and accepts fully cited funding payloads."""

import pytest

from ai_core.ingestion.schema import parse_extraction_payload


def _cited(value: str, page: int = 1) -> dict:
    return {
        "value": value,
        "page": page,
        "quote": f"Izvor kaže: {value}",
        "confidence": 0.91,
        "document_id": "doc-1",
    }


def _funding_payload(**overrides):
    payload = {
        "classification": "funding",
        "call_type": "grant",
        "fields": {
            "title": _cited("TRA EXPERTNET"),
            "deadline": _cited("2027-01-28"),
            "budget": _cited("7.214,28 KM"),
            "eligibility": _cited("MMSP iz Tešnja"),
            "call_type": _cited("grant"),
        },
    }
    payload.update(overrides)
    return payload


def test_cited_funding_payload_is_accepted():
    result = parse_extraction_payload(_funding_payload())
    assert result.classification == "funding"
    assert result.fields["deadline"].page == 1
    assert result.fields["budget"].quote


@pytest.mark.parametrize(
    "field_patch, message",
    [
        ({"quote": ""}, "missing quote"),
        ({"page": None}, "missing page"),
        ({"confidence": None}, "missing confidence"),
        ({"document_id": ""}, "missing document_id"),
    ],
)
def test_uncited_fields_are_rejected(field_patch, message):
    payload = _funding_payload()
    payload["fields"]["deadline"] = {**payload["fields"]["deadline"], **field_patch}
    with pytest.raises(ValueError, match=message):
        parse_extraction_payload(payload)


def test_funding_payload_requires_all_cited_fields():
    payload = _funding_payload()
    del payload["fields"]["eligibility"]
    with pytest.raises(ValueError, match="missing cited fields"):
        parse_extraction_payload(payload)
