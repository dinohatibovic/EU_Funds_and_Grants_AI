"""Resumable harvest, expired deadlines, SEDIA drafts and daily gate."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ai_core.ingestion.sedia_drafts import (
    bih_open_forthcoming_query,
    drafts_from_sedia_records,
    programme_relevant,
)
from ai_core.rag_pipeline.grant_visibility import is_user_visible_grant
from backend.app.core import config
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.harvest_store import (
    get_harvest_state,
    job_already_ran,
    mark_job_ran,
    queue_counts,
)
from infrastructure.scripts.daily_gate import main as daily_gate_main
from infrastructure.scripts.harvest_calls import SEDIA_CURSOR_KEY, run_harvest

LISTING = Path(__file__).resolve().parents[1] / "monitor_tests" / "fixtures" / "listing.html"
LISTING_HTML = LISTING.read_text(encoding="utf-8")
CALL_HTML = """
<html><body>
<h1>JAVNI POZIV za mikro, mala i srednja preduzeća – podrška digitalizaciji kroz projekat EXPERTNET</h1>
<p>Raspisivač: TRA Tešanj. Rok: 28.01.2027. Iznos do 7.214,28 KM.</p>
</body></html>
"""
EXPIRED_HTML = """
<html><body>
<h1>Javni poziv za srednjoškolce: Besplatna Arduino obuka u TECH LAB-u</h1>
<p>Rok: 09.11.2026.</p>
</body></html>
"""


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "harvest.db"))
    migrate_catalog()


def _config():
    return {
        "sites": [
            {
                "id": "tra_tesanj",
                "name": "TRA Tešanj — javni pozivi",
                "url": "https://tra.ba/category/javni-pozivi/",
                "domestic": True,
                "level": "općina",
                "oblast": "privreda",
            },
            {
                "id": "later_site",
                "name": "Kasniji izvor",
                "url": "https://example.org/ostalo",
                "domestic": False,
            },
        ]
    }


def _fetch(url: str):
    if "javni-pozivi" in url:
        return url, LISTING_HTML
    if "expertnet" in url:
        return url, CALL_HTML
    if "arduino" in url:
        return url, EXPIRED_HTML
    return url, "<html><body>Nema poziva</body></html>"


def _extract(text, url):
    if "arduino" in url or "Arduino" in text:
        return {
            "source_url": url,
            "fields": {
                "title": {"value": "Javni poziv za srednjoškolce: Besplatna Arduino obuka u TECH LAB-u", "quote": "Arduino", "confidence": 0.9},
                "deadline": {"value": "2026-11-09", "quote": "Rok: 09.11.2026.", "confidence": 0.9},
            },
        }
    return {
        "source_url": url,
        "fields": {
            "title": {
                "value": "JAVNI POZIV za mikro, mala i srednja preduzeća – podrška digitalizaciji kroz projekat EXPERTNET",
                "quote": "EXPERTNET",
                "confidence": 0.9,
            },
            "institution": {"value": "TRA Tešanj", "quote": "TRA Tešanj", "confidence": 0.9},
            "deadline": {"value": "2027-01-28", "quote": "Rok: 28.01.2027.", "confidence": 0.9},
            "amount": {"value": "do 7.214,28 KM", "quote": "do 7.214,28 KM", "confidence": 0.9},
        },
    }


def test_harvest_creates_open_draft_and_skips_expired(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    result = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    assert len(result["created"]) == 1
    stored = get_catalog_grant(result["created"][0]["id"])
    assert stored["verification_status"] == "pending"
    assert stored["lifecycle_status"] == "draft"
    assert stored["url"].startswith("https://tra.ba/")
    assert is_user_visible_grant(stored) is False
    assert any(item.get("reason") == "deadline_passed" for item in result["skipped"])
    assert queue_counts()["pending"] >= 1


def test_harvest_resumes_remaining_listing(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    first = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    second = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    assert first["listings_used"] == 1
    assert second["listings_used"] == 1
    assert queue_counts()["pending"] == 0


def test_sedia_fixture_creates_only_open_relevant_drafts():
    records = [
        {
            "reference": "HORIZON-TEST-1",
            "summary": "Open Horizon topic",
            "url": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/HORIZON-TEST-1",
            "metadata": {
                "title": ["Horizon open topic for associated countries"],
                "identifier": ["HORIZON-TEST-1"],
                "frameworkProgramme": ["HORIZON"],
                "status": ["OPEN"],
                "deadlineDate": ["2027-06-30T17:00:00Z"],
                "budget": ["1000000"],
            },
        },
        {
            "reference": "HORIZON-TEST-OLD",
            "summary": "Closed deadline",
            "url": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/HORIZON-TEST-OLD",
            "metadata": {
                "title": ["Expired Horizon topic"],
                "identifier": ["HORIZON-TEST-OLD"],
                "frameworkProgramme": ["HORIZON"],
                "status": ["OPEN"],
                "deadlineDate": ["2026-01-01T17:00:00Z"],
            },
        },
        {
            "reference": "OTHER-1",
            "summary": "Unrelated programme",
            "metadata": {
                "title": ["Unrelated"],
                "identifier": ["OTHER-1"],
                "frameworkProgramme": ["TEST-PROGRAMME"],
                "status": ["OPEN"],
                "deadlineDate": ["2027-06-30T17:00:00Z"],
            },
        },
    ]
    drafts = drafts_from_sedia_records(records, today=date(2027, 1, 1))
    assert len(drafts) == 1
    assert drafts[0]["url"].startswith("https://ec.europa.eu/")
    assert drafts[0]["deadline"] == "2027-06-30"
    assert "CC BY 4.0" in drafts[0]["note"]
    assert programme_relevant("43108390") is True
    query = bih_open_forthcoming_query(today=date(2027, 1, 1))
    must = query["bool"]["must"]
    assert {"terms": {"status": ["31094501", "31094502"]}} in must
    assert any("frameworkProgramme" in item.get("terms", {}) for item in must)


def _horizon_record(reference: str, title: str) -> dict:
    return {
        "reference": reference,
        "summary": title,
        "url": f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{reference}",
        "metadata": {
            "title": [title],
            "identifier": [reference],
            "frameworkProgramme": ["43108390"],
            "status": ["31094502"],
            "deadlineDate": ["2027-06-30T17:00:00Z"],
        },
    }


def test_sedia_max_pages_keeps_listing_drafts_and_resumes(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    pages = {
        1: [_horizon_record("HORIZON-PAGE-1", "Clean hydrogen valleys for Western Balkans")],
        2: [_horizon_record("HORIZON-PAGE-2", "Digital Europe cybersecurity scholarships")],
    }

    def fetch(max_pages, today=None):
        start = int(get_harvest_state(SEDIA_CURSOR_KEY) or "1")
        records = []
        page = start
        fetched = 0
        while fetched < max_pages and page in pages:
            records.extend(pages[page])
            page += 1
            fetched += 1
        next_page = page if page in pages or page <= 2 else 1
        if page > 2:
            next_page = 1
        return records, {
            "start_page": start,
            "pages_fetched": fetched,
            "next_page": next_page,
            "termination_reason": "max_pages" if next_page != 1 else "short_page",
        }

    first = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        sedia_fetch=fetch,
        include_sedia=True,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        max_sedia_pages=1,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    assert len(first["created"]) == 2
    assert first["sedia_created"] == 1
    assert first["sedia_progress"]["termination_reason"] == "max_pages"
    assert get_harvest_state(SEDIA_CURSOR_KEY) == "2"

    second = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        sedia_fetch=fetch,
        include_sedia=True,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        max_sedia_pages=1,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    assert second["sedia_created"] == 1
    assert get_harvest_state(SEDIA_CURSOR_KEY) == "1"
    titles = {item["title"] for item in second["created"]}
    assert "Digital Europe cybersecurity scholarships" in titles


def test_sedia_failure_does_not_fail_listing_harvest(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)

    def boom(max_pages, today=None):
        raise RuntimeError("SEDIA pagination reached max_pages before deterministic completion")

    result = run_harvest(
        fetch_page=_fetch,
        extractor=_extract,
        sedia_fetch=boom,
        include_sedia=True,
        max_listings=1,
        max_pages=10,
        max_ai_calls=10,
        delay=0,
        today=date(2027, 1, 1),
        config=_config(),
    )
    assert len(result["created"]) == 1
    assert result["created"][0]["url"].startswith("https://tra.ba/")
    assert result["sedia_created"] == 0
    assert any(str(item.get("reason") or "").startswith("sedia_failed:") for item in result["skipped"])


def test_daily_gate_runs_once_per_day(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    state = tmp_path / "daily.json"
    assert daily_gate_main(["--job", "url-monitor", "--state-file", str(state), "--date", "2027-01-01"]) == 0
    daily_gate_main(["--job", "url-monitor", "--state-file", str(state), "--date", "2027-01-01", "--mark"])
    from infrastructure.scripts import daily_gate

    assert daily_gate._file_ran(state, "url-monitor", "2027-01-01") is True
    mark_job_ran("deadline-reminders", "2027-01-01")
    assert job_already_ran("deadline-reminders", "2027-01-01") is True
