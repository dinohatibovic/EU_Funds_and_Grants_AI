"""
backend/app/services/ai.py — Servisni sloj koji spaja backend sa AI slojem (ai_core).

Drži globalne klijente (embeddings, vector store, Gemini) i grants cache.
Ostali moduli MORAJU pristupati preko modula (services.ai.embedding_client),
ne preko from-importa, jer se klijenti inicijalizuju tek na startupu.
"""

import hashlib
import json
import logging
from typing import Dict, List

from ai_core.rag_pipeline.grant_metadata import (
    build_chroma_metadata,
    build_embedding_text,
)
from backend.app.core import config
from backend.app.services import catalog as catalog_service

logger = logging.getLogger("eu_grants_api")

# --- Globalni klijenti (inicijalizuju se u init_ai_clients na startupu) ---
embedding_client = None
chroma_client = None
vector_store = None
genai_client = None

# Cache grantova (učitava se iz kataloga, uz JSON fallback)
_grants_cache: List[Dict] = []

_EMBED_BATCH_SIZE = 10  # Gemini ima rate limite — šaljemo u manjim grupama


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_grants_cache() -> None:
    """Učitava grantove iz kataloga; JSON ostaje fallback ako je katalog prazan."""
    global _grants_cache
    try:
        catalog_records = catalog_service.list_catalog_grants()
    except Exception as exc:
        logger.warning("Katalog nije dostupan (%s) — koristim data/grants.json.", exc)
        catalog_records = []

    if catalog_records:
        _grants_cache = catalog_records
        logger.info("✅ Grants cache učitan iz kataloga: %s grantova.", len(_grants_cache))
        return

    if config.GRANTS_FILE.exists():
        with open(config.GRANTS_FILE, "r", encoding="utf-8") as f:
            _grants_cache = json.load(f)
        logger.info("✅ Grants cache učitan iz JSON-a: %s grantova.", len(_grants_cache))
    else:
        _grants_cache = []
        logger.warning("⚠️ data/grants.json nije pronađen — grants cache prazan.")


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
    tekst poziva nije promijenio — cold start više ne gradi ChromaDB iznova.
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
            retained_metas.append(metadata)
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
