#!/usr/bin/env python3
"""Reject pending harvest drafts that fail the open-call quality checks.

Default is a dry run. Pass --apply to write reject decisions.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from ai_core.ingestion.call_quality import pending_draft_is_junk
from backend.app.db.migrate import migrate_catalog
from backend.app.services.review import list_pending_calls, reject_call

logger = logging.getLogger("reject_junk_drafts")


def find_junk_drafts(*, today: date | None = None) -> list[dict]:
    migrate_catalog()
    found = []
    for call in list_pending_calls():
        reason = pending_draft_is_junk(call, today=today)
        if reason:
            found.append(
                {
                    "id": call.get("id"),
                    "title": call.get("title"),
                    "url": call.get("url"),
                    "deadline": call.get("deadline"),
                    "reason": reason,
                }
            )
    return found


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Odbij junk nacrte. Podrazumijevano samo dry-run.")
    parser.add_argument("--apply", action="store_true", help="Stvarno odbij pronađene nacrte.")
    parser.add_argument("--report-json", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    junk = find_junk_drafts(today=datetime.now(timezone.utc).date())
    report = {"dry_run": not args.apply, "count": len(junk), "drafts": junk}
    if args.apply:
        for item in junk:
            reject_call(str(item["id"]), "reject_junk_drafts", f"junk:{item['reason']}")
        report["rejected"] = len(junk)
    if args.report_json:
        args.report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info("%s junk nacrta (%s)", len(junk), "apply" if args.apply else "dry-run")
    for item in junk:
        logger.info("%s | %s | %s", item["reason"], item["title"], item["url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
