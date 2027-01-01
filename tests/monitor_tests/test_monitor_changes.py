"""Monitor detects changed calls, listing hashes and RSS/sitemap entries."""

from infrastructure.scripts.url_monitor import (
    CallEntry,
    SiteResult,
    diff_against_state,
    parse_feed_entries,
)


RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>Javni poziv EXPERTNET digitalizacija</title>
<link>https://tra.ba/expertnet-rss</link>
<pubDate>28.12.2026</pubDate>
</item>
</channel></rss>
"""


def test_parse_rss_feed_entries():
    entries = parse_feed_entries(RSS, "https://tra.ba/feed")
    assert len(entries) == 1
    assert entries[0].url == "https://tra.ba/expertnet-rss"
    assert "EXPERTNET" in entries[0].title


def test_changed_title_is_reported_after_seed():
    previous = {
        "version": 1,
        "seeded": True,
        "sites": {
            "tra_tesanj": {
                "ok": True,
                "content_hash": "old-listing",
                "entries": {
                    "https://tra.ba/expertnet": {
                        "title": "Stari naslov",
                        "date": "28.12.2026",
                        "first_seen": "2026-12-30T07:00:00+00:00",
                        "content_hash": "abc",
                    }
                },
            }
        },
    }
    results = [
        SiteResult(
            site_id="tra_tesanj",
            name="TRA Tešanj",
            url="https://tra.ba/category/javni-pozivi/",
            ok=True,
            content_hash="new-listing",
            entries=[
                CallEntry(
                    title="TRA EXPERTNET novi naslov",
                    url="https://tra.ba/expertnet",
                    date="28.12.2026",
                )
            ],
        )
    ]
    _state, report = diff_against_state(results, previous, now="2027-01-01T07:00:00+00:00")
    assert report["new_calls"] == []
    assert len(report["changed_calls"]) == 1
    assert report["changed_calls"][0]["title"] == "TRA EXPERTNET novi naslov"
