"""Extract draft call fields with Gemini. Uncertain facts stay empty."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

logger = logging.getLogger(__name__)

GenerateFn = Callable[[str, str | None], str]

DRAFT_FIELDS = (
    "title",
    "institution",
    "deadline",
    "amount",
    "beneficiaries",
    "sectors",
    "region",
)
MIN_CONFIDENCE = 0.55
MAX_PAGE_CHARS = 12000

SYSTEM_PROMPT = """Ti izvlačiš činjenice samo iz priloženog teksta službene stranice.
Ne izmišljaj rok, iznos, korisnike, sektore ni regiju.
Ako podatak nije jasno naveden, ostavi value prazan.
Svako popunjeno polje mora imati citat koji se doslovno pojavljuje u tekstu.
source_url mora biti tačno URL koji je dat u upitu.
FinAssistBH nije povezan s EU ni s organima vlasti.
"""


def _strip_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    return text


def _empty_field() -> dict[str, Any]:
    return {"value": "", "quote": "", "confidence": 0.0}


def empty_extraction(source_url: str) -> dict[str, Any]:
    return {
        "source_url": source_url,
        "fields": {name: _empty_field() for name in DRAFT_FIELDS},
    }


def _quote_in_text(quote: str, page_text: str) -> bool:
    needle = " ".join((quote or "").split()).casefold()
    haystack = " ".join((page_text or "").split()).casefold()
    return bool(needle) and needle in haystack


def parse_gemini_extraction(
    raw: str,
    *,
    source_url: str,
    page_text: str,
) -> dict[str, Any]:
    """Validate model JSON and drop any field that is uncited or uncertain."""
    result = empty_extraction(source_url)
    try:
        payload = json.loads(_strip_fences(raw))
    except json.JSONDecodeError:
        logger.warning("Gemini ekstrakcija nije JSON.")
        return result
    if not isinstance(payload, dict):
        return result

    cited_url = str(payload.get("source_url") or "").strip()
    if cited_url and cited_url.rstrip("/") != source_url.rstrip("/"):
        logger.warning("Gemini source_url ne odgovara službenoj stranici.")
        return result

    raw_fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else payload
    if not isinstance(raw_fields, dict):
        return result

    for name in DRAFT_FIELDS:
        item = raw_fields.get(name)
        if not isinstance(item, dict):
            continue
        value = str(item.get("value") or "").strip()
        quote = str(item.get("quote") or "").strip()
        try:
            confidence = float(item.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        if not value or confidence < MIN_CONFIDENCE:
            continue
        if not _quote_in_text(quote, page_text):
            continue
        result["fields"][name] = {
            "value": value,
            "quote": quote,
            "confidence": confidence,
        }
    return result


def build_extract_prompt(page_text: str, source_url: str) -> str:
    clipped = (page_text or "")[:MAX_PAGE_CHARS]
    return f"""Izvuci nacrt javnog poziva iz teksta službene stranice.

source_url: {source_url}

Vrati samo JSON:
{{
  "source_url": "{source_url}",
  "fields": {{
    "title": {{"value": "", "quote": "", "confidence": 0}},
    "institution": {{"value": "", "quote": "", "confidence": 0}},
    "deadline": {{"value": "", "quote": "", "confidence": 0}},
    "amount": {{"value": "", "quote": "", "confidence": 0}},
    "beneficiaries": {{"value": "", "quote": "", "confidence": 0}},
    "sectors": {{"value": "", "quote": "", "confidence": 0}},
    "region": {{"value": "", "quote": "", "confidence": 0}}
  }}
}}

Pravila:
- Koristi samo tekst ispod.
- deadline ostavi prazan ako datum nije jasan; ako jeste, koristi YYYY-MM-DD.
- Ne popunjavaj polje ako nisi siguran.
- quote mora biti doslovan isječak iz teksta.

TEKST STRANICE:
{clipped}
"""


def extract_draft_fields(
    page_text: str,
    source_url: str,
    *,
    generate: GenerateFn | None = None,
) -> dict[str, Any]:
    if not (source_url or "").strip():
        raise ValueError("source_url je obavezan")
    if generate is None:
        from ai_core.agent.genai_client import GenAIClient

        client = GenAIClient(temperature=0.0)
        generate = client.generate
    raw = generate(build_extract_prompt(page_text, source_url), SYSTEM_PROMPT)
    return parse_gemini_extraction(raw or "", source_url=source_url, page_text=page_text)
