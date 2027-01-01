"""Ingest monitored calls into pending review. Nothing is auto-published."""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import Any, Callable
from urllib.parse import urlparse

from ai_core.ingestion.classify import classify_extraction, heuristic_classification
from ai_core.ingestion.cost_guard import CostGuard
from ai_core.ingestion.dedup import find_duplicate_call_id
from ai_core.ingestion.extract_text import (
    extract_docx_pages,
    extract_html_pages,
    extract_pdf_pages,
    pages_to_document_text,
)
from ai_core.ingestion.schema import parse_extraction_payload
from ai_core.ingestion.storage import DocumentStorage, content_hash
from backend.app.db.migrate import EMBEDDING_DIMENSIONS
from backend.app.services import ingestion_store

logger = logging.getLogger(__name__)

FetchBytes = Callable[[str], tuple[bytes, str, str]]
Extractor = Callable[[str, str, str], dict[str, Any]]
Embedder = Callable[[str], list[float]]


def _guess_kind(url: str, content_type: str) -> str:
    lowered = f"{url} {content_type}".lower()
    if "pdf" in lowered:
        return "pdf"
    if "word" in lowered or lowered.endswith(".docx") or ".docx" in lowered:
        return "docx"
    return "html"


def _extract_pages(kind: str, payload: bytes, gemini_reader=None):
    if kind == "pdf":
        return extract_pdf_pages(payload, gemini_reader=gemini_reader)
    if kind == "docx":
        return extract_docx_pages(payload)
    return extract_html_pages(payload.decode("utf-8", "replace"))


def default_extractor(title: str, text: str, document_id: str) -> dict[str, Any]:
    classification, call_type = heuristic_classification(title, text)
    quote = (text or title or "nema teksta")[:240]
    fields = {}
    if classification == "funding":
        fields = {
            "title": {
                "value": title,
                "page": 1,
                "quote": title or quote,
                "confidence": 0.55,
                "document_id": document_id,
            },
            "deadline": {
                "value": "NOT_AVAILABLE",
                "page": 1,
                "quote": quote,
                "confidence": 0.2,
                "document_id": document_id,
            },
            "budget": {
                "value": "NOT_AVAILABLE",
                "page": 1,
                "quote": quote,
                "confidence": 0.2,
                "document_id": document_id,
            },
            "eligibility": {
                "value": "NOT_AVAILABLE",
                "page": 1,
                "quote": quote,
                "confidence": 0.2,
                "document_id": document_id,
            },
            "call_type": {
                "value": call_type,
                "page": 1,
                "quote": quote,
                "confidence": 0.5,
                "document_id": document_id,
            },
        }
    return {
        "classification": classification,
        "call_type": call_type,
        "fields": fields,
    }


def _fake_embedding(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values = [0.0] * EMBEDDING_DIMENSIONS
    for index, byte in enumerate(digest):
        values[index] = byte / 255.0
    return values


def ingest_candidate(
    candidate: dict[str, Any],
    *,
    fetch_bytes: FetchBytes,
    extractor: Extractor | None = None,
    embedder: Embedder | None = None,
    storage: DocumentStorage | None = None,
    guard: CostGuard | None = None,
    gemini_reader=None,
) -> dict[str, Any]:
    """Download, extract, cite, dedup and store one call as pending review."""
    guard = guard or CostGuard.from_env()
    storage = storage or DocumentStorage()
    extractor = extractor or default_extractor
    embedder = embedder or _fake_embedding

    url = str(candidate.get("url") or "").strip()
    title = str(candidate.get("title") or url)
    source_url = str(candidate.get("site_url") or url)
    if not url:
        return {"status": "skipped", "reason": "missing_url"}

    estimated_tokens = 2000
    if not guard.allow_document(estimated_tokens):
        return {"status": "capped", "reason": "cost_guard"}

    payload, content_type, filename = fetch_bytes(url)
    kind = _guess_kind(url, content_type)
    pages = _extract_pages(kind, payload, gemini_reader=gemini_reader)
    text = pages_to_document_text(pages)
    document_id = content_hash(payload)[:16]
    stored = storage.save(filename or "document.bin", payload, content_type)

    raw_extraction = extractor(title, text, document_id)
    extraction = classify_extraction(raw_extraction)
    guard.record(docs=1, tokens=estimated_tokens)

    if extraction.classification == "noise":
        return {"status": "noise", "url": url}

    cited_fields = {
        name: field.model_dump()
        for name, field in extraction.fields.items()
    }
    parse_extraction_payload(
        {
            "classification": extraction.classification,
            "call_type": extraction.call_type,
            "fields": cited_fields,
        }
    )

    embedding = embedder(f"{title}\n{text[:4000]}")
    duplicate_id = find_duplicate_call_id(
        embedding,
        ingestion_store.list_call_embeddings(),
    )
    if duplicate_id:
        ingestion_store.attach_source_to_call(duplicate_id, url)
        if source_url and source_url != url:
            ingestion_store.attach_source_to_call(duplicate_id, source_url)
        return {
            "status": "merged",
            "call_id": duplicate_id,
            "url": url,
        }

    call_id = "pending_" + uuid.uuid4().hex[:12]
    ingestion_store.insert_pending_call(
        call_id=call_id,
        title=cited_fields.get("title", {}).get("value") or title,
        url=url,
        source_url=source_url,
        call_type=extraction.call_type,
        fields=cited_fields,
        description=text[:4000],
    )
    ingestion_store.insert_document(
        {
            "id": document_id,
            "call_id": call_id,
            "source_id": urlparse(url).netloc,
            "url": url,
            "filename": filename,
            "content_type": content_type,
            "storage_backend": stored["storage_backend"],
            "storage_path": stored["storage_path"],
            "content_hash": stored["content_hash"],
            "extracted_text": text,
            "page_count": len(pages),
        }
    )
    ingestion_store.insert_extracted_fields(call_id, cited_fields)
    for index, page in enumerate(pages):
        if not page.text.strip():
            continue
        ingestion_store.insert_chunk(
            chunk_id=f"{document_id}_{page.page}_{index}",
            document_id=document_id,
            call_id=call_id,
            page_number=page.page,
            chunk_index=index,
            chunk_text=page.text,
        )

    from ai_core.vector_store.grant_store import GrantVectorStore

    store = GrantVectorStore()
    store.upsert_one(
        call_id,
        text[:4000] or title,
        {
            "grant_id": call_id,
            "title": title,
            "status": "needs_review",
            "verification_status": "pending_review",
            "url": url,
        },
        embedding,
        content_hash=stored["content_hash"],
    )
    return {
        "status": "pending_review",
        "call_id": call_id,
        "url": url,
        "verification_status": "pending_review",
    }


def ingest_monitor_report(
    report: dict[str, Any],
    *,
    fetch_bytes: FetchBytes,
    extractor: Extractor | None = None,
    embedder: Embedder | None = None,
    guard: CostGuard | None = None,
) -> list[dict[str, Any]]:
    guard = guard or CostGuard.from_env()
    results = []
    candidates = list(report.get("new_calls") or []) + list(report.get("changed_calls") or [])
    for candidate in candidates:
        result = ingest_candidate(
            candidate,
            fetch_bytes=fetch_bytes,
            extractor=extractor,
            embedder=embedder,
            guard=guard,
        )
        results.append(result)
        if result.get("status") == "capped":
            break
    return results
