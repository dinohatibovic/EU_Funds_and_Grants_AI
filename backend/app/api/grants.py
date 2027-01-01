"""
backend/app/api/grants.py — REST endpointi za pregled grantova.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException

from ai_core.rag_pipeline.grant_visibility import (
    filter_user_visible_grants,
    is_user_visible_grant,
)
from backend.app.services import ai as ai_services
from backend.app.services.catalog_order import (
    apply_catalog_display_fields,
    sort_catalog_grants,
)

router = APIRouter()


def _visible_grants() -> list:
    """Confirmed open calls only; history stays in the cache and file."""
    ai_services.ensure_grants_cache()
    return filter_user_visible_grants(ai_services._grants_cache)

LOCAL_CATEGORIES = {"Kantonalni (ZDK)", "Lokalni", "ZDK", "Tešanj", "ZEDA"}
LOCAL_KEYWORDS = ["zdk", "tešanj", "tesanj", "zeda", "zenica", "kanton", "federalni zavod za zapošljavanje"]


@router.get("/grants")
def list_grants(
    category: Optional[str] = None,
    relevance: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
):
    """
    Vraća listu svih dostupnih grantova iz baze.
    Parametri: category, relevance (High/Medium/Low), page, page_size.
    """
    filtered = apply_catalog_display_fields(_visible_grants())

    if category:
        filtered = [g for g in filtered if category.lower() in g.get("category", "").lower()]
    if relevance:
        filtered = [g for g in filtered if g.get("relevance", "").lower() == relevance.lower()]

    filtered = sort_catalog_grants(filtered, "recommended")
    total = len(filtered)
    start = (page - 1) * page_size
    paginated = filtered[start: start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "grants": paginated,
    }


@router.get("/grants/local")
def list_local_grants():
    """
    Vraća grantove relevantne za ZDK kanton i Tešanj (Tier 1 prioritet).
    Uključuje kantonalne i federalne pozive koji pokrivaju ZDK područje.
    """
    local = []
    for g in _visible_grants():
        cat = g.get("category", "").lower()
        title = g.get("title", "").lower()
        desc = g.get("description", "").lower()
        combined = f"{cat} {title} {desc}"
        if any(kw in combined for kw in LOCAL_KEYWORDS) or g.get("category") in LOCAL_CATEGORIES:
            local.append(g)

    return {
        "region": "ZDK — Zeničko-dobojski kanton / Tešanj",
        "total": len(local),
        "note": "Ovi grantovi su direktno relevantni za poduzetnike iz ZDK kantona.",
        "grants": local,
    }


@router.get("/grants/urgent")
def list_urgent_grants(days: int = 30):
    """
    Vraća grantove čiji rok ističe unutar zadanog broja dana (default: 30).
    """
    today = datetime.now(timezone.utc).date()
    urgent = []
    for g in _visible_grants():
        deadline_str = g.get("deadline", "")
        if not deadline_str or deadline_str in ("N/A", "Varijabilno", ""):
            continue
        try:
            deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
            days_left = (deadline - today).days
            if 0 <= days_left <= days:
                urgent.append({**g, "days_left": days_left})
        except ValueError:
            continue

    urgent.sort(key=lambda x: x["days_left"])

    return {
        "window_days": days,
        "total": len(urgent),
        "as_of": today.isoformat(),
        "grants": urgent,
    }

@router.get("/grants/{grant_id}")
def get_grant_by_id(grant_id: str):
    """Return one full grant record by its stable dataset ID."""
    ai_services.ensure_grants_cache()
    for grant in ai_services._grants_cache:
        if grant.get("id") == grant_id:
            if is_user_visible_grant(grant):
                return grant
            break

    raise HTTPException(
        status_code=404,
        detail="Grant nije pronađen.",
    )
