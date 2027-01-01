"""Unit tests for the grant-call URL monitor. No network access."""

from __future__ import annotations

import json
import ssl
from pathlib import Path

from infrastructure.scripts.url_monitor import (
    RobotsCache,
    build_issue_body,
    build_ssl_context,
    diff_against_state,
    extract_calls,
    load_monitor_config,
    normalize_url,
    run_monitor,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LISTING_HTML = (FIXTURES / "listing.html").read_text(encoding="utf-8")
PAGE_URL = "https://tra.ba/category/javni-pozivi/"


def test_monitor_urls_file_has_unique_sites():
    from infrastructure.scripts.url_monitor import fetchable_sites

    config = load_monitor_config()
    ids = [site["id"] for site in config["sites"]]
    assert len(ids) == len(set(ids))
    enabled = fetchable_sites(config)
    assert enabled
    assert all(site["url"].startswith("https://") for site in enabled)


def test_extract_calls_from_listing_fixture():
    entries = extract_calls(LISTING_HTML, PAGE_URL)
    titles = [entry.title for entry in entries]
    urls = [entry.url for entry in entries]

    assert any("EXPERTNET" in title for title in titles)
    assert any("Arduino" in title for title in titles)
    assert all("kontakt" not in url for url in urls)
    expertnet = next(entry for entry in entries if "EXPERTNET" in entry.title)
    assert expertnet.url.endswith(
        "javni-poziv-za-mikro-mala-i-srednja-preduzeca-podrska-digitalizaciji-kroz-projekat-expertnet"
    )
    assert expertnet.date == "28.12.2026"


def test_normalize_url_strips_fragment_and_trailing_slash():
    assert (
        normalize_url("https://fmon.gov.ba/#konkursi")
        == "https://fmon.gov.ba/"
    )
    assert (
        normalize_url("https://tra.ba/category/javni-pozivi/")
        == "https://tra.ba/category/javni-pozivi"
    )


def test_ssl_context_always_verifies():
    context = build_ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_first_run_seeds_without_reporting_existing_calls():
    results_state = {
        "version": 1,
        "seeded": False,
        "sites": {},
    }
    from infrastructure.scripts.url_monitor import CallEntry, SiteResult

    results = [
        SiteResult(
            site_id="tra_tesanj",
            name="TRA Tešanj — javni pozivi",
            url=PAGE_URL,
            ok=True,
            entries=extract_calls(LISTING_HTML, PAGE_URL),
        )
    ]
    state, report = diff_against_state(results, results_state, now="2026-12-31T07:00:00+00:00")

    assert report["seeded_this_run"] is True
    assert report["new_calls"] == []
    assert report["down_sites"] == []
    assert state["seeded"] is True
    assert len(state["sites"]["tra_tesanj"]["entries"]) == 2
    assert isinstance(extract_calls(LISTING_HTML, PAGE_URL)[0], CallEntry)


def test_second_run_reports_only_new_calls_and_new_outages():
    previous = {
        "version": 1,
        "seeded": True,
        "sites": {
            "tra_tesanj": {
                "ok": True,
                "entries": {
                    "https://tra.ba/2026/11/09/javni-poziv-za-srednjoskolce-besplatna-arduino-obuka-u-tech-lab-u": {
                        "title": "Arduino",
                        "date": "09.11.2026",
                        "first_seen": "2026-12-30T07:00:00+00:00",
                    }
                },
            },
            "zeda_pozivi": {
                "ok": True,
                "entries": {},
            },
        },
    }
    from infrastructure.scripts.url_monitor import SiteResult

    results = [
        SiteResult(
            site_id="tra_tesanj",
            name="TRA Tešanj — javni pozivi",
            url=PAGE_URL,
            ok=True,
            entries=extract_calls(LISTING_HTML, PAGE_URL),
        ),
        SiteResult(
            site_id="zeda_pozivi",
            name="ZEDA — javni pozivi",
            url="https://zeda.ba/javni-pozivi/",
            ok=False,
            error="timed out",
        ),
    ]
    _state, report = diff_against_state(results, previous, now="2026-12-31T07:00:00+00:00")

    assert report["seeded_this_run"] is False
    assert len(report["new_calls"]) == 1
    assert "EXPERTNET" in report["new_calls"][0]["title"]
    assert report["down_sites"][0]["site_id"] == "zeda_pozivi"


def test_failed_site_keeps_previous_entries():
    previous = {
        "version": 1,
        "seeded": True,
        "sites": {
            "tra_tesanj": {
                "ok": True,
                "entries": {
                    "https://tra.ba/old": {
                        "title": "Stari poziv",
                        "date": None,
                        "first_seen": "2026-12-01T07:00:00+00:00",
                    }
                },
            }
        },
    }
    from infrastructure.scripts.url_monitor import SiteResult

    results = [
        SiteResult(
            site_id="tra_tesanj",
            name="TRA",
            url=PAGE_URL,
            ok=False,
            error="HTTP 503",
        )
    ]
    state, report = diff_against_state(results, previous)
    assert "https://tra.ba/old" in state["sites"]["tra_tesanj"]["entries"]
    assert report["down_sites"][0]["error"] == "HTTP 503"


def test_robots_disallow_skips_fetch():
    robots_txt = "User-agent: *\nDisallow: /\n"

    def fake_fetch(url, user_agent, timeout):
        if url.endswith("/robots.txt"):
            return 200, url, robots_txt
        raise AssertionError(f"stranica se ne smije dohvatiti: {url}")

    cache = RobotsCache("FinAssistBH-url-monitor/1.0", 5, fake_fetch)
    assert cache.allowed("https://www.dei.gov.ba/otvoreni-pozivi-23") is False


def test_run_monitor_uses_injected_fetch_and_writes_state(tmp_path):
    urls_file = tmp_path / "urls.json"
    state_file = tmp_path / "state.json"
    urls_file.write_text(
        json.dumps(
            {
                "user_agent": "FinAssistBH-url-monitor/1.0",
                "sites": [
                    {
                        "id": "tra_tesanj",
                        "name": "TRA Tešanj — javni pozivi",
                        "url": PAGE_URL,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def fake_fetch(url, user_agent, timeout):
        if url.endswith("/robots.txt"):
            return 200, url, "User-agent: *\nAllow: /\n"
        if url.rstrip("/") == PAGE_URL.rstrip("/"):
            return 200, PAGE_URL, LISTING_HTML
        raise AssertionError(url)

    report = run_monitor(
        urls_file=urls_file,
        state_file=state_file,
        delay=0,
        fetch_fn=fake_fetch,
        sleeper=lambda _seconds: None,
    )
    saved = json.loads(state_file.read_text(encoding="utf-8"))

    assert report["seeded_this_run"] is True
    assert report["new_calls"] == []
    assert saved["seeded"] is True
    assert len(saved["sites"]["tra_tesanj"]["entries"]) == 2

    report_again = run_monitor(
        urls_file=urls_file,
        state_file=state_file,
        delay=0,
        fetch_fn=fake_fetch,
        sleeper=lambda _seconds: None,
    )
    assert report_again["seeded_this_run"] is False
    assert report_again["new_calls"] == []


def test_issue_body_is_bosnian_and_lists_links():
    body = build_issue_body(
        {
            "checked": 2,
            "new_calls": [
                {
                    "title": "EXPERTNET",
                    "date": "28.12.2026",
                    "site_name": "TRA Tešanj — javni pozivi",
                    "site_url": PAGE_URL,
                    "url": "https://tra.ba/expertnet",
                }
            ],
            "down_sites": [
                {
                    "site_name": "ZEDA — javni pozivi",
                    "site_url": "https://zeda.ba/javni-pozivi/",
                    "error": "timed out",
                }
            ],
        }
    )
    assert "Novi pozivi" in body
    assert "https://tra.ba/expertnet" in body
    assert "Stranice koje nisu dostupne" in body
    assert "ZEDA" in body
