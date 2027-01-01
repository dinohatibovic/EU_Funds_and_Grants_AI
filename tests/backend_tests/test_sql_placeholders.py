"""Dialect SQL templates keep values bound and reject unknown edit columns."""

from backend.app.core import config
from backend.app.core.database import q
from backend.app.services.review import _edit_update_sql, _quoted_edit_column


def test_q_uses_sqlite_placeholders_without_database_url(monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    assert q("SELECT * FROM calls WHERE id = ?") == "SELECT * FROM calls WHERE id = ?"


def test_q_uses_postgres_placeholders_with_database_url(monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://example")
    assert q("SELECT * FROM calls WHERE id = ?") == "SELECT * FROM calls WHERE id = %s"
    assert q("VALUES (?::vector)") == "VALUES (%s::vector)"


def test_edit_sql_allows_only_known_columns(monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    sql = _edit_update_sql(["title", "budget"])
    assert sql == "UPDATE calls SET title = ?, budget = ?, updated_at = ? WHERE id = ?"
    try:
        _quoted_edit_column("payload; DROP TABLE calls")
        raise AssertionError("unknown column must be rejected")
    except ValueError:
        pass
