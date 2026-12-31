"""Argon2id hashing, legacy SHA-256 verification, and login rehash."""

import hashlib
import secrets

from backend.app.core.database import db_ctx, db_exec, init_user_db, ph
from backend.app.core.security import (
    hash_password,
    password_needs_rehash,
    verify_password,
)


def _legacy_sha256(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
    return f"{salt}:{digest}"


def test_hash_password_uses_argon2id():
    stored = hash_password("sigurna123")
    assert stored.startswith("$argon2id$")
    assert verify_password("sigurna123", stored) is True
    assert verify_password("pogresna", stored) is False
    assert password_needs_rehash(stored) is False


def test_legacy_sha256_still_verifies():
    stored = _legacy_sha256("stara-lozinka")
    assert verify_password("stara-lozinka", stored) is True
    assert verify_password("pogresna", stored) is False
    assert password_needs_rehash(stored) is True


def test_invalid_hash_is_rejected():
    assert verify_password("bilo-sta", "") is False
    assert verify_password("bilo-sta", "nije-hash") is False
    assert verify_password("bilo-sta", "abc:def") is False


def test_login_rehashes_legacy_sha256(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.core import config
    from backend.app import main as app_module

    db_path = tmp_path / "rehash_users.db"
    monkeypatch.setattr(config, "DB_PATH", str(db_path))
    monkeypatch.setattr(config, "DATABASE_URL", None)
    init_user_db()

    email = "legacy.user@example.com"
    password = "stara-lozinka"
    legacy_hash = _legacy_sha256(password)

    with db_ctx() as (conn, cf):
        db_exec(
            conn,
            cf,
            f"INSERT INTO users (email, password_hash) VALUES ({ph()}, {ph()})",
            (email, legacy_hash),
        )

    client = TestClient(app_module.app)
    response = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    assert "token" in response.json()

    with db_ctx() as (conn, cf):
        row = db_exec(
            conn,
            cf,
            f"SELECT password_hash FROM users WHERE email = {ph()}",
            (email,),
        ).fetchone()

    upgraded = row["password_hash"]
    assert upgraded.startswith("$argon2id$")
    assert upgraded != legacy_hash
    assert verify_password(password, upgraded) is True

    second = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert second.status_code == 200
