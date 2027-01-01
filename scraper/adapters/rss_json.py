"""RSS 2.0, Atom 1.0, job sitemap, and JSON job feed parser."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup

from scraper.models import RawJob
from scraper.safety import resolve_and_validate_link

_WS_RE = re.compile(r"\s+")
_TECHNOMEDIA_SLUG_RE = re.compile(r"[?&]jobsitemap=([^&]+)-job-(\d+)$", re.IGNORECASE)


def _strip_html(raw: str, max_len: int = 1200) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(raw, "lxml").get_text(" ", strip=True)
    return _WS_RE.sub(" ", text).strip()[:max_len]


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def extract_jobs_from_feed(content: str, base_url: str, uni_config: dict) -> list[RawJob]:
    """Parse RSS 2.0, Atom 1.0, a job sitemap, or simple JSON job listing into validated RawJob items."""
    allowed_domains = uni_config.get("allowed_domains", [])
    uni_id = uni_config["id"]
    stripped = content.lstrip()

    # JSON feed / BITE-like JSON array
    if stripped.startswith("{") or stripped.startswith("["):
        return _parse_json_feed(stripped, base_url, uni_id, allowed_domains)

    # XML RSS / Atom feed
    try:
        root = ET.fromstring(stripped)
    except ET.ParseError:
        return []

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    root_name = _local_tag(root.tag)

    if root_name == "rss" or root_name == "rdf":
        for elem in root.iter():
            if _local_tag(elem.tag) != "item":
                continue
            title = ""
            link = ""
            desc = ""
            pub = ""
            for child in elem:
                ctag = _local_tag(child.tag)
                text = (child.text or "").strip()
                if ctag == "title" and not title:
                    title = _strip_html(text, 240)
                elif ctag == "link" and not link:
                    link = text
                elif ctag in ("description", "encoded", "summary") and len(text) > len(desc):
                    desc = text
                elif ctag in ("pubdate", "date") and not pub:
                    pub = text
            valid_url = resolve_and_validate_link(link, base_url, allowed_domains)
            if title and valid_url and valid_url not in seen_urls:
                seen_urls.add(valid_url)
                jobs.append(RawJob(
                    university_id=uni_id,
                    title=title,
                    url=valid_url,
                    snippet=_strip_html(desc, 1200),
                    published_hint=pub,
                    source_kind="rss",
                ))
    elif root_name == "feed":
        for elem in root:
            if _local_tag(elem.tag) != "entry":
                continue
            title = ""
            link = ""
            desc = ""
            pub = ""
            for child in elem:
                ctag = _local_tag(child.tag)
                if ctag == "title" and not title:
                    title = _strip_html(child.text or "", 240)
                elif ctag == "link":
                    rel = (child.attrib.get("rel") or "alternate").lower()
                    href = child.attrib.get("href") or (child.text or "").strip()
                    if href and (rel == "alternate" or not link):
                        link = href
                elif ctag in ("summary", "content") and len(child.text or "") > len(desc):
                    desc = child.text or ""
                elif ctag in ("updated", "published") and not pub:
                    pub = (child.text or "").strip()
            valid_url = resolve_and_validate_link(link, base_url, allowed_domains)
            if title and valid_url and valid_url not in seen_urls:
                seen_urls.add(valid_url)
                jobs.append(RawJob(
                    university_id=uni_id,
                    title=title,
                    url=valid_url,
                    snippet=_strip_html(desc, 1200),
                    published_hint=pub,
                    source_kind="rss",
                ))
    elif root_name == "urlset":
        # Technomedia portals need a browser session but publish one sitemap entry per job and campus.
        # Entries only carry a run-together slug; the real title comes from the posting page.
        seen_job_numbers: set[str] = set()
        for elem in root.iter():
            if _local_tag(elem.tag) != "loc":
                continue
            valid_url = resolve_and_validate_link((elem.text or "").strip(), base_url, allowed_domains)
            slug = _TECHNOMEDIA_SLUG_RE.search(valid_url or "")
            if not valid_url or not slug or slug.group(2) in seen_job_numbers:
                continue
            seen_job_numbers.add(slug.group(2))
            jobs.append(RawJob(
                university_id=uni_id,
                title=slug.group(1).replace("-", " ")[:240],
                url=valid_url,
                source_kind="sitemap",
            ))

    return jobs


def _parse_json_feed(
    raw_json: str, base_url: str, uni_id: str, allowed_domains: list[str]
) -> list[RawJob]:
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError:
        return []

    if isinstance(payload, dict):
        items = (
            payload.get("items")
            or payload.get("jobs")
            or payload.get("jobPostings")
            or payload.get("results")
            or []
        )
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        href = str(item.get("url") or item.get("link") or item.get("applyUrl") or "").strip()
        desc = str(item.get("description") or item.get("summary") or item.get("text") or "").strip()
        dept = str(item.get("department") or "").strip()
        pub = str(item.get("date") or item.get("published") or item.get("deadline") or "").strip()
        # Enrich generic Jobbnorge-style titles (e.g. "PhD Research Fellowship") with concise subtitle
        if title and desc and len(title) <= 45 and len(desc) <= 120 and desc.lower() not in title.lower():
            title = f"{title}: {desc}"
        snippet_parts = [p for p in (dept, desc, f"Deadline: {pub}" if item.get("deadline") else "") if p]
        snippet_text = " | ".join(dict.fromkeys(snippet_parts))
        valid_url = resolve_and_validate_link(href, base_url, allowed_domains)
        if title and valid_url and valid_url not in seen_urls:
            seen_urls.add(valid_url)
            jobs.append(RawJob(
                university_id=uni_id,
                title=_WS_RE.sub(" ", title)[:240],
                url=valid_url,
                snippet=_strip_html(snippet_text, 1200),
                published_hint=pub,
                source_kind="rss",
            ))
    return jobs
