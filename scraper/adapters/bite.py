"""BITE Bewerbermanager (b-ite.com) Jobs API v5 adapter for German universities."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from scraper.fetch import send_with_retry
from scraper.models import RawJob
from scraper.safety import USER_AGENT, sanitize_public_url

logger = logging.getLogger(__name__)

_LISTING_ATTR_RE = re.compile(
    r'data-bite-jobs-api-listing=["\']([a-zA-Z0-9_-]{2,80}):([a-zA-Z0-9_-]{2,80})(?:#[^"\']*)?["\']'
)
_CS_ASSETS_HTML_RE = re.compile(
    r'https?://cs-assets\.b-ite\.com/([a-zA-Z0-9_-]{2,80})/jobs-api\.html\b'
)
_CS_ASSETS_JS_RE = re.compile(
    r'https?://cs-assets\.b-ite\.com/([a-zA-Z0-9_-]{2,80})/jobs-api/([a-zA-Z0-9_-]{2,80})\.min\.js\b'
)
_API_KEY_RE = re.compile(r'["\']?key["\']?\s*:\s*["\']([0-9a-f]{32,64})["\']')
_INLINE_KEY_RE = re.compile(
    r'(?:["\']?key["\']?\s*:\s*|data-bite-key\s*=\s*|data-key\s*=\s*)["\']([0-9a-f]{40})["\']',
    re.IGNORECASE,
)
_BITE_LEGACY_SCRIPT_RE = re.compile(r'static\.b-ite\.com/js/jobs-api\.js', re.IGNORECASE)
_HEX40_RE = re.compile(r'["\']([0-9a-f]{40})["\']')
_WS_RE = re.compile(r"\s+")
_ISO_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BITE_SEARCH_URL = "https://jobs.b-ite.com/api/v1/postings/search"
BITE_SHARED_HOSTS = ("b-ite.com", "stelle.pro", "bewerbermanagement.net")
MAX_LISTING_JS_BYTES = 256 * 1024
MAX_RAW_POSTING_BYTES = 1024 * 1024


def _clean_text(text: str, max_len: int = 3500) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


def find_bite_listings(html: str) -> list[tuple[str, str]]:
    """Return unique (customer, target) pairs from BITE attributes, iframes, or asset scripts."""
    if not html:
        return []
    seen: set[tuple[str, str]] = set()
    results: list[tuple[str, str]] = []
    for customer, target in _LISTING_ATTR_RE.findall(html):
        pair = (customer, target)
        if pair not in seen:
            seen.add(pair)
            results.append(pair)
    for customer, target in _CS_ASSETS_JS_RE.findall(html):
        pair = (customer, target)
        if pair not in seen:
            seen.add(pair)
            results.append(pair)
    for customer in _CS_ASSETS_HTML_RE.findall(html):
        pair = (customer, "main-listing")
        if pair not in seen:
            seen.add(pair)
            results.append(pair)
    return results


def find_bite_inline_keys(html: str) -> list[str]:
    """Extract inline 40-hex BITE API keys from pages using legacy static.b-ite.com/js/jobs-api.js."""
    if not html or not _BITE_LEGACY_SCRIPT_RE.search(html):
        return []
    keys: list[str] = []
    seen: set[str] = set()
    for key in _INLINE_KEY_RE.findall(html):
        if key not in seen:
            seen.add(key)
            keys.append(key)
    if not keys:
        for key in _HEX40_RE.findall(html):
            if key not in seen:
                seen.add(key)
                keys.append(key)
    return keys[:3]


def _fetch_bite_api_keys(
    listings: list[tuple[str, str]],
    client: httpx.Client,
    errors: list[str],
) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for customer, target in listings:
        js_url = f"https://cs-assets.b-ite.com/{customer}/jobs-api/{target}.min.js"
        try:
            resp = send_with_retry(lambda: client.get(js_url))
            if resp.status_code != 200 or len(resp.content) > MAX_LISTING_JS_BYTES:
                # A missing script is an outdated widget, not an outage
                if resp.status_code not in (200, 404, 410):
                    errors.append(f"BITE widget: HTTP {resp.status_code}")
                continue
            found = _API_KEY_RE.findall(resp.text)
            if not found:
                # Some minified BITE bundles hoist the 40-hex key into a variable (`var p="...",createClient({key:p})`)
                found = _HEX40_RE.findall(resp.text)[:3]
            for key in found:
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        except httpx.HTTPError as exc:
            logger.warning("BITE listing JS fetch failed for %s: %s", js_url, exc)
            errors.append(f"BITE widget: {type(exc).__name__}")
    return keys


def _effective_domains(uni_config: dict[str, Any]) -> list[str]:
    """University allowlist plus BITE's shared hosting domains."""
    domains = list(uni_config.get("allowed_domains") or [])
    domains.extend(host for host in BITE_SHARED_HOSTS if host not in domains)
    return domains


def _bite_client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html, text/javascript;q=0.8, */*;q=0.5",
        },
        follow_redirects=False,
        transport=transport,
    )


def fetch_bite_detail(
    posting_url: str,
    uni_config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Fetch the full body of a single BITE posting ("" when unavailable)."""
    with _bite_client(transport) as client:
        return _fetch_raw_posting_text(posting_url, _effective_domains(uni_config), client)


def _fetch_raw_posting_text(
    posting_url: str,
    effective_domains: list[str],
    client: httpx.Client,
) -> str:
    raw_url = sanitize_public_url(f"{posting_url.rstrip('/')}/raw", effective_domains)
    if not raw_url:
        return ""
    try:
        resp = client.get(raw_url)
        if resp.status_code != 200 or len(resp.content) > MAX_RAW_POSTING_BYTES:
            return ""
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup.find_all(["script", "style", "noscript"]):
            tag.decompose()
        return _clean_text(soup.get_text(" ", strip=True), 3500)
    except httpx.HTTPError as exc:
        logger.debug("BITE raw posting fetch failed for %s: %s", raw_url, exc)
        return ""


def extract_jobs_from_bite(
    listings: list[tuple[str, str]],
    uni_config: dict[str, Any],
    max_detail_fetches: int = 15,
    transport: httpx.BaseTransport | None = None,
    extra_keys: list[str] | None = None,
    seen_urls_hint: set[str] | None = None,
    errors: list[str] | None = None,
    empty_boards: list[str] | None = None,
) -> list[RawJob]:
    """Query BITE's structured JSON Jobs API v5 for all discovered widgets on a university page.

    Every reason the result may be missing open postings is appended to `errors`; the key of every
    board that answered "no open postings" is appended to `empty_boards`.

    Note: Deliberately ignores BITE's `keywords` field because employers often attach
    school-wide SEO keywords to every posting (even administrative roles).
    """
    if not listings and not extra_keys:
        return []

    uni_id = uni_config["id"]
    effective_domains = _effective_domains(uni_config)

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    known_urls = seen_urls_hint or set()
    detail_fetches = 0
    problems = errors if errors is not None else []

    with _bite_client(transport) as client:
        api_keys = _fetch_bite_api_keys(listings, client, problems)
        for k in extra_keys or []:
            if k not in api_keys:
                api_keys.append(k)

        collected: list[tuple[str, str, str, str]] = []
        for key in api_keys:
            try:
                resp = send_with_retry(
                    lambda: client.post(
                        BITE_SEARCH_URL,
                        headers={"Content-Type": "application/json", "Accept": "application/json"},
                        json={"key": key, "channel": 0, "locale": "de"},
                    )
                )
                if resp.status_code != 200:
                    logger.warning("BITE search HTTP %s for %s", resp.status_code, uni_id)
                    problems.append(f"BITE search: HTTP {resp.status_code}")
                    continue
                payload = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("BITE search failed for %s: %s", uni_id, exc)
                problems.append(f"BITE search: {type(exc).__name__}")
                continue

            postings = payload.get("jobPostings") if isinstance(payload, dict) else None
            page = payload.get("page") if isinstance(payload, dict) else None
            total = page.get("total") if isinstance(page, dict) else None
            if total == 0 and not postings:
                # An empty board has no jobPostings field at all
                if empty_boards is not None:
                    empty_boards.append(key)
                continue
            if not isinstance(postings, list):
                problems.append("BITE search: unexpected response")
                continue
            if isinstance(total, int) and total > len(postings):
                problems.append(f"BITE search: only {len(postings)} of {total} postings listed")

            for item in postings:
                if not isinstance(item, dict):
                    continue
                title = _clean_text(str(item.get("title") or ""), 260)
                raw_url = str(item.get("url") or "").strip()
                valid_url = sanitize_public_url(raw_url, effective_domains)
                if not title or not valid_url or valid_url in seen_urls:
                    continue
                seen_urls.add(valid_url)

                ends_on = str(item.get("endsOn") or "")[:10]
                published_hint = f"Bewerbungsfrist: {ends_on}" if _ISO_PREFIX_RE.match(ends_on) else ""
                snippet = _clean_text(str(item.get("description") or ""), 1200)
                collected.append((title, valid_url, snippet, published_hint))

        # Prioritize unseen postings for raw detail fetches so old jobs don't starve new ones
        collected.sort(key=lambda row: (row[1] in known_urls,))

        for title, valid_url, listing_snippet, published_hint in collected:
            snippet = listing_snippet
            has_detail = False
            if detail_fetches < max_detail_fetches and valid_url not in known_urls:
                raw_text = _fetch_raw_posting_text(valid_url, effective_domains, client)
                detail_fetches += 1
                has_detail = bool(raw_text)
                if len(raw_text) > len(snippet):
                    snippet = raw_text

            jobs.append(RawJob(
                university_id=uni_id,
                title=title,
                url=valid_url,
                snippet=snippet,
                published_hint=published_hint,
                source_kind="bite",
                index_snippet=listing_snippet,
                has_detail=has_detail,
            ))

    return jobs
