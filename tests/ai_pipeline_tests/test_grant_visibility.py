"""Visibility rules for confirmed open grant calls."""

import json
from datetime import date
from pathlib import Path

from ai_core.rag_pipeline.grant_visibility import (
    filter_user_visible_grants,
    filter_visible_search_hits,
    grant_record_from_metadata,
    is_closed_grant,
    is_expired_grant,
    is_unverified_grant,
    is_user_visible_grant,
)

GRANTS_FILE = Path(__file__).resolve().parents[2] / "data" / "grants.json"
AS_OF = date(2027, 1, 1)


def _grant(**overrides):
    record = {
        "id": "open-1",
        "title": "Potvrđeni otvoreni poziv",
        "status": "otvoren",
        "deadline": "2027-01-28",
        "url": "https://example.org/open-call",
        "verified_score": 90,
    }
    record.update(overrides)
    return record


def test_open_verified_call_is_visible():
    assert is_user_visible_grant(_grant(), today=AS_OF) is True


def test_expired_call_is_hidden():
    expired = _grant(deadline="2026-12-31")
    assert is_expired_grant(expired, today=AS_OF) is True
    assert is_user_visible_grant(expired, today=AS_OF) is False


def test_deadline_day_is_still_open():
    same_day = _grant(deadline="2027-01-01")
    assert is_expired_grant(same_day, today=AS_OF) is False
    assert is_user_visible_grant(same_day, today=AS_OF) is True


def test_closed_call_is_hidden():
    closed = _grant(status="zatvoren", deadline="2027-01-28")
    assert is_closed_grant(closed) is True
    assert is_user_visible_grant(closed, today=AS_OF) is False


def test_unverified_call_is_hidden():
    unverified = _grant(status="neprovjereno")
    assert is_unverified_grant(unverified) is True
    assert is_user_visible_grant(unverified, today=AS_OF) is False


def test_verified_program_without_open_status_is_hidden():
    program = _grant(status="verified", deadline=None)
    assert is_user_visible_grant(program, today=AS_OF) is False


def test_open_call_without_source_url_is_hidden():
    no_url = _grant(url="")
    assert is_user_visible_grant(no_url, today=AS_OF) is False


def test_filter_keeps_history_out_of_user_results():
    records = [
        _grant(id="open"),
        _grant(id="expired", deadline="2026-03-11", status="zatvoren"),
        _grant(id="closed", status="closed"),
        _grant(id="unverified", status="neprovjereno"),
    ]

    visible = filter_user_visible_grants(records, today=AS_OF)

    assert [record["id"] for record in visible] == ["open"]
    assert len(records) == 4


def test_metadata_keeps_verification_and_lifecycle_status():
    record = grant_record_from_metadata(
        {
            "grant_id": "reviewed-1",
            "status": "otvoren",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
            "verified_score": 90,
            "verification_status": "rejected",
            "lifecycle_status": "open",
        }
    )

    assert record["verification_status"] == "rejected"
    assert record["lifecycle_status"] == "open"
    assert is_user_visible_grant(record, today=AS_OF) is False


def test_closed_lifecycle_in_metadata_is_hidden():
    visible_docs, visible_metas = filter_visible_search_hits(
        ["Zatvoreni poziv ostaje u indeksu."],
        [
            {
                "grant_id": "closed-lifecycle",
                "status": "otvoren",
                "deadline": "2027-01-28",
                "url": "https://tra.ba/poziv",
                "verified_score": 90,
                "verification_status": "approved",
                "lifecycle_status": "closed",
            }
        ],
        today=AS_OF,
    )

    assert visible_docs == []
    assert visible_metas == []


def test_search_hits_exclude_stale_and_unverified_context():
    documents = [
        "Otvoreni poziv za digitalizaciju.",
        "Zatvoreni FMRPO poziv 27.400.000 KM.",
        "Istekli poziv.",
        "Neprovjereni program.",
    ]
    metadatas = [
        {
            "grant_id": "open",
            "status": "otvoren",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
            "verified_score": 90,
        },
        {
            "grant_id": "closed",
            "status": "zatvoren",
            "deadline": "2026-03-11",
            "url": "https://javnipozivi.fmrpo.gov.ba/",
            "verified_score": 20,
        },
        {
            "grant_id": "expired",
            "status": "otvoren",
            "deadline": "2026-12-15",
            "url": "https://example.org/expired",
            "verified_score": 90,
        },
        {
            "grant_id": "unverified",
            "status": "neprovjereno",
            "deadline": "",
            "url": "https://example.org/unverified",
            "verified_score": 40,
        },
    ]

    visible_docs, visible_metas = filter_visible_search_hits(
        documents,
        metadatas,
        today=AS_OF,
    )

    assert visible_docs == ["Otvoreni poziv za digitalizaciju."]
    assert [meta["grant_id"] for meta in visible_metas] == ["open"]


def test_dataset_history_is_kept_and_filtered_at_request_time():
    grants = json.loads(GRANTS_FILE.read_text(encoding="utf-8"))
    visible = filter_user_visible_grants(grants, today=AS_OF)

    assert len(grants) == 31
    assert [grant["id"] for grant in visible] == ["local_grant_009"]
    assert visible[0]["url"].startswith("https://tra.ba/")

    after_deadline = filter_user_visible_grants(
        grants,
        today=date(2027, 1, 29),
    )
    assert after_deadline == []
