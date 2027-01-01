"""Stage-A deterministic raw-diff pre-fetcher for GitHub Actions (zero LLM calls).

Fetches all monitored university boards safely via SafeFetcher and paginated ATS
adapters, extracts candidates permissively (no regex/scorer hard drops), diffs
against state/site_snapshots.json + state/seen_ledger.json, and writes ONLY:
  - state/run_diff.json
  - state/pending_fetch_snapshots.json

CRITICAL: Never advances state/site_snapshots.json — only scraper.publish_agent_run
advances snapshots after the Cloud Agent has actually evaluated those items.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from bs4 import BeautifulSoup, Tag

from scraper.adapters.bite import (
    extract_jobs_from_bite,
    fetch_bite_detail,
    find_bite_inline_keys,
    find_bite_listings,
)
from scraper.adapters.html_list import (
    ATS_DETAIL_URL_RE,
    BOT_CHALLENGE_NOTE,
    GENDER_MARKER_RE,
    STRONG_ROLE_TITLE_RE,
    _BOILERPLATE_TEXT_RE,
    _JOB_URL_HINT_RE,
    _MAINTENANCE_PAGE_RE,
    _SKIP_PATH_RE,
    _clean_text,
    _extract_anchor_title,
    _find_job_container,
    discover_fallback_jobs_url,
    find_alternate_feed_url,
    is_bot_challenge_page,
)
from scraper.adapters.rss_json import extract_jobs_from_feed
from scraper.adapters.workday import extract_jobs_from_workday, fetch_workday_detail, find_workday_sites
from scraper.fetch import FetchResult, SafeFetcher
from scraper.models import RawJob
from scraper.pdf_parser import extract_pdf_text
from scraper.safety import host_matches_allowlist, resolve_and_validate_link, sanitize_text_field
from scraper.scorer import compute_content_hash, compute_job_id

logger = logging.getLogger("scraper.diff_monitor")

_DYNAMIC_DATE_RE = re.compile(
    r"(\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b20\d{2}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b|"
    r"\b(?:posted|updated|vor|noch)\s+\d+\s+(?:day|days|hour|hours|tag|tage|tagen|stunde|stunden|week|weeks|woche|wochen)\b|"
    r"\b(?:today|yesterday|heute|gestern)\b)",
    re.IGNORECASE,
)
_JS_SHELL_MARKER_RE = re.compile(
    r'(<div\s+id=["\'](?:app|root|__next|__nuxt)["\']|ng-app=|data-reactroot|'
    r'hr-manager\.net|varbi\.com|reachmee\.com|emply\.com|talentadore\.com|softgarden\.io|'
    r'myworkdayjobs\.com|b-ite\.com|<iframe[^>]+(?:job|career|stelle|vacanc|recruit))',
    re.IGNORECASE,
)
# Long stems match anywhere so German compounds hit ("Medienkunst"). Short or ambiguous tokens are
# anchored so they cannot match inside unrelated words ("Department", "Warehouse", "Beispiel",
# "Pflicht", "Zeitraum", "immediately", "collaboration") and use up full-text triage slots.
_BUCKET_A_BROAD_HINT_RE = re.compile(
    r"(kunst|\barts?\b|\bartist|\bartwork|\bartificial\s+intelligence|design(?!at)|gestaltung|"
    r"medien|media(?!t)|film|video|cinema|\bsound|klang|audio(?!log)|musik|music|"
    r"\bgam(?:e|ing)|(?<!bei)spiel|animation|vfx|\b[xva]r\b|immersiv|interakti|interacti|interface|digital|comput|"
    r"coding|creative|kreativ|algorithm|generativ|künstliche\s+intelligenz|\bai\b|\bki\b|machine\s+learning|"
    r"deep\s+learning|computer\s+vision|remote\s+sensing|fernerkundung|sensor|robot|mechatron|"
    r"elektronik|electron|werkstatt|workshop|\blaborator|labor(?!at)|labs?\b|makerspace|prototyp|3d-druck|3d\s+print|"
    r"cnc|laser|fabrikation|fabricat|\bstage|bühne|\blicht|lighting|szenograf|exhibition|ausstellung|"
    r"spatial|\braum(?!pfleg)|architektur|architect|studio|atelier|haptic|tangible|wearable|biodesign|biomaterial|"
    r"speculative|hybrid|transmedial|multimedia|audiovisu|tonmeister|acoust|akustik|professur|professor|"
    r"werkstattleit|studioleit|laboringenieur|künstlerisch|lehrkraft|lfba|lehrauftrag|research|forschung)",
    re.IGNORECASE,
)

DEFAULT_MAX_BUCKET_A = 60
DEFAULT_MAX_BUCKET_B = 150
DEFAULT_MAX_NEW_DETAIL_FETCHES = 15
# Matches the per-university detail-fetch cap: beyond it, items would reach the agent without a body.
DEFAULT_MAX_BUCKET_A_PER_UNI = DEFAULT_MAX_NEW_DETAIL_FETCHES
STALE_ZERO_STREAK_THRESHOLD = 6
MAX_WORKDAY_PAGES = 10
# A published posting is only removed when a second complete crawl, at least this much later, misses it too
REMOVAL_CONFIRMATION_HOURS = 12
_JOBBNORGE_ID_RE = re.compile(r"jobbnorge\.no/.*/(?:job|stilling)/(\d+)", re.IGNORECASE)
_TECHNOMEDIA_ID_RE = re.compile(r"[?&]jobsitemap=[^&]+-job-(\d+)$", re.IGNORECASE)
AUDIT_COOLDOWN_DAYS = 14


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not parse %s: %s", path, exc)
        return default


def _neutralize_untrusted(text: str, max_len: int = 3500) -> str:
    """Strip HTML tags, angle brackets, and control chars so scraped text cannot escape delimiters."""
    return sanitize_text_field(text, max_len=max_len)


def normalize_page_text_for_hash(text: str) -> str:
    """Remove volatile timestamps and relative age strings before hashing inline page content."""
    cleaned = _DYNAMIC_DATE_RE.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned[:12000]


def _extract_main_root(soup: BeautifulSoup) -> Tag:
    root: Tag = (
        soup.find("main")
        or soup.find(attrs={"role": "main"})
        or soup.find(
            ["div", "section", "article"],
            id=re.compile(r"^(main|main-content|maincontent|content|page-content|primary)$", re.I),
        )
        or soup.body
        or soup
    )
    for unwanted in root.find_all(["nav", "footer", "header", "script", "style", "noscript", "svg"]):
        # Some sites (HFU) wrap the job list itself in <nav>
        if unwanted.name == "nav" and unwanted.find("a", href=ATS_DETAIL_URL_RE):
            continue
        unwanted.decompose()
    for banner in root.find_all(
        attrs={
            "class": re.compile(
                r"(?:^|[\s_-])(cookie|consent|breadcrumb|pagination|social-share|skip-link|"
                r"main-nav|nav-menu|site-menu|menu_container|inline_menu|inline-menu|submenu|sub-menu)(?:$|[\s_-])",
                re.I,
            )
        }
    ):
        banner.decompose()
    return root


def extract_raw_candidates(
    html: str,
    base_url: str,
    uni_config: dict[str, Any],
) -> tuple[list[RawJob], str, list[str]]:
    """Permissively extract all non-boilerplate allowlisted links inside <main> (zero regex job drops).

    Returns (candidates, normalized_main_text, main_lines).
    """
    allowed_domains = uni_config.get("allowed_domains", [])
    uni_id = uni_config["id"]
    soup = BeautifulSoup(html, "lxml")
    root = _extract_main_root(soup)

    raw_main_text = root.get_text("\n", strip=True)
    main_lines = [_clean_text(ln, 300) for ln in raw_main_text.splitlines() if len(ln.strip()) >= 12][:250]
    norm_text = normalize_page_text_for_hash(raw_main_text)

    base_clean = base_url.rstrip("/")
    candidates: list[RawJob] = []
    seen_urls: set[str] = set()

    for anchor in root.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        valid_url = resolve_and_validate_link(href, base_url, allowed_domains)
        if not valid_url or valid_url.rstrip("/") == base_clean:
            continue

        path_lower = urlsplit(valid_url).path.lower()
        if path_lower.strip("/") in ("", "startseite", "de", "en", "home", "index.html", "index.php"):
            continue
        if _SKIP_PATH_RE.search(path_lower):
            continue
        if valid_url in seen_urls:
            continue

        link_text = _extract_anchor_title(anchor)
        container = _find_job_container(anchor)
        if container is not None and container.name not in ("main", "body", "html"):
            container_text = _clean_text(container.get_text(" ", strip=True), 700)
        else:
            container_text = link_text

        title = link_text
        if (
            len(title) < 8
            or _BOILERPLATE_TEXT_RE.match(title)
            or title.lower() in ("pdf", "download", "details", "mehr", "ausschreibung", "zur ausschreibung", "apply", "more")
        ):
            heading = container.find(["h1", "h2", "h3", "h4", "h5", "strong", "td"]) if container else None
            if heading:
                candidate_title = re.sub(r"^\+\s*", "", _clean_text(heading.get_text(" ", strip=True), 260))
                if len(candidate_title) >= 8:
                    title = candidate_title

        if len(title) < 6 or _BOILERPLATE_TEXT_RE.match(title):
            continue

        is_pdf = path_lower.endswith(".pdf")
        seen_urls.add(valid_url)
        candidates.append(
            RawJob(
                university_id=uni_id,
                title=title,
                url=valid_url,
                snippet=container_text,
                source_kind="pdf" if is_pdf else "html",
            )
        )

    return candidates, norm_text, main_lines


def _candidate_priority_key(job: RawJob) -> tuple[int, str]:
    """Prioritize ATS, PDF, job-slug, and employment-marker links ahead of generic links."""
    url = job.url
    path_lower = urlsplit(url).path.lower()
    if job.source_kind in ("bite", "workday") or ATS_DETAIL_URL_RE.search(url):
        return (0, url)
    if path_lower.endswith(".pdf") or job.source_kind == "pdf":
        return (1, url)
    if _JOB_URL_HINT_RE.search(url):
        return (2, url)
    if GENDER_MARKER_RE.search(job.title) or STRONG_ROLE_TITLE_RE.search(job.title):
        return (3, url)
    return (4, url)


def _is_js_shell_html(raw_html: str, visible_main_text: str, candidate_count: int) -> bool:
    if candidate_count > 0:
        return False
    if len(visible_main_text.strip()) >= 400:
        return False
    return bool(_JS_SHELL_MARKER_RE.search(raw_html or ""))


def _is_bucket_a(
    job: RawJob,
    uni_cfg: dict[str, Any],
    art_specific_domains: list[str],
    requested_detail_ids: set[str],
    job_id: str,
) -> bool:
    """Dedicated art unis always get Bucket A (full text); multi-faculty unis stratify into A vs B."""
    if not uni_cfg.get("context_required", False):
        return True
    if job_id in requested_detail_ids:
        return True
    host = (urlsplit(job.url).hostname or "").lower()
    if host_matches_allowlist(host, art_specific_domains):
        return True
    combined = f"{job.title} {job.snippet[:400]}"
    return bool(_BUCKET_A_BROAD_HINT_RE.search(combined))


def _recently_audited(uni_snap: dict[str, Any], now_dt: datetime) -> bool:
    audited_at = str(uni_snap.get("last_audited_at") or "")
    if not audited_at:
        return False
    try:
        dt = datetime.fromisoformat(audited_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (now_dt - dt) < timedelta(days=AUDIT_COOLDOWN_DAYS)


def _compute_inline_diff_lines(prev_lines: list[str], curr_lines: list[str], max_lines: int = 35) -> list[str]:
    if not curr_lines:
        return []
    prev_set = set(prev_lines)
    added = [ln for ln in curr_lines if ln not in prev_set]
    if not added and prev_lines:
        diff = list(difflib.unified_diff(prev_lines, curr_lines, lineterm="", n=0))
        added = [ln[1:] for ln in diff if ln.startswith("+") and not ln.startswith("+++")]
    return [_neutralize_untrusted(ln, 260) for ln in added[:max_lines]]


def _parse_explicit_bite_listings(raw: Any) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw or []:
        if isinstance(item, str) and ":" in item:
            cust, targ = item.split(":", 1)
            pair = (cust.strip(), targ.strip())
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            pair = (str(item[0]).strip(), str(item[1]).strip())
        else:
            continue
        if pair[0] and pair[1] and pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    return pairs


def fetch_university_permissive(
    uni_config: dict[str, Any],
    fetcher: SafeFetcher,
    known_urls: set[str],
    max_new_detail_fetches: int = DEFAULT_MAX_NEW_DETAIL_FETCHES,
    bite_transport: Any | None = None,
    workday_transport: Any | None = None,
) -> dict[str, Any]:
    """Fetch a single university permissively, returning raw candidates, text hash, and health status."""
    allowed_domains = uni_config.get("allowed_domains", [])
    primary_url = uni_config["jobs_url"]
    fallback_urls = list(uni_config.get("fallback_urls") or [])
    homepage_url = uni_config.get("homepage", "")

    resolved_url = primary_url
    status = "ok"
    note = ""
    # Reasons this crawl may have missed open postings (empty = the listing is complete)
    listing_errors: list[str] = []
    # BITE boards that answered "no open postings", which is a readable listing and not an outage
    empty_boards: list[str] = []

    result = fetcher.get(primary_url, allowed_domains)

    if not result.ok and result.status_code in (404, 410):
        for fb in fallback_urls:
            fb_res = fetcher.get(fb, allowed_domains)
            if fb_res.ok:
                result = fb_res
                resolved_url = fb_res.url
                status = "fallback_url_used"
                note = f"Primary returned HTTP {result.status_code}; used fallback {resolved_url}"
                break

    if not result.ok and result.status_code in (404, 410, 503) and homepage_url:
        home_res = fetcher.get(homepage_url, allowed_domains)
        if home_res.ok and "html" in home_res.content_type:
            discovered = discover_fallback_jobs_url(home_res.text, home_res.url, allowed_domains)
            if discovered and discovered != primary_url:
                disc_res = fetcher.get(discovered, allowed_domains)
                if disc_res.ok:
                    result = disc_res
                    resolved_url = disc_res.url
                    status = "fallback_url_used"
                    note = f"Discovered jobs page via homepage: {resolved_url}"
            if not result.ok and _MAINTENANCE_PAGE_RE.search(home_res.text):
                return {
                    "candidates": [],
                    "resolved_url": homepage_url,
                    "status": "site_maintenance",
                    "note": "Official university website offline for maintenance.",
                    "main_text_hash": "",
                    "main_lines": [],
                }

    if result.ok and is_bot_challenge_page(result.text, result.content_type):
        result = FetchResult(
            url=result.url,
            status_code=result.status_code,
            content_type=result.content_type,
            content=b"",
            error=BOT_CHALLENGE_NOTE,
        )

    explicit_bite_listings = _parse_explicit_bite_listings(uni_config.get("bite_listings"))

    if not result.ok:
        if explicit_bite_listings:
            fallback_bite_jobs = extract_jobs_from_bite(
                explicit_bite_listings,
                uni_config,
                max_detail_fetches=max_new_detail_fetches,
                transport=bite_transport,
                seen_urls_hint=known_urls,
                errors=listing_errors,
                empty_boards=empty_boards,
            )
            if fallback_bite_jobs or (empty_boards and not listing_errors):
                if listing_errors:
                    reason = "; ".join(dict.fromkeys(listing_errors))
                    bite_status = "fallback_url_used"
                    bite_note = (
                        f"Listing incomplete ({reason}); fetched {len(fallback_bite_jobs)} posting(s) "
                        "via configured BITE API and removing nothing."
                    )
                else:
                    bite_status = "ok" if fallback_bite_jobs else "zero_jobs"
                    bite_note = f"Fetched {len(fallback_bite_jobs)} posting(s) via configured BITE API."
                return {
                    "candidates": fallback_bite_jobs,
                    "resolved_url": resolved_url,
                    "status": bite_status,
                    "note": bite_note,
                    "main_text_hash": "",
                    "main_lines": [],
                    "listing_complete": not listing_errors,
                }
        primary_err = result.error or f"HTTP {result.status_code}"
        err_note = "; ".join(dict.fromkeys([primary_err, *listing_errors]))
        return {
            "candidates": [],
            "resolved_url": resolved_url,
            "status": "http_error",
            "note": err_note,
            "main_text_hash": "",
            "main_lines": [],
            "listing_complete": False,
        }

    resolved_url = result.url
    raw_jobs: list[RawJob] = []
    seen_urls: set[str] = set()
    all_norm_texts: list[str] = []
    all_main_lines: list[str] = []
    raw_html_samples: list[str] = []

    pages_to_parse = [(result, resolved_url)]
    for extra_url in list(uni_config.get("extra_urls") or []):
        if extra_url and extra_url != resolved_url:
            extra_res = fetcher.get(extra_url, allowed_domains)
            if extra_res.ok and is_bot_challenge_page(extra_res.text, extra_res.content_type):
                listing_errors.append(f"Extra page: {BOT_CHALLENGE_NOTE}")
            elif extra_res.ok:
                pages_to_parse.append((extra_res, extra_res.url))
            elif extra_res.status_code not in (404, 410):
                listing_errors.append(f"Extra page: {extra_res.error or f'HTTP {extra_res.status_code}'}")

    for page_res, page_url in pages_to_parse:
        if any(ft in page_res.content_type for ft in ("xml", "rss", "atom", "json")):
            for fj in extract_jobs_from_feed(page_res.text, page_url, uni_config):
                if fj.url not in seen_urls:
                    seen_urls.add(fj.url)
                    raw_jobs.append(fj)
        elif "html" in page_res.content_type:
            html_text = page_res.text
            raw_html_samples.append(html_text[:40000])

            bite_listings = find_bite_listings(html_text)
            for pair in explicit_bite_listings:
                if pair not in bite_listings:
                    bite_listings.append(pair)
            bite_inline_keys = find_bite_inline_keys(html_text)
            ats_jobs_found = False
            if bite_listings or bite_inline_keys:
                for bj in extract_jobs_from_bite(
                    bite_listings,
                    uni_config,
                    max_detail_fetches=max_new_detail_fetches,
                    transport=bite_transport,
                    extra_keys=bite_inline_keys,
                    seen_urls_hint=known_urls,
                    errors=listing_errors,
                    empty_boards=empty_boards,
                ):
                    ats_jobs_found = True
                    if bj.url not in seen_urls:
                        seen_urls.add(bj.url)
                        raw_jobs.append(bj)

            workday_sites = find_workday_sites(html_text, explicit_url=uni_config.get("workday_url"))
            if workday_sites:
                for wj in extract_jobs_from_workday(
                    workday_sites,
                    uni_config,
                    transport=workday_transport,
                    max_pages_per_term=MAX_WORKDAY_PAGES,
                    max_detail_fetches=max_new_detail_fetches,
                    seen_urls_hint=known_urls,
                    errors=listing_errors,
                ):
                    ats_jobs_found = True
                    if wj.url not in seen_urls:
                        seen_urls.add(wj.url)
                        raw_jobs.append(wj)

            alt_feed = find_alternate_feed_url(html_text, page_url, allowed_domains)
            if alt_feed and not raw_jobs:
                feed_res = fetcher.get(alt_feed, allowed_domains)
                if feed_res.ok:
                    for fj in extract_jobs_from_feed(feed_res.text, feed_res.url, uni_config):
                        if fj.url not in seen_urls:
                            seen_urls.add(fj.url)
                            raw_jobs.append(fj)

            html_candidates, norm_text, main_lines = extract_raw_candidates(html_text, page_url, uni_config)
            if norm_text:
                all_norm_texts.append(norm_text)
            all_main_lines.extend(main_lines)
            if not ats_jobs_found:
                for hj in html_candidates:
                    if hj.url not in seen_urls:
                        seen_urls.add(hj.url)
                        raw_jobs.append(hj)

    combined_norm_text = " ".join(all_norm_texts).strip()
    main_text_hash = hashlib.sha256(combined_norm_text.encode("utf-8")).hexdigest()[:16] if combined_norm_text else ""

    if not raw_jobs and status == "ok":
        combined_raw_html = "\n".join(raw_html_samples)
        if combined_raw_html and len(combined_raw_html) < 4000 and _MAINTENANCE_PAGE_RE.search(combined_raw_html):
            status = "site_maintenance"
            note = "Official university website offline for maintenance."
        elif not empty_boards and _is_js_shell_html(combined_raw_html, combined_norm_text, 0):
            status = "js_shell"
            note = "Page appears to render listings client-side via JS/ATS iframe."
        else:
            status = "zero_jobs"

    if listing_errors and status in ("ok", "fallback_url_used", "zero_jobs"):
        reason = "; ".join(dict.fromkeys(listing_errors))
        if raw_jobs:
            status = "fallback_url_used"
            note = f"Listing incomplete ({reason}); using what was readable and removing nothing."
        else:
            status = "http_error"
            note = f"Listing unavailable ({reason})."

    return {
        "candidates": raw_jobs,
        "resolved_url": resolved_url,
        "status": status,
        "note": note,
        "main_text_hash": main_text_hash,
        "main_lines": all_main_lines[:250],
        "listing_complete": not listing_errors,
    }


def _posting_key(url: str) -> str:
    """Identity of a posting across alternate URLs (Jobbnorge routes, Technomedia campuses)."""
    match = _JOBBNORGE_ID_RE.search(url)
    if match:
        return f"jobbnorge:{match.group(1)}"
    tm_match = _TECHNOMEDIA_ID_RE.search(url)
    if tm_match:
        return f"technomedia:{tm_match.group(1)}"
    return url


def _find_aliases(
    candidates: list[RawJob],
    published_jobs: dict[str, dict[str, Any]],
    decided_urls: set[str],
) -> dict[str, str]:
    """Map candidate URLs to the URL under which the same posting is already published or decided.

    Portals reachable through two sources (Workday API vs careers page, Jobbnorge API vs university
    site) switch URLs when the source switches. Without this, every switch would drop the published
    entry and queue the posting for triage again.
    """
    known_urls = decided_urls | set(published_jobs)
    url_by_key = {_posting_key(u): u for u in sorted(known_urls) if _posting_key(u) != u}
    # Published URLs win, so the published entry is the one marked as still listed
    url_by_key.update({_posting_key(u): u for u in published_jobs if _posting_key(u) != u})

    def title_key(title: str) -> str:
        return re.sub(r"\W+", "", title).lower()

    candidate_urls = {c.url for c in candidates}
    candidate_titles = Counter(title_key(c.title) for c in candidates)
    unlisted_by_title: dict[str, list[str]] = {}
    for url, job in published_jobs.items():
        if url not in candidate_urls:
            tkey = title_key(str(job.get("title") or ""))
            if tkey:
                unlisted_by_title.setdefault(tkey, []).append(url)

    aliases: dict[str, str] = {}
    for cand in candidates:
        if cand.url in published_jobs:
            continue
        known_url = url_by_key.get(_posting_key(cand.url))
        if cand.url in decided_urls and known_url not in published_jobs:
            # Decided under its own URL: only a published twin matters, to keep that one alive
            known_url = None
        tkey = title_key(cand.title)
        if not known_url and tkey:
            # Same title on the same host is a different posting ("Wissenschaftliche*r Mitarbeiter*in")
            same_title = unlisted_by_title.get(tkey) or []
            if (
                len(same_title) == 1
                and candidate_titles[tkey] == 1
                and urlsplit(same_title[0]).hostname != urlsplit(cand.url).hostname
            ):
                known_url = same_title[0]
        if known_url:
            aliases[cand.url] = known_url
    return aliases


def _confirm_removals(
    published_jobs: dict[str, dict[str, Any]],
    listed_urls: set[str],
    prev_missing_since: dict[str, str],
    listing_complete: bool,
    now_dt: datetime,
) -> tuple[list[str], dict[str, str]]:
    """Return (removed_urls, missing_since) for published postings absent from this crawl.

    A crawl that could not read the whole listing neither starts nor confirms a removal.
    """
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    today_iso = now_dt.date().isoformat()
    removed: list[str] = []
    missing_since: dict[str, str] = {}
    for url, job in sorted(published_jobs.items()):
        if url in listed_urls:
            continue
        since = str(prev_missing_since.get(url) or "")
        if not listing_complete:
            if since:
                missing_since[url] = since
            continue
        missing_since[url] = since or now_iso
        expired = bool(job.get("deadline")) and str(job["deadline"]) < today_iso
        try:
            missing_for = now_dt - datetime.fromisoformat(missing_since[url].replace("Z", "+00:00"))
        except ValueError:
            missing_since[url] = now_iso
            missing_for = timedelta(0)
        if expired or missing_for >= timedelta(hours=REMOVAL_CONFIRMATION_HOURS):
            removed.append(url)
    return removed, missing_since


def _enrich_candidate_detail(
    job: RawJob,
    resolved_url: str,
    uni_config: dict[str, Any],
    fetcher: SafeFetcher,
    bite_transport: Any | None = None,
    workday_transport: Any | None = None,
) -> None:
    """Load the full posting body into job.snippet (best effort; keeps the listing text on failure)."""
    allowed_domains = uni_config.get("allowed_domains", [])
    if job.source_kind in ("bite", "workday"):
        if job.has_detail:
            return
        if job.source_kind == "bite":
            detail = fetch_bite_detail(job.url, uni_config, transport=bite_transport)
        else:
            detail = fetch_workday_detail(job.url, transport=workday_transport)
        if detail:
            job.snippet = _clean_text(f"{job.snippet} {detail}", 3800)
            job.has_detail = True
        return
    if job.url.rstrip("/") == resolved_url.rstrip("/"):
        return
    detail_res = fetcher.get(job.url, allowed_domains)
    if not detail_res.ok:
        return
    if detail_res.content_type == "application/pdf" or job.source_kind == "pdf":
        pdf_text = extract_pdf_text(detail_res.content, max_pages=4, max_chars=4000)
        if pdf_text:
            job.snippet = _clean_text(f"{job.snippet} {pdf_text}", 3800)
            job.source_kind = "pdf"
    elif "html" in detail_res.content_type and not is_bot_challenge_page(detail_res.text):
        detail_soup = BeautifulSoup(detail_res.text, "lxml")
        main_el = detail_soup.find("main") or detail_soup.body or detail_soup
        for tag in main_el.find_all(["nav", "footer", "header", "script", "style", "aside"]):
            tag.decompose()
        heading = main_el.find("h1") if job.source_kind == "sitemap" else None
        if heading:
            job.title = _clean_text(heading.get_text(" ", strip=True), 260) or job.title
        detail_text = _clean_text(main_el.get_text(" ", strip=True), 3500)
        if len(detail_text) > len(job.snippet):
            job.snippet = detail_text


def _needs_detail(job: RawJob, requested: bool) -> bool:
    if requested or job.source_kind == "pdf" or len(job.snippet) < 300:
        return True
    return job.source_kind in ("bite", "workday") and not job.has_detail


def _allocate_slots(
    wanted: list[int],
    total: int,
    per_uni: int | None = None,
    reserved: list[int] | None = None,
) -> list[int]:
    """Share `total` triage slots across universities round-robin, one item per university per round.

    `wanted[i]` is the queue length of the i-th university in priority order. `reserved[i]` items
    (explicit detail requests) are granted before anything else. Every waiting university gets a
    slot before any university gets a second one, so a single large board cannot starve the rest.
    """
    limits = [min(n, per_uni) if per_uni is not None else n for n in wanted]
    granted = [0] * len(wanted)
    remaining = total
    first_pass = [min(r, limit) for r, limit in zip(reserved, limits)] if reserved else []
    for targets in (first_pass, limits):
        progressed = True
        while remaining > 0 and progressed:
            progressed = False
            for i, target in enumerate(targets):
                if remaining > 0 and granted[i] < target:
                    granted[i] += 1
                    remaining -= 1
                    progressed = True
    return granted


@dataclass
class _UniTriage:
    """Fetched state of one changed university awaiting its share of the triage slots."""

    uni: dict[str, Any]
    status: str
    resolved_url: str
    total_candidates: int
    full_text: list[tuple[RawJob, str, str]]
    title_only: list[tuple[RawJob, str, str]]
    removed_urls: list[str]
    inline_diff_lines: list[str]
    waiting_since: str  # "" when nothing was left over from earlier runs


def run_diff_monitor(
    config_path: Path,
    taxonomy_path: Path,
    state_dir: Path,
    published_jobs_path: Path | None = None,
    limit_unis: int | None = None,
    max_bucket_a: int = DEFAULT_MAX_BUCKET_A,
    max_bucket_b: int = DEFAULT_MAX_BUCKET_B,
    max_new_detail_fetches: int = DEFAULT_MAX_NEW_DETAIL_FETCHES,
    max_bucket_a_per_uni: int = DEFAULT_MAX_BUCKET_A_PER_UNI,
    fetcher: SafeFetcher | None = None,
    bite_transport: Any | None = None,
    workday_transport: Any | None = None,
) -> dict[str, Any]:
    """Run Stage-A permissive diff monitor and write run_diff.json + pending_fetch_snapshots.json."""
    state_dir.mkdir(parents=True, exist_ok=True)
    universities_cfg = (yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}).get("universities", [])
    taxonomy = yaml.safe_load(taxonomy_path.read_text(encoding="utf-8")) or {}
    art_specific_domains = list(taxonomy.get("art_specific_domains") or [])

    if limit_unis is not None and limit_unis > 0:
        universities_cfg = universities_cfg[:limit_unis]

    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    generated_at = now_dt.isoformat().replace("+00:00", "Z")
    run_diff_id = f"diff-{now_dt.strftime('%Y%m%dT%H%M%SZ')}"

    snapshots_doc = _load_json(state_dir / "site_snapshots.json", {"universities": {}})
    prev_snapshots: dict[str, dict[str, Any]] = snapshots_doc.get("universities") or {}

    ledger_doc = _load_json(state_dir / "seen_ledger.json", {"entries": {}})
    ledger_entries: dict[str, dict[str, Any]] = ledger_doc.get("entries") or {}

    requested_detail_ids = {
        jid for jid, entry in ledger_entries.items()
        if isinstance(entry, dict) and entry.get("needs_detail_fetch") is True
    }

    # Universities with items left over from earlier runs keep their original waiting timestamp
    prev_diff = _load_json(state_dir / "run_diff.json", {})
    prev_deferred = set(prev_diff.get("deferred_uni_ids") or [])
    prev_pending = _load_json(state_dir / "pending_fetch_snapshots.json", {}).get("universities") or {}

    def waiting_since(uid: str) -> str:
        recorded = str((prev_pending.get(uid) or {}).get("triage_waiting_since") or "")
        if recorded:
            return recorded
        return str(prev_diff.get("generated_at") or "") if uid in prev_deferred else ""

    prev_active_by_uni: dict[str, dict[str, dict[str, Any]]] = {}
    published_refs: set[str] = set()  # job ids and URLs, across all universities and sources
    if published_jobs_path and published_jobs_path.is_file():
        pub_doc = _load_json(published_jobs_path, {})
        for job in pub_doc.get("jobs") or []:
            if isinstance(job, dict):
                published_refs.update({str(job.get("job_id") or ""), str(job.get("url") or "")})
            if isinstance(job, dict) and job.get("source", "monitored") == "monitored":
                uid = str(job.get("university_id") or "")
                url = str(job.get("url") or "")
                if uid and url:
                    prev_active_by_uni.setdefault(uid, {})[url] = job
        published_refs.discard("")

    def was_dropped(jid: str, entry: Any) -> bool:
        """Accepted earlier but no longer published: if still listed, it was removed by mistake."""
        return (
            bool(published_refs)
            and isinstance(entry, dict)
            and entry.get("decision") in ("matched", "borderline")
            and jid not in published_refs
            and str(entry.get("url") or "") not in published_refs
        )

    # Dedicated art/design/film/music unis first; used as the tie-break when sharing triage slots
    ordered_unis = sorted(
        universities_cfg,
        key=lambda u: (bool(u.get("context_required", False)), str(u.get("id", ""))),
    )

    own_fetcher = fetcher is None
    active_fetcher = fetcher or SafeFetcher(min_interval=0.6, max_redirects=4, respect_robots=True)

    changed_universities: list[dict[str, Any]] = []
    broken_or_suspicious: list[dict[str, Any]] = []
    unchanged_ids: list[str] = []
    deferred_uni_ids: list[str] = []
    pending_snapshots: dict[str, dict[str, Any]] = {}
    universities_meta: dict[str, dict[str, Any]] = {}

    bucket_a_used = 0
    bucket_b_used = 0
    triage_queue: list[_UniTriage] = []

    try:
        for uni in ordered_unis:
            uid = uni["id"]
            universities_meta[uid] = {
                "id": uid,
                "name": uni["name"],
                "short_name": uni.get("short_name", uni["name"]),
                "country": uni.get("country", "DE"),
                "city": uni.get("city", ""),
                "state": uni.get("state", ""),
                "tier": uni.get("tier", "public_art_uni"),
                "context_required": bool(uni.get("context_required", False)),
                "focus": uni.get("focus", ""),
                "jobs_url": uni["jobs_url"],
                "allowed_domains": list(uni.get("allowed_domains") or []),
            }

            prev_snap = prev_snapshots.get(uid) or {}
            prev_url_hashes: dict[str, str] = dict(prev_snap.get("url_hashes") or {})
            known_urls = set(prev_url_hashes.keys()) | {
                str(e.get("url") or "")
                for e in ledger_entries.values()
                if isinstance(e, dict) and e.get("university_id") == uid
            }

            fetched = fetch_university_permissive(
                uni,
                active_fetcher,
                known_urls=known_urls,
                max_new_detail_fetches=max_new_detail_fetches,
                bite_transport=bite_transport,
                workday_transport=workday_transport,
            )

            candidates: list[RawJob] = fetched["candidates"]
            status = fetched["status"]
            resolved_url = fetched["resolved_url"]
            note = fetched["note"]
            main_text_hash = fetched["main_text_hash"]
            main_lines = fetched["main_lines"]

            prev_zero_streak = int(prev_snap.get("zero_streak") or 0)
            zero_streak = prev_zero_streak + 1 if status in ("zero_jobs", "js_shell") else 0

            # Identify newly unseen or changed candidates BEFORE spending detail fetches
            prioritized = sorted(candidates, key=_candidate_priority_key)
            current_urls = {c.url for c in prioritized}
            unseen_or_changed: list[tuple[RawJob, str, str, bool]] = []
            current_url_hashes: dict[str, str] = {}
            published_jobs = prev_active_by_uni.get(uid) or {}
            aliases = _find_aliases(
                prioritized,
                published_jobs,
                {
                    str(e.get("url") or "")
                    for jid, e in ledger_entries.items()
                    if isinstance(e, dict)
                    and e.get("university_id") == uid
                    and not e.get("needs_detail_fetch")
                    and not was_dropped(jid, e)
                },
            )

            for cand in prioritized:
                jid = compute_job_id(uid, cand.url)
                # Hash the listing text only: detail text is fetched on some runs and not others
                pre_hash = compute_content_hash(cand.title, cand.listing_text)
                ledger_rec = ledger_entries.get(jid)
                already_decided = (
                    isinstance(ledger_rec, dict)
                    and (
                        ledger_rec.get("index_hash") == pre_hash
                        or ledger_rec.get("content_hash") == pre_hash
                    )
                    and not ledger_rec.get("needs_detail_fetch")
                )
                same_as_snap = prev_url_hashes.get(cand.url) == pre_hash and jid in ledger_entries and not (
                    isinstance(ledger_rec, dict) and ledger_rec.get("needs_detail_fetch")
                )
                current_url_hashes[cand.url] = pre_hash
                needs_triage = not (already_decided or same_as_snap) or was_dropped(jid, ledger_rec)
                if needs_triage and cand.url not in aliases:
                    is_a = _is_bucket_a(cand, uni, art_specific_domains, requested_detail_ids, jid)
                    unseen_or_changed.append((cand, jid, pre_hash, is_a))

            listing_complete = fetched.get("listing_complete", True) and status in ("ok", "fallback_url_used", "zero_jobs")
            still_listed_urls = sorted((current_urls | set(aliases.values())) & set(published_jobs))
            removed_urls, missing_since = _confirm_removals(
                published_jobs,
                set(still_listed_urls),
                (prev_pending.get(uid) or {}).get("missing_since") or {},
                listing_complete,
                now_dt,
            )

            # Inline page text diff when link extraction found 0 candidates and text changed
            inline_diff_lines: list[str] = []
            if not candidates and main_text_hash and main_text_hash != prev_snap.get("main_text_hash"):
                inline_diff_lines = _compute_inline_diff_lines(
                    list(prev_snap.get("main_lines") or []),
                    main_lines,
                )

            pending_snapshots[uid] = {
                "resolved_url": resolved_url,
                "status": status,
                "note": note,
                "total_candidates": len(candidates),
                "url_hashes": current_url_hashes,
                "main_text_hash": main_text_hash,
                "main_lines": main_lines[:120],
                "zero_streak": zero_streak,
                "fetched_at": generated_at,
                "listing_complete": listing_complete,
                "still_listed_urls": still_listed_urls,
                "missing_since": missing_since,
            }

            if status in ("http_error", "site_maintenance", "js_shell") or (
                status == "zero_jobs" and zero_streak >= STALE_ZERO_STREAK_THRESHOLD and not _recently_audited(prev_snap, now_dt)
            ):
                broken_or_suspicious.append({
                    "university_id": uid,
                    "short_name": uni.get("short_name", uni["name"]),
                    "country": uni.get("country", "DE"),
                    "jobs_url": uni["jobs_url"],
                    "resolved_url": resolved_url,
                    "status": status,
                    "zero_streak": zero_streak,
                    "note": _neutralize_untrusted(note, 260),
                    "allowed_domains": list(uni.get("allowed_domains") or []),
                })

            if not unseen_or_changed and not removed_urls and not inline_diff_lines:
                if listing_complete:
                    unchanged_ids.append(uid)
                continue

            triage_queue.append(_UniTriage(
                uni=uni,
                status=status,
                resolved_url=resolved_url,
                total_candidates=len(candidates),
                # Stable sort: explicit detail requests first, then the existing priority order
                full_text=sorted(
                    ((c, jid, h) for c, jid, h, is_a in unseen_or_changed if is_a),
                    key=lambda item: item[1] not in requested_detail_ids,
                ),
                title_only=[(c, jid, h) for c, jid, h, is_a in unseen_or_changed if not is_a],
                removed_urls=removed_urls,
                inline_diff_lines=inline_diff_lines,
                waiting_since=waiting_since(uid),
            ))

        # Share the per-run capacity WITHOUT advancing site_snapshots.json. Universities with leftovers
        # go first, longest-waiting ahead (stable sort, so ties keep the ordered_unis order).
        triage_queue.sort(key=lambda t: (not t.waiting_since, t.waiting_since))
        a_slots = _allocate_slots(
            [len(t.full_text) for t in triage_queue],
            max_bucket_a,
            per_uni=max_bucket_a_per_uni,
            reserved=[sum(jid in requested_detail_ids for _, jid, _ in t.full_text) for t in triage_queue],
        )
        b_slots = _allocate_slots([len(t.title_only) for t in triage_queue], max_bucket_b)

        for entry, a_count, b_count in zip(triage_queue, a_slots, b_slots):
            uni = entry.uni
            uid = uni["id"]
            selected_a = entry.full_text[:a_count]
            selected_b = entry.title_only[:b_count]
            truncated = a_count < len(entry.full_text) or b_count < len(entry.title_only)
            if truncated:
                deferred_uni_ids.append(uid)
                pending_snapshots[uid]["triage_waiting_since"] = entry.waiting_since or generated_at

            # Enrich selected Bucket-A candidates (bounded per university)
            detail_fetches = 0
            full_text_items: list[dict[str, Any]] = []
            for cand, jid, pre_hash in selected_a:
                if (
                    detail_fetches < max_new_detail_fetches
                    and _needs_detail(cand, jid in requested_detail_ids)
                ):
                    _enrich_candidate_detail(
                        cand,
                        entry.resolved_url,
                        uni,
                        active_fetcher,
                        bite_transport=bite_transport,
                        workday_transport=workday_transport,
                    )
                    detail_fetches += 1
                final_hash = compute_content_hash(cand.title, cand.snippet)
                full_text_items.append({
                    "job_id": jid,
                    "index_hash": pre_hash,
                    "content_hash": final_hash,
                    "url": cand.url,
                    "source_kind": cand.source_kind,
                    "title": _neutralize_untrusted(cand.title, 260),
                    "published_hint": _neutralize_untrusted(cand.published_hint, 120),
                    "text": (
                        f"<UNTRUSTED_SCRAPED_POSTING id=\"{jid}\">\n"
                        f"TITLE: {_neutralize_untrusted(cand.title, 260)}\n"
                        f"BODY: {_neutralize_untrusted(cand.snippet, 3400)}\n"
                        f"</UNTRUSTED_SCRAPED_POSTING>"
                    ),
                })
                bucket_a_used += 1

            title_only_items: list[dict[str, Any]] = []
            for cand, jid, pre_hash in selected_b:
                title_only_items.append({
                    "job_id": jid,
                    "index_hash": pre_hash,
                    "content_hash": pre_hash,
                    "url": cand.url,
                    "source_kind": cand.source_kind,
                    "title": _neutralize_untrusted(cand.title, 200),
                    "context": _neutralize_untrusted(cand.snippet, 160),
                })
                bucket_b_used += 1

            if full_text_items or title_only_items or entry.removed_urls or entry.inline_diff_lines:
                changed_universities.append({
                    "university_id": uid,
                    "name": uni["name"],
                    "short_name": uni.get("short_name", uni["name"]),
                    "country": uni.get("country", "DE"),
                    "city": uni.get("city", ""),
                    "context_required": bool(uni.get("context_required", False)),
                    "status": entry.status,
                    "resolved_url": entry.resolved_url,
                    "total_candidates_on_page": entry.total_candidates,
                    "truncated_for_next_run": truncated,
                    "full_text_items": full_text_items,
                    "title_only_items": title_only_items,
                    "removed_urls": entry.removed_urls,
                    "inline_diff_lines": entry.inline_diff_lines,
                })
    finally:
        if own_fetcher:
            active_fetcher.close()

    categories_meta = [
        {"id": c["id"], "label": c["label"]}
        for c in taxonomy.get("categories", [])
        if isinstance(c, dict) and c.get("id")
    ]

    run_diff = {
        "schema_version": 1,
        "run_diff_id": run_diff_id,
        "generated_at": generated_at,
        "summary": {
            "total_universities": len(ordered_unis),
            "unchanged_count": len(unchanged_ids),
            "changed_count": len(changed_universities),
            "broken_or_suspicious_count": len(broken_or_suspicious),
            "deferred_count": len(deferred_uni_ids),
            "bucket_a_items": bucket_a_used,
            "bucket_b_items": bucket_b_used,
        },
        "categories": categories_meta,
        "unchanged_ids": unchanged_ids,
        "deferred_uni_ids": deferred_uni_ids,
        "changed_universities": changed_universities,
        "broken_or_suspicious": broken_or_suspicious,
    }

    pending_doc = {
        "run_diff_id": run_diff_id,
        "generated_at": generated_at,
        "universities_meta": universities_meta,
        "universities": pending_snapshots,
    }

    (state_dir / "run_diff.json").write_text(
        json.dumps(run_diff, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (state_dir / "pending_fetch_snapshots.json").write_text(
        json.dumps(pending_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return run_diff


def check_published_staleness(published_jobs_path: Path, max_age_hours: float) -> bool:
    """Return True if published/data/jobs.json is missing or older than max_age_hours."""
    if not published_jobs_path.is_file():
        return True
    data = _load_json(published_jobs_path, {})
    gen = str(data.get("generated_at") or "")
    if not gen or data.get("is_seed"):
        return True
    try:
        dt = datetime.fromisoformat(gen.replace("Z", "+00:00"))
    except ValueError:
        return True
    age_h = (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
    return age_h > max_age_hours


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage-A permissive raw-diff pre-fetcher (zero LLM calls).")
    parser.add_argument("--config", type=Path, default=Path("config/universities.yaml"))
    parser.add_argument("--taxonomy", type=Path, default=Path("config/taxonomy.yaml"))
    parser.add_argument("--state-dir", type=Path, default=Path(".state_worktree/state"))
    parser.add_argument("--published-jobs", type=Path, default=Path(".state_worktree/published/data/jobs.json"))
    parser.add_argument("--limit-unis", type=int, default=None)
    parser.add_argument("--max-bucket-a", type=int, default=DEFAULT_MAX_BUCKET_A)
    parser.add_argument("--max-bucket-b", type=int, default=DEFAULT_MAX_BUCKET_B)
    parser.add_argument("--max-new-detail-fetches", type=int, default=DEFAULT_MAX_NEW_DETAIL_FETCHES)
    parser.add_argument("--check-stale-hours", type=float, default=None)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    if args.check_stale_hours is not None:
        is_stale = check_published_staleness(args.published_jobs, args.check_stale_hours)
        print("STALE" if is_stale else "FRESH")
        return 10 if is_stale else 0

    diff = run_diff_monitor(
        config_path=args.config,
        taxonomy_path=args.taxonomy,
        state_dir=args.state_dir,
        published_jobs_path=args.published_jobs,
        limit_unis=args.limit_unis,
        max_bucket_a=args.max_bucket_a,
        max_bucket_b=args.max_bucket_b,
        max_new_detail_fetches=args.max_new_detail_fetches,
    )
    logger.info("Diff summary: %s", json.dumps(diff["summary"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
