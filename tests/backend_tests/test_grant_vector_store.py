"""Persistent vector store works on the local SQLite fake."""

from __future__ import annotations

from backend.app.core import config
from backend.app.db.migrate import EMBEDDING_DIMENSIONS, migrate_catalog
from ai_core.vector_store.grant_store import GrantVectorStore, cosine_similarity


def _vector(seed: float) -> list[float]:
    values = [0.0] * EMBEDDING_DIMENSIONS
    values[0] = seed
    values[1] = 1.0 - seed
    return values


def test_sqlite_vector_store_roundtrip_and_search(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "vectors.db"))
    migrate_catalog()

    store = GrantVectorStore()
    store.sync_documents(
        documents=["digitalizacija MSP Tešanj", "poljoprivreda ruralni razvoj"],
        metadatas=[
            {"grant_id": "g1", "title": "Digital", "status": "otvoren"},
            {"grant_id": "g2", "title": "Agri", "status": "otvoren"},
        ],
        ids=["g1", "g2"],
        embeddings=[_vector(0.9), _vector(0.1)],
    )

    assert store.collection.count() == 2
    restarted = GrantVectorStore()
    assert restarted.collection.count() == 2

    results = restarted.query([_vector(0.95)], n_results=1)
    assert results["ids"][0][0] == "g1"

    hybrid = restarted.query_hybrid(
        "digitalizacija Tešanj",
        [_vector(0.95)],
        n_results=2,
    )
    assert "g1" in hybrid["ids"][0]


def test_cosine_similarity_identical_vectors():
    vector = _vector(0.4)
    assert cosine_similarity(vector, vector) > 0.99
