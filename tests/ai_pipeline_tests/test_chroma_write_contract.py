import pytest

from ai_core.vector_store.grant_store import GrantVectorStore
from backend.app.core import config
from backend.app.db.migrate import EMBEDDING_DIMENSIONS, migrate_catalog


def _vector(seed: float) -> list[float]:
    values = [0.0] * EMBEDDING_DIMENSIONS
    values[0] = seed
    values[1] = 1.0 - seed
    return values


def _store(monkeypatch, tmp_path) -> GrantVectorStore:
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "vectors.db"))
    migrate_catalog()
    return GrantVectorStore()


def _batch():
    return {
        "documents": ["grant one", "grant two"],
        "metadatas": [
            {"status": "verified"},
            {"status": "rolling"},
        ],
        "ids": ["grant-1", "grant-2"],
        "embeddings": [
            _vector(0.1),
            _vector(0.2),
        ],
    }


def test_sync_documents_upserts_complete_batch(monkeypatch, tmp_path):
    store = _store(monkeypatch, tmp_path)
    batch = _batch()

    result = store.sync_documents(**batch)

    stored = store.get()
    assert result == 2
    assert stored["ids"] == ["grant-1", "grant-2"]
    assert stored["documents"] == batch["documents"]


def test_sync_documents_deletes_only_stale_ids(monkeypatch, tmp_path):
    store = _store(monkeypatch, tmp_path)
    store.sync_documents(
        documents=["grant one", "grant two", "grant old"],
        metadatas=[
            {"status": "verified"},
            {"status": "rolling"},
            {"status": "closed"},
        ],
        ids=["grant-1", "grant-2", "grant-old"],
        embeddings=[_vector(0.1), _vector(0.2), _vector(0.3)],
    )

    result = store.sync_documents(**_batch())

    stored_ids = set(store.get()["ids"])
    assert result == 2
    assert stored_ids == {"grant-1", "grant-2"}
    assert "grant-old" not in stored_ids


def test_upsert_failure_does_not_delete_existing_records(
    monkeypatch,
    tmp_path,
):
    store = _store(monkeypatch, tmp_path)
    store.sync_documents(
        documents=["grant old"],
        metadatas=[{"status": "closed"}],
        ids=["grant-old"],
        embeddings=[_vector(0.3)],
    )

    from ai_core.vector_store import grant_store as grant_store_module

    original_db_exec = grant_store_module.db_exec

    def failing_insert(conn, cursor_factory, sql, params=None):
        if "INSERT INTO call_embeddings" in sql:
            raise RuntimeError("upsert failed")
        if params is None:
            return original_db_exec(conn, cursor_factory, sql)
        return original_db_exec(conn, cursor_factory, sql, params)

    monkeypatch.setattr(grant_store_module, "db_exec", failing_insert)

    with pytest.raises(RuntimeError, match="upsert failed"):
        store.sync_documents(**_batch())

    stored_ids = set(store.get()["ids"])
    assert stored_ids == {"grant-old"}


@pytest.mark.parametrize(
    "changes, message",
    [
        (
            {"documents": []},
            "equal lengths",
        ),
        (
            {"ids": []},
            "At least one document",
        ),
        (
            {"ids": ["grant-1", "grant-1"]},
            "unique",
        ),
    ],
)
def test_sync_documents_validates_before_writing(
    monkeypatch,
    tmp_path,
    changes,
    message,
):
    store = _store(monkeypatch, tmp_path)
    batch = _batch()
    batch.update(changes)

    with pytest.raises(ValueError, match=message):
        store.sync_documents(**batch)

    assert store.collection.count() == 0
