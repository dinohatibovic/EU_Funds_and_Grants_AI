"""Search and AI answers follow the live catalog after review and auto-close."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from fastapi.testclient import TestClient

from ai_core.vector_store.grant_store import GrantVectorStore
from backend.app.api.schemas import AIAnswerRequest
from backend.app.api.search import _execute_ai_answer
from backend.app.core import config, rate_limit
from backend.app.core.database import db_ctx, db_exec, init_user_db, q
from backend.app.core.security import create_jwt
from backend.app.db.migrate import EMBEDDING_DIMENSIONS, migrate_catalog
from backend.app.services import ai as ai_services
from backend.app.services.catalog import (
    auto_close_expired_calls,
    get_catalog_grant,
    import_grant_record,
)
from backend.app.services.ingestion_store import insert_pending_call

CALL_ID = "pending_visibility_1"
CALL_TITLE = "JedinstveniPozivVidljivostXYZ"
CALL_QUERY = "JedinstveniPozivVidljivostXYZ digitalizacija"


class _FakeEmbeddingClient:
    def generate_embeddings(self, texts):
        vectors = []
        for index, _text in enumerate(texts):
            vector = [0.0] * EMBEDDING_DIMENSIONS
            vector[0] = 1.0
            vector[1] = float(index + 1) / 100.0
            vectors.append(vector)
        return vectors


class _FakeGenAI:
    def __init__(self):
        self.prompt = ""
        self.calls = 0

    def generate(self, prompt, system_prompt=None):
        self.calls += 1
        self.prompt = prompt
        self.system_prompt = system_prompt
        return f"{CALL_TITLE} je otvoren. Izvor: https://tra.ba/poziv-vidljivost"


def _vector():
    values = [0.0] * EMBEDDING_DIMENSIONS
    values[0] = 1.0
    return values


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "visibility.db"))
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module

    client = TestClient(app_module.app)
    store = GrantVectorStore()
    genai = _FakeGenAI()
    monkeypatch.setattr(ai_services, "embedding_client", _FakeEmbeddingClient())
    monkeypatch.setattr(ai_services, "vector_store", store)
    monkeypatch.setattr(ai_services, "chroma_client", store)
    monkeypatch.setattr(ai_services, "genai_client", genai)
    return client, store, genai


def _pending_call():
    insert_pending_call(
        call_id=CALL_ID,
        title=CALL_TITLE,
        url="https://tra.ba/poziv-vidljivost",
        source_url="https://tra.ba/category/javni-pozivi/",
        call_type="grant",
        fields={
            "deadline": {"value": (date.today() + timedelta(days=14)).isoformat()},
            "budget": {"value": "7.214,28 KM"},
        },
        description="Otvoreni lokalni poziv za digitalizaciju MMSP.",
    )


def _auth_headers():
    return {"Authorization": f"Bearer {create_jwt('korisnik@example.com')}"}


def _admin_headers():
    return {"Authorization": f"Bearer {create_jwt('admin@example.com')}"}


def _search_ids(client):
    response = client.post(
        "/search",
        headers=_auth_headers(),
        json={"query": CALL_QUERY, "n_results": 5},
    )
    assert response.status_code == 200
    metadatas = response.json()["metadatas"][0]
    return [item.get("grant_id") for item in metadatas]


def _stored_metadata(call_id: str) -> dict:
    with db_ctx() as (conn, cursor_factory):
        row = db_exec(
            conn,
            cursor_factory,
            q("SELECT metadata FROM call_embeddings WHERE call_id = ?"),
            (call_id,),
        ).fetchone()
    if row is None:
        return {}
    payload = row["metadata"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
    if isinstance(payload, dict):
        return payload
    import json

    return json.loads(payload or "{}")


def test_approve_reject_updates_search_and_ai_without_restart(monkeypatch, tmp_path):
    client, _store, genai = _client(monkeypatch, tmp_path)
    _pending_call()

    approved = client.post(
        f"/admin/calls/{CALL_ID}/approve",
        headers=_admin_headers(),
        json={"notes": "izvor provjeren"},
    )
    assert approved.status_code == 200
    stored = get_catalog_grant(CALL_ID)
    assert stored["verification_status"] == "approved"
    assert CALL_ID in _search_ids(client)

    answer = asyncio.run(
        _execute_ai_answer(AIAnswerRequest(query=CALL_QUERY, language="bs"))
    )
    assert CALL_TITLE in genai.prompt
    assert [item.grant_id for item in answer.results] == [CALL_ID]
    metadata = _stored_metadata(CALL_ID)
    assert metadata.get("verification_status") == "approved"
    assert metadata.get("status") == "otvoren"

    rejected = client.post(
        f"/admin/calls/{CALL_ID}/reject",
        headers=_admin_headers(),
        json={"notes": "povučeno"},
    )
    assert rejected.status_code == 200
    assert get_catalog_grant(CALL_ID)["verification_status"] == "rejected"
    assert CALL_ID not in _search_ids(client)

    genai.calls = 0
    genai.prompt = ""
    hidden = asyncio.run(
        _execute_ai_answer(AIAnswerRequest(query=CALL_QUERY, language="bs"))
    )
    assert genai.calls == 0
    assert hidden.results == []
    assert CALL_TITLE not in hidden.answer
    rejected_metadata = _stored_metadata(CALL_ID)
    assert rejected_metadata.get("verification_status") == "rejected"


def test_stale_embedding_metadata_cannot_override_rejected_catalog(
    monkeypatch,
    tmp_path,
):
    client, store, genai = _client(monkeypatch, tmp_path)
    _pending_call()
    client.post(
        f"/admin/calls/{CALL_ID}/approve",
        headers=_admin_headers(),
        json={"notes": "ok"},
    )
    store.add_documents(
        documents=["stale approved metadata"],
        metadatas=[
            {
                "grant_id": CALL_ID,
                "title": CALL_TITLE,
                "status": "otvoren",
                "deadline": (date.today() + timedelta(days=14)).isoformat(),
                "url": "https://tra.ba/poziv-vidljivost",
                "verified_score": 90,
                "verification_status": "approved",
                "lifecycle_status": "open",
            }
        ],
        ids=[CALL_ID],
        embeddings=[_vector()],
    )
    client.post(
        f"/admin/calls/{CALL_ID}/reject",
        headers=_admin_headers(),
        json={"notes": "povučeno"},
    )
    # Simulate a failed metadata refresh: catalog is rejected, vectors still look open.
    store.add_documents(
        documents=["stale approved metadata"],
        metadatas=[
            {
                "grant_id": CALL_ID,
                "title": CALL_TITLE,
                "status": "otvoren",
                "deadline": (date.today() + timedelta(days=14)).isoformat(),
                "url": "https://tra.ba/poziv-vidljivost",
                "verified_score": 90,
                "verification_status": "approved",
                "lifecycle_status": "open",
            }
        ],
        ids=[CALL_ID],
        embeddings=[_vector()],
    )

    assert CALL_ID not in _search_ids(client)
    hidden = asyncio.run(
        _execute_ai_answer(AIAnswerRequest(query=CALL_QUERY, language="bs"))
    )
    assert hidden.results == []
    assert CALL_TITLE not in genai.prompt


def test_auto_close_hides_call_from_search_and_ai(monkeypatch, tmp_path):
    client, store, genai = _client(monkeypatch, tmp_path)
    deadline = date.today() + timedelta(days=10)
    import_grant_record(
        {
            "id": "close-visibility-1",
            "title": CALL_TITLE,
            "description": "Otvoreni lokalni poziv za digitalizaciju MMSP.",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": deadline.isoformat(),
            "url": "https://tra.ba/poziv-vidljivost",
            "verified_score": 90,
            "source_priority": 50,
            "regions": ["BiH"],
            "beneficiary_types": ["SME"],
            "budget": "7.214,28 KM",
        }
    )
    ai_services.sync_catalog_call_embedding("close-visibility-1")
    assert "close-visibility-1" in _search_ids(client)

    closed = auto_close_expired_calls(today=deadline + timedelta(days=1))
    assert closed == 1
    stored = get_catalog_grant("close-visibility-1")
    assert stored["lifecycle_status"] == "closed"
    assert stored["status"] == "zatvoren"
    assert "close-visibility-1" not in _search_ids(client)

    hidden = asyncio.run(
        _execute_ai_answer(AIAnswerRequest(query=CALL_QUERY, language="bs"))
    )
    assert hidden.results == []
    metadata = _stored_metadata("close-visibility-1")
    assert metadata.get("lifecycle_status") == "closed"
    assert metadata.get("status") == "zatvoren"
    assert store.collection.count() == 1


def test_resync_refreshes_metadata_when_embedding_text_is_unchanged(
    monkeypatch,
    tmp_path,
):
    _client(monkeypatch, tmp_path)
    deadline = (date.today() + timedelta(days=12)).isoformat()
    import_grant_record(
        {
            "id": "resync-visibility-1",
            "title": CALL_TITLE,
            "description": "Otvoreni lokalni poziv za digitalizaciju MMSP.",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": deadline,
            "url": "https://tra.ba/poziv-vidljivost",
            "verified_score": 90,
            "source_priority": 50,
            "regions": ["BiH"],
            "beneficiary_types": ["SME"],
            "budget": "7.214,28 KM",
        }
    )
    ai_services.load_grants_cache()
    asyncio.run(ai_services.auto_ingest_grants())
    stale = _stored_metadata("resync-visibility-1")
    stale["verification_status"] = "approved"
    stale["lifecycle_status"] = "open"
    stale["status"] = "otvoren"
    store = ai_services.chroma_client
    current = store.get(
        ids=["resync-visibility-1"],
        include=["documents", "embeddings"],
    )
    store.add_documents(
        documents=current["documents"],
        metadatas=[stale],
        ids=["resync-visibility-1"],
        embeddings=current["embeddings"],
    )

    with db_ctx() as (conn, cursor_factory):
        db_exec(
            conn,
            cursor_factory,
            q("""
            UPDATE calls
            SET verification_status = ?,
                legacy_status = ?,
                updated_at = ?
            WHERE id = ?
            """),
            ("rejected", "neprovjereno", "2027-01-01T00:00:00+00:00", "resync-visibility-1"),
        )

    ai_services.load_grants_cache()
    asyncio.run(ai_services.auto_ingest_grants())
    refreshed = _stored_metadata("resync-visibility-1")
    assert refreshed.get("verification_status") == "rejected"
    assert refreshed.get("status") == "neprovjereno"
