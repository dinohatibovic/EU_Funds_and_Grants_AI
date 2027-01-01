"""Public catalog ordering: featured pin, domestic BiH, then EU/international."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from ai_core.rag_pipeline.grant_visibility import parse_deadline
from backend.app.core import config

logger = logging.getLogger("eu_grants_api")

GROUP_RANK = {
    "featured": 0,
    "domestic": 1,
    "international": 2,
}
FEATURED_TRUE = frozenset({"1", "true", "yes", "da"})
UPCOMING_STATUSES = frozenset({"u_pripremi", "upcoming"})
INTERNATIONAL_HOST_MARKERS = (
    "europa.eu",
    "funding-tenders",
    "undp.org",
    "javnipoziv.undp.ba",
    "giz.de",
    "ebrd.com",
    "wbif.eu",
    "interreg",
    "worldbank.org",
)
INTERNATIONAL_TEXT_MARKERS = (
    "funding & tenders",
    "european commission",
    "horizon",
    "horizont",
    "erasmus",
    "interreg",
    "life programme",
    "digital europe",
    "digitalna evropa",
    "single market",
    "eic ",
    "undp",
    "giz",
    "ebrd",
    "western balkans",
    "eu grant",
    "eu/",
)


def _truthy_featured(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in FEATURED_TRUE
    return bool(value)


def is_featured_grant(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    if str(record.get("catalog_group") or "").strip().lower() == "featured":
        return True
    return _truthy_featured(record.get("featured"))


def is_upcoming_grant(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    status = str(record.get("status") or "").strip().lower()
    lifecycle = str(record.get("lifecycle_status") or "").strip().lower()
    return status in UPCOMING_STATUSES or lifecycle == "upcoming"


def _source_host(url: Any) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    try:
        return (urlparse(text).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def is_international_grant(record: dict[str, Any] | None) -> bool:
    """EU Funding & Tenders and other non-domestic sources."""
    if not record:
        return False

    host = _source_host(record.get("url"))
    if any(marker in host for marker in INTERNATIONAL_HOST_MARKERS):
        return True

    combined = " ".join(
        [
            str(record.get("category") or ""),
            str(record.get("title") or ""),
            str(record.get("url") or ""),
            str(record.get("institution") or ""),
        ]
    ).lower()
    if "privat" in combined:
        return False
    return any(marker in combined for marker in INTERNATIONAL_TEXT_MARKERS)


def catalog_group(record: dict[str, Any] | None) -> str:
    if is_featured_grant(record):
        return "featured"
    if is_international_grant(record):
        return "international"
    return "domestic"


def _featured_ids_from_file(path: Path | None = None) -> set[str]:
    grants_file = path or config.GRANTS_FILE
    if not grants_file.exists():
        return set()
    try:
        payload = json.loads(grants_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Featured oznake nisu učitane iz %s (%s).", grants_file, exc)
        return set()
    if not isinstance(payload, list):
        return set()
    return {
        str(item.get("id") or "").strip()
        for item in payload
        if isinstance(item, dict) and _truthy_featured(item.get("featured"))
        and str(item.get("id") or "").strip()
    }


def apply_catalog_display_fields(
    records: Iterable[dict[str, Any]],
    *,
    grants_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Stamp featured and catalog_group so API and UI share one order."""
    featured_ids = _featured_ids_from_file(grants_file)
    stamped: list[dict[str, Any]] = []
    for record in records:
        item = dict(record or {})
        item_id = str(item.get("id") or "").strip()
        item["featured"] = bool(item_id and item_id in featured_ids) or _truthy_featured(
            item.get("featured")
        )
        item["catalog_group"] = catalog_group(item)
        stamped.append(item)
    return stamped


def _deadline_sort_value(record: dict[str, Any]) -> tuple[int, date]:
    parsed = parse_deadline(record.get("deadline"))
    if parsed is None:
        return (1, date.max)
    return (0, parsed)


def _amount_sort_value(record: dict[str, Any]) -> tuple[int, float]:
    raw = record.get("budget") or record.get("per_beneficiary_amount") or ""
    text = str(raw).replace(" ", "")
    digits = []
    started = False
    for char in text:
        if char.isdigit() or (started and char in ".,"):
            digits.append(char)
            started = True
        elif started:
            break
    if not digits:
        return (1, 0.0)
    token = "".join(digits)
    if "," in token and "." not in token:
        token = token.replace(",", ".")
    else:
        token = token.replace(",", "")
    try:
        return (0, -float(token))
    except ValueError:
        return (1, 0.0)


def _group_rank(record: dict[str, Any]) -> tuple[int, int]:
    return (
        GROUP_RANK.get(catalog_group(record), 1),
        1 if is_upcoming_grant(record) else 0,
    )


def sort_catalog_grants(
    records: Iterable[dict[str, Any]],
    sort_key: str = "recommended",
) -> list[dict[str, Any]]:
    """Keep featured and domestic groups first; apply the chosen sort inside."""
    key = (sort_key or "recommended").strip().lower()
    items = [dict(record) for record in records]
    if key == "deadline":
        items.sort(
            key=lambda record: (
                *_group_rank(record),
                *_deadline_sort_value(record),
                str(record.get("title") or ""),
            )
        )
        return items
    if key == "amount":
        items.sort(
            key=lambda record: (
                *_group_rank(record),
                *_amount_sort_value(record),
                str(record.get("title") or ""),
            )
        )
        return items

    items.sort(key=lambda record: str(record.get("title") or ""))
    items.sort(key=lambda record: str(record.get("last_checked_at") or ""), reverse=True)
    items.sort(key=_group_rank)
    return items
