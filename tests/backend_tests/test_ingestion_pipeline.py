"""Pending-review ingestion, citation enforcement, dedup and cost guards."""

from __future__ import annotations

from ai_core.ingestion.cost_guard import CostGuard
from ai_core.ingestion.pipeline import ingest_candidate
from ai_core.rag_pipeline.grant_visibility import is_user_visible_grant
from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec
from backend.app.db.migrate import EMBEDDING_DIMENSIONS, migrate_catalog
from backend.app.services.catalog import get_catalog_grant
from backend.app.services.ingestion_store import list_approved_chunks


HTML = """
<html><body>
<h1>Javni poziv za digitalizaciju MMSP</h1>
<p>Rok: 28.01.2027. Iznos do 7.214,28 KM. Pravo prijave imaju MMSP iz Tešnja.</p>
</body></html>
""".encode("utf-8")


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "ingest.db"))
    monkeypatch.setenv("DOCUMENT_STORE_PATH", str(tmp_path / "docs"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    migrate_catalog()


def _fetch(_url: str):
    return HTML, "text/html", "poziv.html"


def _cited_extractor(title, text, document_id):
    quote = "Rok: 28.01.2027. Iznos do 7.214,28 KM."
    return {
        "classification": "funding",
        "call_type": "grant",
        "fields": {
            "title": {
                "value": title,
                "page": 1,
                "quote": title,
                "confidence": 0.9,
                "document_id": document_id,
            },
            "deadline": {
                "value": "2027-01-28",
                "page": 1,
                "quote": quote,
                "confidence": 0.9,
                "document_id": document_id,
            },
            "budget": {
                "value": "7.214,28 KM",
                "page": 1,
                "quote": quote,
                "confidence": 0.88,
                "document_id": document_id,
            },
            "eligibility": {
                "value": "MMSP iz Tešnja",
                "page": 1,
                "quote": "Pravo prijave imaju MMSP iz Tešnja.",
                "confidence": 0.86,
                "document_id": document_id,
            },
            "call_type": {
                "value": "grant",
                "page": 1,
                "quote": "Javni poziv",
                "confidence": 0.8,
                "document_id": document_id,
            },
        },
    }


def _embed(_text: str) -> list[float]:
    values = [0.0] * EMBEDDING_DIMENSIONS
    values[0] = 1.0
    return values


def test_ingested_call_lands_as_pending_review(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    result = ingest_candidate(
        {
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://tra.ba/poziv-digital",
            "site_url": "https://tra.ba/category/javni-pozivi/",
        },
        fetch_bytes=_fetch,
        extractor=_cited_extractor,
        embedder=_embed,
        guard=CostGuard(max_docs=5, max_tokens=10000),
    )
    assert result["status"] == "pending_review"
    stored = get_catalog_grant(result["call_id"])
    assert stored["verification_status"] == "pending_review"
    assert stored["status"] == "needs_review"
    assert is_user_visible_grant(stored) is False
    assert list_approved_chunks(result["call_id"]) == []

    with db_ctx() as (conn, cursor_factory):
        fields = db_exec(
            conn,
            cursor_factory,
            "SELECT field_name, quoted_text, page_number, confidence FROM extracted_fields",
        ).fetchall()
    assert len(fields) == 5
    assert all(row["quoted_text"] and row["page_number"] and row["confidence"] is not None for row in fields)


def test_duplicate_publication_merges_sources(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    first = ingest_candidate(
        {
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://tra.ba/poziv-digital",
            "site_url": "https://tra.ba/category/javni-pozivi/",
        },
        fetch_bytes=_fetch,
        extractor=_cited_extractor,
        embedder=_embed,
        guard=CostGuard(max_docs=5, max_tokens=10000),
    )
    second = ingest_candidate(
        {
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://zeda.ba/poziv-digital",
            "site_url": "https://zeda.ba/javni-pozivi/",
        },
        fetch_bytes=_fetch,
        extractor=_cited_extractor,
        embedder=_embed,
        guard=CostGuard(max_docs=5, max_tokens=10000),
    )
    assert first["status"] == "pending_review"
    assert second["status"] == "merged"
    assert second["call_id"] == first["call_id"]

    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT source_url FROM call_sources WHERE call_id = ?",
            (first["call_id"],),
        ).fetchall()
    urls = {row["source_url"] for row in rows}
    assert "https://tra.ba/poziv-digital" in urls
    assert "https://zeda.ba/poziv-digital" in urls


def test_cost_guard_stops_after_doc_cap(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    guard = CostGuard(max_docs=1, max_tokens=10000)
    first = ingest_candidate(
        {
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://tra.ba/poziv-a",
        },
        fetch_bytes=_fetch,
        extractor=_cited_extractor,
        embedder=_embed,
        guard=guard,
    )
    second = ingest_candidate(
        {
            "title": "Javni poziv za digitalizaciju MMSP",
            "url": "https://tra.ba/poziv-b",
        },
        fetch_bytes=_fetch,
        extractor=_cited_extractor,
        embedder=_embed,
        guard=guard,
    )
    assert first["status"] == "pending_review"
    assert second["status"] == "capped"


def test_uncited_extractor_payload_is_rejected(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)

    def bad_extractor(title, text, document_id):
        payload = _cited_extractor(title, text, document_id)
        payload["fields"]["budget"]["quote"] = ""
        return payload

    try:
        ingest_candidate(
            {
                "title": "Javni poziv za digitalizaciju MMSP",
                "url": "https://tra.ba/poziv-bad",
            },
            fetch_bytes=_fetch,
            extractor=bad_extractor,
            embedder=_embed,
            guard=CostGuard(max_docs=5, max_tokens=10000),
        )
        raise AssertionError("uncited field must be rejected")
    except ValueError as exc:
        assert "missing quote" in str(exc)
