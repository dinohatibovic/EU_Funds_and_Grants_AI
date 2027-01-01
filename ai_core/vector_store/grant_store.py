"""Persistent grant embeddings in PostgreSQL/pgvector or local SQLite.

The store keeps a collection-like surface so search, health and
existing tests can keep using ``collection.count()`` and ``query_hybrid``.
Embeddings survive process restarts, so a Render cold start does not
rebuild the collection from Gemini.
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any

from ai_core.rag_pipeline.grant_metadata import build_chroma_metadata
from ai_core.vector_store.bm25_index import BM25Index, reciprocal_rank_fusion
from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec, q
from backend.app.db.migrate import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

DEFAULT_VECTOR_COLLECTION = "eu_grants"


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_load(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _row_to_dict(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        return dict(row)
    return {key: row[key] for key in row.keys()}


def encode_embedding(values: list[float]) -> str:
    if config.DATABASE_URL:
        return "[" + ",".join(str(float(item)) for item in values) + "]"
    return json.dumps([float(item) for item in values])


def decode_embedding(value: Any) -> list[float]:
    if value is None:
        return []
    if isinstance(value, list):
        return [float(item) for item in value]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        parsed = json.loads(text)
        return [float(item) for item in parsed]
    return []


def _safe_cosine_distance(value) -> float:
    """pgvector cosine distance; NaN/Inf (npr. nulti vektori) tretiraj kao 1."""
    try:
        distance = float(value)
    except (TypeError, ValueError):
        return 1.0
    if math.isnan(distance) or math.isinf(distance):
        return 1.0
    return distance


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return dot / math.sqrt(left_norm * right_norm)


class _CollectionView:
    def __init__(self, store: "GrantVectorStore"):
        self._store = store

    def count(self) -> int:
        return self._store.count()

    def get(self, ids=None, include=None):
        return self._store.get(ids=ids, include=include)

    def query(self, query_embeddings, n_results=5):
        return self._store.query(query_embeddings, n_results=n_results)

    def add(self, documents, metadatas, ids, embeddings):
        return self._store.add_documents(
            documents=documents,
            metadatas=metadatas,
            ids=ids,
            embeddings=embeddings,
        )


class GrantVectorStore:
    """Drop-in retrieval store backed by the catalog database."""

    def __init__(self):
        self.collection = _CollectionView(self)
        self._bm25 = BM25Index()
        self._rebuild_bm25()
        logger.info("Grant vector store ready (%s documents).", self.count())

    def count(self) -> int:
        with db_ctx() as (conn, cursor_factory):
            row = db_exec(
                conn,
                cursor_factory,
                "SELECT COUNT(*) AS n FROM call_embeddings",
            ).fetchone()
        data = _row_to_dict(row)
        return int(data.get("n") or 0)

    def existing_hashes(self) -> dict[str, str]:
        with db_ctx() as (conn, cursor_factory):
            rows = db_exec(
                conn,
                cursor_factory,
                "SELECT call_id, content_hash FROM call_embeddings",
            ).fetchall()
        hashes = {}
        for raw in rows:
            row = _row_to_dict(raw)
            hashes[str(row.get("call_id"))] = str(row.get("content_hash") or "")
        return hashes

    def get(self, ids=None, include=None):
        include = include or ["documents", "metadatas"]
        with db_ctx() as (conn, cursor_factory):
            if "embeddings" in include:
                rows = db_exec(
                    conn,
                    cursor_factory,
                    """
                    SELECT call_id, document_text, metadata, embedding
                    FROM call_embeddings
                    """,
                ).fetchall()
            else:
                rows = db_exec(
                    conn,
                    cursor_factory,
                    """
                    SELECT call_id, document_text, metadata
                    FROM call_embeddings
                    """,
                ).fetchall()
        records = [_row_to_dict(row) for row in rows]
        if ids:
            wanted = set(ids)
            records = [row for row in records if row.get("call_id") in wanted]
            order = {call_id: index for index, call_id in enumerate(ids)}
            records.sort(key=lambda row: order.get(row.get("call_id"), 10**9))

        payload = {"ids": [row.get("call_id") for row in records]}
        if "documents" in include:
            payload["documents"] = [row.get("document_text") or "" for row in records]
        if "metadatas" in include:
            payload["metadatas"] = [
                _json_load(row.get("metadata"), {}) for row in records
            ]
        if "embeddings" in include:
            payload["embeddings"] = [
                decode_embedding(row.get("embedding")) for row in records
            ]
        return payload

    def sync_documents(self, documents, metadatas, ids, embeddings):
        lengths = {len(documents), len(metadatas), len(ids), len(embeddings)}
        if not ids:
            raise ValueError(
                "At least one document is required for synchronization."
            )
        if len(lengths) != 1:
            raise ValueError(
                "Documents, metadatas, ids and embeddings "
                "must have equal lengths."
            )
        if len(set(ids)) != len(ids):
            raise ValueError("Document IDs must be unique.")

        existing_ids = set(self.get().get("ids") or [])
        with db_ctx() as (conn, cursor_factory):
            for call_id, document, metadata, embedding in zip(
                ids, documents, metadatas, embeddings
            ):
                if len(embedding) != EMBEDDING_DIMENSIONS:
                    raise ValueError(
                        f"Embedding for {call_id} must have "
                        f"{EMBEDDING_DIMENSIONS} dimensions."
                    )
                encoded = encode_embedding(list(embedding))
                metadata_json = _json_dump(metadata or {})
                content_hash = str((metadata or {}).get("content_hash") or "")
                if config.DATABASE_URL:
                    db_exec(
                        conn,
                        cursor_factory,
                        q("""
                        INSERT INTO call_embeddings (
                            call_id, embedding, document_text, content_hash, metadata
                        ) VALUES (?, ?::vector, ?, ?, ?::jsonb)
                        ON CONFLICT (call_id) DO UPDATE SET
                            embedding = EXCLUDED.embedding,
                            document_text = EXCLUDED.document_text,
                            content_hash = EXCLUDED.content_hash,
                            metadata = EXCLUDED.metadata,
                            updated_at = CURRENT_TIMESTAMP
                        """),
                        (call_id, encoded, document, content_hash, metadata_json),
                    )
                else:
                    db_exec(
                        conn,
                        cursor_factory,
                        q("""
                        INSERT INTO call_embeddings (
                            call_id, embedding, document_text, content_hash, metadata
                        ) VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT (call_id) DO UPDATE SET
                            embedding = excluded.embedding,
                            document_text = excluded.document_text,
                            content_hash = excluded.content_hash,
                            metadata = excluded.metadata
                        """),
                        (call_id, encoded, document, content_hash, metadata_json),
                    )

            stale_ids = sorted(existing_ids - set(ids))
            for stale_id in stale_ids:
                db_exec(
                    conn,
                    cursor_factory,
                    q("DELETE FROM call_embeddings WHERE call_id = ?"),
                    (stale_id,),
                )

        self._rebuild_bm25()
        return self.count()

    def add_documents(self, documents, metadatas, ids, embeddings):
        """Insert or update the given records without deleting others."""
        lengths = {len(documents), len(metadatas), len(ids), len(embeddings)}
        if not ids:
            raise ValueError(
                "At least one document is required for insertion."
            )
        if len(lengths) != 1:
            raise ValueError(
                "Documents, metadatas, ids and embeddings "
                "must have equal lengths."
            )
        if len(set(ids)) != len(ids):
            raise ValueError("Document IDs must be unique.")

        with db_ctx() as (conn, cursor_factory):
            for call_id, document, metadata, embedding in zip(
                ids, documents, metadatas, embeddings
            ):
                if len(embedding) != EMBEDDING_DIMENSIONS:
                    raise ValueError(
                        f"Embedding for {call_id} must have "
                        f"{EMBEDDING_DIMENSIONS} dimensions."
                    )
                encoded = encode_embedding(list(embedding))
                metadata_json = _json_dump(metadata or {})
                content_hash = str((metadata or {}).get("content_hash") or "")
                if config.DATABASE_URL:
                    db_exec(
                        conn,
                        cursor_factory,
                        q("""
                        INSERT INTO call_embeddings (
                            call_id, embedding, document_text, content_hash, metadata
                        ) VALUES (?, ?::vector, ?, ?, ?::jsonb)
                        ON CONFLICT (call_id) DO UPDATE SET
                            embedding = EXCLUDED.embedding,
                            document_text = EXCLUDED.document_text,
                            content_hash = EXCLUDED.content_hash,
                            metadata = EXCLUDED.metadata,
                            updated_at = CURRENT_TIMESTAMP
                        """),
                        (call_id, encoded, document, content_hash, metadata_json),
                    )
                else:
                    db_exec(
                        conn,
                        cursor_factory,
                        q("""
                        INSERT INTO call_embeddings (
                            call_id, embedding, document_text, content_hash, metadata
                        ) VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT (call_id) DO UPDATE SET
                            embedding = excluded.embedding,
                            document_text = excluded.document_text,
                            content_hash = excluded.content_hash,
                            metadata = excluded.metadata
                        """),
                        (call_id, encoded, document, content_hash, metadata_json),
                    )

        self._rebuild_bm25()
        return True

    def upsert_one(
        self,
        call_id: str,
        document: str,
        metadata: dict,
        embedding: list[float],
        content_hash: str = "",
    ) -> None:
        meta = dict(metadata or {})
        if content_hash:
            meta["content_hash"] = content_hash
        current = self.get()
        ids = list(current.get("ids") or [])
        documents = list(current.get("documents") or [])
        metadatas = list(current.get("metadatas") or [])
        embeddings = [
            decode_embedding(item)
            for item in (self.get(include=["embeddings"]).get("embeddings") or [])
        ]
        if call_id in ids:
            index = ids.index(call_id)
            documents[index] = document
            metadatas[index] = meta
            embeddings[index] = embedding
        else:
            ids.append(call_id)
            documents.append(document)
            metadatas.append(meta)
            embeddings.append(embedding)
        if ids:
            self.sync_documents(documents, metadatas, ids, embeddings)

    def _rebuild_bm25(self) -> None:
        data = self.get(include=["documents"])
        ids = data.get("ids") or []
        docs = data.get("documents") or []
        if ids and docs and len(ids) == len(docs):
            self._bm25.build(ids, docs)
        else:
            self._bm25 = BM25Index()

    def _all_vectors(self) -> list[tuple[str, list[float], str, dict]]:
        data = self.get(include=["documents", "metadatas", "embeddings"])
        rows = []
        for call_id, document, metadata, embedding in zip(
            data.get("ids") or [],
            data.get("documents") or [],
            data.get("metadatas") or [],
            data.get("embeddings") or [],
        ):
            rows.append((call_id, embedding, document, metadata or {}))
        return rows

    def query(self, query_embeddings, n_results=5):
        query_vector = (query_embeddings or [[]])[0]
        limit = max(1, n_results)
        if config.DATABASE_URL:
            return self._query_postgres(query_vector, limit)
        return self._query_sqlite(query_vector, limit)

    def _empty_query_result(self):
        return {
            "ids": [[]],
            "documents": [[]],
            "metadatas": [[]],
            "distances": [[]],
        }

    def _format_query_result(self, scored, limit):
        scored.sort(key=lambda item: item[0], reverse=True)
        top = scored[:limit] if scored else []
        if not top:
            return self._empty_query_result()
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2] for item in top]],
            "metadatas": [[item[3] for item in top]],
            "distances": [[1.0 - item[0] for item in top]],
        }

    def _query_sqlite(self, query_vector, limit):
        scored = []
        for call_id, embedding, document, metadata in self._all_vectors():
            scored.append(
                (
                    cosine_similarity(query_vector, embedding),
                    call_id,
                    document,
                    metadata,
                )
            )
        return self._format_query_result(scored, limit)

    def _query_postgres(self, query_vector, limit):
        unusable_query = (
            not query_vector
            or len(query_vector) != EMBEDDING_DIMENSIONS
            or all(float(value) == 0.0 for value in query_vector)
        )
        with db_ctx() as (conn, cursor_factory):
            if unusable_query:
                rows = db_exec(
                    conn,
                    cursor_factory,
                    q("""
                    SELECT call_id, document_text, metadata
                    FROM call_embeddings
                    """),
                ).fetchall()
                scored = []
                for raw in rows:
                    row = _row_to_dict(raw)
                    scored.append(
                        (
                            0.0,
                            row.get("call_id"),
                            row.get("document_text") or "",
                            _json_load(row.get("metadata"), {}),
                        )
                    )
                return self._format_query_result(scored, limit)

            encoded = encode_embedding(list(query_vector))
            rows = db_exec(
                conn,
                cursor_factory,
                q("""
                SELECT call_id, document_text, metadata,
                       (embedding <=> ?::vector) AS distance
                FROM call_embeddings
                ORDER BY distance
                """),
                (encoded,),
            ).fetchall()

        ranked = []
        for raw in rows:
            row = _row_to_dict(raw)
            distance = _safe_cosine_distance(row.get("distance"))
            ranked.append(
                (
                    distance,
                    row.get("call_id"),
                    row.get("document_text") or "",
                    _json_load(row.get("metadata"), {}),
                )
            )
        ranked.sort(key=lambda item: item[0])
        top = ranked[:limit] if ranked else []
        if not top:
            return self._empty_query_result()
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2] for item in top]],
            "metadatas": [[item[3] for item in top]],
            "distances": [[item[0] for item in top]],
        }

    def query_hybrid(
        self,
        query_text: str,
        query_embeddings,
        n_results: int = 5,
        *,
        candidate_n: int | None = None,
        rrf_k: int = 60,
        vector_weight: float = 1.0,
        bm25_weight: float = 1.0,
    ):
        doc_count = self.count()
        if doc_count == 0:
            return {
                "ids": [[]],
                "documents": [[]],
                "metadatas": [[]],
                "distances": [[]],
            }

        n_results = max(1, min(n_results, doc_count))
        pool = candidate_n or min(max(n_results * 3, n_results), doc_count)
        pool = max(1, min(pool, doc_count))

        vector_hits = self.query(query_embeddings, n_results=pool)
        vec_ids = list((vector_hits or {}).get("ids", [[]])[0] or [])

        if getattr(self, "_bm25", None) is None or self._bm25.n_docs == 0:
            self._rebuild_bm25()

        bm25_hits = self._bm25.top_n(query_text or "", pool)
        bm25_ids = [doc_id for doc_id, _ in bm25_hits]
        fused = reciprocal_rank_fusion(
            [vec_ids, bm25_ids],
            k=rrf_k,
            weights=[vector_weight, bm25_weight],
        )
        top_ids = [doc_id for doc_id, _ in fused[:n_results]]
        fetched = self.get(ids=top_ids, include=["documents", "metadatas"])
        by_id = {
            call_id: (document, metadata)
            for call_id, document, metadata in zip(
                fetched.get("ids") or [],
                fetched.get("documents") or [],
                fetched.get("metadatas") or [],
            )
        }
        ordered_ids, ordered_docs, ordered_metas, ordered_dists = [], [], [], []
        rrf_scores = {doc_id: score for doc_id, score in fused}
        for doc_id in top_ids:
            if doc_id not in by_id:
                continue
            document, metadata = by_id[doc_id]
            ordered_ids.append(doc_id)
            ordered_docs.append(document)
            ordered_metas.append(metadata)
            ordered_dists.append(1.0 / (rrf_scores.get(doc_id, 1e-9)))

        return {
            "ids": [ordered_ids],
            "documents": [ordered_docs],
            "metadatas": [ordered_metas],
            "distances": [ordered_dists],
        }


def metadata_for_grant(record: dict) -> dict:
    metadata = build_chroma_metadata(record)
    metadata["last_checked_at"] = str(record.get("last_checked_at") or "")
    metadata["verification_status"] = str(record.get("verification_status") or "")
    metadata["lifecycle_status"] = str(record.get("lifecycle_status") or "")
    metadata["call_type"] = str(record.get("call_type") or "grant")
    return metadata
