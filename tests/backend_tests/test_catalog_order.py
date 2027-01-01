"""Public catalog pins featured calls, then domestic BiH, then EU."""

from datetime import date, timedelta

from backend.app.api import grants as grants_api
from backend.app.services.catalog_order import (
    apply_catalog_display_fields,
    catalog_group,
    sort_catalog_grants,
)


def _grant(**overrides):
    record = {
        "id": "call-1",
        "title": "Poziv",
        "category": "Federalni",
        "status": "otvoren",
        "deadline": (date.today() + timedelta(days=20)).isoformat(),
        "url": "https://fmrpo.gov.ba/poziv",
        "verified_score": 90,
        "verification_status": "approved",
        "lifecycle_status": "open",
        "last_checked_at": "2027-01-01T00:00:00+00:00",
    }
    record.update(overrides)
    return record


def test_featured_flag_pins_call_ahead_of_sooner_eu_deadline():
    grants = [
        _grant(
            id="eu-soon",
            title="Horizon Europe topic",
            category="Horizon Europe",
            url="https://ec.europa.eu/info/funding-tenders/topic",
            institution="European Commission Funding & Tenders Portal",
            deadline="2027-01-10",
        ),
        _grant(
            id="zeda",
            title="ZEDA refundacija",
            category="Kantonalni (ZDK)",
            url="https://zeda.ba/javni-pozivi/",
            deadline="2027-03-01",
        ),
        _grant(
            id="local_grant_009",
            title="TRA Tešanj EXPERTNET",
            category="Lokalni (Tešanj)",
            url="https://tra.ba/poziv",
            featured=True,
            deadline="2027-01-28",
        ),
    ]

    ordered = sort_catalog_grants(grants, "deadline")
    assert [item["id"] for item in ordered] == [
        "local_grant_009",
        "zeda",
        "eu-soon",
    ]
    assert catalog_group(grants[2]) == "featured"
    assert catalog_group(grants[1]) == "domestic"
    assert catalog_group(grants[0]) == "international"


def test_upcoming_calls_follow_open_calls_inside_each_group():
    grants = [
        _grant(
            id="bih-upcoming",
            status="u_pripremi",
            lifecycle_status="upcoming",
            last_checked_at="2027-01-04T00:00:00+00:00",
        ),
        _grant(
            id="bih-open",
            last_checked_at="2026-12-01T00:00:00+00:00",
        ),
        _grant(
            id="eu-upcoming",
            category="Horizon Europe",
            url="https://ec.europa.eu/topic",
            status="u_pripremi",
            lifecycle_status="upcoming",
        ),
        _grant(
            id="eu-open",
            category="Horizon Europe",
            url="https://ec.europa.eu/open",
        ),
    ]

    ordered = sort_catalog_grants(grants, "recommended")
    assert [item["id"] for item in ordered] == [
        "bih-open",
        "bih-upcoming",
        "eu-open",
        "eu-upcoming",
    ]


def test_featured_overlay_uses_grants_json_flag(tmp_path):
    grants_file = tmp_path / "grants.json"
    grants_file.write_text(
        '[{"id": "local_grant_009", "featured": true}]',
        encoding="utf-8",
    )
    stamped = apply_catalog_display_fields(
        [
            _grant(id="local_grant_009", title="TRA", featured=False),
            _grant(id="eu-1", category="EU Grant", url="https://ec.europa.eu/x"),
        ],
        grants_file=grants_file,
    )
    by_id = {item["id"]: item for item in stamped}
    assert by_id["local_grant_009"]["featured"] is True
    assert by_id["local_grant_009"]["catalog_group"] == "featured"
    assert by_id["eu-1"]["catalog_group"] == "international"


def test_list_grants_returns_featured_then_domestic_then_eu(monkeypatch):
    cache = [
        _grant(
            id="eu-soon",
            title="Horizon Europe topic",
            category="Horizon Europe",
            url="https://ec.europa.eu/info/funding-tenders/topic",
            institution="European Commission Funding & Tenders Portal",
        ),
        _grant(
            id="local_grant_009",
            title="TRA Tešanj EXPERTNET",
            category="Lokalni (Tešanj)",
            url="https://tra.ba/poziv",
            featured=True,
        ),
        _grant(
            id="zeda",
            title="ZEDA refundacija",
            category="Kantonalni (ZDK)",
            url="https://zeda.ba/javni-pozivi/",
        ),
    ]
    monkeypatch.setattr(grants_api.ai_services, "_grants_cache", cache)
    monkeypatch.setattr(grants_api.ai_services, "ensure_grants_cache", lambda: None)

    listed = grants_api.list_grants(page=1, page_size=20)
    assert [item["id"] for item in listed["grants"]] == [
        "local_grant_009",
        "zeda",
        "eu-soon",
    ]
    assert listed["grants"][0]["featured"] is True
    assert listed["grants"][0]["catalog_group"] == "featured"
