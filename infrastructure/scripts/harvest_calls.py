#!/usr/bin/env python3
"""Resumable harvest of currently open calls into pending drafts."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable

from ai_core.ingestion.call_quality import (
    draft_rejection_reason,
    listing_link_is_junk,
    listing_link_sort_key,
    normalize_deadline,
    page_is_rolling,
)
from ai_core.ingestion.cost_guard import CostGuard
from ai_core.ingestion.extract_text import extract_html_pages, pages_to_document_text
from ai_core.ingestion.gemini_extract import extract_draft_fields
from ai_core.ingestion.sedia_drafts import bih_open_forthcoming_query, drafts_from_sedia_records
from ai_core.ingestion.title_dedup import find_duplicate_call
from backend.app.db.migrate import migrate_catalog
from backend.app.services.draft_store import insert_draft_call, list_calls_for_dedup
from backend.app.services.harvest_store import (
    get_harvest_state,
    get_queue_item,
    mark_queue_done,
    mark_queue_retry,
    next_pending,
    queue_counts,
    set_harvest_state,
    touch_queue_item,
    upsert_queue_item,
)
from infrastructure.scripts.draft_calls import secrets_missing
from infrastructure.scripts.url_monitor import (
    USER_AGENT_FALLBACK,
    default_fetch,
    extract_calls,
    fetchable_sites,
    load_monitor_config,
)

logger = logging.getLogger("harvest_calls")
DEFAULT_MAX_LISTINGS = 15
DEFAULT_MAX_PAGES = 30
DEFAULT_MAX_AI_CALLS = 30
DEFAULT_MAX_SEDIA_PAGES = 3
DEFAULT_LINKS_PER_LISTING = 8
SEDIA_CURSOR_KEY = "sedia_next_page"
SEDIA_QUERY_KEY = "sedia_query"
LISTING_HINTS = (
    "javni-poziv",
    "javni_poziv",
    "javnipoziv",
    "konkurs",
    "natjecaj",
    "pozivi",
    "calls",
    "grant",
)
FetchFn = Callable[[str], tuple[str, str]]
ExtractFn = Callable[[str, str], dict[str, Any]]
SediaFetchFn = Callable[[], list[dict[str, Any]]]


def default_page_fetch(url: str) -> tuple[str, str]:
    _status, final_url, body = default_fetch(url, USER_AGENT_FALLBACK, 20)
    return final_url or url, body


def listing_priority(site: dict[str, Any]) -> int:
    score = 0
    if site.get("domestic") is True:
        score += 50
    url = str(site.get("url") or "").lower()
    if any(hint in url for hint in LISTING_HINTS):
        score += 30
    level = str(site.get("level") or "").lower()
    if level in {"općina", "opcina", "kanton", "entitet", "država", "drzava"}:
        score += 20
    oblast = str(site.get("oblast") or "").lower()
    if any(token in oblast for token in ("privreda", "poljoprivreda", "obrt")):
        score += 10
    return score


def seed_listing_queue(config: dict[str, Any] | None = None) -> int:
    payload = config or load_monitor_config()
    added = 0
    for site in fetchable_sites(payload):
        site_id = str(site.get("id") or "")
        url = str(site.get("url") or "").strip()
        if not site_id or not url:
            continue
        upsert_queue_item(
            item_id=f"listing:{site_id}",
            kind="listing",
            url=url,
            site_id=site_id,
            title=str(site.get("name") or site.get("institution") or site_id),
            institution=str(site.get("institution") or site.get("name") or ""),
            priority=listing_priority(site),
        )
        added += 1
    return added


def enqueue_call_candidates(candidates: list[dict[str, str]]) -> int:
    added = 0
    for candidate in candidates:
        url = str(candidate.get("url") or "").strip()
        if not url:
            continue
        upsert_queue_item(
            item_id=f"call:{url}",
            kind="call",
            url=url,
            site_id=str(candidate.get("site_id") or ""),
            title=str(candidate.get("title") or url),
            institution=str(candidate.get("institution") or ""),
            priority=40,
        )
        added += 1
    return added


def _page_text(html: str) -> str:
    return pages_to_document_text(extract_html_pages(html))


def _insert_extracted_draft(
    *,
    candidate: dict[str, str],
    final_url: str,
    html: str,
    extractor: ExtractFn,
    existing: list[dict[str, Any]],
    today: date | None,
) -> dict[str, str] | None:
    text = _page_text(html)
    extraction = extractor(text, final_url or candidate["url"])
    fields = extraction.get("fields") or {}
    title = str((fields.get("title") or {}).get("value") or "").strip()
    source_url = str(extraction.get("source_url") or final_url or candidate["url"]).strip()
    deadline = normalize_deadline(str((fields.get("deadline") or {}).get("value") or ""))
    if not source_url or not title:
        return {"status": "skipped", "reason": "missing_source_or_title", "url": candidate["url"]}
    reason = draft_rejection_reason(
        title=title,
        url=source_url,
        page_text=text,
        deadline=deadline,
        today=today,
    )
    if reason:
        return {"status": "skipped", "reason": reason, "url": source_url}
    if not deadline and page_is_rolling(text):
        deadline = ""
    duplicate = find_duplicate_call(url=source_url, title=title, existing=existing)
    if duplicate:
        return {"status": "skipped", "reason": "duplicate", "url": source_url}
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
    existing.append(record)
    return {"status": "created", **record}


def _sedia_start_page(query: dict[str, Any]) -> int:
    fingerprint = json.dumps(query, ensure_ascii=False, sort_keys=True)
    if get_harvest_state(SEDIA_QUERY_KEY) != fingerprint:
        return 1
    raw = get_harvest_state(SEDIA_CURSOR_KEY)
    try:
        page = int(raw)
    except (TypeError, ValueError):
        return 1
    return page if page >= 1 else 1


def _store_sedia_progress(query: dict[str, Any], next_page: int | None) -> None:
    fingerprint = json.dumps(query, ensure_ascii=False, sort_keys=True)
    set_harvest_state(SEDIA_QUERY_KEY, fingerprint)
    set_harvest_state(SEDIA_CURSOR_KEY, str(next_page or 1))


async def _fetch_sedia_records(
    max_pages: int = DEFAULT_MAX_SEDIA_PAGES,
    *,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # Lazy import: harvest without SEDIA must start even if httpx is missing.
    from backend.app.integrations.sedia.client import SediaClient
    from backend.app.integrations.sedia.fetcher import fetch_sedia_pages

    query = bih_open_forthcoming_query(today=today)
    start_page = _sedia_start_page(query)
    async with SediaClient() as client:
        async def _sleep(seconds: float) -> None:
            await asyncio.sleep(seconds)

        result = await fetch_sedia_pages(
            client=client,
            filters=query,
            page_size=50,
            max_pages=max_pages,
            start_page=start_page,
            allow_partial=True,
            sleep=_sleep,
        )
    payload = result.payload if hasattr(result, "payload") else {}
    records = payload.get("results") if isinstance(payload, dict) else []
    progress = {
        "start_page": start_page,
        "pages_fetched": result.pages_fetched,
        "next_page": result.next_page or 1,
        "termination_reason": result.termination_reason,
        "reported_total": result.reported_total,
    }
    return [item for item in records or [] if isinstance(item, dict)], progress


def harvest_sedia_drafts(
    records: list[dict[str, Any]],
    *,
    existing: list[dict[str, Any]],
    max_drafts: int,
    today: date | None = None,
) -> list[dict[str, str]]:
    created = []
    for draft in drafts_from_sedia_records(records, today=today):
        if len(created) >= max_drafts:
            break
        duplicate = find_duplicate_call(url=draft["url"], title=draft["title"], existing=existing)
        if duplicate:
            continue
        call_id = insert_draft_call(
            title=draft["title"],
            url=draft["url"],
            source_url=draft["source_url"],
            institution=draft["institution"],
            deadline=draft["deadline"],
            amount=draft["amount"],
            beneficiaries=draft["beneficiaries"],
            sectors=draft["sectors"],
            region=draft["region"],
            fields=draft["fields"],
            description=draft["description"],
            lifecycle_status=str(draft.get("lifecycle_status") or "draft"),
            opening_date=str(draft.get("opening_date") or ""),
        )
        record = {"id": call_id, "title": draft["title"], "url": draft["url"]}
        created.append(record)
        existing.append(record)
    return created


def run_harvest(
    *,
    fetch_page: FetchFn | None = None,
    extractor: ExtractFn | None = None,
    sedia_records: list[dict[str, Any]] | None = None,
    sedia_fetch: Callable[..., tuple[list[dict[str, Any]], dict[str, Any]]] | None = None,
    max_listings: int = DEFAULT_MAX_LISTINGS,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_ai_calls: int = DEFAULT_MAX_AI_CALLS,
    max_sedia_pages: int = DEFAULT_MAX_SEDIA_PAGES,
    include_sedia: bool = False,
    delay: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
    today: date | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fetch_page = fetch_page or default_page_fetch
    extractor = extractor or (lambda text, url: extract_draft_fields(text, url))
    guard = CostGuard(max_docs=max_ai_calls, max_tokens=int(os.getenv("INGEST_MAX_TOKENS_PER_RUN", "200000")))
    migrate_catalog()
    seed_listing_queue(config)
    existing = list_calls_for_dedup()
    created: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    listings_used = 0
    pages_used = 0
    ai_used = 0

    pending_calls = next_pending("call", max_pages)
    listings = next_pending("listing", max_listings)

    def process_call(item: dict[str, Any], site_url: str = "") -> bool:
        nonlocal pages_used, ai_used
        if pages_used >= max_pages or ai_used >= max_ai_calls or not guard.allow_document(2000):
            return False
        candidate = {
            "title": str(item.get("title") or item.get("url") or ""),
            "url": str(item.get("url") or ""),
            "site_url": site_url or str(item.get("url") or ""),
            "institution": str(item.get("institution") or ""),
        }
        junk = listing_link_is_junk(candidate["title"], candidate["url"], today=today)
        if junk:
            skipped.append({"url": candidate["url"], "reason": junk})
            mark_queue_done(str(item["id"]))
            return True
        queued = get_queue_item(str(item.get("id") or ""))
        if queued and str(queued.get("status") or "") in {"done", "failed"}:
            skipped.append({"url": candidate["url"], "reason": "already_processed"})
            return True
        duplicate = find_duplicate_call(url=candidate["url"], title=candidate["title"], existing=existing)
        if duplicate:
            skipped.append({"url": candidate["url"], "reason": "duplicate"})
            mark_queue_done(str(item["id"]))
            return True
        try:
            final_url, html = fetch_page(candidate["url"])
        except Exception as exc:
            skipped.append({"url": candidate["url"], "reason": f"fetch_failed:{exc}"})
            mark_queue_retry(str(item["id"]), str(exc))
            return True
        pages_used += 1
        result = _insert_extracted_draft(
            candidate=candidate,
            final_url=final_url,
            html=html,
            extractor=extractor,
            existing=existing,
            today=today,
        )
        ai_used += 1
        guard.record(docs=1, tokens=2000)
        if result and result.get("status") == "created":
            created.append({"id": result["id"], "title": result["title"], "url": result["url"]})
        elif result:
            skipped.append(result)
        mark_queue_done(str(item["id"]))
        if delay:
            sleeper(delay)
        return True

    for listing in listings:
        if pages_used >= max_pages or ai_used >= max_ai_calls:
            break
        listings_used += 1
        touch_queue_item(str(listing["id"]))
        try:
            final_url, html = fetch_page(str(listing["url"]))
        except Exception as exc:
            mark_queue_retry(str(listing["id"]), str(exc))
            skipped.append({"url": listing["url"], "reason": f"listing_failed:{exc}"})
            continue
        entries = extract_calls(html, final_url)
        candidates = []
        for entry in entries:
            junk = listing_link_is_junk(entry.title, entry.url, today=today)
            if junk:
                skipped.append({"url": entry.url, "reason": junk})
                continue
            candidates.append(entry)
        candidates.sort(key=lambda entry: listing_link_sort_key(entry.title, entry.url))
        handled = 0
        remaining_new = 0
        for entry in candidates:
            call_item = {
                "id": f"call:{entry.url}",
                "url": entry.url,
                "title": entry.title,
                "institution": listing.get("institution") or listing.get("title") or "",
            }
            queued = get_queue_item(call_item["id"])
            if queued and str(queued.get("status") or "") in {"done", "failed"}:
                skipped.append({"url": entry.url, "reason": "already_processed"})
                continue
            remaining_new += 1
            if handled >= DEFAULT_LINKS_PER_LISTING:
                continue
            if pages_used >= max_pages or ai_used >= max_ai_calls or not guard.allow_document(2000):
                break
            upsert_queue_item(
                item_id=call_item["id"],
                kind="call",
                url=entry.url,
                site_id=str(listing.get("site_id") or ""),
                title=entry.title,
                institution=str(call_item["institution"]),
                priority=int(listing.get("priority") or 0),
            )
            process_call(call_item, site_url=str(listing["url"]))
            handled += 1
            remaining_new -= 1
        if remaining_new <= 0:
            mark_queue_done(str(listing["id"]))
        if delay:
            sleeper(delay)

    for item in pending_calls:
        if pages_used >= max_pages or ai_used >= max_ai_calls:
            break
        if not process_call(item):
            break

    sedia_created: list[dict[str, str]] = []
    sedia_progress: dict[str, Any] = {}
    if include_sedia:
        try:
            records = sedia_records
            if records is None:
                if sedia_fetch is not None:
                    records, sedia_progress = sedia_fetch(max_sedia_pages, today=today)
                else:
                    records, sedia_progress = asyncio.run(
                        _fetch_sedia_records(max_sedia_pages, today=today)
                    )
                query = bih_open_forthcoming_query(today=today)
                _store_sedia_progress(query, sedia_progress.get("next_page"))
            sedia_created = harvest_sedia_drafts(
                records or [],
                existing=existing,
                max_drafts=max(0, max_ai_calls),
                today=today,
            )
            created.extend(sedia_created)
        except Exception as exc:
            logger.warning("SEDIA harvest nije uspio; listing nacrti ostaju: %s", exc)
            skipped.append({"url": "sedia", "reason": f"sedia_failed:{exc}"})

    return {
        "created": created,
        "skipped": skipped,
        "listings_used": listings_used,
        "pages_used": pages_used,
        "ai_used": ai_used,
        "sedia_created": len(sedia_created),
        "sedia_progress": sedia_progress,
        "queue": queue_counts(),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Harvest otvorenih poziva u nacrte.")
    parser.add_argument("--max-listings", type=int, default=int(os.getenv("HARVEST_MAX_LISTINGS_PER_RUN", DEFAULT_MAX_LISTINGS)))
    parser.add_argument("--max-pages", type=int, default=int(os.getenv("HARVEST_MAX_PAGES_PER_RUN", DEFAULT_MAX_PAGES)))
    parser.add_argument("--max-ai-calls", type=int, default=int(os.getenv("HARVEST_MAX_AI_CALLS_PER_RUN", DEFAULT_MAX_AI_CALLS)))
    parser.add_argument("--max-sedia-pages", type=int, default=int(os.getenv("HARVEST_MAX_SEDIA_PAGES_PER_RUN", DEFAULT_MAX_SEDIA_PAGES)))
    parser.add_argument("--include-sedia", action="store_true")
    parser.add_argument("--require-secrets", action="store_true")
    parser.add_argument("--report-json", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    if args.require_secrets:
        missing = secrets_missing()
        if missing:
            logger.info("Preskačem harvest: nedostaju tajne: %s", ", ".join(missing))
            return 0
    include_sedia = args.include_sedia or (os.getenv("SEDIA_DRAFTS_ENABLED") or "").strip() in {"1", "true", "yes"}
    result = run_harvest(
        max_listings=args.max_listings,
        max_pages=args.max_pages,
        max_ai_calls=args.max_ai_calls,
        max_sedia_pages=args.max_sedia_pages,
        include_sedia=include_sedia,
    )
    if args.report_json:
        args.report_json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info(
        "Harvest nacrti: %s; listinga: %s; stranica: %s; AI: %s; red: %s",
        len(result["created"]),
        result["listings_used"],
        result["pages_used"],
        result["ai_used"],
        result["queue"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
