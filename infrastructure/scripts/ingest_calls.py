#!/usr/bin/env python3
"""Ingest new or changed monitored calls into pending review."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from urllib.request import Request, urlopen

from ai_core.ingestion.pipeline import ingest_monitor_report
from backend.app.db.migrate import migrate_catalog

logger = logging.getLogger("ingest_calls")
USER_AGENT = "FinAssistBH-ingest/1.0"


def fetch_bytes(url: str) -> tuple[bytes, str, str]:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=30) as response:
        payload = response.read()
        content_type = response.headers.get_content_type() or "application/octet-stream"
        filename = url.rstrip("/").rsplit("/", 1)[-1] or "document"
        return payload, content_type, filename


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingestira nove i izmijenjene pozive na pregled.")
    parser.add_argument("--report-json", type=Path, required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    migrate_catalog()
    report = json.loads(args.report_json.read_text(encoding="utf-8"))
    results = ingest_monitor_report(report, fetch_bytes=fetch_bytes)
    pending = sum(1 for item in results if item.get("status") == "pending_review")
    merged = sum(1 for item in results if item.get("status") == "merged")
    logger.info("Pending review: %s; merged: %s; ukupno: %s", pending, merged, len(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
