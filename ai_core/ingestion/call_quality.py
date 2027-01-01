"""Cheap checks that a harvested page is a real, currently open funding call."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from ai_core.rag_pipeline.grant_visibility import parse_deadline

FUNDING_HINTS = (
    "javni poziv",
    "javni natječaj",
    "javni natjecaj",
    "javni konkurs",
    "natječaj",
    "natjecaj",
    "konkurs za",
    "poziv za",
    "grant",
    "subvenc",
    "poticaj",
    "podsticaj",
    "sufinans",
    "bespovrat",
    "call for proposal",
    "open call",
)
ROLLING_HINTS = (
    "trajno otvoren",
    "otvoren do opoziva",
    "do isteka sredstava",
    "do utroška sredstava",
    "rolling",
    "kontinuirano otvoren",
    "prijave su otvorene",
)
JUNK_TITLE_EXACT = {
    "javne rasprave",
    "javne nabavke",
    "pomoćnici ministra",
    "pomocnici ministra",
    "djelokrug ministarstva",
    "sektor prometa i veza",
    "uncategorized",
    "o ministarstvu",
    "sljedeća »",
    "sljedeca »",
    "sljedeća",
    "prethodna",
    "3",
    "10",
}
JUNK_HINTS = (
    "javne nabavk",
    "javna nabavk",
    "javne rasprav",
    "pomoćnici ministra",
    "pomocnici ministra",
    "djelokrug",
    "o ministarstvu",
    "uncategorized",
    "nadzornog odbora",
    "nadzorni odbor",
    "izbor članova",
    "izbor clanova",
    "ribolov",
    "lovno pravo",
    "koncesij",
    "odluka o utrošku",
    "odluka o utrosku",
    "odluka",
    "obrazac",
    "pravilnik",
    "rezultat",
    "rang lista",
    "konačna lista",
    "konacna lista",
    "oglas za posao",
    "zapošljav",
    "zaposljav",
    "sljedeća",
    "sljedeca",
)
NAV_PATH_HINTS = (
    "/category/",
    "/tag/",
    "/page/",
    "/author/",
    "/o-ministarstvu",
    "/djelokrug",
    "/kontakt",
    "/login",
)
DATE_PATH = re.compile(r"/(20\d{2})/(\d{2})/(\d{2})/")
YEAR_PATH = re.compile(r"/(20\d{2})/")
PAGINATION_TITLE = re.compile(r"^(?:\d+|sljedeća.*|sljedeca.*|prethodna.*|next|previous|»|«)$", re.I)


def _norm(text: str) -> str:
    return " ".join((text or "").casefold().split())


def listing_link_is_junk(title: str, url: str, *, today: date | None = None) -> str | None:
    """Return a skip reason when a listing link cannot be a funding call."""
    clean_title = _norm(title)
    clean_url = (url or "").strip()
    if not clean_title or not clean_url:
        return "empty_link"
    if PAGINATION_TITLE.match(clean_title) or clean_title in JUNK_TITLE_EXACT:
        return "nav_or_pagination"
    if any(hint in clean_title for hint in JUNK_HINTS):
        return "not_funding_call"
    path = urlparse(clean_url).path.casefold()
    if any(hint in path for hint in NAV_PATH_HINTS) and not any(hint in path for hint in ("poziv", "natjec", "konkurs", "grant")):
        return "nav_or_category"
    if url_is_stale(clean_url, today=today) or url_year_is_archive(clean_url, today=today):
        return "stale_url"
    if not any(hint in f"{clean_title} {path}" for hint in FUNDING_HINTS):
        return "no_call_keywords"
    return None


def url_year_is_archive(url: str, *, today: date | None = None) -> bool:
    as_of = today or datetime.now(timezone.utc).date()
    years = [int(match.group(1)) for match in YEAR_PATH.finditer(urlparse(url or "").path)]
    return any(year < as_of.year - 1 for year in years)


def listing_link_sort_key(title: str, url: str) -> tuple:
    match = DATE_PATH.search(urlparse(url or "").path)
    stamp = "".join(match.groups()) if match else ""
    year_match = YEAR_PATH.search(urlparse(url or "").path)
    year = year_match.group(1) if year_match else ""
    likely_open = 0 if any(token in _norm(title) for token in ("javni poziv", "javni konkurs", "javni natje")) else 1
    return (likely_open, stamp == "" and year == "", -(int(stamp) if stamp.isdigit() else int(year or 0)), title)


def url_is_stale(url: str, *, today: date | None = None, max_age_days: int = 365) -> bool:
    match = DATE_PATH.search(urlparse(url or "").path)
    if not match:
        return False
    try:
        published = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return False
    as_of = today or datetime.now(timezone.utc).date()
    return published < as_of - timedelta(days=max_age_days)


def page_has_call_keywords(text: str) -> bool:
    haystack = _norm(text)
    return any(hint in haystack for hint in FUNDING_HINTS)


def page_is_rolling(text: str) -> bool:
    haystack = _norm(text)
    return any(hint in haystack for hint in ROLLING_HINTS)


def normalize_deadline(value: str) -> str:
    text = (value or "").strip()
    parsed = parse_deadline(text)
    if parsed is None:
        for fmt in ("%d.%m.%Y", "%d.%m.%y"):
            try:
                parsed = datetime.strptime(text[:10], fmt).date()
                break
            except ValueError:
                continue
    return parsed.isoformat() if parsed else ""


def deadline_is_open(value: str, *, today: date | None = None) -> bool:
    iso = normalize_deadline(value)
    if not iso:
        return False
    as_of = today or datetime.now(timezone.utc).date()
    return date.fromisoformat(iso) >= as_of


def draft_rejection_reason(
    *,
    title: str,
    url: str,
    page_text: str,
    deadline: str,
    today: date | None = None,
) -> str | None:
    junk = listing_link_is_junk(title, url, today=today)
    if junk:
        return junk
    if not page_has_call_keywords(f"{title} {page_text}"):
        return "no_call_keywords"
    if page_is_rolling(page_text) and not normalize_deadline(deadline):
        return None
    if not deadline_is_open(deadline, today=today):
        if normalize_deadline(deadline):
            return "deadline_passed"
        return "missing_deadline"
    return None


def pending_draft_is_junk(record: dict[str, Any], *, today: date | None = None) -> str | None:
    title = str(record.get("title") or "")
    url = str(record.get("url") or "")
    deadline = str(record.get("deadline") or "")
    description = str(record.get("description") or "")
    return draft_rejection_reason(
        title=title,
        url=url,
        page_text=description,
        deadline=deadline,
        today=today,
    )
