"""ICS generation for approved call deadlines, including VALARM reminders."""

from datetime import date, datetime, timezone

from backend.app.services.calendar_ics import (
    DISCLAIMER,
    build_calendar,
    build_vevent,
    event_title,
    google_calendar_url,
    is_calendar_eligible,
    outlook_calendar_url,
)


TODAY = date(2027, 1, 1)
NOW = datetime(2027, 1, 1, 8, 0, tzinfo=timezone.utc)


def _call(**overrides):
    record = {
        "id": "local_grant_009",
        "title": "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
        "status": "otvoren",
        "deadline": "2027-01-28",
        "url": "https://tra.ba/poziv",
        "verified_score": 90,
        "verification_status": "approved",
        "lifecycle_status": "open",
    }
    record.update(overrides)
    return record


def test_ics_contains_all_day_event_and_valarms():
    body = build_calendar([_call()], today=TODAY, now=NOW)
    unfolded = body.replace("\r\n ", "")
    assert "BEGIN:VCALENDAR" in unfolded
    assert "BEGIN:VEVENT" in unfolded
    assert "DTSTART;VALUE=DATE:20270128" in unfolded
    assert "DTEND;VALUE=DATE:20270129" in unfolded
    assert "BEGIN:VALARM" in unfolded
    assert "TRIGGER:-P7D" in unfolded
    assert "TRIGGER:-P2D" in unfolded
    assert unfolded.count("BEGIN:VALARM") == 2
    assert "https://tra.ba/poziv" in unfolded
    assert "FinAssistBH nije povezan s Evropskom unijom" in unfolded
    assert DISCLAIMER.split(".")[0] in unfolded
    assert "Rok: TRA Tešanj EXPERTNET" in unfolded
    assert "još 27 dana" in unfolded
    assert "BEGIN:VTODO" not in unfolded


def test_unverified_or_unsourced_calls_are_omitted():
    unverified = _call(status="neprovjereno", verified_score=10, verification_status="unverified")
    no_url = _call(id="no-url", url="")
    no_deadline = _call(id="rolling", deadline=None)
    assert is_calendar_eligible(unverified, today=TODAY) is False
    assert build_vevent(unverified, today=TODAY, now=NOW) is None
    body = build_calendar([unverified, no_url, no_deadline], today=TODAY, now=NOW)
    assert "BEGIN:VEVENT" not in body


def test_google_and_outlook_links_include_deadline_and_source():
    google = google_calendar_url(_call(), today=TODAY)
    outlook = outlook_calendar_url(_call(), today=TODAY)
    assert google.startswith("https://calendar.google.com/calendar/render?")
    assert "20270128%2F20270129" in google or "20270128/20270129" in google
    assert "tra.ba" in google
    assert outlook.startswith("https://outlook.live.com/calendar/0/deeplink/compose?")
    assert "2027-01-28" in outlook
    assert event_title(_call(), today=TODAY).startswith("Rok:")
