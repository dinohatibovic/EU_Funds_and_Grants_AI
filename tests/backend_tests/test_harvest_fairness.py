"""Harvest rotation, SEDIA upcoming drafts, approve visibility and cache refresh."""

from __future__ import annotations

from datetime import date

from ai_core.ingestion.call_quality import listing_link_is_junk
from ai_core.ingestion.sedia_drafts import drafts_from_sedia_records
from ai_core.rag_pipeline.grant_visibility import is_user_visible_grant
from backend.app.core import config
from backend.app.db.migrate import migrate_catalog
from backend.app.services import ai as ai_services
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.draft_store import insert_draft_call
from backend.app.services.harvest_store import get_queue_item, queue_counts
from backend.app.services.review import approve_call
from infrastructure.scripts.harvest_calls import run_harvest

TODAY = date(2027, 1, 1)


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "fair.db"))
    migrate_catalog()


def _listing_html(prefix: str, count: int) -> str:
    links = []
    for index in range(count):
        links.append(
            f'<a href="/2026/12/{(index % 28) + 1:02d}/javni-poziv-{prefix}-{index}/">'
            f"Javni poziv {prefix} {index}</a>"
        )
    links.append('<a href="/obrasci/obrazac-prijave.pdf">Obrazac za prijavu</a>')
    links.append('<a href="/docs/pravilnik.pdf">Pravilnik o dodjeli</a>')
    links.append('<a href="/2024/01/10/javni-poziv-arhiva/">Javni poziv arhiva 2024</a>')
    links.append('<a href="/odluke/odluka-o-dodjeli/">Odluka o dodjeli sredstava</a>')
    return "<html><body>" + "\n".join(links) + "</body></html>"


def test_listing_filters_skip_forms_rules_archives_and_decisions():
    assert listing_link_is_junk("Obrazac za prijavu", "https://centar.ba/obrazac.pdf", today=TODAY)
    assert listing_link_is_junk("Pravilnik o dodjeli", "https://centar.ba/pravilnik.pdf", today=TODAY)
    assert listing_link_is_junk("Javni poziv arhiva 2024", "https://centar.ba/2024/01/10/javni-poziv-arhiva/", today=TODAY)
    assert listing_link_is_junk("Odluka o dodjeli sredstava", "https://centar.ba/odluka/", today=TODAY)
    assert listing_link_is_junk(
        "Javni poziv za digitalizaciju",
        "https://centar.ba/2026/12/20/javni-poziv-digital/",
        today=TODAY,
    ) is None


def test_harvest_rotates_listings_and_does_not_reprocess_done_calls(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    fetched: list[str] = []

    def fetch(url: str):
        fetched.append(url)
        if url.rstrip("/").endswith("centar-pozivi"):
            return url, _listing_html("centar", 20)
        if url.rstrip("/").endswith("zeda-pozivi"):
            return url, _listing_html("zeda", 3)
        return url, (
            "<html><body><h1>Javni poziv za digitalizaciju</h1>"
            "<p>Rok: 28.02.2027.</p></body></html>"
        )

    def extract(text, url):
        return {
            "source_url": url,
            "fields": {
                "title": {"value": f"Javni poziv {url}", "quote": "Javni poziv", "confidence": 0.9},
                "deadline": {"value": "2027-02-28", "quote": "Rok: 28.02.2027.", "confidence": 0.9},
            },
        }

    config_sites = {
        "sites": [
            {"id": "centar", "name": "Centar", "url": "https://www.centar.ba/centar-pozivi", "domestic": True},
            {"id": "zeda", "name": "ZEDA", "url": "https://zeda.ba/zeda-pozivi", "domestic": True},
        ]
    }
    first = run_harvest(
        fetch_page=fetch,
        extractor=extract,
        max_listings=2,
        max_pages=20,
        max_ai_calls=20,
        delay=0,
        today=TODAY,
        config=config_sites,
    )
    assert first["listings_used"] == 2
    centar_calls = [url for url in fetched if "javni-poziv-centar-" in url]
    zeda_calls = [url for url in fetched if "javni-poziv-zeda-" in url]
    assert 1 <= len(centar_calls) <= 8
    assert len(zeda_calls) == 3
    assert get_queue_item("listing:centar")["status"] == "pending"
    assert get_queue_item("listing:zeda")["status"] == "done"

    fetched.clear()
    second = run_harvest(
        fetch_page=fetch,
        extractor=extract,
        max_listings=2,
        max_pages=20,
        max_ai_calls=20,
        delay=0,
        today=TODAY,
        config=config_sites,
    )
    assert second["listings_used"] >= 1
    repeated = [url for url in fetched if url in centar_calls]
    assert repeated == []
    assert queue_counts()["pending"] >= 1


def _sedia(reference: str, title: str, status: str, **extra):
    metadata = {
        "title": [title],
        "identifier": [reference],
        "frameworkProgramme": ["HORIZON"],
        "status": [status],
        "deadlineDate": ["2027-06-30T17:00:00Z"],
        "callTitle": extra.get("callTitle", ["EIC Accelerator"]),
        "startDate": extra.get("startDate", ["2027-03-01T00:00:00Z"]),
    }
    return {
        "reference": reference,
        "summary": title,
        "url": f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{reference}",
        "metadata": metadata,
    }


def test_sedia_skips_cancelled_and_keeps_forthcoming_upcoming():
    drafts = drafts_from_sedia_records(
        [
            _sedia("OPEN-1", "Open topic", "OPEN"),
            _sedia("SOON-1", "Short proposal", "FORTHCOMING"),
            _sedia("CAN-1", "Cancelled topic", "CANCELLED"),
        ],
        today=TODAY,
    )
    by_url = {item["url"]: item for item in drafts}
    assert len(drafts) == 2
    soon = next(item for item in drafts if item["lifecycle_status"] == "upcoming")
    assert soon["title"] == "EIC Accelerator – Short proposal"
    assert soon["opening_date"] == "2027-03-01"
    assert all("CAN-1" not in item["url"] for item in drafts)
    assert any(item["lifecycle_status"] == "draft" for item in drafts)
    assert by_url


def test_approve_harvested_draft_becomes_public_and_cache_refreshes(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    call_id = insert_draft_call(
        title="Javni poziv za digitalizaciju MMSP",
        url="https://tra.ba/poziv-digital",
        source_url="https://tra.ba/category/javni-pozivi/",
        institution="TRA Tešanj",
        deadline="2027-01-28",
    )
    stored = get_catalog_grant(call_id)
    assert stored["verified_score"] == 0
    assert is_user_visible_grant(stored, today=TODAY) is False

    ai_services.load_grants_cache()
    approve_call(call_id, "admin@example.com", "provjereno")
    approved = get_catalog_grant(call_id)
    assert approved["verification_status"] == "approved"
    assert approved["status"] == "otvoren"
    assert int(approved["verified_score"]) >= 50
    assert approved["url"].startswith("https://")
    assert is_user_visible_grant(approved, today=TODAY) is True

    ai_services._grants_cache = []
    ai_services._grants_cache_stamp = "stale"
    ai_services.ensure_grants_cache()
    visible_ids = {item["id"] for item in ai_services._grants_cache}
    assert call_id in visible_ids


def test_approve_upcoming_draft_stays_upcoming(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    call_id = insert_draft_call(
        title="EIC Accelerator – Short proposal",
        url="https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/EIC-1",
        source_url="https://ec.europa.eu/",
        institution="European Commission Funding & Tenders Portal",
        deadline="2027-06-30",
        lifecycle_status="upcoming",
        opening_date="2027-03-01",
    )
    approve_call(call_id, "admin@example.com")
    stored = get_catalog_grant(call_id)
    assert stored["lifecycle_status"] == "upcoming"
    assert stored["status"] == "u_pripremi"
    assert is_user_visible_grant(stored, today=TODAY) is False
