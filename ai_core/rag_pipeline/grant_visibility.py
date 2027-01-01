"""User-facing visibility rules for confirmed open grant calls.

History stays in ``data/grants.json``. Callers filter at request time so
expired, closed and unverified records never reach listings or AI answers.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable
from urllib.parse import urlparse

OPEN_STATUSES = frozenset({"otvoren", "open"})
CLOSED_STATUSES = frozenset({"zatvoren", "closed"})
UNVERIFIED_STATUSES = frozenset(
    {
        "neprovjereno",
        "neizvjesno",
        "needs_review",
        "unverified",
    }
)
MIN_VERIFIED_SCORE = 50


def current_request_date() -> date:
    """Return the UTC calendar date used for request-time deadline checks."""
    return datetime.now(timezone.utc).date()


def _normalized_status(record: dict[str, Any]) -> str:
    return str(record.get("status") or "").strip().lower()


def _normalized_url(record: dict[str, Any]) -> str:
    return str(record.get("url") or "").strip()


def _has_source_url(record: dict[str, Any]) -> bool:
    url = _normalized_url(record)
    if not url:
        return False

    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _verified_score(record: dict[str, Any]) -> int | None:
    value = record.get("verified_score")
    if value is None or str(value).strip() == "":
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_deadline(value: Any) -> date | None:
    """Parse an ISO deadline; empty or invalid values mean no dated deadline."""
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    text = str(value).strip()
    if not text or text.upper() in {"N/A", "NOT_AVAILABLE", "VARIJABILNO"}:
        return None

    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def is_closed_grant(record: dict[str, Any]) -> bool:
    return _normalized_status(record) in CLOSED_STATUSES


def is_unverified_grant(record: dict[str, Any]) -> bool:
    status = _normalized_status(record)
    if status in UNVERIFIED_STATUSES or not status:
        return True

    score = _verified_score(record)
    if score is None or score < MIN_VERIFIED_SCORE:
        return True

    return not _has_source_url(record)


def is_expired_grant(
    record: dict[str, Any],
    *,
    today: date | None = None,
) -> bool:
    deadline = parse_deadline(record.get("deadline"))
    if deadline is None:
        return False

    as_of = today or current_request_date()
    return deadline < as_of


def is_open_grant(record: dict[str, Any]) -> bool:
    return _normalized_status(record) in OPEN_STATUSES


def is_user_visible_grant(
    record: dict[str, Any] | None,
    *,
    today: date | None = None,
) -> bool:
    """Return True only for confirmed open calls that users may see."""
    if not record:
        return False

    if is_closed_grant(record):
        return False

    if is_unverified_grant(record):
        return False

    if not is_open_grant(record):
        return False

    if is_expired_grant(record, today=today):
        return False

    verification_status = str(record.get("verification_status") or "").strip().lower()
    if verification_status and verification_status != "approved":
        return False

    lifecycle_status = str(record.get("lifecycle_status") or "").strip().lower()
    if lifecycle_status == "closed":
        return False

    return True


def grant_record_from_metadata(
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    """Map Chroma metadata onto the grants.json visibility fields."""
    meta = metadata or {}
    deadline = meta.get("deadline")
    if isinstance(deadline, str) and not deadline.strip():
        deadline = None

    return {
        "id": meta.get("grant_id") or meta.get("id") or "",
        "status": meta.get("status"),
        "deadline": deadline,
        "url": meta.get("url"),
        "verified_score": meta.get("verified_score"),
        "verification_status": meta.get("verification_status"),
        "lifecycle_status": meta.get("lifecycle_status"),
    }


def filter_user_visible_grants(
    records: Iterable[dict[str, Any]],
    *,
    today: date | None = None,
) -> list[dict[str, Any]]:
    as_of = today or current_request_date()
    return [
        record
        for record in records
        if is_user_visible_grant(record, today=as_of)
    ]


def filter_visible_search_hits(
    documents: list[Any],
    metadatas: list[Any],
    *,
    today: date | None = None,
) -> tuple[list[Any], list[Any]]:
    """Drop expired, closed and unverified hits from RAG retrieval."""
    as_of = today or current_request_date()
    visible_documents: list[Any] = []
    visible_metadatas: list[Any] = []

    for document, metadata in zip(documents, metadatas):
        record = grant_record_from_metadata(
            metadata if isinstance(metadata, dict) else {}
        )
        if is_user_visible_grant(record, today=as_of):
            visible_documents.append(document)
            visible_metadatas.append(metadata or {})

    return visible_documents, visible_metadatas
