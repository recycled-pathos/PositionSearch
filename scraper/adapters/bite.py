"""BITE Bewerbermanager (b-ite.com) Jobs API v5 adapter for German universities."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from scraper.models import RawJob
from scraper.safety import USER_AGENT, sanitize_public_url

logger = logging.getLogger(__name__)

_LISTING_ATTR_RE = re.compile(
    r'data-bite-jobs-api-listing=["\']([a-zA-Z0-9_-]{2,80}):([a-zA-Z0-9_-]{2,80})(?:#[^"\']*)?["\']'
)
_API_KEY_RE = re.compile(r'key\s*:\s*["\']([0-9a-f]{32,64})["\']')
_WS_RE = re.compile(r"\s+")
_ISO_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BITE_SEARCH_URL = "https://jobs.b-ite.com/api/v1/postings/search"
MAX_LISTING_JS_BYTES = 256 * 1024
MAX_RAW_POSTING_BYTES = 1024 * 1024


def _clean_text(text: str, max_len: int = 3500) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


def find_bite_listings(html: str) -> list[tuple[str, str]]:
    """Return unique (customer, target) pairs declared via data-bite-jobs-api-listing."""
    if not html:
        return []
    seen: set[tuple[str, str]] = set()
    results: list[tuple[str, str]] = []
    for customer, target in _LISTING_ATTR_RE.findall(html):
        pair = (customer, target)
        if pair not in seen:
            seen.add(pair)
            results.append(pair)
    return results


def _fetch_bite_api_keys(
    listings: list[tuple[str, str]],
    client: httpx.Client,
) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for customer, target in listings:
        js_url = f"https://cs-assets.b-ite.com/{customer}/jobs-api/{target}.min.js"
        try:
            resp = client.get(js_url)
            if resp.status_code != 200 or len(resp.content) > MAX_LISTING_JS_BYTES:
                continue
            for key in _API_KEY_RE.findall(resp.text):
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        except httpx.HTTPError as exc:
            logger.debug("BITE listing JS fetch failed for %s: %s", js_url, exc)
    return keys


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
) -> list[RawJob]:
    """Query BITE's structured JSON Jobs API v5 for all discovered widgets on a university page.

    Note: Deliberately ignores BITE's `keywords` field because employers often attach
    school-wide SEO keywords to every posting (even administrative roles).
    """
    if not listings:
        return []

    uni_id = uni_config["id"]
    effective_domains = list(uni_config.get("allowed_domains") or [])
    if "b-ite.com" not in effective_domains:
        effective_domains.append("b-ite.com")

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    detail_fetches = 0

    with httpx.Client(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html, text/javascript;q=0.8, */*;q=0.5",
        },
        follow_redirects=False,
        transport=transport,
    ) as client:
        api_keys = _fetch_bite_api_keys(listings, client)
        for key in api_keys:
            try:
                resp = client.post(
                    BITE_SEARCH_URL,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json={"key": key, "channel": 0, "locale": "de"},
                )
                if resp.status_code != 200:
                    logger.debug("BITE search HTTP %s for %s", resp.status_code, uni_id)
                    continue
                payload = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                logger.debug("BITE search failed for %s: %s", uni_id, exc)
                continue

            postings = payload.get("jobPostings") if isinstance(payload, dict) else None
            if not isinstance(postings, list):
                continue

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
                if detail_fetches < max_detail_fetches:
                    raw_text = _fetch_raw_posting_text(valid_url, effective_domains, client)
                    detail_fetches += 1
                    if len(raw_text) > len(snippet):
                        snippet = raw_text

                jobs.append(RawJob(
                    university_id=uni_id,
                    title=title,
                    url=valid_url,
                    snippet=snippet,
                    published_hint=published_hint,
                    source_kind="bite",
                ))

    return jobs
