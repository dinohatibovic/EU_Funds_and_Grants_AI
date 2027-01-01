"""Saved calls, tokenized calendar feed auth and revocation."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from backend.app.core import config, rate_limit
from backend.app.core.database import init_user_db
from backend.app.core.security import create_jwt
from backend.app.db.migrate import migrate_catalog
from backend.app.services.catalog import import_grant_record
from backend.app.services.notifications import upsert_profile
from backend.app.services.saved_calls import save_call


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", None)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "calendar.db"))
    init_user_db()
    migrate_catalog()
    rate_limit._rate_limit_store.clear()
    from backend.app import main as app_module
    from backend.app.services import ai as ai_services

    ai_services.load_grants_cache()
    return TestClient(app_module.app)


def _open_call(call_id: str, title: str, days: int = 20):
    import_grant_record(
        {
            "id": call_id,
            "title": title,
            "description": "Otvoreni poziv za digitalizaciju MSP u Tešnju.",
            "category": "Lokalni (Tešanj)",
            "status": "otvoren",
            "deadline": (date.today() + timedelta(days=days)).isoformat(),
            "url": "https://tra.ba/poziv",
            "verified_score": 90,
            "relevance": "High",
            "budget": "7.000 KM",
            "sectors": ["digitalization"],
            "regions": ["BiH"],
        }
    )


def test_public_ics_download_does_not_require_login(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    _open_call("calendar_public_1", "Javni poziv za kalendar")
    from backend.app.services import ai as ai_services

    ai_services.load_grants_cache()
    response = client.get("/calendar/calls/calendar_public_1.ics")
    assert response.status_code == 200
    assert "text/calendar" in response.headers["content-type"]
    assert "TRIGGER:-P7D" in response.text
    assert "TRIGGER:-P2D" in response.text
    missing = client.get("/calendar/calls/does-not-exist.ics")
    assert missing.status_code == 404


def test_saved_calls_and_feed_require_valid_token(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    _open_call("saved_call_1", "Sačuvani poziv za digitalizaciju")
    _open_call("other_call_1", "Drugi poziv za poljoprivredu")
    token = create_jwt("korisnik@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    denied = client.get("/me/saved-calls")
    assert denied.status_code == 401

    saved = client.put("/me/saved-calls/saved_call_1", headers=headers)
    assert saved.status_code == 200
    assert saved.json()["ids"] == ["saved_call_1"]

    feed_info = client.get("/me/calendar", headers=headers)
    assert feed_info.status_code == 200
    payload = feed_info.json()
    assert payload["https_url"].endswith(".ics")
    assert payload["webcal_url"].startswith("webcal://")
    feed_token = payload["token"]

    feed = client.get(f"/calendar/feed/{feed_token}.ics")
    assert feed.status_code == 200
    assert "Sačuvani poziv za digitalizaciju" in feed.text
    assert "BEGIN:VALARM" in feed.text

    bad = client.get("/calendar/feed/not-a-real-token.ics")
    assert bad.status_code == 404

    rotated = client.post("/me/calendar/rotate", headers=headers)
    assert rotated.status_code == 200
    new_token = rotated.json()["token"]
    assert new_token != feed_token
    assert client.get(f"/calendar/feed/{feed_token}.ics").status_code == 404
    assert client.get(f"/calendar/feed/{new_token}.ics").status_code == 200

    revoked = client.delete("/me/calendar", headers=headers)
    assert revoked.status_code == 200
    assert client.get(f"/calendar/feed/{new_token}.ics").status_code == 404


def test_feed_includes_profile_matches_and_skips_unverified(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    _open_call("match_call_1", "Digitalizacija MMSP Tešanj")
    import_grant_record(
        {
            "id": "hidden_call_1",
            "title": "Neprovjereni poziv",
            "description": "Ne smije u kalendar.",
            "category": "Lokalni (Tešanj)",
            "status": "neprovjereno",
            "deadline": (date.today() + timedelta(days=12)).isoformat(),
            "url": "https://tra.ba/skriveno",
            "verified_score": 20,
        }
    )
    upsert_profile("profil@example.com", "digitalizacija", "Tešanj", "malo")
    save_call("profil@example.com", "match_call_1")
    headers = {"Authorization": f"Bearer {create_jwt('profil@example.com')}"}
    feed_token = client.get("/me/calendar", headers=headers).json()["token"]
    body = client.get(f"/calendar/feed/{feed_token}.ics").text
    assert "Digitalizacija MMSP Tešanj" in body
    assert "Neprovjereni poziv" not in body
    assert "tra.ba/skriveno" not in body
