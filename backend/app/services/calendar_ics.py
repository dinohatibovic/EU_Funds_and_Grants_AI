"""ICS calendar generation for approved grant-call deadlines."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from ai_core.rag_pipeline.grant_visibility import (
    is_user_visible_grant,
    parse_deadline,
)
from backend.app.core import config

SARAJEVO_TZ = ZoneInfo("Europe/Sarajevo")
DISCLAIMER = (
    "FinAssistBH nije povezan s Evropskom unijom ni s organima vlasti. "
    "Iznos, rok i uslovi vrijede samo uz službeni izvor. "
    "Uvijek provjerite uslove na stranici izdavača poziva."
)
PRODID = "-//FinAssistBH//Grant Calls//BS"


def _has_source_url(call: dict[str, Any]) -> bool:
    url = str(call.get("url") or "").strip()
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_calendar_eligible(call: dict[str, Any] | None, *, today: date | None = None) -> bool:
    """Only approved open calls with a dated deadline and official source."""
    if not call or not is_user_visible_grant(call, today=today):
        return False
    if not _has_source_url(call):
        return False
    return parse_deadline(call.get("deadline")) is not None


def escape_ics_text(value: Any) -> str:
    text = str(value or "")
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold_ics_line(line: str) -> str:
    """Fold a content line at 75 octets, as required by RFC 5545."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: list[str] = []
    remaining = encoded
    first = True
    while remaining:
        limit = 75 if first else 74
        cut = min(limit, len(remaining))
        while cut > 0:
            try:
                remaining[:cut].decode("utf-8")
                break
            except UnicodeDecodeError:
                cut -= 1
        if cut <= 0:
            cut = min(limit, len(remaining))
        piece = remaining[:cut].decode("utf-8")
        chunks.append(piece if first else " " + piece)
        remaining = remaining[cut:]
        first = False
    return "\r\n".join(chunks)


def days_remaining_label(deadline: date, today: date) -> str:
    days_left = (deadline - today).days
    if days_left < 0:
        return "rok istekao"
    if days_left == 0:
        return "ističe danas"
    if days_left == 1:
        return "još 1 dan"
    return f"još {days_left} dana"


def event_title(call: dict[str, Any], *, today: date | None = None) -> str:
    title = str(call.get("title") or "Poziv").strip() or "Poziv"
    deadline = parse_deadline(call.get("deadline"))
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    if deadline is None:
        return f"Rok: {title}"
    days_left = (deadline - as_of).days
    if 0 <= days_left <= 30:
        return f"Rok: {title} — {days_remaining_label(deadline, as_of)}"
    return f"Rok: {title}"


def event_description(call: dict[str, Any], *, today: date | None = None) -> str:
    deadline = parse_deadline(call.get("deadline"))
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    parts = [
        str(call.get("title") or "Poziv"),
        f"Rok: {deadline.isoformat() if deadline else 'nije potvrđen'}",
    ]
    if deadline is not None:
        parts.append(days_remaining_label(deadline, as_of).capitalize())
    url = str(call.get("url") or "").strip()
    if url:
        parts.append(f"Službeni izvor: {url}")
    catalog = f"{config.public_site_url()}/pozivi.html"
    parts.append(f"Katalog: {catalog}")
    parts.append(DISCLAIMER)
    return "\n".join(parts)


def _utc_stamp(now: datetime | None = None) -> str:
    stamp = now or datetime.now(timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _date_stamp(value: date) -> str:
    return value.strftime("%Y%m%d")


def _alarm_lines(days_before: int, title: str) -> list[str]:
    return [
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{escape_ics_text(f'Podsjetnik: {title} — rok za {days_before} dana')}",
        f"TRIGGER:-P{days_before}D",
        "END:VALARM",
    ]


def build_vevent(
    call: dict[str, Any],
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> str | None:
    if not is_calendar_eligible(call, today=today):
        return None
    deadline = parse_deadline(call.get("deadline"))
    if deadline is None:
        return None
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    title = event_title(call, today=as_of)
    uid = f"{call.get('id') or 'call'}@finassistbh"
    lines = [
        "BEGIN:VEVENT",
        f"UID:{escape_ics_text(uid)}",
        f"DTSTAMP:{_utc_stamp(now)}",
        f"DTSTART;VALUE=DATE:{_date_stamp(deadline)}",
        f"DTEND;VALUE=DATE:{_date_stamp(deadline + timedelta(days=1))}",
        f"SUMMARY:{escape_ics_text(title)}",
        f"DESCRIPTION:{escape_ics_text(event_description(call, today=as_of))}",
        f"URL:{escape_ics_text(call.get('url'))}",
        "TRANSP:TRANSPARENT",
        *_alarm_lines(7, str(call.get("title") or "Poziv")),
        *_alarm_lines(2, str(call.get("title") or "Poziv")),
        "END:VEVENT",
    ]
    return "\r\n".join(fold_ics_line(line) for line in lines)


def build_calendar(
    calls: Iterable[dict[str, Any]],
    *,
    calendar_name: str = "FinAssistBH pozivi",
    today: date | None = None,
    now: datetime | None = None,
) -> str:
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    events = []
    seen: set[str] = set()
    for call in calls:
        call_id = str(call.get("id") or "")
        if call_id and call_id in seen:
            continue
        event = build_vevent(call, today=as_of, now=now)
        if not event:
            continue
        if call_id:
            seen.add(call_id)
        events.append(event)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics_text(calendar_name)}",
        "X-WR-TIMEZONE:Europe/Sarajevo",
    ]
    body = "\r\n".join(fold_ics_line(line) for line in lines)
    if events:
        body = body + "\r\n" + "\r\n".join(events)
    return body + "\r\nEND:VCALENDAR\r\n"


def google_calendar_url(call: dict[str, Any], *, today: date | None = None) -> str | None:
    from urllib.parse import urlencode

    if not is_calendar_eligible(call, today=today):
        return None
    deadline = parse_deadline(call.get("deadline"))
    if deadline is None:
        return None
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    params = {
        "action": "TEMPLATE",
        "text": event_title(call, today=as_of),
        "dates": f"{_date_stamp(deadline)}/{_date_stamp(deadline + timedelta(days=1))}",
        "details": event_description(call, today=as_of),
        "location": str(call.get("url") or ""),
    }
    return "https://calendar.google.com/calendar/render?" + urlencode(params)


def outlook_calendar_url(call: dict[str, Any], *, today: date | None = None) -> str | None:
    from urllib.parse import urlencode

    if not is_calendar_eligible(call, today=today):
        return None
    deadline = parse_deadline(call.get("deadline"))
    if deadline is None:
        return None
    as_of = today or datetime.now(SARAJEVO_TZ).date()
    params = {
        "path": "/calendar/action/compose",
        "rru": "addevent",
        "subject": event_title(call, today=as_of),
        "startdt": deadline.isoformat(),
        "enddt": (deadline + timedelta(days=1)).isoformat(),
        "allday": "true",
        "body": event_description(call, today=as_of),
        "location": str(call.get("url") or ""),
    }
    return "https://outlook.live.com/calendar/0/deeplink/compose?" + urlencode(params)
