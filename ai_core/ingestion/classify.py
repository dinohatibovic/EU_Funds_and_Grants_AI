"""Classify funding vs noise and grant vs credit from cited extraction."""

from __future__ import annotations

from ai_core.ingestion.schema import ExtractionResult, parse_extraction_payload

NOISE_HINTS = (
    "radionica",
    "obuka",
    "konkurs za posao",
    "zaposlenje",
    "javna nabavka",
    "tender za radove",
)
CREDIT_HINTS = ("kredit", "zajam", "loan", "credit", "pozajmic")
FUNDING_HINTS = (
    "javni poziv",
    "grant",
    "sufinans",
    "bespovrat",
    "poticaj",
    "natječaj",
    "natjecaj",
)


def heuristic_classification(title: str, text: str) -> tuple[str, str]:
    haystack = f"{title} {text}".lower()
    if any(hint in haystack for hint in NOISE_HINTS) and not any(
        hint in haystack for hint in FUNDING_HINTS
    ):
        return "noise", "grant"
    call_type = "credit" if any(hint in haystack for hint in CREDIT_HINTS) else "grant"
    classification = (
        "funding" if any(hint in haystack for hint in FUNDING_HINTS) else "noise"
    )
    return classification, call_type


def classify_extraction(payload: dict) -> ExtractionResult:
    return parse_extraction_payload(payload)
