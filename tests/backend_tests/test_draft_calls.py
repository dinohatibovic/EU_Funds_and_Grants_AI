"""Monitor changes become unpublished drafts; duplicates and caps are enforced."""

from __future__ import annotations

from ai_core.rag_pipeline.grant_visibility import is_user_visible_grant
from backend.app.core import config
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import get_catalog_grant, import_grant_record
from infrastructure.scripts.draft_calls import create_drafts_from_report, main

PAGE = """
<html><body>
<h1>Javni poziv za digitalizaciju MMSP</h1>
<p>Raspisivač: TRA Tešanj. Rok: 28.01.2027. Iznos do 7.214,28 KM.</p>
<p>Pravo prijave imaju MMSP iz Tešnja.</p>
</body></html>
"""


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "drafts.db"))
    migrate_catalog()


def _fetch(url: str):
    return url, PAGE


def _extract(text, url):
    return {
        "source_url": url,
        "fields": {
            "title": {"value": "Javni poziv za digitalizaciju MMSP", "quote": "Javni poziv za digitalizaciju MMSP", "confidence": 0.9},
            "institution": {"value": "TRA Tešanj", "quote": "TRA Tešanj", "confidence": 0.9},
            "deadline": {"value": "2027-01-28", "quote": "Rok: 28.01.2027.", "confidence": 0.9},
            "amount": {"value": "do 7.214,28 KM", "quote": "Iznos do 7.214,28 KM", "confidence": 0.9},
            "beneficiaries": {"value": "MMSP iz Tešnja", "quote": "MMSP iz Tešnja", "confidence": 0.9},
            "sectors": {"value": "", "quote": "", "confidence": 0},
            "region": {"value": "", "quote": "", "confidence": 0},
        },
    }


def test_monitor_change_creates_hidden_draft(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    result = create_drafts_from_report(
        {
            "seeded_this_run": False,
            "new_calls": [
                {
                    "title": "Javni poziv za digitalizaciju MMSP",
                    "url": "https://tra.ba/poziv-digital",
                    "site_url": "https://tra.ba/category/javni-pozivi/",
                    "site_name": "TRA Tešanj",
                }
            ],
        },
        fetch_page=_fetch,
        extractor=_extract,
        delay=0,
    )
    assert len(result["created"]) == 1
    stored = get_catalog_grant(result["created"][0]["id"])
    assert stored["verification_status"] == "pending"
    assert stored["lifecycle_status"] == "draft"
    assert stored["url"] == "https://tra.ba/poziv-digital"
    assert stored["budget"] == "do 7.214,28 KM"
    assert stored["deadline"] == "2027-01-28"
    assert stored["sectors"] == []
    assert stored["regions"] == []
    assert is_user_visible_grant(stored) is False


def test_duplicate_url_or_title_is_skipped(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    import_grant_record(
        {
            "id": "existing_1",
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://tra.ba/poziv-digital",
            "status": "otvoren",
            "verified_score": 90,
        }
    )
    result = create_drafts_from_report(
        {
            "seeded_this_run": False,
            "new_calls": [
                {
                    "title": "Javni poziv za digitalizaciju MMSP",
                    "url": "https://tra.ba/poziv-digital/",
                    "site_url": "https://tra.ba/category/javni-pozivi/",
                }
            ],
        },
        fetch_page=_fetch,
        extractor=_extract,
        delay=0,
    )
    assert result["created"] == []
    assert result["skipped"][0]["reason"] == "duplicate"


def test_page_cap_stops_extra_drafts(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    result = create_drafts_from_report(
        {
            "seeded_this_run": False,
            "new_calls": [
                {"title": "Javni poziv A", "url": "https://tra.ba/a", "site_url": "https://tra.ba/list"},
                {"title": "Javni poziv B", "url": "https://tra.ba/b", "site_url": "https://tra.ba/list"},
            ],
        },
        fetch_page=_fetch,
        extractor=_extract,
        max_pages=1,
        max_ai_calls=1,
        delay=0,
    )
    assert len(result["created"]) == 1
    assert result["skipped"][-1]["reason"] == "capped"


def test_missing_secrets_exit_zero(monkeypatch, tmp_path):
    report = tmp_path / "report.json"
    report.write_text('{"seeded_this_run": true, "new_calls": []}', encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["--report-json", str(report), "--require-secrets"]) == 0
