"""Catalog schema, grants.json import, auto-close and last-checked dates."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from backend.app.core import config
from backend.app.core.database import db_ctx, db_exec
from backend.app.db.migrate import catalog_table_names, migrate_catalog
from backend.app.services.catalog import (
    auto_close_expired_calls,
    get_catalog_grant,
    import_grant_record,
    import_grants_from_file,
    infer_call_type,
    infer_lifecycle_status,
    infer_verification_status,
    list_catalog_grants,
)

GRANTS_FILE = Path(__file__).resolve().parents[2] / "data" / "grants.json"


def _isolate_sqlite(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "catalog.db"))
    migrate_catalog()


def test_migrate_creates_required_tables(monkeypatch, tmp_path):
    _isolate_sqlite(monkeypatch, tmp_path)
    with db_ctx() as (conn, cursor_factory):
        rows = db_exec(
            conn,
            cursor_factory,
            "SELECT name FROM sqlite_master WHERE type = 'table'",
        ).fetchall()
    names = {row["name"] for row in rows}
    for table in catalog_table_names():
        assert table in names


def test_import_preserves_legacy_statuses(monkeypatch, tmp_path):
    _isolate_sqlite(monkeypatch, tmp_path)
    counts = import_grants_from_file(GRANTS_FILE)
    source = json.loads(GRANTS_FILE.read_text(encoding="utf-8"))

    assert counts["inserted"] == len(source)
    imported = {record["id"]: record for record in list_catalog_grants()}
    assert set(imported) == {record["id"] for record in source}

    for original in source:
        stored = imported[original["id"]]
        assert stored["status"] == original["status"]
        assert stored["title"] == original["title"]
        assert stored["url"] == original["url"]
        assert stored["last_checked_at"]
        assert stored["call_type"] in {"grant", "credit"}
        assert stored["verification_status"] in {
            "approved",
            "unverified",
            "pending_review",
            "rejected",
        }
        assert stored["lifecycle_status"] in {
            "open",
            "closed",
            "upcoming",
            "unknown",
        }


def test_second_import_does_not_overwrite_catalog(monkeypatch, tmp_path):
    _isolate_sqlite(monkeypatch, tmp_path)
    import_grants_from_file(GRANTS_FILE)
    first = get_catalog_grant("local_grant_009")
    counts = import_grants_from_file(GRANTS_FILE)
    second = get_catalog_grant("local_grant_009")
    assert counts["skipped"] >= 1
    assert first["title"] == second["title"]
    assert first["status"] == second["status"]


def test_auto_close_expired_open_call(monkeypatch, tmp_path):
    _isolate_sqlite(monkeypatch, tmp_path)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    import_grant_record(
        {
            "id": "expired-open",
            "title": "Istekli otvoreni poziv",
            "description": "Test",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": yesterday,
            "url": "https://tra.ba/istekli",
            "verified_score": 90,
            "source_priority": 50,
            "regions": ["BiH"],
            "beneficiary_types": ["SME"],
            "budget": "1.000 KM",
        }
    )
    closed = auto_close_expired_calls(today=date.today())
    stored = get_catalog_grant("expired-open")
    assert closed == 1
    assert stored["lifecycle_status"] == "closed"
    assert stored["status"] == "zatvoren"


def test_open_call_with_future_deadline_stays_open(monkeypatch, tmp_path):
    _isolate_sqlite(monkeypatch, tmp_path)
    future = (date.today() + timedelta(days=10)).isoformat()
    import_grant_record(
        {
            "id": "still-open",
            "title": "Otvoreni poziv",
            "description": "Test",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": future,
            "url": "https://tra.ba/otvoren",
            "verified_score": 90,
            "source_priority": 50,
            "regions": ["BiH"],
            "beneficiary_types": ["SME"],
        }
    )
    closed = auto_close_expired_calls(today=date.today())
    stored = get_catalog_grant("still-open")
    assert closed == 0
    assert stored["lifecycle_status"] == "open"
    assert stored["status"] == "otvoren"
    assert stored["last_checked_at"]


def test_status_helpers_keep_verification_separate_from_lifecycle():
    unverified = {
        "status": "neprovjereno",
        "verified_score": 40,
        "url": "https://example.com/poziv",
        "deadline": None,
    }
    closed = {
        "status": "zatvoren",
        "verified_score": 90,
        "url": "https://example.com/zatvoren",
        "deadline": "2020-01-01",
    }
    credit = {
        "title": "Kreditna linija za obrte",
        "description": "Povoljni kredit",
        "status": "otvoren",
        "verified_score": 80,
        "url": "https://example.com/kredit",
    }
    assert infer_verification_status(unverified) == "unverified"
    assert infer_lifecycle_status(closed) == "closed"
    assert infer_call_type(credit) == "credit"
