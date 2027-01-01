"""Public ICS downloads and private calendar subscription feeds."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from backend.app.core.security import get_current_user
from backend.app.services.calendar_feed import (
    ensure_calendar_feed,
    issue_calendar_token,
    lookup_email_by_token,
    render_feed_ics,
    revoke_calendar_token,
)
from backend.app.services.calendar_ics import build_calendar, is_calendar_eligible
from backend.app.services.catalog import get_catalog_grant
from backend.app.services import ai as ai_services

router = APIRouter()

ICS_MEDIA_TYPE = "text/calendar; charset=utf-8"


def _ics_response(body: str, filename: str) -> Response:
    return Response(
        content=body,
        media_type=ICS_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-cache",
        },
    )


def _visible_call(call_id: str) -> dict | None:
    grant = None
    try:
        grant = get_catalog_grant(call_id)
    except Exception:
        grant = None
    if grant is None:
        for item in ai_services._grants_cache:
            if str(item.get("id") or "") == call_id:
                grant = item
                break
    if grant and is_calendar_eligible(grant):
        return grant
    return None


@router.get("/calendar/calls/{call_id}.ics")
def download_call_ics(call_id: str):
    """Download a one-shot deadline event. Login is not required."""
    if call_id.endswith(".ics"):
        call_id = call_id[: -len(".ics")]
    call = _visible_call(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Poziv nije dostupan za kalendar.")
    body = build_calendar([call], calendar_name=str(call.get("title") or "FinAssistBH poziv"))
    safe_name = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in call_id)[:80]
    return _ics_response(body, f"finassistbh-{safe_name or 'poziv'}.ics")


@router.get("/calendar/feed/{token}")
def calendar_feed(token: str):
    if token.endswith(".ics"):
        token = token[: -len(".ics")]
    email = lookup_email_by_token(token)
    if not email:
        raise HTTPException(status_code=404, detail="Kalendarski link nije važeći.")
    return _ics_response(render_feed_ics(email), "finassistbh-moji-pozivi.ics")


@router.get("/me/calendar")
def read_calendar_feed(current_user: str = Depends(get_current_user)):
    return ensure_calendar_feed(current_user)


@router.post("/me/calendar/rotate")
def rotate_calendar_feed(current_user: str = Depends(get_current_user)):
    return issue_calendar_token(current_user, rotate=True)


@router.delete("/me/calendar")
def revoke_calendar_feed(current_user: str = Depends(get_current_user)):
    return revoke_calendar_token(current_user)
