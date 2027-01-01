"""PostgreSQL cosine SQL path and SQLite retrieval parity."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock

from ai_core.vector_store.grant_store import GrantVectorStore, cosine_similarity
from backend.app.core import config
from backend.app.db.migrate import EMBEDDING_DIMENSIONS, migrate_catalog


def _vector(seed: float) -> list[float]:
    values = [0.0] * EMBEDDING_DIMENSIONS
    values[0] = seed
    values[1] = 1.0 - seed
    return values


def _store_without_init() -> GrantVectorStore:
    store = GrantVectorStore.__new__(GrantVectorStore)
    return store


def test_postgres_query_uses_static_cosine_sql(monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://example")
    captured = {}

    def fake_db_exec(conn, cursor_factory, sql, params=()):
        captured["sql"] = sql
        captured["params"] = params
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            {
                "call_id": "g1",
                "document_text": "digitalizacija",
                "metadata": {"grant_id": "g1"},
                "distance": 0.05,
            },
            {
                "call_id": "g2",
                "document_text": "poljoprivreda",
                "metadata": {"grant_id": "g2"},
                "distance": 0.40,
            },
        ]
        return cursor

    @contextmanager
    def fake_db_ctx():
        yield object(), object()

    monkeypatch.setattr(
        "ai_core.vector_store.grant_store.db_ctx",
        fake_db_ctx,
    )
    monkeypatch.setattr(
        "ai_core.vector_store.grant_store.db_exec",
        fake_db_exec,
    )

    query_vector = _vector(0.9)
    result = _store_without_init().query([query_vector], n_results=10)

    sql = " ".join(captured["sql"].split())
    assert "embedding <=> %s::vector" in sql
    assert "ORDER BY distance" in sql
    assert "LIMIT" not in sql
    assert captured["params"][0].startswith("[")
    assert result["ids"] == [["g1", "g2"]]
    assert result["documents"] == [["digitalizacija", "poljoprivreda"]]
    assert result["distances"][0][0] == 0.05
    assert result["distances"][0][1] == 0.40


def test_postgres_nan_distance_becomes_zero_similarity(monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://example")

    def fake_db_exec(conn, cursor_factory, sql, params=()):
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            {
                "call_id": "zero",
                "document_text": "nulti vektor",
                "metadata": {},
                "distance": float("nan"),
            }
        ]
        return cursor

    @contextmanager
    def fake_db_ctx():
        yield object(), object()

    monkeypatch.setattr(
        "ai_core.vector_store.grant_store.db_ctx",
        fake_db_ctx,
    )
    monkeypatch.setattr(
        "ai_core.vector_store.grant_store.db_exec",
        fake_db_exec,
    )

    result = _store_without_init().query([_vector(0.3)], n_results=1)
    assert result["ids"] == [["zero"]]
    assert result["distances"] == [[1.0]]


def test_sqlite_query_matches_python_cosine(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "parity.db"))
    migrate_catalog()

    store = GrantVectorStore()
    first = _vector(0.9)
    second = _vector(0.1)
    query_vector = _vector(0.95)
    store.sync_documents(
        documents=["digitalizacija", "poljoprivreda"],
        metadatas=[{"grant_id": "g1"}, {"grant_id": "g2"}],
        ids=["g1", "g2"],
        embeddings=[first, second],
    )

    result = store.query([query_vector], n_results=2)
    expected = sorted(
        [
            (cosine_similarity(query_vector, first), "g1"),
            (cosine_similarity(query_vector, second), "g2"),
        ],
        reverse=True,
    )

    assert result["ids"][0] == [item[1] for item in expected]
    assert result["distances"][0][0] == 1.0 - expected[0][0]


def test_get_skips_embedding_column_when_not_requested(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "get.db"))
    migrate_catalog()

    store = GrantVectorStore()
    store.sync_documents(
        documents=["opis"],
        metadatas=[{"grant_id": "g1"}],
        ids=["g1"],
        embeddings=[_vector(0.5)],
    )

    captured = []
    original = __import__(
        "ai_core.vector_store.grant_store",
        fromlist=["db_exec"],
    ).db_exec

    def tracking_exec(conn, cursor_factory, sql, params=()):
        captured.append(sql)
        return original(conn, cursor_factory, sql, params)

    monkeypatch.setattr(
        "ai_core.vector_store.grant_store.db_exec",
        tracking_exec,
    )

    payload = store.get(include=["documents", "metadatas"])
    assert "embeddings" not in payload
    select_statements = [
        sql for sql in captured if "FROM call_embeddings" in sql
    ]
    assert select_statements
    assert all(
        "embedding" not in sql.lower().split("from call_embeddings")[0]
        for sql in select_statements
    )

    with_embeddings = store.get(include=["embeddings"])
    assert with_embeddings["embeddings"][0][0] == 0.5
