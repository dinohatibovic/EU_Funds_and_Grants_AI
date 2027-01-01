"""Deduplicate draft calls by official URL and title similarity."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlparse, urlunparse

DEFAULT_TITLE_THRESHOLD = 0.88


def normalize_call_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse(("https" if parsed.scheme in {"http", "https"} else parsed.scheme, host, path, "", "", ""))


def normalize_title(title: str) -> str:
    text = (title or "").casefold()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def title_similarity(left: str, right: str) -> float:
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def find_duplicate_call(
    *,
    url: str,
    title: str,
    existing: list[dict[str, Any]],
    threshold: float = DEFAULT_TITLE_THRESHOLD,
) -> dict[str, Any] | None:
    wanted_url = normalize_call_url(url)
    for record in existing:
        existing_url = normalize_call_url(str(record.get("url") or ""))
        if wanted_url and existing_url and wanted_url == existing_url:
            return record
        if title_similarity(title, str(record.get("title") or "")) >= threshold:
            return record
    return None
