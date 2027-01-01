"""Admin review endpoints. Only ADMIN_EMAILS may approve calls."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.app.core.security import get_current_admin, get_current_user
from backend.app.services import ai as ai_services
from backend.app.services.notifications import (
    get_profile,
    notify_new_approved_call,
    upsert_profile,
)
from backend.app.services.review import (
    approve_call,
    bulk_review,
    edit_call,
    list_pending_calls,
    reject_call,
)

router = APIRouter()


class ReviewNotes(BaseModel):
    notes: str = ""


class EditCallRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    budget: str | None = None
    deadline: str | None = None
    url: str | None = None
    call_type: str | None = None
    category: str | None = None
    institution: str | None = None
    regions: str | list[str] | None = None
    beneficiary_types: str | list[str] | None = None
    sectors: str | list[str] | None = None
    notes: str = ""


class BulkReviewRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)
    notes: str = ""


class ProfileRequest(BaseModel):
    activity: str = Field(default="", max_length=200)
    municipality: str = Field(default="", max_length=120)
    company_size: str = Field(default="", max_length=80)
    notify_new_calls: bool | None = None
    notify_deadlines: bool | None = None
    notify_push_new_calls: bool | None = None
    notify_push_deadlines: bool | None = None
    notify_calendar: bool | None = None


@router.get("/admin/pending")
def admin_pending(current_admin: str = Depends(get_current_admin)):
    return {"reviewer": current_admin, "calls": list_pending_calls()}


@router.get("/admin/drafts")
def admin_drafts(current_admin: str = Depends(get_current_admin)):
    return {"reviewer": current_admin, "calls": list_pending_calls()}


@router.post("/admin/calls/{call_id}/edit")
def admin_edit(
    call_id: str,
    payload: EditCallRequest,
    current_admin: str = Depends(get_current_admin),
):
    updates = payload.model_dump(exclude_none=True)
    notes = updates.pop("notes", "")
    try:
        call = edit_call(call_id, current_admin, updates, notes)
    except KeyError:
        raise HTTPException(status_code=404, detail="Poziv nije pronađen.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "edited", "call": call}


@router.post("/admin/calls/{call_id}/approve")
def admin_approve(
    call_id: str,
    payload: ReviewNotes | None = None,
    current_admin: str = Depends(get_current_admin),
):
    notes = payload.notes if payload else ""
    try:
        call = approve_call(call_id, current_admin, notes)
    except KeyError:
        raise HTTPException(status_code=404, detail="Poziv nije pronađen.")
    ai_services.load_grants_cache()
    ai_services.sync_catalog_call_embedding(call_id)
    notify_new_approved_call(call)
    return {"status": "approved", "call": call}


@router.post("/admin/calls/bulk-approve")
def admin_bulk_approve(
    payload: BulkReviewRequest,
    current_admin: str = Depends(get_current_admin),
):
    result = bulk_review(payload.ids, current_admin, "approve", payload.notes)
    ai_services.load_grants_cache()
    for call in result["updated"]:
        call_id = str(call.get("id") or "")
        if call_id:
            ai_services.sync_catalog_call_embedding(call_id)
            notify_new_approved_call(call)
    return {"status": "approved", **result}


@router.post("/admin/calls/bulk-reject")
def admin_bulk_reject(
    payload: BulkReviewRequest,
    current_admin: str = Depends(get_current_admin),
):
    result = bulk_review(payload.ids, current_admin, "reject", payload.notes)
    ai_services.load_grants_cache()
    for call in result["updated"]:
        call_id = str(call.get("id") or "")
        if call_id:
            ai_services.sync_catalog_call_embedding(call_id)
    return {"status": "rejected", **result}


@router.post("/admin/calls/{call_id}/reject")
def admin_reject(
    call_id: str,
    payload: ReviewNotes | None = None,
    current_admin: str = Depends(get_current_admin),
):
    notes = payload.notes if payload else ""
    try:
        call = reject_call(call_id, current_admin, notes)
    except KeyError:
        raise HTTPException(status_code=404, detail="Poziv nije pronađen.")
    ai_services.load_grants_cache()
    ai_services.sync_catalog_call_embedding(call_id)
    return {"status": "rejected", "call": call}


@router.get("/profile")
def read_profile(current_user: str = Depends(get_current_user)):
    profile = get_profile(current_user) or {
        "email": current_user,
        "activity": "",
        "municipality": "",
        "company_size": "",
    }
    profile.setdefault("notify_new_calls", True)
    profile.setdefault("notify_deadlines", True)
    profile.setdefault("notify_push_new_calls", True)
    profile.setdefault("notify_push_deadlines", True)
    profile.setdefault("notify_calendar", True)
    return profile


@router.post("/profile")
def save_profile(
    payload: ProfileRequest,
    current_user: str = Depends(get_current_user),
):
    return upsert_profile(
        current_user,
        payload.activity,
        payload.municipality,
        payload.company_size,
        notify_new_calls=payload.notify_new_calls,
        notify_deadlines=payload.notify_deadlines,
        notify_push_new_calls=payload.notify_push_new_calls,
        notify_push_deadlines=payload.notify_push_deadlines,
        notify_calendar=payload.notify_calendar,
    )
