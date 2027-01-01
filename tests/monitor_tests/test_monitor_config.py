"""Loader and source-list checks for grant-call monitoring. No network access."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.error import HTTPError

import pytest

from infrastructure.scripts.url_monitor import (
    fetch_with_retries,
    fetchable_sites,
    is_blocked_source_url,
    is_discouraged_aggregator_url,
    load_monitor_config,
    run_monitor,
    site_is_fetchable,
)

BLOCKED_NEW_HOSTS = (
    "bhgrant.ba",
    "grantedai.com",
    "mreza-mira.net",
    "studomat.ba",
    "eumogucnosti.rs",
    "webalkans.eu",
    "euresurs.ba",
    "star.study",
)
OWNER_SOURCE_IDS = {
    "life_cinea",
    "interreg_eu",
    "eic_ec",
    "single_market_programme",
    "ipr_bih",
}


def test_loader_keeps_legacy_sites_and_new_metadata():
    config = load_monitor_config()
    sites = config["sites"]
    ids = {site["id"] for site in sites}

    assert "tesanj_javni_pozivi" in ids
    assert "eu_ft" in ids
    assert OWNER_SOURCE_IDS <= ids
    assert len(sites) == 228
    assert len(fetchable_sites(config)) == 206

    added = [site for site in sites if "institution" in site]
    assert len(added) == 167
    for site in added:
        assert site["institution"]
        assert site["level"]
        assert site["oblast"]
        assert isinstance(site["domestic"], bool)
        assert "enabled" in site
        assert "needs_manual_check" in site


def test_disabled_sources_need_manual_check_and_are_not_fetched():
    config = load_monitor_config()
    disabled = [site for site in config["sites"] if site.get("enabled") is False]

    assert len(disabled) == 22
    assert all(site.get("needs_manual_check") is True for site in disabled)
    assert all(not site_is_fetchable(site) for site in disabled)
    assert any(not site.get("url") for site in disabled)
    assert any(site.get("manual_check_reason", "").startswith("HTTP 403") for site in disabled)
    assert any(site.get("manual_check_reason", "").startswith("HTTP 401") for site in disabled)
    assert any(site.get("manual_check_reason", "").startswith("HTTP 412") for site in disabled)
    assert any("ERROR" in (site.get("manual_check_reason") or "") for site in disabled)


def test_new_sources_exclude_competitor_and_aggregators():
    config = load_monitor_config()
    added = [site for site in config["sites"] if "institution" in site]
    for site in added:
        url = site.get("url") or ""
        if not url:
            continue
        assert not is_blocked_source_url(url)
        assert not is_discouraged_aggregator_url(url)
        lowered = url.lower()
        assert all(host not in lowered for host in BLOCKED_NEW_HOSTS)


def test_loader_rejects_blocked_aggregator(tmp_path):
    path = tmp_path / "urls.json"
    path.write_text(
        json.dumps(
            {
                "sites": [
                    {
                        "id": "bhgrant",
                        "name": "BH Grant",
                        "url": "https://bhgrant.ba/",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="agregator"):
        load_monitor_config(path)


def test_loader_rejects_duplicate_urls(tmp_path):
    path = tmp_path / "urls.json"
    path.write_text(
        json.dumps(
            {
                "sites": [
                    {"id": "one", "name": "One", "url": "https://example.org/pozivi/"},
                    {"id": "two", "name": "Two", "url": "https://example.org/pozivi"},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicirani URL"):
        load_monitor_config(path)


def test_run_monitor_skips_disabled_sources(tmp_path):
    urls_file = tmp_path / "urls.json"
    state_file = tmp_path / "state.json"
    urls_file.write_text(
        json.dumps(
            {
                "user_agent": "FinAssistBH-url-monitor/1.0",
                "sites": [
                    {
                        "id": "enabled_site",
                        "name": "Enabled",
                        "url": "https://example.org/javni-pozivi/",
                    },
                    {
                        "id": "disabled_site",
                        "name": "Disabled",
                        "url": "https://blocked.example.org/pozivi/",
                        "enabled": False,
                        "needs_manual_check": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    fetched: list[str] = []

    def fake_fetch(url, user_agent, timeout):
        fetched.append(url)
        if url.endswith("/robots.txt"):
            return 200, url, "User-agent: *\nAllow: /\n"
        if "example.org/javni-pozivi" in url:
            return 200, url, "<html><a href='/poziv-1'>Javni poziv za MSP 01.02.2027</a></html>"
        return 404, url, ""

    report = run_monitor(
        urls_file=urls_file,
        state_file=state_file,
        delay=0,
        fetch_fn=fake_fetch,
        sleeper=lambda _seconds: None,
    )
    saved = json.loads(state_file.read_text(encoding="utf-8"))

    assert report["checked"] == 1
    assert "disabled_site" not in saved["sites"]
    assert all("blocked.example.org" not in url for url in fetched)


def test_http_403_is_not_retried():
    attempts = {"count": 0}

    def fake_fetch(url, user_agent, timeout):
        attempts["count"] += 1
        raise HTTPError(url, 403, "Forbidden", hdrs=None, fp=None)

    with pytest.raises(HTTPError):
        fetch_with_retries(
            "https://example.org/",
            "FinAssistBH-url-monitor/1.0",
            5,
            3,
            fake_fetch,
            sleeper=lambda _seconds: None,
        )
    assert attempts["count"] == 1
