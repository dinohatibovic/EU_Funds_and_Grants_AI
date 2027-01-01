"""Harvest runtime imports and RLS migration stay safe for workflow installs."""

from __future__ import annotations

import ast
from pathlib import Path

from backend.app.db import migrate

HARVEST = Path(__file__).resolve().parents[2] / "infrastructure" / "scripts" / "harvest_calls.py"
MIGRATE = Path(__file__).resolve().parents[2] / "backend" / "app" / "db" / "migrate.py"


def test_harvest_script_does_not_import_sedia_at_module_level():
    tree = ast.parse(HARVEST.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            "backend.app.integrations.sedia"
        ):
            raise AssertionError("SEDIA import mora biti lazy da harvest radi bez httpx")
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "sedia" not in alias.name


def test_harvest_rls_migration_enables_rls_only_on_postgres(monkeypatch):
    statements: list[str] = []

    def fake_exec(conn, cursor_factory, sql, params=None):
        statements.append(sql)
        return None

    monkeypatch.setattr(migrate, "_is_postgres", lambda: True)
    monkeypatch.setattr(migrate, "db_exec", fake_exec)
    migrate._enable_harvest_rls(None, None)
    joined = "\n".join(statements)
    assert "ALTER TABLE harvest_queue ENABLE ROW LEVEL SECURITY" in joined
    assert "ALTER TABLE job_runs ENABLE ROW LEVEL SECURITY" in joined
    assert "ALTER TABLE harvest_state ENABLE ROW LEVEL SECURITY" in joined
    assert "FORCE ROW LEVEL SECURITY" not in joined

    statements.clear()
    monkeypatch.setattr(migrate, "_is_postgres", lambda: False)
    migrate._enable_harvest_rls(None, None)
    assert statements == []


def test_migrate_source_documents_owner_bypass():
    source = MIGRATE.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "006_harvest_rls" in source
    assert "007_harvest_state" in source
    assert "ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in source
