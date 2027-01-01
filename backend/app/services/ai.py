"""
backend/app/services/ai.py — Servisni sloj koji spaja backend sa AI slojem (ai_core).

Drži globalne klijente (embeddings, vector store, Gemini) i grants cache.
Ostali moduli MORAJU pristupati preko modula (services.ai.embedding_client),
ne preko from-importa, jer se klijenti inicijalizuju tek na startupu.
"""

import hashlib
import json
import logging
import time
from typing import Dict, List

from ai_core.rag_pipeline.grant_metadata import (
    build_chroma_metadata,
    build_embedding_text,
)
from backend.app.core import config
from backend.app.services import catalog as catalog_service
from backend.app.services.catalog_order import apply_catalog_display_fields

logger = logging.getLogger("eu_grants_api")

# --- Globalni klijenti (inicijalizuju se u init_ai_clients na startupu) ---
embedding_client = None
chroma_client = None
vector_store = None
genai_client = None

# Cache grantova (učitava se iz kataloga, uz JSON fallback)
_grants_cache: List[Dict] = []
_grants_cache_stamp = ""
_grants_cache_loaded_at = 0.0
GRANTS_CACHE_TTL_SECONDS = 300

_EMBED_BATCH_SIZE = 10  # Gemini ima rate limite — šaljemo u manjim grupama


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalized_catalog_record(grant: Dict) -> Dict:
    """Fill metadata-contract defaults so catalog rows can be embedded."""
    record = dict(grant or {})
    record["id"] = str(record.get("id") or "").strip()
    record["title"] = str(record.get("title") or record["id"] or "Poziv")
    record["description"] = str(record.get("description") or "")
    record["category"] = str(record.get("category") or "")
    record["budget"] = str(record.get("budget") or "")
    record["note"] = str(record.get("note") or "")
    record["url"] = str(record.get("url") or "")
    record["relevance"] = str(record.get("relevance") or "")
    record["status"] = str(record.get("status") or "neprovjereno")
    if record.get("deadline") in ("", None):
        record["deadline"] = None
    try:
        record["verified_score"] = int(record.get("verified_score") or 0)
    except (TypeError, ValueError):
        record["verified_score"] = 0
    try:
        record["source_priority"] = int(record.get("source_priority") or 50)
    except (TypeError, ValueError):
        record["source_priority"] = 50
    if not record.get("regions"):
        record["regions"] = ["BiH"]
    if not record.get("beneficiary_types"):
        record["beneficiary_types"] = ["SME"]
    if record.get("sectors") is None:
        record["sectors"] = []
    return record


def metadata_for_catalog_grant(grant: Dict, content_hash: str = "") -> Dict:
    """Build stored vector metadata from the current catalog record."""
    from ai_core.vector_store.grant_store import metadata_for_grant

    record = _normalized_catalog_record(grant)
    metadata = dict(build_chroma_metadata(record))
    metadata.update(metadata_for_grant(record))
    if content_hash:
        metadata["content_hash"] = content_hash
    return metadata


def refresh_embedding_metadata(
    grant: Dict,
    existing_metadata: Dict | None,
    content_hash: str = "",
) -> Dict:
    """Refresh stored metadata even when the embedding text is unchanged."""
    existing = dict(existing_metadata or {})
    digest = content_hash or str(existing.get("content_hash") or "")
    try:
        return metadata_for_catalog_grant(grant, digest)
    except Exception as exc:
        logger.warning(
            "Puna metadata nije obnovljena za %s (%s) — osvježavam statusna polja.",
            grant.get("id"),
            exc,
        )
        existing["grant_id"] = grant.get("id") or existing.get("grant_id")
        existing["status"] = grant.get("status") or existing.get("status")
        existing["deadline"] = grant.get("deadline") or ""
        existing["url"] = grant.get("url") or existing.get("url")
        if grant.get("verified_score") is not None:
            existing["verified_score"] = grant.get("verified_score")
        existing["verification_status"] = str(grant.get("verification_status") or "")
        existing["lifecycle_status"] = str(grant.get("lifecycle_status") or "")
        if digest:
            existing["content_hash"] = digest
        return existing


def _store_supports_embedding_sync(store) -> bool:
    return (
        store is not None
        and callable(getattr(store, "get", None))
        and callable(getattr(store, "add_documents", None))
    )


def sync_catalog_call_embedding(call_id: str) -> None:
    """Write current catalog metadata, and embed the call when it is missing."""
    store = vector_store or chroma_client
    if not _store_supports_embedding_sync(store):
        return

    grant = catalog_service.get_catalog_grant(call_id)
    if not grant:
        return

    record = _normalized_catalog_record(grant)
    try:
        text = build_embedding_text(record)
        digest = _content_hash(text)
        metadata = refresh_embedding_metadata(record, {}, digest)
    except Exception as exc:
        logger.warning(
            "Embedding poziva %s nije pripremljen (%s).",
            call_id,
            exc,
        )
        return

    try:
        current = store.get(
            ids=[call_id],
            include=["documents", "metadatas", "embeddings"],
        ) or {}
    except Exception as exc:
        logger.warning(
            "Postojeći embedding za %s nije pročitan (%s).",
            call_id,
            exc,
        )
        current = {}

    if not isinstance(current, dict):
        current = {}

    existing_ids = list(current.get("ids") or [])
    embeddings = list(current.get("embeddings") or [])
    documents = list(current.get("documents") or [])
    metadatas = list(current.get("metadatas") or [])
    embedding = embeddings[0] if existing_ids and embeddings else None
    document = documents[0] if documents else text
    existing_metadata = metadatas[0] if metadatas else {}

    if embedding and str((existing_metadata or {}).get("content_hash") or "") == digest:
        document = document or text
    elif embedding_client is not None:
        generated = embedding_client.generate_embeddings([text])
        if not generated:
            logger.warning("Embedding za %s nije generisan.", call_id)
            if not embedding:
                return
        else:
            embedding = generated[0]
            document = text
    elif not embedding:
        return

    try:
        store.add_documents(
            documents=[document],
            metadatas=[metadata],
            ids=[call_id],
            embeddings=[embedding],
        )
    except Exception as exc:
        logger.warning(
            "Embedding metadata za %s nije upisana (%s).",
            call_id,
            exc,
        )


def ensure_grants_cache() -> None:
    """Reload the in-memory catalog when the DB changed or the TTL expired."""
    now = time.monotonic()
    try:
        stamp = catalog_service.catalog_updated_stamp()
    except Exception:
        stamp = _grants_cache_stamp
    stale = (now - _grants_cache_loaded_at) >= GRANTS_CACHE_TTL_SECONDS
    if _grants_cache_loaded_at and stamp == _grants_cache_stamp and not stale:
        return
    load_grants_cache()


def load_grants_cache() -> None:
    """Učitava grantove iz kataloga; JSON ostaje fallback ako je katalog prazan."""
    global _grants_cache, _grants_cache_stamp, _grants_cache_loaded_at
    try:
        catalog_records = catalog_service.list_catalog_grants()
    except Exception as exc:
        logger.warning("Katalog nije dostupan (%s) — koristim data/grants.json.", exc)
        catalog_records = []

    if catalog_records:
        _grants_cache = apply_catalog_display_fields(catalog_records)
        try:
            _grants_cache_stamp = catalog_service.catalog_updated_stamp()
        except Exception:
            _grants_cache_stamp = ""
        _grants_cache_loaded_at = time.monotonic()
        logger.info("✅ Grants cache učitan iz kataloga: %s grantova.", len(_grants_cache))
        return

    if config.GRANTS_FILE.exists():
        with open(config.GRANTS_FILE, "r", encoding="utf-8") as f:
            _grants_cache = apply_catalog_display_fields(json.load(f))
        logger.info("✅ Grants cache učitan iz JSON-a: %s grantova.", len(_grants_cache))
    else:
        _grants_cache = []
        logger.warning("⚠️ data/grants.json nije pronađen — grants cache prazan.")
    _grants_cache_loaded_at = time.monotonic()


def init_ai_clients() -> None:
    """Inicijalizuje Gemini embedding, perzistentni vector store i GenAI klijente."""
    global embedding_client, chroma_client, vector_store, genai_client
    from ai_core.agent.genai_client import GenAIClient
    from ai_core.embeddings.embedding_client import EmbeddingClient
    from ai_core.vector_store.grant_store import GrantVectorStore

    embedding = EmbeddingClient()
    store = GrantVectorStore()
    genai = GenAIClient()
    embedding_client = embedding
    vector_store = store
    chroma_client = store
    genai_client = genai
    logger.info("✅ Klijenti za Gemini AI i perzistentni vector store su spremni.")


async def auto_ingest_grants() -> None:
    """
    Upisuje embeddinge u katalog. Postojeći vektori se ne regenerišu ako se
    tekst poziva nije promijenio — cold start više ne gradi vektore iznova.
    """
    store = vector_store or chroma_client
    if store is None or embedding_client is None:
        logger.warning("⚠️ Vector store ili embedding klijent nije spreman.")
        return

    grants = list(_grants_cache)
    if not grants and config.GRANTS_FILE.exists():
        with open(config.GRANTS_FILE, "r", encoding="utf-8") as f:
            grants = json.load(f)

    if not grants:
        logger.warning("⚠️ Nema grantova za ingestion.")
        return

    from ai_core.vector_store.grant_store import metadata_for_grant

    existing_hashes = {}
    if hasattr(store, "existing_hashes"):
        existing_hashes = store.existing_hashes()

    pending_records = []
    pending_texts = []
    pending_hashes = []
    retained_ids = []
    retained_docs = []
    retained_metas = []
    retained_embeddings = []

    current = store.get(include=["documents", "metadatas", "embeddings"]) if hasattr(store, "get") else {}
    current_by_id = {}
    for call_id, document, metadata, embedding in zip(
        current.get("ids") or [],
        current.get("documents") or [],
        current.get("metadatas") or [],
        current.get("embeddings") or [],
    ):
        current_by_id[call_id] = (document, metadata, embedding)

    for grant in grants:
        text = build_embedding_text(grant)
        digest = _content_hash(text)
        grant_id = grant["id"]
        if existing_hashes.get(grant_id) == digest and grant_id in current_by_id:
            document, metadata, embedding = current_by_id[grant_id]
            retained_ids.append(grant_id)
            retained_docs.append(document)
            retained_metas.append(
                refresh_embedding_metadata(grant, metadata, digest)
            )
            retained_embeddings.append(embedding)
            continue
        pending_records.append(grant)
        pending_texts.append(text)
        pending_hashes.append(digest)

    new_embeddings: list = []
    for i in range(0, len(pending_texts), _EMBED_BATCH_SIZE):
        chunk = pending_texts[i: i + _EMBED_BATCH_SIZE]
        batch_emb = embedding_client.generate_embeddings(chunk)
        if not batch_emb:
            logger.error(
                "❌ Embedding batch %s neuspješan — prekidam ingestion.",
                i // _EMBED_BATCH_SIZE + 1,
            )
            return
        new_embeddings.extend(batch_emb)

    if len(new_embeddings) != len(pending_records):
        logger.error("❌ Broj embeddinga ne odgovara broju novih grantova — prekidam.")
        return

    ids = list(retained_ids)
    documents = list(retained_docs)
    metadatas = list(retained_metas)
    embeddings = list(retained_embeddings)

    for grant, text, digest, embedding in zip(
        pending_records,
        pending_texts,
        pending_hashes,
        new_embeddings,
    ):
        metadata = build_chroma_metadata(grant)
        metadata.update(metadata_for_grant(grant))
        metadata["content_hash"] = digest
        ids.append(grant["id"])
        documents.append(text)
        metadatas.append(metadata)
        embeddings.append(embedding)

    if not ids:
        logger.warning("⚠️ Nema dokumenata za sinhronizaciju.")
        return

    stored_count = store.sync_documents(
        documents=documents,
        metadatas=metadatas,
        ids=ids,
        embeddings=embeddings,
    )
    logger.info(
        "✅ Auto-ingestion završen — %s grantova u vector store (novih embeddinga: %s).",
        stored_count,
        len(pending_records),
    )
