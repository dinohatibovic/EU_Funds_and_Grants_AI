#!/usr/bin/env python3
"""Turn monitor page changes into unpublished draft calls."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

from ai_core.ingestion.call_quality import (
    draft_rejection_reason,
    listing_link_is_junk,
    normalize_deadline,
)
from ai_core.ingestion.extract_text import extract_html_pages, pages_to_document_text
from ai_core.ingestion.gemini_extract import extract_draft_fields
from ai_core.ingestion.title_dedup import find_duplicate_call
from backend.app.db.migrate import migrate_catalog
from backend.app.services.draft_store import insert_draft_call, list_calls_for_dedup
from infrastructure.scripts.url_monitor import (
    USER_AGENT_FALLBACK,
    default_fetch,
    extract_calls,
)

logger = logging.getLogger("draft_calls")
DEFAULT_MAX_PAGES = 30
DEFAULT_MAX_AI_CALLS = 30
FetchFn = Callable[[str], tuple[str, str]]
ExtractFn = Callable[[str, str], dict[str, Any]]


def secrets_missing() -> list[str]:
    missing = []
    if not (os.getenv("GEMINI_API_KEY") or "").strip():
        missing.append("GEMINI_API_KEY")
    if not (os.getenv("DATABASE_URL") or "").strip():
        missing.append("DATABASE_URL")
    return missing


def _page_text(html: str) -> str:
    return pages_to_document_text(extract_html_pages(html))


def default_page_fetch(url: str) -> tuple[str, str]:
    _status, final_url, body = default_fetch(url, USER_AGENT_FALLBACK, 20)
    return final_url or url, body


def collect_candidates(report: dict[str, Any], fetch_page: FetchFn) -> list[dict[str, str]]:
    if report.get("seeded_this_run"):
        return []
    found: dict[str, dict[str, str]] = {}

    def add(title: str, url: str, site_url: str, institution: str) -> None:
        cleaned = (url or "").strip()
        if not cleaned:
            return
        found[cleaned] = {
            "title": title or cleaned,
            "url": cleaned,
            "site_url": site_url or cleaned,
            "institution": institution or "",
        }

    for item in list(report.get("new_calls") or []) + list(report.get("changed_calls") or []):
        url = str(item.get("url") or "").strip()
        site_url = str(item.get("site_url") or url)
        institution = str(item.get("site_name") or "")
        title = str(item.get("title") or "")
        if item.get("listing_changed") or url.rstrip("/") == site_url.rstrip("/"):
            try:
                final_url, html = fetch_page(site_url or url)
            except Exception as exc:
                logger.warning("Listing nije dohvaćen (%s): %s", site_url or url, exc)
                continue
            for entry in extract_calls(html, final_url):
                add(entry.title, entry.url, site_url or final_url, institution)
            continue
        add(title, url, site_url, institution)
    return list(found.values())


def create_drafts_from_report(
    report: dict[str, Any],
    *,
    fetch_page: FetchFn | None = None,
    extractor: ExtractFn | None = None,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_ai_calls: int = DEFAULT_MAX_AI_CALLS,
    sleeper: Callable[[float], None] = time.sleep,
    delay: float = 1.0,
) -> dict[str, Any]:
    fetch_page = fetch_page or default_page_fetch
    extractor = extractor or (lambda text, url: extract_draft_fields(text, url))
    migrate_catalog()
    existing = list_calls_for_dedup()
    candidates = collect_candidates(report, fetch_page)
    created: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    pages_used = 0
    ai_used = 0

    for candidate in candidates:
        if pages_used >= max_pages or ai_used >= max_ai_calls:
            skipped.append({"url": candidate["url"], "reason": "capped"})
            try:
                from infrastructure.scripts.harvest_calls import enqueue_call_candidates
                enqueue_call_candidates(candidates[candidates.index(candidate):])
            except Exception as exc:
                logger.warning("Preostali kandidati nisu stavljeni u red: %s", exc)
            break
        junk = listing_link_is_junk(candidate["title"], candidate["url"])
        if junk:
            skipped.append({"url": candidate["url"], "reason": junk})
            continue
        duplicate = find_duplicate_call(
            url=candidate["url"],
            title=candidate["title"],
            existing=existing,
        )
        if duplicate:
            skipped.append({"url": candidate["url"], "reason": "duplicate", "call_id": str(duplicate.get("id"))})
            continue
        try:
            final_url, html = fetch_page(candidate["url"])
        except Exception as exc:
            skipped.append({"url": candidate["url"], "reason": f"fetch_failed:{exc}"})
            continue
        pages_used += 1
        text = _page_text(html)
        extraction = extractor(text, final_url or candidate["url"])
        ai_used += 1
        fields = extraction.get("fields") or {}
        title = str((fields.get("title") or {}).get("value") or "").strip()
        source_url = str(extraction.get("source_url") or final_url or candidate["url"]).strip()
        deadline = normalize_deadline(str((fields.get("deadline") or {}).get("value") or ""))
        if not source_url or not title:
            skipped.append({"url": candidate["url"], "reason": "missing_source_or_title"})
            continue
        reason = draft_rejection_reason(
            title=title,
            url=source_url,
            page_text=text,
            deadline=deadline,
        )
        if reason:
            skipped.append({"url": source_url, "reason": reason})
            continue
        duplicate = find_duplicate_call(url=source_url, title=title, existing=existing)
        if duplicate:
            skipped.append({"url": source_url, "reason": "duplicate", "call_id": str(duplicate.get("id"))})
            continue
        call_id = insert_draft_call(
            title=title,
            url=source_url,
            source_url=candidate.get("site_url") or source_url,
            institution=str((fields.get("institution") or {}).get("value") or candidate.get("institution") or ""),
            deadline=deadline,
            amount=str((fields.get("amount") or {}).get("value") or ""),
            beneficiaries=str((fields.get("beneficiaries") or {}).get("value") or ""),
            sectors=str((fields.get("sectors") or {}).get("value") or ""),
            region=str((fields.get("region") or {}).get("value") or ""),
            fields=fields,
            description=text[:2000],
        )
        record = {"id": call_id, "title": title, "url": source_url}
        created.append(record)
        existing.append(record)
        if delay:
            sleeper(delay)

    return {
        "created": created,
        "skipped": skipped,
        "pages_used": pages_used,
        "ai_used": ai_used,
        "candidates": len(candidates),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Pravi nacrte poziva iz izvještaja monitora.")
    parser.add_argument("--report-json", type=Path, required=True)
    parser.add_argument("--max-pages", type=int, default=int(os.getenv("DRAFT_MAX_PAGES_PER_RUN", DEFAULT_MAX_PAGES)))
    parser.add_argument("--max-ai-calls", type=int, default=int(os.getenv("DRAFT_MAX_AI_CALLS_PER_RUN", DEFAULT_MAX_AI_CALLS)))
    parser.add_argument("--require-secrets", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    if args.require_secrets:
        missing = secrets_missing()
        if missing:
            logger.info("Preskačem nacrte: nedostaju tajne: %s", ", ".join(missing))
            return 0
    report = json.loads(args.report_json.read_text(encoding="utf-8"))
    result = create_drafts_from_report(
        report,
        max_pages=args.max_pages,
        max_ai_calls=args.max_ai_calls,
    )
    logger.info(
        "Nacrti: %s; preskočeno: %s; stranica: %s; AI poziva: %s",
        len(result["created"]),
        len(result["skipped"]),
        result["pages_used"],
        result["ai_used"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
