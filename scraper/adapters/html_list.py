"""Resilient HTML job page parser, fallback discovery, and bounded detail/PDF enricher."""

from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from scraper.adapters.rss_json import extract_jobs_from_feed
from scraper.fetch import SafeFetcher
from scraper.models import RawJob
from scraper.pdf_parser import extract_pdf_text
from scraper.safety import resolve_and_validate_link

logger = logging.getLogger(__name__)

_WS_RE = re.compile(r"\s+")

# Anchor text / URL patterns that indicate boilerplate navigation rather than job postings
_BOILERPLATE_TEXT_RE = re.compile(
    r"^(impressum|datenschutz|datenschutzhinweise|kontakt|startseite|home|suche|search|"
    r"menü|menu|navigation|sitemap|barrierefreiheit|leichte sprache|gebärdensprache|"
    r"english|deutsch|login|anmelden|abmelden|mehr erfahren|weiterlesen|read more|more|"
    r"zurück|back|top|nach oben|drucken|print|teilen|share|rss|feed|newsletter|"
    r"cookie|einstellungen|akzeptieren|ablehnen|initiativbewerbung|"
    r"hinweise zur bewerbung|bewerbungshinweise|allgemeine hinweise|"
    r"datenschutzinformationen für bewerber|gleichstellung|chancengleichheit|"
    r"familienfreundliche hochschule|karriere|stellenangebote|stellenausschreibungen|"
    r"offene stellen|stellenanzeigen|jobs|vacancies|berufungen|lehraufträge|aktuelles|"
    r"hochschule|studium|forschung|lehre|service|verwaltung|organisation|über uns)$",
    re.IGNORECASE,
)

# URL slugs strongly suggesting an actual job posting or official PDF
_JOB_URL_HINT_RE = re.compile(
    r"(\.pdf$|/stelle|/stellen|/job|/jobs|/karriere|/vacanc|/berufung|/ausschreibung|"
    r"/career|/offene-stelle|/jobposting|b-ite\.com|stellenticket|id=\d+|job_id=|tx_news|"
    r"tx_job|stellenangebot|stellenausschreibung)",
    re.IGNORECASE,
)

# Title hints that look like real German/English academic/workshop job titles
_JOB_TITLE_HINT_RE = re.compile(
    r"(\(m/w/d\)|\(w/m/d\)|\(d/m/w\)|\(m/f/d\)|\(all genders\)|professur|professor|"
    r"mitarbeiter|werkstatt|labor|lehrkraft|lfba|lehrauftrag|dozent|lecturer|"
    r"leitung|referent|koordinator|engineer|ingenieur|techniker|technische|"
    r"hilfskraft|shk|whk|tutor|assistenz|assistant|research|fellow|postdoc|"
    r"doktorand|phd|tv-l|tvöd|w2|w3|w1|e\s?1[0-5]|e\s?[6-9]|ausschreibung|stelle|"
    r"medien|media|design|kunst|art|film|sound|klang|digital|elektronik|ki\b|ai\b|"
    r"studio|werk|gestalt|informatik|game|xr|vr|coding|prototyp|fablab)",
    re.IGNORECASE,
)

# Used only for self-healing same-domain fallback discovery from homepage
_FALLBACK_JOB_PAGE_RE = re.compile(
    r"(stellenausschreibung|stellenangebot|offene[- ]stellen|stellenanzeigen|"
    r"karriere|vacancies|/jobs/?$|/stellen/?$|/stellen\.html|/careers/?$)",
    re.IGNORECASE,
)

# Non-job path patterns to ignore
_SKIP_PATH_RE = re.compile(
    r"(/impressum|/datenschutz|/privacy|/kontakt|/contact|/sitemap|/suche|/search|"
    r"/login|/wp-login|/calendar|/events|/veranstaltungen|/ausstellungen|/presse)",
    re.IGNORECASE,
)


def _clean_text(text: str, max_len: int = 800) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


def find_alternate_feed_url(html: str, base_url: str, allowed_domains: list[str]) -> str | None:
    """Detect allowlisted RSS/Atom feed advertised on a university's job page."""
    soup = BeautifulSoup(html, "lxml")
    for link in soup.find_all("link", rel=True, href=True):
        rels = [r.lower() for r in (link.get("rel") or [])]
        ltype = (link.get("type") or "").lower()
        if "alternate" in rels and any(
            ft in ltype for ft in ("rss+xml", "atom+xml", "application/json")
        ):
            href = str(link.get("href", ""))
            # Only use feed if URL or title suggests jobs/stellen (avoid general news feeds)
            title_attr = str(link.get("title", "")).lower()
            if any(k in (href.lower() + " " + title_attr) for k in ("stelle", "job", "karriere", "vacanc")):
                valid = resolve_and_validate_link(href, base_url, allowed_domains)
                if valid:
                    return valid
    return None


def discover_fallback_jobs_url(html: str, homepage_url: str, allowed_domains: list[str]) -> str | None:
    """Scan homepage for a same-domain link to Stellenausschreibungen/Karriere/Jobs."""
    soup = BeautifulSoup(html, "lxml")
    best_url: str | None = None
    best_score = 0
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        text = _clean_text(anchor.get_text(" ", strip=True), 120)
        valid = resolve_and_validate_link(href, homepage_url, allowed_domains)
        if not valid or valid.rstrip("/") == homepage_url.rstrip("/"):
            continue
        combined = f"{text} {urlsplit(valid).path}"
        if not _FALLBACK_JOB_PAGE_RE.search(combined):
            continue
        score = 1
        if "stellenausschreibung" in combined.lower() or "stellenangebot" in combined.lower():
            score += 4
        elif "offene" in combined.lower() or "stellenanzeig" in combined.lower():
            score += 3
        elif "vacanc" in combined.lower() or "/jobs" in valid.lower():
            score += 2
        if score > best_score:
            best_score = score
            best_url = valid
    return best_url


def extract_jobs_from_html(html: str, base_url: str, uni_config: dict) -> list[RawJob]:
    """Extract validated RawJob candidates from a German university job listing page."""
    allowed_domains = uni_config.get("allowed_domains", [])
    uni_id = uni_config["id"]
    soup = BeautifulSoup(html, "lxml")

    # Prefer <main> or primary content area when present to avoid sidebar/menu noise
    root: Tag = (
        soup.find("main")
        or soup.find(attrs={"role": "main"})
        or soup.find(id=re.compile(r"^(main|content|page-content|primary)", re.I))
        or soup.body
        or soup
    )

    # Work on a detached copy so removing boilerplate doesn't mutate caller state
    for unwanted in root.find_all(["nav", "footer", "script", "style", "noscript", "svg", "form"]):
        unwanted.decompose()
    for banner in root.find_all(
        attrs={"class": re.compile(r"(cookie|consent|breadcrumb|pagination|social-share|skip-link)", re.I)}
    ):
        banner.decompose()

    base_clean = base_url.rstrip("/")
    jobs: list[RawJob] = []
    seen_urls: set[str] = set()

    for anchor in root.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        valid_url = resolve_and_validate_link(href, base_url, allowed_domains)
        if not valid_url:
            continue
        if valid_url.rstrip("/") == base_clean:
            continue

        path_lower = urlsplit(valid_url).path.lower()
        if _SKIP_PATH_RE.search(path_lower):
            continue
        if valid_url in seen_urls:
            continue

        link_text = _clean_text(anchor.get_text(" ", strip=True), 260)
        # If anchor text is generic ("PDF", "Details", "Mehr"), look for heading in parent container
        container = _find_job_container(anchor)
        container_text = _clean_text(container.get_text(" ", strip=True), 700) if container else link_text

        title = link_text
        if len(title) < 10 or _BOILERPLATE_TEXT_RE.match(title) or title.lower() in ("pdf", "download", "details", "ausschreibung", "zur ausschreibung"):
            heading = container.find(["h1", "h2", "h3", "h4", "h5", "strong", "td"]) if container else None
            if heading:
                candidate_title = _clean_text(heading.get_text(" ", strip=True), 260)
                if len(candidate_title) >= 10:
                    title = candidate_title

        if len(title) < 10 or _BOILERPLATE_TEXT_RE.match(title):
            continue

        url_looks_like_job = bool(_JOB_URL_HINT_RE.search(valid_url))
        title_looks_like_job = bool(_JOB_TITLE_HINT_RE.search(title))
        is_pdf = path_lower.endswith(".pdf")

        # Require at least one positive signal (job-like URL, PDF, or job-like title)
        if not (url_looks_like_job or title_looks_like_job or is_pdf):
            continue

        # Skip PDFs that are clearly generic info brochures (e.g., Datenschutz, Leitfaden)
        if is_pdf and re.search(
            r"(datenschutz|hinweise|leitfaden|satzung|ordnung|berufungsordnung|merkblatt|formular|lageplan)",
            title + " " + path_lower,
            re.IGNORECASE,
        ) and not _JOB_TITLE_HINT_RE.search(title):
            continue

        seen_urls.add(valid_url)
        jobs.append(RawJob(
            university_id=uni_id,
            title=title,
            url=valid_url,
            snippet=container_text,
            source_kind="pdf" if is_pdf else "html",
        ))

    return jobs


def _find_job_container(anchor: Tag) -> Tag | None:
    """Walk up at most 4 ancestors to find the semantic job card/row enclosing `anchor`."""
    current = anchor.parent
    for _ in range(4):
        if not isinstance(current, Tag):
            return None
        if current.name in ("article", "li", "tr"):
            return current
        classes = " ".join(current.get("class") or []).lower()
        if current.name in ("div", "section") and any(
            tok in classes for tok in ("job", "stelle", "vacanc", "teaser", "item", "card", "accordion", "entry", "row")
        ):
            return current
        current = current.parent
    return anchor.parent if isinstance(anchor.parent, Tag) else None


def scrape_university(
    uni_config: dict,
    fetcher: SafeFetcher,
    max_detail_fetches: int = 12,
) -> tuple[list[RawJob], str, str, str]:
    """Scrape a single university safely within its allowed_domains.

    Returns:
        (raw_jobs, resolved_url, status_code_label, note)
    """
    allowed_domains = uni_config.get("allowed_domains", [])
    primary_url = uni_config["jobs_url"]
    fallback_urls = list(uni_config.get("fallback_urls") or [])
    homepage_url = uni_config.get("homepage", "")

    resolved_url = primary_url
    status = "ok"
    note = ""

    result = fetcher.get(primary_url, allowed_domains)

    # Try explicit fallback URLs if primary returns 404/410
    if not result.ok and result.status_code in (404, 410):
        for fb in fallback_urls:
            fb_res = fetcher.get(fb, allowed_domains)
            if fb_res.ok:
                result = fb_res
                resolved_url = fb_res.url
                status = "fallback_url_used"
                note = f"Primary returned HTTP 404; used fallback {resolved_url}"
                break

    # Self-healing same-domain discovery from homepage if still 404
    if not result.ok and result.status_code in (404, 410) and homepage_url:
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

    if not result.ok:
        return [], resolved_url, "http_error", result.error or f"HTTP {result.status_code}"

    resolved_url = result.url
    raw_jobs: list[RawJob] = []

    if any(ft in result.content_type for ft in ("xml", "rss", "atom", "json")):
        raw_jobs = extract_jobs_from_feed(result.text, resolved_url, uni_config)
    elif "html" in result.content_type:
        html_text = result.text
        # Check if an explicit job RSS/Atom feed is advertised on the page
        alt_feed = find_alternate_feed_url(html_text, resolved_url, allowed_domains)
        if alt_feed:
            feed_res = fetcher.get(alt_feed, allowed_domains)
            if feed_res.ok:
                raw_jobs = extract_jobs_from_feed(feed_res.text, feed_res.url, uni_config)
        if not raw_jobs:
            raw_jobs = extract_jobs_from_html(html_text, resolved_url, uni_config)

    # Bounded depth-1 enrichment for short snippets or official job PDFs
    enriched_count = 0
    for job in raw_jobs:
        if enriched_count >= max_detail_fetches:
            break
        needs_enrich = job.source_kind == "pdf" or len(job.snippet) < 250
        if not needs_enrich:
            continue
        # Only enrich if URL is strictly allowlisted and different from listing page
        if job.url.rstrip("/") == resolved_url.rstrip("/"):
            continue
        detail_res = fetcher.get(job.url, allowed_domains)
        enriched_count += 1
        if not detail_res.ok:
            continue
        if detail_res.content_type == "application/pdf" or job.source_kind == "pdf":
            pdf_text = extract_pdf_text(detail_res.content, max_pages=3, max_chars=4000)
            if pdf_text:
                job.snippet = _clean_text(f"{job.snippet} {pdf_text}", 4000)
                job.source_kind = "pdf"
        elif "html" in detail_res.content_type:
            detail_soup = BeautifulSoup(detail_res.text, "lxml")
            main_el = detail_soup.find("main") or detail_soup.body or detail_soup
            for tag in main_el.find_all(["nav", "footer", "header", "script", "style", "aside"]):
                tag.decompose()
            detail_text = _clean_text(main_el.get_text(" ", strip=True), 3500)
            if len(detail_text) > len(job.snippet):
                job.snippet = detail_text

    if not raw_jobs and status == "ok":
        status = "zero_jobs"

    return raw_jobs, resolved_url, status, note
