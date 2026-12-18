"""Workday (myworkdayjobs.com) public CXS JSON job-search adapter for Nordic & Canadian universities."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from scraper.models import RawJob
from scraper.safety import USER_AGENT, sanitize_public_url

logger = logging.getLogger(__name__)

_WORKDAY_URL_RE = re.compile(
    r"https://([a-z0-9-]+)\.(wd\d+\.myworkdayjobs\.com)/(?:([a-z]{2}-[A-Z]{2})/)?([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")
_SKIP_SITE_SEGMENTS = frozenset({"login", "userhome", "wday", "cxs", "en-us", "fr-ca"})


def _clean(text: str, max_len: int = 800) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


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
) -> list[RawJob]:
    """Query Workday's public CXS JSON endpoint for active university job postings."""
    if not sites:
        return []

    uni_id = uni_config["id"]
    context_required = bool(uni_config.get("context_required", False))
    search_terms = ["", "art", "design", "media"] if context_required else [""]
    allowed = list(uni_config.get("allowed_domains") or [])
    if "myworkdayjobs.com" not in allowed:
        allowed.append("myworkdayjobs.com")

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()

    with httpx.Client(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        follow_redirects=False,
        transport=transport,
    ) as client:
        for tenant, wd_host, site in sites[:2]:
            api_url = f"https://{tenant}.{wd_host}/wday/cxs/{tenant}/{site}/jobs"
            base_web = f"https://{tenant}.{wd_host}/{site}"
            for term in search_terms:
                try:
                    resp = client.post(
                        api_url,
                        json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term},
                    )
                    if resp.status_code != 200:
                        logger.debug("Workday HTTP %s for %s (%s)", resp.status_code, uni_id, api_url)
                        break
                    payload = resp.json()
                except (httpx.HTTPError, ValueError) as exc:
                    logger.debug("Workday request failed for %s: %s", uni_id, exc)
                    break

                postings = payload.get("jobPostings") if isinstance(payload, dict) else None
                if not isinstance(postings, list):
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
                    snippet_parts = [p for p in [title, loc, bullet_str, posted] if p]

                    jobs.append(RawJob(
                        university_id=uni_id,
                        title=title,
                        url=valid_url,
                        snippet=_clean(" — ".join(snippet_parts), 900),
                        published_hint=posted,
                        source_kind="workday",
                    ))

    return jobs
