"""Saved calls, notification preferences and Web Push subscriptions."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.app.core.security import get_current_user
from backend.app.services.notifications import get_profile, upsert_profile
from backend.app.services.push import (
    delete_subscription,
    save_subscription,
    vapid_public_key,
)
from backend.app.services.saved_calls import (
    list_saved_call_ids,
    merge_saved_calls,
    save_call,
    unsave_call,
)

router = APIRouter()


class SavedCallsPayload(BaseModel):
    ids: list[str] = Field(default_factory=list)
    merge: bool = True


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=8, max_length=2000)
    keys: PushKeys


class PushUnsubscribeRequest(BaseModel):
    endpoint: str | None = None


class NotificationSettingsRequest(BaseModel):
    notify_new_calls: bool | None = None
    notify_deadlines: bool | None = None
    notify_push_new_calls: bool | None = None
    notify_push_deadlines: bool | None = None
    notify_calendar: bool | None = None
    activity: str | None = None
    municipality: str | None = None
    company_size: str | None = None


def _settings_payload(email: str) -> dict:
    profile = get_profile(email) or {
        "email": email,
        "activity": "",
        "municipality": "",
        "company_size": "",
    }
    return {
        "email": email,
        "activity": profile.get("activity") or "",
        "municipality": profile.get("municipality") or "",
        "company_size": profile.get("company_size") or "",
        "notify_new_calls": bool(profile.get("notify_new_calls", True)),
        "notify_deadlines": bool(profile.get("notify_deadlines", True)),
        "notify_push_new_calls": bool(profile.get("notify_push_new_calls", True)),
        "notify_push_deadlines": bool(profile.get("notify_push_deadlines", True)),
        "notify_calendar": bool(profile.get("notify_calendar", True)),
        "saved_call_ids": list_saved_call_ids(email),
    }


@router.get("/me/saved-calls")
def read_saved_calls(current_user: str = Depends(get_current_user)):
    return {"ids": list_saved_call_ids(current_user)}


@router.put("/me/saved-calls")
def put_saved_calls(
    payload: SavedCallsPayload,
    current_user: str = Depends(get_current_user),
):
    ids = merge_saved_calls(current_user, payload.ids) if payload.merge else None
    if ids is None:
        from backend.app.services.saved_calls import replace_saved_calls

        ids = replace_saved_calls(current_user, payload.ids)
    return {"ids": ids}


@router.put("/me/saved-calls/{call_id}")
def put_saved_call(call_id: str, current_user: str = Depends(get_current_user)):
    return {"ids": save_call(current_user, call_id)}


@router.delete("/me/saved-calls/{call_id}")
def delete_saved_call(call_id: str, current_user: str = Depends(get_current_user)):
    return {"ids": unsave_call(current_user, call_id)}


@router.get("/push/vapid-public-key")
def read_vapid_public_key():
    key = vapid_public_key()
    return {"enabled": bool(key), "publicKey": key}


@router.post("/me/push/subscribe")
def subscribe_push(
    payload: PushSubscribeRequest,
    request: Request,
    current_user: str = Depends(get_current_user),
):
    if not payload.endpoint.startswith("https://"):
        raise HTTPException(status_code=400, detail="Push endpoint mora biti HTTPS.")
    return save_subscription(
        current_user,
        payload.endpoint,
        payload.keys.p256dh,
        payload.keys.auth,
        request.headers.get("user-agent", ""),
    )


@router.post("/me/push/unsubscribe")
def unsubscribe_push(
    payload: PushUnsubscribeRequest | None = None,
    current_user: str = Depends(get_current_user),
):
    endpoint = payload.endpoint if payload else None
    deleted = delete_subscription(current_user, endpoint)
    return {"deleted": deleted}


@router.get("/me/notification-settings")
def read_notification_settings(current_user: str = Depends(get_current_user)):
    return _settings_payload(current_user)


@router.post("/me/notification-settings")
def save_notification_settings(
    payload: NotificationSettingsRequest,
    current_user: str = Depends(get_current_user),
):
    current = get_profile(current_user) or {}
    upsert_profile(
        current_user,
        payload.activity if payload.activity is not None else str(current.get("activity") or ""),
        payload.municipality
        if payload.municipality is not None
        else str(current.get("municipality") or ""),
        payload.company_size
        if payload.company_size is not None
        else str(current.get("company_size") or ""),
        notify_new_calls=payload.notify_new_calls,
        notify_deadlines=payload.notify_deadlines,
        notify_push_new_calls=payload.notify_push_new_calls,
        notify_push_deadlines=payload.notify_push_deadlines,
        notify_calendar=payload.notify_calendar,
    )
    return _settings_payload(current_user)
