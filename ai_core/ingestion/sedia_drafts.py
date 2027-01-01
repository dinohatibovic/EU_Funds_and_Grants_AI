"""Turn official SEDIA records into unpublished draft calls."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable
from urllib.parse import quote

from ai_core.rag_pipeline.ingestion.sedia_adapter import (
    SediaAdapterError,
    sedia_record_to_grant_metadata,
)

BIH_PROGRAMME_HINTS = (
    "horizon",
    "life",
    "interreg",
    "creative europe",
    "creative_europe",
    "erasmus",
    "digital europe",
    "digital_europe",
    "single market",
    "smp",
    "cosme",
)
# Official SEDIA frameworkProgramme codes for BiH-eligible direct-management calls.
BIH_PROGRAMME_IDS = (
    "43108390",  # Horizon Europe
    "43152860",  # Digital Europe
    "43252405",  # LIFE
    "43353764",  # Erasmus+
    "43252476",  # Single Market Programme
    "43251814",  # Creative Europe
)
SEDIA_STATUS_FORTHCOMING = "31094501"
SEDIA_STATUS_OPEN = "31094502"
SEDIA_TOPIC_TYPE = "1"
PORTAL_TOPIC = (
    "https://ec.europa.eu/info/funding-tenders/opportunities/"
    "portal/screen/opportunities/topic-details/"
)


def programme_relevant(category: str) -> bool:
    haystack = (category or "").casefold()
    if haystack in {item.casefold() for item in BIH_PROGRAMME_IDS}:
        return True
    return any(hint in haystack for hint in BIH_PROGRAMME_HINTS)


def bih_open_forthcoming_query(*, today: date | None = None) -> dict[str, Any]:
    as_of = today or datetime.now(timezone.utc).date()
    return {
        "bool": {
            "must": [
                {"terms": {"type": [SEDIA_TOPIC_TYPE]}},
                {"terms": {"status": [SEDIA_STATUS_FORTHCOMING, SEDIA_STATUS_OPEN]}},
                {"terms": {"frameworkProgramme": list(BIH_PROGRAMME_IDS)}},
                {"range": {"deadlineDate": {"gte": f"{as_of.isoformat()}T00:00:00.000+0000"}}},
            ]
        }
    }


def official_topic_url(record_id: str, raw_url: str = "") -> str:
    url = (raw_url or "").strip()
    if url.startswith("https://") and "europa.eu" in url:
        return url
    identifier = (record_id or "").strip()
    if not identifier:
        return ""
    return PORTAL_TOPIC + quote(identifier, safe="-_.")


def _countries(record: dict[str, Any]) -> list[str]:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    values: list[str] = []
    for key in ("countries", "eligibleCountries", "country"):
        raw = metadata.get(key)
        if isinstance(raw, list):
            values.extend(str(item) for item in raw if item)
        elif raw:
            values.append(str(raw))
    return values


def bih_not_excluded(record: dict[str, Any]) -> bool:
    countries = [item.casefold() for item in _countries(record)]
    if not countries:
        return True
    blocked_only = all(
        token in {"us", "usa", "united states", "china", "cn"}
        for token in countries
    )
    if blocked_only:
        return False
    allowed = (
        "ba",
        "bih",
        "bosnia",
        "western balkans",
        "associated",
        "eu",
        "horizon",
    )
    return any(any(token in country for token in allowed) for country in countries)


GENERIC_TITLES = {
    "short proposal",
    "full proposal",
    "proposal",
    "topic",
    "call",
}


def _meta_list(record: dict[str, Any], key: str) -> list[str]:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    raw = metadata.get(key)
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if raw:
        return [str(raw).strip()]
    return []


def record_is_cancelled(record: dict[str, Any]) -> bool:
    haystack = " ".join(
        _meta_list(record, "status")
        + _meta_list(record, "callStatus")
        + [str(record.get("status") or "")]
    ).casefold()
    return "cancel" in haystack


def display_title(record: dict[str, Any], topic_title: str) -> str:
    title = (topic_title or "").strip()
    call_title = (_meta_list(record, "callTitle") or _meta_list(record, "callIdentifier") or [""])[0]
    if title.casefold() in GENERIC_TITLES and call_title and call_title.casefold() != title.casefold():
        return f"{call_title} – {title}"
    return title or call_title


def opening_date(record: dict[str, Any]) -> str:
    for key in ("startDate", "plannedOpeningDate", "openingDate"):
        values = _meta_list(record, key)
        if values:
            return values[0][:10]
    return ""


def sedia_record_to_draft(
    record: dict[str, Any],
    *,
    today: date | None = None,
) -> dict[str, Any] | None:
    try:
        meta = sedia_record_to_grant_metadata(record)
    except SediaAdapterError:
        return None
    if record_is_cancelled(record):
        return None
    status = str(meta.status or "").lower()
    if status not in {"open", "forthcoming"}:
        return None
    if not programme_relevant(meta.category):
        return None
    if not bih_not_excluded(record):
        return None
    deadline = meta.deadline
    as_of = today or datetime.now(timezone.utc).date()
    if isinstance(deadline, datetime):
        deadline = deadline.date()
    if isinstance(deadline, date) and deadline < as_of:
        return None
    url = official_topic_url(meta.id, meta.url)
    if not url:
        return None
    deadline_text = deadline.isoformat() if isinstance(deadline, date) else ""
    title = display_title(record, meta.title)
    opens = opening_date(record)
    quote_bits = [title]
    if deadline_text:
        quote_bits.append(deadline_text)
    if meta.budget:
        quote_bits.append(str(meta.budget))
    quote = " | ".join(quote_bits)
    return {
        "title": title,
        "url": url,
        "lifecycle_status": "upcoming" if status == "forthcoming" else "draft",
        "opening_date": opens,
        "source_url": url,
        "institution": "European Commission Funding & Tenders Portal",
        "deadline": deadline_text,
        "amount": str(meta.budget or ""),
        "beneficiaries": "",
        "sectors": "",
        "region": "",
        "description": (meta.description or "")[:2000],
        "fields": {
            "title": {"value": title, "quote": meta.title or title, "confidence": 0.95},
            "deadline": {
                "value": deadline_text,
                "quote": deadline_text or quote,
                "confidence": 0.9 if deadline_text else 0,
            },
            "amount": {
                "value": str(meta.budget or ""),
                "quote": str(meta.budget or quote),
                "confidence": 0.85 if meta.budget else 0,
            },
            "institution": {
                "value": "European Commission Funding & Tenders Portal",
                "quote": "European Commission",
                "confidence": 0.8,
            },
        },
        "note": "Izvor: EU Funding & Tenders Portal. CC BY 4.0. FinAssistBH nije povezan s EU.",
    }


def drafts_from_sedia_records(
    records: Iterable[dict[str, Any]],
    *,
    today: date | None = None,
) -> list[dict[str, Any]]:
    drafts = []
    for record in records:
        if not isinstance(record, dict):
            continue
        draft = sedia_record_to_draft(record, today=today)
        if draft:
            drafts.append(draft)
    return drafts
