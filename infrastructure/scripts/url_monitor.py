#!/usr/bin/env python3
"""Daily monitor for newly published grant calls.

The URL list lives in data/monitor_urls.json. State is a JSON file so the
GitHub Actions workflow can persist it without paid services or new secrets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_URLS_FILE = REPO_ROOT / "data" / "monitor_urls.json"
DEFAULT_STATE_FILE = REPO_ROOT / "data" / "url_monitor_state.json"
DEFAULT_TIMEOUT = 20
DEFAULT_RETRIES = 3
DEFAULT_DELAY = 1.0
NON_RETRYABLE_HTTP = {401, 403, 412}
# Competitor/aggregator hosts must not be added as monitored publishers.
# Existing monitor entries that predate this list stay until an owner removes them.
BLOCKED_SOURCE_HOSTS = (
    "bhgrant.ba",
    "grantedai.com",
    "mreza-mira.net",
    "studomat.ba",
    "eumogucnosti.rs",
    "star.study",
)
DISCOURAGED_AGGREGATOR_HOSTS = (
    "webalkans.eu",
    "euresurs.ba",
    "eufondovikonkursi.com",
)
USER_AGENT_FALLBACK = (
    "FinAssistBH-url-monitor/1.0 "
    "(+https://github.com/dinohatibovic/EU_Funds_and_Grants_AI; javni pozivi)"
)

CALL_KEYWORDS = (
    "javni poziv",
    "javni natječaj",
    "javni natjecaj",
    "javni konkurs",
    "natječaj",
    "natjecaj",
    "konkurs",
    "poziv za",
    "grant",
    "call for",
    "open call",
    "opportunity",
    "tender",
)
LISTING_HINTS = (
    "javni-poziv",
    "javni_poziv",
    "javnipoziv",
    "javni-pozivi",
    "konkurs",
    "natjecaj",
    "natječaj",
    "calls",
    "pozivi",
    "tender",
)
SKIP_SCHEMES = ("javascript:", "mailto:", "tel:")
SKIP_PATH_BITS = (
    "/feed",
    "/wp-json",
    "/login",
    "/cart",
    "facebook.com",
    "twitter.com",
    "instagram.com",
    "youtube.com",
)
DATE_PATTERNS = (
    re.compile(r"\b(\d{1,2}\.\d{1,2}\.\d{4})\b"),
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
)

logger = logging.getLogger("url_monitor")


@dataclass
class CallEntry:
    title: str
    url: str
    date: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {"title": self.title, "url": self.url, "date": self.date}


@dataclass
class SiteResult:
    site_id: str
    name: str
    url: str
    ok: bool
    entries: list[CallEntry] = field(default_factory=list)
    error: str | None = None
    skipped_robots: bool = False
    content_hash: str | None = None


FetchFn = Callable[[str, str, float], tuple[int, str, str]]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _hostname(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        return host[4:]
    return host


def _host_matches(url: str, hosts: tuple[str, ...]) -> bool:
    host = _hostname(url)
    return any(host == blocked or host.endswith("." + blocked) for blocked in hosts)


def is_blocked_source_url(url: str) -> bool:
    return _host_matches(url, BLOCKED_SOURCE_HOSTS)


def is_discouraged_aggregator_url(url: str) -> bool:
    return _host_matches(url, DISCOURAGED_AGGREGATOR_HOSTS)


def site_is_fetchable(site: dict) -> bool:
    """Return True when the daily monitor may request this source."""
    if site.get("enabled") is False:
        return False
    if site.get("needs_manual_check") is True:
        return False
    url = (site.get("url") or "").strip()
    return bool(url)


def fetchable_sites(config: dict) -> list[dict]:
    return [site for site in config.get("sites") or [] if site_is_fetchable(site)]


def load_monitor_config(path: Path = DEFAULT_URLS_FILE) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    sites = payload.get("sites")
    if not isinstance(sites, list) or not sites:
        raise ValueError("monitor_urls.json mora sadržavati listu sites")
    ids = [site.get("id") for site in sites]
    if any(not site_id for site_id in ids):
        raise ValueError("monitor_urls.json ima zapis bez id vrijednosti")
    if len(ids) != len(set(ids)):
        raise ValueError("monitor_urls.json ima duplicirane id vrijednosti")

    seen_urls: set[str] = set()
    for site in sites:
        url = (site.get("url") or "").strip()
        fetchable = site_is_fetchable(site)
        if fetchable and not url:
            raise ValueError(f"{site['id']}: uključeni izvor mora imati URL")
        if url:
            if is_blocked_source_url(url):
                raise ValueError(f"{site['id']}: agregator ili zabranjeni izvor nije dozvoljen")
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"{site['id']}: URL mora biti http(s)")
            if fetchable and parsed.scheme != "https":
                raise ValueError(f"{site['id']}: automatsko praćenje zahtijeva https URL")
            normalized = normalize_url(url)
            if normalized in seen_urls:
                raise ValueError(f"{site['id']}: duplicirani URL {url}")
            seen_urls.add(normalized)
        elif fetchable:
            raise ValueError(f"{site['id']}: uključeni izvor mora imati URL")
        if site.get("enabled") is False and not site.get("needs_manual_check"):
            raise ValueError(
                f"{site['id']}: isključeni izvor mora biti označen needs_manual_check"
            )
    return payload


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "seeded": False, "sites": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def normalize_url(url: str) -> str:
    cleaned, _frag = urldefrag(url.strip())
    parsed = urlparse(cleaned)
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    normalized = parsed._replace(path=path, fragment="").geturl()
    return normalized


def build_ssl_context(extra_certs: list[bytes] | None = None) -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    if extra_certs:
        for cert in extra_certs:
            context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(cert))
    return context


def _is_incomplete_chain(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "unable to get local issuer certificate" in text or "certificate verify failed" in text


def _peer_certificate_der(hostname: str, timeout: float) -> bytes:
    """Read the leaf certificate so a missing intermediate can be fetched.

    The subsequent content request still verifies the chain. This peek is
    used only after a verified request failed because the chain was incomplete.
    """
    peek = ssl.create_default_context()
    peek.check_hostname = False
    peek.verify_mode = ssl.CERT_NONE
    with ssl.create_connection((hostname, 443), timeout=timeout) as sock:
        with peek.wrap_socket(sock, server_hostname=hostname) as wrapped:
            cert = wrapped.getpeercert(binary_form=True)
    if not cert:
        raise ssl.SSLError("nije moguće pročitati certifikat poslužitelja")
    return cert


def _aia_issuer_urls(cert_der: bytes) -> list[str]:
    try:
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend
        from cryptography.x509.oid import AuthorityInformationAccessOID
    except ImportError:
        return []

    cert = x509.load_der_x509_certificate(cert_der, default_backend())
    try:
        aia = cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess)
    except x509.ExtensionNotFound:
        return []
    urls: list[str] = []
    for desc in aia.value:
        if desc.access_method == AuthorityInformationAccessOID.CA_ISSUERS:
            value = desc.access_location.value
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                urls.append(value)
    return urls


def fetch_missing_intermediates(hostname: str, timeout: float, user_agent: str) -> list[bytes]:
    leaf = _peer_certificate_der(hostname, timeout)
    intermediates: list[bytes] = []
    for issuer_url in _aia_issuer_urls(leaf):
        request = Request(issuer_url, headers={"User-Agent": user_agent})
        with urlopen(request, timeout=timeout, context=build_ssl_context()) as response:
            payload = response.read()
        if b"BEGIN CERTIFICATE" in payload:
            intermediates.append(ssl.PEM_cert_to_DER_cert(payload.decode("ascii", "replace")))
        else:
            intermediates.append(payload)
    return intermediates


def default_fetch(
    url: str,
    user_agent: str,
    timeout: float,
    *,
    allow_incomplete_chain: bool = False,
) -> tuple[int, str, str]:
    request = Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    context = build_ssl_context()
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            body = response.read().decode(response.headers.get_content_charset() or "utf-8", "replace")
            return response.getcode() or 200, response.geturl(), body
    except URLError as exc:
        if not (allow_incomplete_chain and _is_incomplete_chain(exc)):
            raise
        hostname = urlparse(url).hostname
        if not hostname:
            raise
        extras = fetch_missing_intermediates(hostname, timeout, user_agent)
        repaired = build_ssl_context(extras)
        with urlopen(request, timeout=timeout, context=repaired) as response:
            body = response.read().decode(response.headers.get_content_charset() or "utf-8", "replace")
            return response.getcode() or 200, response.geturl(), body


def fetch_with_retries(
    url: str,
    user_agent: str,
    timeout: float,
    retries: int,
    fetch_fn: FetchFn,
    sleeper: Callable[[float], None] = time.sleep,
) -> tuple[int, str, str]:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return fetch_fn(url, user_agent, timeout)
        except HTTPError as exc:
            last_error = exc
            if exc.code in NON_RETRYABLE_HTTP or attempt == retries:
                break
            sleeper(min(2 ** (attempt - 1), 8))
        except (URLError, TimeoutError, ssl.SSLError, OSError) as exc:
            last_error = exc
            if attempt == retries:
                break
            sleeper(min(2 ** (attempt - 1), 8))
    assert last_error is not None
    raise last_error


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._following: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href")
        self._href = href or ""
        self._text = []

    def handle_endtag(self, tag: str) -> None:
        if tag != "a" or self._href is None:
            return
        title = " ".join("".join(self._text).split())
        nearby: list[str] = []
        self.links.append((self._href, title, ""))
        self._following.append(nearby)
        self._href = None
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)
            return
        stripped = data.strip()
        if stripped and self._following:
            self._following[-1].append(stripped)

    def close(self) -> None:
        super().close()
        rebuilt: list[tuple[str, str, str]] = []
        for index, (href, title, _nearby) in enumerate(self.links):
            nearby = " ".join(self._following[index][:8]) if index < len(self._following) else ""
            rebuilt.append((href, title, nearby))
        self.links = rebuilt


def _looks_like_call(title: str, href: str, listing_page: bool) -> bool:
    haystack = f"{title} {href}".lower()
    if any(keyword in haystack for keyword in CALL_KEYWORDS):
        return True
    if listing_page and title and len(title) >= 12:
        return True
    return False


def _extract_date(text: str) -> str | None:
    for pattern in DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def extract_calls(html: str, page_url: str, selectors: dict | None = None) -> list[CallEntry]:
    if selectors:
        selected = _extract_with_selectors(html, page_url, selectors)
        if selected:
            return selected

    parser = _AnchorParser()
    parser.feed(html)
    parser.close()
    listing_page = any(hint in page_url.lower() for hint in LISTING_HINTS)
    found: dict[str, CallEntry] = {}
    for href, title, nearby in parser.links:
        if not href or href.startswith(SKIP_SCHEMES) or href.startswith("#"):
            continue
        absolute = normalize_url(urljoin(page_url, href))
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        lowered = absolute.lower()
        if any(bit in lowered for bit in SKIP_PATH_BITS):
            continue
        if not title:
            continue
        if not _looks_like_call(title, absolute, listing_page):
            continue
        if absolute == normalize_url(page_url):
            continue
        found[absolute] = CallEntry(
            title=title,
            url=absolute,
            date=_extract_date(f"{title} {nearby}"),
        )
    return list(found.values())


def _extract_with_selectors(html: str, page_url: str, selectors: dict) -> list[CallEntry]:
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return []

    soup = BeautifulSoup(html, "html.parser")
    item_selector = selectors.get("item")
    if not item_selector:
        return []
    entries: list[CallEntry] = []
    for item in soup.select(item_selector):
        link_selector = selectors.get("link", "a")
        title_selector = selectors.get("title", link_selector)
        date_selector = selectors.get("date")
        link_el = item.select_one(link_selector)
        title_el = item.select_one(title_selector)
        if link_el is None or not link_el.get("href"):
            continue
        title = (title_el.get_text(" ", strip=True) if title_el else link_el.get_text(" ", strip=True))
        if not title:
            continue
        date_text = ""
        if date_selector:
            date_el = item.select_one(date_selector)
            if date_el:
                date_text = date_el.get_text(" ", strip=True)
        entries.append(
            CallEntry(
                title=title,
                url=normalize_url(urljoin(page_url, link_el["href"])),
                date=_extract_date(date_text) or _extract_date(item.get_text(" ", strip=True)),
            )
        )
    return entries


def content_fingerprint(*parts: str | None) -> str:
    payload = "||".join(part or "" for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _feed_candidates(page_url: str) -> list[str]:
    parsed = urlparse(page_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    trimmed = page_url.rstrip("/")
    return [
        f"{trimmed}/feed",
        f"{trimmed}/rss",
        f"{origin}/feed",
        f"{origin}/rss.xml",
        f"{origin}/sitemap.xml",
    ]


def parse_feed_entries(body: str, page_url: str) -> list[CallEntry]:
    entries: list[CallEntry] = []
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return entries

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    for node in root.iter():
        if local(node.tag) not in {"item", "entry", "url"}:
            continue
        title = ""
        href = ""
        date = None
        for child in list(node):
            name = local(child.tag)
            text = (child.text or "").strip()
            if name in {"title", "loc"} and not title and name == "title":
                title = text
            if name in {"link", "loc", "id"}:
                href = child.attrib.get("href") or text or href
            if name in {"pubdate", "updated", "published", "lastmod"}:
                date = _extract_date(text) or date
        if not href:
            continue
        absolute = normalize_url(urljoin(page_url, href))
        if not title:
            title = absolute
        if _looks_like_call(title, absolute, True):
            entries.append(CallEntry(title=title, url=absolute, date=date))
    return entries


def discover_feed_entries(
    page_url: str,
    *,
    user_agent: str,
    timeout: float,
    fetch_fn: FetchFn,
    robots: RobotsCache | None = None,
    delay: float = 0.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> list[CallEntry]:
    found: dict[str, CallEntry] = {}
    candidates = _feed_candidates(page_url)
    for index, feed_url in enumerate(candidates):
        if robots is not None and not robots.allowed(feed_url):
            continue
        try:
            _status, final_url, body = fetch_fn(feed_url, user_agent, timeout)
        except Exception:
            continue
        if not body or "<" not in body[:200]:
            continue
        for entry in parse_feed_entries(body, final_url or feed_url):
            found[entry.url] = entry
        if delay and index < len(candidates) - 1:
            sleeper(delay)
    return list(found.values())


class RobotsCache:
    def __init__(
        self,
        user_agent: str,
        timeout: float,
        fetch_fn: FetchFn,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.fetch_fn = fetch_fn
        self._parsers: dict[str, RobotFileParser | None] = {}
        self._delays: dict[str, float] = {}

    def allowed(self, url: str) -> bool:
        parser = self._parser_for(url)
        if parser is None:
            return True
        return parser.can_fetch(self.user_agent, url)

    def crawl_delay(self, url: str) -> float | None:
        origin = _origin(url)
        if origin not in self._parsers:
            self._parser_for(url)
        return self._delays.get(origin)

    def _parser_for(self, url: str) -> RobotFileParser | None:
        origin = _origin(url)
        if origin in self._parsers:
            return self._parsers[origin]
        robots_url = f"{origin}/robots.txt"
        parser = RobotFileParser()
        parser.set_url(robots_url)
        try:
            _status, _final, body = self.fetch_fn(robots_url, self.user_agent, self.timeout)
            parser.parse(body.splitlines())
            delay = parser.crawl_delay(self.user_agent)
            if delay:
                self._delays[origin] = float(delay)
            self._parsers[origin] = parser
            return parser
        except Exception:
            # Missing robots.txt is treated as allow, which matches common crawler practice.
            self._parsers[origin] = None
            return None


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def check_site(
    site: dict,
    *,
    user_agent: str,
    timeout: float,
    retries: int,
    fetch_fn: FetchFn,
    robots: RobotsCache,
    sleeper: Callable[[float], None] = time.sleep,
    delay: float = 0.0,
) -> SiteResult:
    site_id = site["id"]
    name = site.get("name") or site_id
    url = (site.get("url") or "").strip()
    fetch_url = urldefrag(url)[0]
    if not site_is_fetchable(site):
        return SiteResult(
            site_id=site_id,
            name=name,
            url=url or "",
            ok=False,
            error="izvor je isključen iz automatskog dohvata; potrebna ručna provjera",
        )
    if not robots.allowed(fetch_url):
        return SiteResult(
            site_id=site_id,
            name=name,
            url=url,
            ok=False,
            error="robots.txt zabranjuje pristup",
            skipped_robots=True,
        )
    try:
        _status, final_url, html = fetch_with_retries(
            fetch_url,
            user_agent,
            timeout,
            retries,
            fetch_fn,
            sleeper=sleeper,
        )
        page_url = final_url or fetch_url
        entries = extract_calls(html, page_url, site.get("selectors"))
        entries.extend(
            discover_feed_entries(
                page_url,
                user_agent=user_agent,
                timeout=timeout,
                fetch_fn=fetch_fn,
                robots=robots,
                delay=delay,
                sleeper=sleeper,
            )
        )
        deduped: dict[str, CallEntry] = {}
        for entry in entries:
            deduped[entry.url] = entry
        listing_hash = hashlib.sha256(html.encode("utf-8", "replace")).hexdigest()
        return SiteResult(
            site_id=site_id,
            name=name,
            url=url,
            ok=True,
            entries=list(deduped.values()),
            content_hash=listing_hash,
        )
    except Exception as exc:
        return SiteResult(
            site_id=site_id,
            name=name,
            url=url,
            ok=False,
            error=str(exc),
        )


def diff_against_state(
    results: list[SiteResult],
    previous: dict,
    *,
    now: str | None = None,
) -> tuple[dict, dict]:
    now = now or utc_now()
    seeded = bool(previous.get("seeded"))
    previous_sites = previous.get("sites") or {}
    new_calls: list[dict] = []
    changed_calls: list[dict] = []
    down_sites: list[dict] = []
    recovered_sites: list[dict] = []
    next_sites: dict = {}

    for result in results:
        old = previous_sites.get(result.site_id) or {}
        old_entries = old.get("entries") or {}
        was_ok = old.get("ok", True)
        if result.ok:
            current_entries = {}
            for entry in result.entries:
                previous_entry = old_entries.get(entry.url) or {}
                first_seen = previous_entry.get("first_seen", now)
                fingerprint = content_fingerprint(entry.title, entry.date, entry.url)
                current_entries[entry.url] = {
                    "title": entry.title,
                    "date": entry.date,
                    "first_seen": first_seen,
                    "content_hash": fingerprint,
                }
                payload = {
                    "site_id": result.site_id,
                    "site_name": result.name,
                    "site_url": result.url,
                    "title": entry.title,
                    "url": entry.url,
                    "date": entry.date,
                }
                if seeded and entry.url not in old_entries:
                    new_calls.append(payload)
                elif seeded and previous_entry:
                    old_hash = previous_entry.get("content_hash") or content_fingerprint(
                        previous_entry.get("title"),
                        previous_entry.get("date"),
                        entry.url,
                    )
                    if old_hash != fingerprint:
                        changed_calls.append(payload)
            if seeded and old.get("content_hash") and result.content_hash:
                if old.get("content_hash") != result.content_hash and not any(
                    item["site_id"] == result.site_id for item in changed_calls
                ):
                    changed_calls.append(
                        {
                            "site_id": result.site_id,
                            "site_name": result.name,
                            "site_url": result.url,
                            "title": result.name,
                            "url": result.url,
                            "date": None,
                            "listing_changed": True,
                        }
                    )
            if seeded and not was_ok:
                recovered_sites.append(
                    {"site_id": result.site_id, "site_name": result.name, "site_url": result.url}
                )
            next_sites[result.site_id] = {
                "url": result.url,
                "name": result.name,
                "ok": True,
                "last_error": None,
                "entries": current_entries,
                "content_hash": result.content_hash,
            }
        else:
            if seeded and was_ok:
                down_sites.append(
                    {
                        "site_id": result.site_id,
                        "site_name": result.name,
                        "site_url": result.url,
                        "error": result.error,
                    }
                )
            next_sites[result.site_id] = {
                "url": result.url,
                "name": result.name,
                "ok": False,
                "last_error": result.error,
                "entries": old_entries,
            }

    state = {
        "version": 1,
        "seeded": True,
        "updated_at": now,
        "sites": next_sites,
    }
    report = {
        "seeded_this_run": not seeded,
        "new_calls": new_calls,
        "changed_calls": changed_calls,
        "down_sites": down_sites,
        "recovered_sites": recovered_sites,
        "checked": len(results),
        "failed": sum(1 for result in results if not result.ok),
    }
    return state, report


def run_monitor(
    *,
    urls_file: Path = DEFAULT_URLS_FILE,
    state_file: Path = DEFAULT_STATE_FILE,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    delay: float = DEFAULT_DELAY,
    fetch_fn: FetchFn | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict:
    config = load_monitor_config(urls_file)
    user_agent = config.get("user_agent") or USER_AGENT_FALLBACK
    previous = load_state(state_file)

    def bound_fetch(url: str, agent: str, request_timeout: float) -> tuple[int, str, str]:
        allow = any(
            site.get("tls_incomplete_chain")
            and urlparse(site.get("url") or "").hostname == urlparse(url).hostname
            for site in config["sites"]
        ) or urlparse(url).hostname == "fmpvs.gov.ba"
        if fetch_fn is not None:
            return fetch_fn(url, agent, request_timeout)
        return default_fetch(
            url,
            agent,
            request_timeout,
            allow_incomplete_chain=allow,
        )

    robots = RobotsCache(user_agent, timeout, bound_fetch)
    results: list[SiteResult] = []
    active_sites = fetchable_sites(config)
    skipped = len(config["sites"]) - len(active_sites)
    if skipped:
        logger.info("Preskočeno izvora za ručnu provjeru: %s", skipped)
    for index, site in enumerate(active_sites):
        result = check_site(
            site,
            user_agent=user_agent,
            timeout=timeout,
            retries=retries,
            fetch_fn=bound_fetch,
            robots=robots,
            sleeper=sleeper,
            delay=delay,
        )
        results.append(result)
        if result.ok:
            logger.info("%s: %s poziva", site["id"], len(result.entries))
        else:
            logger.warning("%s: %s", site["id"], result.error)
        if index < len(active_sites) - 1:
            wait = robots.crawl_delay(site.get("url") or "") or delay
            sleeper(wait)

    state, report = diff_against_state(results, previous)
    save_state(state_file, state)
    return report


def build_issue_body(report: dict) -> str:
    lines = [
        "Dnevni pregled javnih poziva koje prati FinAssistBH.",
        "",
    ]
    new_calls = report.get("new_calls") or []
    changed_calls = report.get("changed_calls") or []
    down_sites = report.get("down_sites") or []
    if new_calls:
        lines.append("## Novi pozivi")
        lines.append("")
        for call in new_calls:
            date = f" ({call['date']})" if call.get("date") else ""
            lines.append(
                f"- **{call['title']}**{date}  "
                f"Izvor: {call['site_name']} — {call['site_url']}  "
                f"Link: {call['url']}"
            )
            lines.append("")
    if changed_calls:
        lines.append("## Izmijenjeni pozivi")
        lines.append("")
        for call in changed_calls:
            date = f" ({call['date']})" if call.get("date") else ""
            lines.append(
                f"- **{call['title']}**{date}  "
                f"Izvor: {call['site_name']} — {call['site_url']}  "
                f"Link: {call['url']}"
            )
        lines.append("")
    if down_sites:
        lines.append("## Stranice koje nisu dostupne")
        lines.append("")
        for site in down_sites:
            lines.append(
                f"- {site['site_name']} ({site['site_url']}): {site.get('error') or 'nepoznata greška'}"
            )
        lines.append("")
    if not new_calls and not changed_calls and not down_sites:
        lines.append("Nema novih poziva ni novih prekida dostupnosti.")
        lines.append("")
    lines.append(f"Provjereno stranica: {report.get('checked', 0)}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prati nove javne pozive na službenim stranicama.")
    parser.add_argument("--urls-file", type=Path, default=DEFAULT_URLS_FILE)
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE)
    parser.add_argument("--report-json", type=Path)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    report = run_monitor(
        urls_file=args.urls_file,
        state_file=args.state_file,
        timeout=args.timeout,
        retries=args.retries,
        delay=args.delay,
    )
    if args.report_json:
        args.report_json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if report["seeded_this_run"]:
        logger.info("Prvo pokretanje: stanje je spremljeno, issue se ne otvara.")
    else:
        logger.info(
            "Novi pozivi: %s; nedostupne stranice: %s",
            len(report["new_calls"]),
            len(report["down_sites"]),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
