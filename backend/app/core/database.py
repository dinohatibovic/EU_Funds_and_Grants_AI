"""
backend/app/core/database.py — Sloj baze korisnika.

PostgreSQL (Supabase) kad je DATABASE_URL postavljen, inače SQLite.
SQLite je samo za lokalni razvoj i testove. U produkciji startup pada
ako PostgreSQL nije dostupan.
"""

import contextlib
import sqlite3

from backend.app.core import config


def ph() -> str:
    """SQL parameter placeholder — %s za PostgreSQL, ? za SQLite."""
    return "%s" if config.DATABASE_URL else "?"


def q(sql: str) -> str:
    """Vrati statički SQL predložak s placeholderima za aktivni dijalekt.

    Predložak mora koristiti '?' i ne smije ubacivati korisničke vrijednosti.
    """
    if config.DATABASE_URL:
        return sql.replace("?", "%s")
    return sql


@contextlib.contextmanager
def db_ctx():
    """Konekcija ka bazi — PostgreSQL (Supabase) ili SQLite (lokalno)."""
    if config.DATABASE_URL:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(config.DATABASE_URL, sslmode="require")
        try:
            yield conn, psycopg2.extras.RealDictCursor
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(config.DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            yield conn, None
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def db_exec(conn, cf, sql: str, params: tuple = ()):
    """Izvršava SQL upit za PostgreSQL ili SQLite."""
    if cf:  # PostgreSQL — koristi cursor
        cur = conn.cursor(cursor_factory=cf)
        cur.execute(sql, params)
        return cur
    return conn.execute(sql, params)


def init_user_db() -> None:
    """Kreira tabelu korisnika ako ne postoji (PostgreSQL ili SQLite).

    Šema mora odgovarati postojećoj `users` tabeli u Supabase projektu
    (poticaji-bih-eu): email, password_hash, full_name, is_active,
    subscription_tier, created_at, last_login.
    """
    create_sql = (
        """
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT,
            is_active BOOLEAN DEFAULT TRUE,
            subscription_tier TEXT DEFAULT 'free',
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMPTZ
        )
        """
        if config.DATABASE_URL
        else """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT,
            is_active BOOLEAN DEFAULT TRUE,
            subscription_tier TEXT DEFAULT 'free',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_login TEXT
        )
        """
    )
    with db_ctx() as (conn, cf):
        db_exec(conn, cf, create_sql)
