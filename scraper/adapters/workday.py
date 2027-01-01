"""Workday (myworkdayjobs.com) public CXS JSON job-search adapter for Nordic & Canadian universities."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from scraper.fetch import send_with_retry
from scraper.models import RawJob
from scraper.safety import USER_AGENT, sanitize_public_url, sanitize_text_field

logger = logging.getLogger(__name__)

_WORKDAY_URL_RE = re.compile(
    r"https://([a-z0-9-]+)\.(wd\d+\.myworkdayjobs\.com)/(?:([a-z]{2}-[A-Z]{2})/)?([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)
_WORKDAY_HOST_RE = re.compile(r"^wd\d+\.myworkdayjobs\.com$")
_WS_RE = re.compile(r"\s+")
_SKIP_SITE_SEGMENTS = frozenset({"login", "userhome", "wday", "cxs", "en-us", "fr-ca"})
# After this many failed requests a board counts as down; asking further only prolongs rate limits.
_MAX_FAILED_REQUESTS = 3
_CONTEXT_SEARCH_TERMS = ("", "art", "design", "media", "sound", "game", "film", "workshop", "lab", "ai")


def _clean(text: str, max_len: int = 800) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


def _workday_client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        follow_redirects=False,
        transport=transport,
    )


def fetch_workday_detail(job_url: str, transport: httpx.BaseTransport | None = None) -> str:
    """Fetch the full description for a posting URL produced by extract_jobs_from_workday."""
    parsed = urlsplit(job_url)
    tenant, _, wd_host = (parsed.hostname or "").partition(".")
    site, _, ext_path = parsed.path.lstrip("/").partition("/")
    if parsed.scheme != "https" or not _WORKDAY_HOST_RE.match(wd_host) or not (tenant and site and ext_path):
        return ""
    with _workday_client(transport) as client:
        return _fetch_workday_detail(client, tenant, wd_host, site, ext_path)


def _fetch_workday_detail(
    client: httpx.Client,
    tenant: str,
    wd_host: str,
    site: str,
    ext_path: str,
) -> str:
    """Fetch full Workday CXS job detail description for an unseen posting."""
    clean_path = ext_path if ext_path.startswith("/") else "/" + ext_path
    detail_url = f"https://{tenant}.{wd_host}/wday/cxs/{tenant}/{site}{clean_path}"
    try:
        resp = client.get(detail_url)
        if resp.status_code != 200 or len(resp.content) > 1024 * 1024:
            return ""
        payload = resp.json()
    except (httpx.HTTPError, ValueError):
        return ""
    if not isinstance(payload, dict):
        return ""
    info = payload.get("jobPostingInfo")
    if not isinstance(info, dict):
        return ""
    desc = info.get("jobDescription") or ""
    deadline = info.get("endDate") or ""
    parts = [sanitize_text_field(str(desc), max_len=3400)]
    if deadline:
        parts.insert(0, f"Application deadline: {str(deadline)[:10]}")
    return _clean(" — ".join(p for p in parts if p), 3500)


def find_workday_sites(html: str, explicit_url: str | None = None) -> list[tuple[str, str, str]]:
    """Return unique (tenant, host_suffix, site) tuples found on a university's career page."""
    sources = [explicit_url or "", html or ""]
    seen: set[tuple[str, str, str]] = set()
    results: list[tuple[str, str, str]] = []
    for src in sources:
        for tenant, wd_host, _locale, site in _WORKDAY_URL_RE.findall(src):
            tenant_l = tenant.lower()
            wd_host_l = wd_host.lower()
            site_clean = site.strip("/")
            if not site_clean or site_clean.lower() in _SKIP_SITE_SEGMENTS:
                continue
            key = (tenant_l, wd_host_l, site_clean)
            if key not in seen:
                seen.add(key)
                results.append(key)
    return results


def extract_jobs_from_workday(
    sites: list[tuple[str, str, str]],
    uni_config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
    max_pages_per_term: int = 3,
    max_detail_fetches: int = 0,
    seen_urls_hint: set[str] | None = None,
    errors: list[str] | None = None,
) -> list[RawJob]:
    """Query Workday's public CXS JSON endpoint (with pagination & optional detail fetch).

    Every reason the result may be missing open postings is appended to `errors`, so callers can
    tell "this job is gone" from "this request failed".
    """
    if not sites:
        return []

    uni_id = uni_config["id"]
    context_required = bool(uni_config.get("context_required", False))
    search_terms = list(_CONTEXT_SEARCH_TERMS) if context_required else [""]
    allowed = list(uni_config.get("allowed_domains") or [])
    if "myworkdayjobs.com" not in allowed:
        allowed.append("myworkdayjobs.com")

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    known_urls = seen_urls_hint or set()
    detail_fetches = 0
    page_size = 20
    problems = errors if errors is not None else []

    with _workday_client(transport) as client:
        for tenant, wd_host, site in sites[:2]:
            api_url = f"https://{tenant}.{wd_host}/wday/cxs/{tenant}/{site}/jobs"
            base_web = f"https://{tenant}.{wd_host}/{site}"
            failed_requests = 0
            listed_all = False
            for term in search_terms:
                # Searches only return subsets of the full list, so they are needed just to reach
                # postings beyond the page cap (or to salvage some when the full list failed).
                if listed_all or failed_requests >= _MAX_FAILED_REQUESTS:
                    break
                term_pages = max_pages_per_term if term == "" else 1
                term_total: int | None = None
                for page_idx in range(term_pages):
                    offset = page_idx * page_size
                    request_body = {
                        "appliedFacets": {},
                        "limit": page_size,
                        "offset": offset,
                        "searchText": term,
                    }
                    failure = ""
                    payload: Any = None
                    try:
                        resp = send_with_retry(lambda: client.post(api_url, json=request_body))
                        if resp.status_code == 200:
                            payload = resp.json()
                        else:
                            failure = f"HTTP {resp.status_code}"
                    except (httpx.HTTPError, ValueError) as exc:
                        failure = type(exc).__name__
                    postings = payload.get("jobPostings") if isinstance(payload, dict) else None
                    if not failure and not isinstance(postings, list):
                        failure = "unexpected response"
                    if failure:
                        failed_requests += 1
                        logger.warning("Workday request failed for %s (%r, offset %s): %s", uni_id, term, offset, failure)
                        # A failed search term hides nothing the full list would not have shown
                        if term == "":
                            problems.append(f"Workday: {failure}")
                        break

                    if page_idx == 0:
                        # Only the first page reports the real total; later pages say 0
                        raw_total = payload.get("total")
                        term_total = raw_total if isinstance(raw_total, int) and raw_total > 0 else None
                    if not postings:
                        if term == "":
                            if term_total is not None and offset < term_total:
                                problems.append(f"Workday: only {offset} of {term_total} postings listed")
                            else:
                                listed_all = True
                        break

                    for item in postings:
                        if not isinstance(item, dict):
                            continue
                        title = _clean(str(item.get("title") or ""), 240)
                        ext_path = str(item.get("externalPath") or "").strip()
                        if not title or not ext_path:
                            continue
                        full_url = f"{base_web}{ext_path if ext_path.startswith('/') else '/' + ext_path}"
                        valid_url = sanitize_public_url(full_url, allowed)
                        if not valid_url or valid_url in seen_urls:
                            continue
                        seen_urls.add(valid_url)

                        loc = str(item.get("locationsText") or "").strip()
                        posted = str(item.get("postedOn") or "").strip()
                        bullets = item.get("bulletFields") or []
                        bullet_str = " | ".join(str(b) for b in bullets if b)
                        # "Posted 3 Days Ago" changes daily, so it must not reach change detection
                        index_snippet = _clean(" — ".join(p for p in [title, loc, bullet_str] if p), 900)
                        snippet = _clean(" — ".join(p for p in [index_snippet, posted] if p), 900)
                        has_detail = False

                        if (
                            max_detail_fetches > 0
                            and detail_fetches < max_detail_fetches
                            and valid_url not in known_urls
                        ):
                            detail_text = _fetch_workday_detail(client, tenant, wd_host, site, ext_path)
                            detail_fetches += 1
                            if detail_text:
                                snippet = _clean(f"{snippet} — {detail_text}", 3500)
                                has_detail = True

                        jobs.append(RawJob(
                            university_id=uni_id,
                            title=title,
                            url=valid_url,
                            snippet=snippet,
                            published_hint=posted,
                            source_kind="workday",
                            index_snippet=index_snippet,
                            has_detail=has_detail,
                        ))

                    end = offset + len(postings)
                    if len(postings) < page_size or (term_total is not None and end >= term_total):
                        listed_all = listed_all or (term == "" and end >= (term_total or 0))
                        break
                else:
                    if term == "":
                        problems.append(f"Workday: only the first {term_pages * page_size} of {term_total or 'more'} postings listed")

    return jobs
