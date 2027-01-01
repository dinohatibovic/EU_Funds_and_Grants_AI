"""Harvest keeps only real open funding calls and can dry-run junk cleanup."""

from __future__ import annotations

from datetime import date

from ai_core.ingestion.call_quality import listing_link_is_junk, pending_draft_is_junk
from backend.app.core import config
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.draft_store import insert_draft_call
from backend.app.services.review import list_pending_calls
from infrastructure.scripts.harvest_calls import run_harvest
from infrastructure.scripts.reject_junk_drafts import find_junk_drafts, main as cleanup_main

TODAY = date(2027, 1, 1)
JUNK_LINKS = (
    ("Javne rasprave", "https://mg-zzh.com/javne-rasprave/"),
    ("Javne nabavke", "https://mg-zzh.com/javne-nabavke/"),
    ("Pomoćnici ministra", "https://mg-zzh.com/pomocnici-ministra/"),
    ("Djelokrug Ministarstva", "https://mg-zzh.com/djelokrug-ministarstva/"),
    ("Sektor prometa i veza", "https://mg-zzh.com/sektor-prometa-i-veza/"),
    ("Uncategorized", "https://mg-zzh.com/category/uncategorized/"),
    ("Sljedeća »", "https://mg-zzh.com/category/aktualnosti/javni-natjecaji/page/2/"),
    ("3", "https://mg-zzh.com/category/aktualnosti/javni-natjecaji/page/3/"),
    ("10", "https://mg-zzh.com/category/aktualnosti/javni-natjecaji/page/10/"),
    ("O Ministarstvu", "https://mptk.gov.ba/o-ministarstvu"),
    (
        "Javni poziv za dodjelu ribolovnog prava",
        "https://example.gov.ba/2026/12/01/javni-poziv-ribolovno-pravo/",
    ),
    (
        "Javni poziv za izbor članova Nadzornog odbora",
        "https://example.gov.ba/2026/11/01/javni-poziv-nadzorni-odbor/",
    ),
    (
        "Odluka o utrošku sredstava",
        "https://example.gov.ba/odluka-o-utrosku/",
    ),
    (
        "Javni poziv za MSP",
        "https://mg-zzh.com/2025/07/10/javni-poziv-za-msp/",
    ),
)
REAL_TITLE = "Javni poziv za dodjelu poticaja za digitalizaciju obrta"
REAL_URL = "https://mg-zzh.com/javni-poziv-digitalizacija-obrta-2027/"
LISTING_HTML = """
<html><body>
<a href="/javne-rasprave/">Javne rasprave</a>
<a href="/javne-nabavke/">Javne nabavke</a>
<a href="/pomocnici-ministra/">Pomoćnici ministra</a>
<a href="/djelokrug-ministarstva/">Djelokrug Ministarstva</a>
<a href="/sektor-prometa-i-veza/">Sektor prometa i veza</a>
<a href="/category/uncategorized/">Uncategorized</a>
<a href="/category/aktualnosti/javni-natjecaji/page/2/">Sljedeća »</a>
<a href="/category/aktualnosti/javni-natjecaji/page/3/">3</a>
<a href="/category/aktualnosti/javni-natjecaji/page/10/">10</a>
<a href="https://mptk.gov.ba/o-ministarstvu">O Ministarstvu</a>
<a href="/2025/07/10/javni-poziv-za-msp/">Javni poziv za MSP</a>
<a href="/javni-poziv-digitalizacija-obrta-2027/">Javni poziv za dodjelu poticaja za digitalizaciju obrta</a>
</body></html>
"""
REAL_HTML = """
<html><body>
<h1>Javni poziv za dodjelu poticaja za digitalizaciju obrta</h1>
<p>Rok za prijave: 28.02.2027. Iznos do 5.000 KM. Pravo prijave imaju obrti.</p>
</body></html>
"""


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "quality.db"))
    migrate_catalog()


def test_reported_junk_links_are_rejected():
    for title, url in JUNK_LINKS:
        assert listing_link_is_junk(title, url, today=TODAY), title
    assert listing_link_is_junk(REAL_TITLE, REAL_URL, today=TODAY) is None


def test_harvest_creates_only_real_open_call(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)

    def fetch(url: str):
        if "javni-natjecaji" in url and "page/" not in url and url.rstrip("/").endswith("javni-natjecaji"):
            return url, LISTING_HTML
        if "digitalizacija-obrta" in url:
            return url, REAL_HTML
        return url, f"<html><body><h1>{url}</h1></body></html>"

    def extract(text, url):
        if "digitalizacija-obrta" in url:
            return {
                "source_url": url,
                "fields": {
                    "title": {"value": REAL_TITLE, "quote": REAL_TITLE, "confidence": 0.95},
                    "deadline": {"value": "2027-02-28", "quote": "Rok za prijave: 28.02.2027.", "confidence": 0.93},
                    "amount": {"value": "do 5.000 KM", "quote": "do 5.000 KM", "confidence": 0.9},
                },
            }
        return {"source_url": url, "fields": {}}

    result = run_harvest(
        fetch_page=fetch,
        extractor=extract,
        max_listings=1,
        max_pages=20,
        max_ai_calls=20,
        delay=0,
        today=TODAY,
        config={
            "sites": [
                {
                    "id": "mg_zzh",
                    "name": "Ministarstvo gospodarstva ŽZH",
                    "url": "https://mg-zzh.com/category/aktualnosti/javni-natjecaji/",
                    "domestic": True,
                }
            ]
        },
    )
    assert len(result["created"]) == 1
    stored = get_catalog_grant(result["created"][0]["id"])
    assert stored["title"] == REAL_TITLE
    assert stored["deadline"] == "2027-02-28"
    assert stored["url"].rstrip("/") == REAL_URL.rstrip("/")
    created_titles = {item["title"] for item in result["created"]}
    assert "Javne rasprave" not in created_titles
    assert all(item.get("reason") != "created" for item in result["skipped"])


def test_cleanup_dry_run_lists_junk_without_rejecting(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    junk_id = insert_draft_call(
        title="Javne nabavke",
        url="https://mg-zzh.com/javne-nabavke/",
        source_url="https://mg-zzh.com/category/aktualnosti/javni-natjecaji/",
        deadline="",
        description="Navigacija ministarstva",
    )
    real_id = insert_draft_call(
        title=REAL_TITLE,
        url=REAL_URL,
        source_url="https://mptk.gov.ba/konkursi-i-javni-pozivi",
        deadline="2027-02-28",
        description="Javni poziv za dodjelu poticaja. Rok 28.02.2027.",
    )
    junk = find_junk_drafts(today=TODAY)
    assert {item["id"] for item in junk} == {junk_id}
    assert cleanup_main([]) == 0
    pending_ids = {call["id"] for call in list_pending_calls()}
    assert junk_id in pending_ids
    assert real_id in pending_ids
    assert pending_draft_is_junk(get_catalog_grant(real_id), today=TODAY) is None


def test_cleanup_apply_rejects_only_junk(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    junk_id = insert_draft_call(
        title="O Ministarstvu",
        url="https://mptk.gov.ba/o-ministarstvu",
        source_url="https://mptk.gov.ba/konkursi-i-javni-pozivi",
        deadline="",
        description="O Ministarstvu",
    )
    real_id = insert_draft_call(
        title=REAL_TITLE,
        url=REAL_URL,
        source_url="https://mptk.gov.ba/konkursi-i-javni-pozivi",
        deadline="2027-02-28",
        description="Javni poziv za dodjelu poticaja. Rok 28.02.2027.",
    )
    assert cleanup_main(["--apply"]) == 0
    pending_ids = {call["id"] for call in list_pending_calls()}
    assert junk_id not in pending_ids
    assert real_id in pending_ids
