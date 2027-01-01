"""Resilient HTML job page parser, strict genuine-job gate, BITE integration, and fallback discovery."""

from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from scraper.adapters.bite import extract_jobs_from_bite, find_bite_inline_keys, find_bite_listings
from scraper.adapters.rss_json import extract_jobs_from_feed
from scraper.adapters.workday import extract_jobs_from_workday, find_workday_sites
from scraper.fetch import SafeFetcher
from scraper.models import RawJob
from scraper.pdf_parser import extract_pdf_text
from scraper.safety import resolve_and_validate_link

logger = logging.getLogger(__name__)

_WS_RE = re.compile(r"\s+")

# Anchor text that indicates boilerplate navigation rather than job postings
_BOILERPLATE_TEXT_RE = re.compile(
    r"^(impressum|datenschutz|datenschutzhinweise|kontakt|startseite|home|suche|search|"
    r"menü|menu|navigation|sitemap|barrierefreiheit|leichte sprache|gebärdensprache|"
    r"english|deutsch|login|anmelden|abmelden|mehr erfahren|weiterlesen|read more|more|"
    r"zurück|zurücksetzen|reset|back|top|nach oben|drucken|print|teilen|share|rss|feed|newsletter|"
    r"cookie|einstellungen|akzeptieren|ablehnen|initiativbewerbung|"
    r"hinweise zur bewerbung|bewerbungshinweise|bedienungshinweise|allgemeine hinweise|"
    r"datenschutzinformationen für bewerber|gleichstellung|chancengleichheit|"
    r"familienfreundliche hochschule|karriere|stellenangebote|stellenausschreibungen|"
    r"offene stellen|stellenanzeigen|jobs|vacancies|berufungen|lehraufträge|aktuelles|"
    r"hochschule|studium|forschung|lehre|service|verwaltung|organisation|über uns|"
    r"berufungsmonitor|berufsausbildungen|interne stellenausschreibungen|"
    r"job- und praktikabörse|jobbörse|jobbörse für studierende|karriere ausbildung & praktikum)$",
    re.IGNORECASE,
)

# Structured ATS detail URLs that represent real individual job postings
ATS_DETAIL_URL_RE = re.compile(
    r"(/jobposting/[0-9a-f]{12,}|-[a-z]{2}-j\d+\.html\b|stellenticket\.de/.*/offers/|"
    r"candidate\.hr-manager\.net/ApplicationInit\.aspx\?.*ProjectId=\d+|"
    r"\.varbi\.com/.*what:job/jobID:\d+|"
    r"(?:rmpage=job&rmjob=\d+|reachmee\.com/.*job_id=\d+)|"
    r"jobbnorge\.no/.*/(?:job|stilling)/\d+|"
    r"kuntarekry\.fi/.*/\d+|"
    r"talentadore\.com/apply/|"
    r"softgarden\.io/.*/job/\d+|"
    r"karriere\.hs-hannover\.de/bewerbung/beschreibung-\d+|"
    r"taleo\.net/.*/viewRequisition\?.*rid=\d+|"
    r"preview\.cfm\?posting_id=\d+|"
    r"/job/view/\d+|"
    r"umantis\.com/Vacancies/\d+/Description/|"
    r"[?&]jobsitemap=[^&]+-job-\d+$|"
    r"myworkdayjobs\.com/.*/job/)",
    re.IGNORECASE,
)

# URL slugs that suggest a candidate job posting or official PDF
_JOB_URL_HINT_RE = re.compile(
    r"(\.pdf$|/jobposting/|-[a-z]{2}-j\d+\.html\b|/stellenausschreibung|/stellenangebot|"
    r"/offene-stelle|stellenticket\.de/.*/offers/|job_id=|tx_job|/job/view/\d+|"
    r"ProjectId=\d+|what:job/jobID:\d+|rmpage=job|jobbnorge\.no/.*/(?:job|stilling)/|"
    r"talentadore\.com/apply/|softgarden\.io/.*/job/|/bewerbung/beschreibung-\d+|"
    r"/lediga-tjanster/[^/]+|/ledige-stillinger/[^/]+|"
    r"taleo\.net/.*/viewRequisition|preview\.cfm\?posting_id=|"
    r"myworkdayjobs\.com/.*/job/|/vacancies/[^/]+|/open-positions/[^/]+|/careers/[^/]+)",
    re.IGNORECASE,
)

# Strict AGG gender/diversity markers present on nearly all German job postings
GENDER_MARKER_RE = re.compile(
    r"(\(\s*(?:m|w|d|f|x|gn|divers|\*)\s*[/|,-]\s*(?:m|w|d|f|x|divers|\*)"
    r"(?:\s*[/|,-]\s*(?:m|w|d|f|x|divers|\*)){0,3}\s*\)"
    r"|\(\s*all\s+genders\s*\)"
    r"|\b(?:m/w/d/x|w/m/d/x|m/w/d|w/m/d|d/m/w|m\|w\|d|w\|m\|d|m/f/d|f/m/d|m/w/x|w/m/x)\b)",
    re.IGNORECASE,
)

# Strict employment role nouns (DE, EN, DK, SE, NO, FI, FR — NO generic subject-matter words!)
STRONG_ROLE_TITLE_RE = re.compile(
    r"\b(professur|professor\*?in|professorin|professor|professori|professeur|"
    r"gastprofessur|vertretungsprofessur|juniorprofessur|"
    r"assistant\s+professor|associate\s+professor|full\s+professor|visiting\s+professor|"
    r"mitarbeiter\*?in|mitarbeiterin|mitarbeiter|akademische\s+mitarbeit|künstlerische\s+mitarbeit|"
    r"wissenschaftliche\s+mitarbeit|beschäftigte[rn]?|"
    r"lehrkraft|lfba|lehrauftrag|lehrbeauftragte[rn]?|dozent\*?in|dozentin|lecturer|"
    r"sessional\s+(?:instructor|lecturer|faculty)|adjunct|instructor|chargé\s+de\s+cours|"
    r"lektor|universitetslektor|biträdande\s+lektor|adjunkt|førsteamanuensis|amanuensis|hovedlærer|underviser|"
    r"lehtori|yliopistonlehtori|tutkija|väitöskirjatutkija|tohtorikoulutettava|"
    r"werkstattleitung|werkstattleiter\*?in|laborleitung|studioleitung|laboringenieur\*?in|"
    r"techniker\*?in|meister\*?in|meister/-in|veranstaltungstechniker\*?in|"
    r"technician|studio\s+technician|lab\s+(?:manager|coordinator|technician)|workshop\s+(?:manager|lead|technician)|"
    r"fabricator|verkstedmester|verkstedleder|verkstadstekniker|tekniker|työpajamestari|teknikko|avdelingsingeniør|overingeniør|"
    r"studentische[rns]?\s+hilfskraft|wissenschaftliche[rns]?\s+hilfskraft|\bshk\b|\bwhk\b|werkstudent\*?in|"
    r"referent\*?in|sachbearbeiter\*?in|stellenausschreibung|stellenangebot|"
    r"research\s+associate|research\s+fellow|research\s+assistant|researcher|forskare|"
    r"postdoc|postdoctoral|phd\s+(?:position|fellow|candidate|student)|ph\.d\.-stipendiat|stipendiat|doktorand\*?in|"
    r"curator|director\s+of|head\s+of|coordinator|specialist|engineer|developer|"
    r"open\s+position|job\s+opening|vacancy|vacancy\s+notice|course\s+appointments?|faculty\s+position|tenure-track|tenure\s+track)\b",
    re.IGNORECASE,
)

# Concrete employment/contract proof in title or body (multilingual)
EMPLOYMENT_PROOF_RE = re.compile(
    r"\b(tv-l|tvöd|tv-h|entgeltgruppe|besoldungsgruppe|\bw\s?[123]\b|eg\s?\d{1,2}|e\s?1[0-5]\b|"
    r"vollzeit|teilzeit|\d{2}\s*%|wochenstunden|kennziffer|bewerbungsfrist|zu\s+besetzen|"
    r"stellenausschreibung|application\s+deadline|closing\s+date|apply\s+(?:now|by)|full-time|part-time|"
    r"tenure-track|permanent|fixed-term|salary|unbefristet|befristet|"
    r"ansøgningsfrist|søknadsfrist|sista\s+ansökningsdag|ansök\s+senast|haku\s+päättyy|ledig\s+stilling|"
    r"omfattning|anställningsform|visstidsanställning|tidsbegränsad|söker|søger|tiltrædelse|stillingen|fuldtid|deltid|ansøgning|ansökan)\b",
    re.IGNORECASE,
)

# Non-job paths: degree programs, student admission, library, directories, news, policy pages
_SKIP_PATH_RE = re.compile(
    r"(/impressum|/datenschutz|/privacy|/kontakt|/contact|/sitemap|/suche|/search|"
    r"/login|/sign_in|/wp-login|/calendar|/events|/veranstaltungen|/ausstellungen|/termine|/kalender|"
    r"/presse(?:/|$)|/studium(?:/|$)|/studiengaenge|/studiengang|/studienangebot|"
    r"/studienbewerbung|/studieninteressierte|/studienstart|/studienberatung|"
    r"/studierende(?:/|$)|/bewerbung-informationen|/bewerbung-studium|/zulassung|"
    r"/immatrikulation|/mappenberatung|/eignungspruefung|/modulplan|/weiterbildung|"
    r"/campus(?:/|$)|/international-office|/career-service|/career_center|/alumni|"
    r"/bibliothek|/datenbanken|/organisation(?:/|$)|/fachbereiche(?:/|$)|/fachbereich-|"
    r"/fakultaeten(?:/|$)|/fakultaet-|/institute(?:/|$)|/institut-fuer-|/personen(?:/|$)|"
    r"/lehrende(?:/|$)|/projekt/project/|/publikation/|/berufungsmonitor|"
    r"/laufende-berufungsverfahren|/berufungsverfahren/?$|/benefits/?$|/chancengerechtigkeit/?$|"
    r"/interne-stellenausschreibungen|/job-und-praktikaboerse|/ausbildung-praktikum|"
    r"/berufsausbildungen|/anlaufstellen|/ansprechpartner|/stabsstellen/?$|/forschungsstellen|"
    r"/admissions(?:/|$)|/how-to-apply|/uddannelser|/utbildning|/opptak|/hakeminen|"
    r"/future-students|/current-students|/student-services|/co-op-careers|/career-development|"
    r"/career-coop|/karriereveje|/karrierevaerkstedet|/application-faqs|jobteaser\.com)",
    re.IGNORECASE,
)

# Generic hub/directory/program titles that are never individual vacancies
_NON_JOB_TITLE_PREFIX_RE = re.compile(
    r"^(jobbörse|stellenangebote|stellenausschreibungen|offene stellen|stellenanzeigen|"
    r"karriere\b|berufungsmonitor|fachbereich\b|fakultät\b|institut\s+für\b|"
    r"modulplan\b|studienschwerpunkte\b|tutoren\s*\(w/m\)$|studienrichtungskoordinatoren|"
    r"ausbildung\s*&\s*praktikum|beratungsthemen|kompetenzwerkstatt)",
    re.IGNORECASE,
)

# Press releases, prizes, exhibitions, and completed appointments (not open vacancies)
_NEWS_OR_AWARD_TITLE_RE = re.compile(
    r"\b(wird\s+(?:neue[rs]?|direktor|professor|rektor|präsident)|"
    r"erhält\s+.*(?:preis|award)|ausgezeichnet\s+mit|gewinnen\s+.*preis|nachruf|trauert\s+um)\b",
    re.IGNORECASE,
)

# Student degree-program admission announcements ("Bewerbungsschluss für das Wintersemester")
_STUDENT_ADMISSION_RE = re.compile(
    r"((?:bewerbungsschluss|bewerbungsfrist|bewerbung)\s+(?:für\s+das\s+|zum\s+)?(?:wintersemester|sommersemester|studium|bachelor|master)|"
    r"studienbewerbung|eignungsprüfung|mappenprüfung|aufnahmeprüfung|zulassung\s+zum\s+studium|immatrikulation)",
    re.IGNORECASE,
)

# Used only for self-healing same-domain fallback discovery from homepage
_FALLBACK_JOB_PAGE_RE = re.compile(
    r"(stellenausschreibung|stellenangebot|offene[- ]stellen|stellenanzeigen|"
    r"karriere|vacancies|ledige-stillinger|lediga-tjanster|lediga-jobb|"
    r"jobba-pa|jobba-hos-oss|open-positions|open-jobs|vacant-positions|"
    r"careers-at|work-with-us|work-at|/jobs/?$|/stellen/?$|/stellen\.html|/careers/?$)",
    re.IGNORECASE,
)

# Official site-wide maintenance notice detector
_MAINTENANCE_PAGE_RE = re.compile(
    r"(wegen\s+wartungsarbeiten|im\s+wartungsmodus|"
    r"aktuell\s+nicht\s+erreichbar.*wartung|"
    r"site\s+is\s+under\s+maintenance|temporarily\s+unavailable\s+for\s+maintenance)",
    re.IGNORECASE | re.DOTALL,
)

# Anti-bot interstitials are served with HTTP 200 but contain no listings. They must be
# reported as a failed fetch, never as "this university has zero open jobs".
BOT_CHALLENGE_NOTE = "Portal served an anti-bot challenge page instead of its listings."
_BOT_CHALLENGE_RE = re.compile(
    r"(während\s+ihre\s+anfrage\s+geprüft\s+wird|"
    r"checking\s+(?:your\s+browser|if\s+the\s+site\s+connection\s+is\s+secure)|"
    r"verify(?:ing)?\s+(?:that\s+)?you\s+are\s+(?:a\s+)?human|"
    r"making\s+sure\s+you(?:'|’)?\s*(?:a)?re\s+not\s+a\s+bot|"
    r"enable\s+javascript\s+and\s+cookies\s+to\s+continue|"
    r"\bjust\s+a\s+moment\s*(?:\.\.\.|…))",
    re.IGNORECASE,
)
_BOT_CHALLENGE_MAX_VISIBLE_CHARS = 1000


def is_bot_challenge_page(html: str, content_type: str = "text/html") -> bool:
    """True for a near-empty anti-bot page; long real pages quoting such a phrase never match."""
    if "html" not in content_type or not html:
        return False
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()
    visible = _clean_text(soup.get_text(" ", strip=True), _BOT_CHALLENGE_MAX_VISIBLE_CHARS + 1)
    return len(visible) <= _BOT_CHALLENGE_MAX_VISIBLE_CHARS and bool(_BOT_CHALLENGE_RE.search(visible))


def _clean_text(text: str, max_len: int = 800) -> str:
    return _WS_RE.sub(" ", text or "").strip()[:max_len]


def _is_non_job_title(title: str) -> bool:
    if _BOILERPLATE_TEXT_RE.match(title):
        return True
    if not _NON_JOB_TITLE_PREFIX_RE.match(title):
        return False
    # Exact generic hub label "Tutoren (w/m)" is never a specific posting
    if re.match(r"^tutoren\s*\(w/m\)$", title, re.IGNORECASE):
        return True
    # Allow card titles that start with a section prefix (e.g. "Offene Stellen ... (m/w/d)")
    # when they clearly contain a gender marker for a real vacancy
    return not bool(GENDER_MARKER_RE.search(title))


def _extract_anchor_title(anchor: Tag) -> str:
    """Extract the cleanest title from an anchor, preferring inner card headings when present."""
    for selector in ("h1", "h2", "h3", "h4"):
        heading = anchor.find(selector)
        if heading:
            candidate = _clean_text(heading.get_text(" ", strip=True), 260)
            if len(candidate) >= 10:
                return candidate
    card_title = anchor.find(attrs={"class": re.compile(r"\b(card-title|job-title|posting-title)\b", re.I)})
    if card_title:
        candidate = _clean_text(card_title.get_text(" ", strip=True), 260)
        if len(candidate) >= 10:
            return candidate
    return _clean_text(anchor.get_text(" ", strip=True), 260)


def is_genuine_job_posting(
    title: str,
    url: str,
    snippet: str = "",
    source_kind: str = "html",
) -> bool:
    """Strict gate ensuring only genuine employment vacancies enter the scoring pipeline."""
    clean_title = _clean_text(title, 300)
    clean_snippet = _clean_text(snippet, 1200)
    if len(clean_title) < 10:
        return False

    parsed = urlsplit(url)
    path_lower = (parsed.path or "").lower()
    stripped_path = path_lower.strip("/")

    # A root domain URL or generic home page is never an individual job posting
    if stripped_path in ("", "startseite", "de", "en", "home", "index.html", "index.php"):
        return False

    if _SKIP_PATH_RE.search(path_lower):
        return False

    if _is_non_job_title(clean_title):
        return False

    if _NEWS_OR_AWARD_TITLE_RE.search(clean_title):
        return False

    has_gender_title = bool(GENDER_MARKER_RE.search(clean_title))
    has_role_title = bool(STRONG_ROLE_TITLE_RE.search(clean_title))

    # Reject student degree-program admission pages unless the title is explicitly an employment role
    if _STUDENT_ADMISSION_RE.search(f"{clean_title} {clean_snippet[:400]}") and not (
        has_gender_title or has_role_title
    ):
        return False

    # Structured ATS records (BITE / Workday JSON APIs or explicit ATS job-detail URLs) are verified vacancies
    if source_kind in ("bite", "workday") or ATS_DETAIL_URL_RE.search(url):
        return True

    # Generic HTML / PDF / RSS items MUST exhibit concrete employment proof
    if has_gender_title or GENDER_MARKER_RE.search(clean_snippet[:600]):
        return True

    if has_role_title and (
        EMPLOYMENT_PROOF_RE.search(f"{clean_title} {clean_snippet}")
        or path_lower.endswith(".pdf")
    ):
        return True

    return False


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
            title_attr = str(link.get("title", "")).lower()
            if any(k in (href.lower() + " " + title_attr) for k in ("stelle", "job", "karriere", "vacanc")):
                valid = resolve_and_validate_link(href, base_url, allowed_domains)
                if valid:
                    return valid
    return None


def discover_fallback_jobs_url(html: str, homepage_url: str, allowed_domains: list[str]) -> str | None:
    """Scan homepage for a same-domain index link to Stellenausschreibungen/Karriere/Jobs."""
    soup = BeautifulSoup(html, "lxml")
    best_url: str | None = None
    best_score = 0
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        text = _clean_text(anchor.get_text(" ", strip=True), 120)
        valid = resolve_and_validate_link(href, homepage_url, allowed_domains)
        if not valid or valid.rstrip("/") == homepage_url.rstrip("/"):
            continue
        path = urlsplit(valid).path
        path_lower = path.lower()
        # Avoid selecting a single news article or individual job posting as the university index page
        if len(path) > 65 or any(tok in path_lower for tok in ("/news/", "m-w-d", "mwithd", "w-m-d", ".pdf")):
            continue
        if re.search(r"/aktuelles/stellenausschreibung-", path_lower):
            continue
        if _SKIP_PATH_RE.search(path_lower):
            continue
        combined = f"{text} {path}"
        if not _FALLBACK_JOB_PAGE_RE.search(combined):
            continue
        score = 1
        if "stellenausschreibungen" in combined.lower() or "stellenangebote" in combined.lower():
            score += 4
        elif "offene-stellen" in path_lower or "stellenanzeigen" in combined.lower():
            score += 3
        elif "vacanc" in combined.lower() or path_lower.rstrip("/").endswith(("/jobs", "/stellen", "/karriere")):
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

    for unwanted in root.find_all(["nav", "footer", "script", "style", "noscript", "svg"]):
        # Some sites (HFU) wrap the job list itself in <nav>
        if unwanted.name == "nav" and unwanted.find("a", href=ATS_DETAIL_URL_RE):
            continue
        unwanted.decompose()
    for banner in root.find_all(
        attrs={
            "class": re.compile(
                r"(?:^|[\s_-])(cookie|consent|breadcrumb|pagination|social-share|skip-link|main-nav|nav-menu|site-menu|menu_container)(?:$|[\s_-])",
                re.I,
            )
        }
    ):
        banner.decompose()

    base_clean = base_url.rstrip("/")
    jobs: list[RawJob] = []
    seen_urls: set[str] = set()

    for anchor in root.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        valid_url = resolve_and_validate_link(href, base_url, allowed_domains)
        if not valid_url or valid_url.rstrip("/") == base_clean:
            continue

        path_lower = urlsplit(valid_url).path.lower()
        if path_lower.strip("/") in ("", "startseite", "de", "en", "home"):
            continue
        if _SKIP_PATH_RE.search(path_lower):
            continue
        if valid_url in seen_urls:
            continue

        link_text = _extract_anchor_title(anchor)
        container = _find_job_container(anchor)
        container_text = _clean_text(container.get_text(" ", strip=True), 700) if container else link_text

        title = link_text
        if (
            len(title) < 10
            or _BOILERPLATE_TEXT_RE.match(title)
            or title.lower() in ("pdf", "download", "details", "mehr", "ausschreibung", "zur ausschreibung")
        ):
            heading = container.find(["h1", "h2", "h3", "h4", "h5", "strong", "td"]) if container else None
            if heading:
                candidate_title = re.sub(r"^\+\s*", "", _clean_text(heading.get_text(" ", strip=True), 260))
                if len(candidate_title) >= 10:
                    title = candidate_title

        if len(title) < 10 or _is_non_job_title(title):
            continue
        if _NEWS_OR_AWARD_TITLE_RE.search(title):
            continue

        is_pdf = path_lower.endswith(".pdf")
        is_ats = bool(ATS_DETAIL_URL_RE.search(valid_url))
        has_employment_title = bool(GENDER_MARKER_RE.search(title) or STRONG_ROLE_TITLE_RE.search(title))
        url_looks_like_job = bool(_JOB_URL_HINT_RE.search(valid_url))

        # Only accept candidates with a real employment marker, ATS detail URL, or job PDF/slug
        if not (is_ats or has_employment_title or is_pdf or url_looks_like_job):
            continue

        # Skip generic administrative/info PDFs
        if is_pdf and re.search(
            r"(datenschutz|hinweise|leitfaden|satzung|ordnung|berufungsordnung|merkblatt|formular|lageplan|modulhandbuch|studienordnung)",
            title + " " + path_lower,
            re.IGNORECASE,
        ) and not has_employment_title:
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
    bite_transport: object | None = None,
) -> tuple[list[RawJob], str, str, str]:
    """Scrape a single university safely within its allowed_domains."""
    allowed_domains = uni_config.get("allowed_domains", [])
    primary_url = uni_config["jobs_url"]
    fallback_urls = list(uni_config.get("fallback_urls") or [])
    homepage_url = uni_config.get("homepage", "")

    resolved_url = primary_url
    status = "ok"
    note = ""

    result = fetcher.get(primary_url, allowed_domains)

    if not result.ok and result.status_code in (404, 410):
        for fb in fallback_urls:
            fb_res = fetcher.get(fb, allowed_domains)
            if fb_res.ok:
                result = fb_res
                resolved_url = fb_res.url
                status = "fallback_url_used"
                note = f"Primary returned HTTP 404; used fallback {resolved_url}"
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
                return (
                    [],
                    homepage_url,
                    "site_maintenance",
                    "Official university website is temporarily offline for maintenance (Wartungsarbeiten).",
                )

    if not result.ok:
        return [], resolved_url, "http_error", result.error or f"HTTP {result.status_code}"
    if is_bot_challenge_page(result.text, result.content_type):
        return [], resolved_url, "http_error", BOT_CHALLENGE_NOTE

    resolved_url = result.url
    raw_jobs: list[RawJob] = []
    seen_urls: set[str] = set()

    pages_to_parse = [(result, resolved_url)]
    for extra_url in list(uni_config.get("extra_urls") or []):
        if extra_url and extra_url != resolved_url:
            extra_res = fetcher.get(extra_url, allowed_domains)
            if extra_res.ok:
                pages_to_parse.append((extra_res, extra_res.url))

    for page_res, page_url in pages_to_parse:
        if any(ft in page_res.content_type for ft in ("xml", "rss", "atom", "json")):
            for fj in extract_jobs_from_feed(page_res.text, page_url, uni_config):
                if fj.url not in seen_urls:
                    seen_urls.add(fj.url)
                    raw_jobs.append(fj)
        elif "html" in page_res.content_type:
            html_text = page_res.text

            # 1. Structured BITE Bewerbermanager widgets (v4/v5 listings, iframes & v1 inline keys)
            bite_listings = find_bite_listings(html_text)
            bite_inline_keys = find_bite_inline_keys(html_text)
            if bite_listings or bite_inline_keys:
                bite_jobs = extract_jobs_from_bite(
                    bite_listings,
                    uni_config,
                    max_detail_fetches=max_detail_fetches,
                    transport=bite_transport,  # type: ignore[arg-type]
                    extra_keys=bite_inline_keys,
                )
                for bj in bite_jobs:
                    if bj.url not in seen_urls:
                        seen_urls.add(bj.url)
                        raw_jobs.append(bj)

            # 1b. Workday CXS JSON boards (used by Aalto & several Canadian universities)
            workday_sites = find_workday_sites(html_text, explicit_url=uni_config.get("workday_url"))
            if workday_sites:
                for wj in extract_jobs_from_workday(workday_sites, uni_config, max_pages_per_term=10):
                    if wj.url not in seen_urls:
                        seen_urls.add(wj.url)
                        raw_jobs.append(wj)

            # 2. Advertised job RSS/Atom feed
            alt_feed = find_alternate_feed_url(html_text, page_url, allowed_domains)
            if alt_feed and not raw_jobs:
                feed_res = fetcher.get(alt_feed, allowed_domains)
                if feed_res.ok:
                    for fj in extract_jobs_from_feed(feed_res.text, feed_res.url, uni_config):
                        if fj.url not in seen_urls:
                            seen_urls.add(fj.url)
                            raw_jobs.append(fj)

            # 3. Direct HTML / PDF postings on the page
            for hj in extract_jobs_from_html(html_text, page_url, uni_config):
                if hj.url not in seen_urls:
                    seen_urls.add(hj.url)
                    raw_jobs.append(hj)

    # Bounded depth-1 enrichment for non-BITE/non-Workday short snippets or official job PDFs
    enriched_count = 0
    for job in raw_jobs:
        if job.source_kind in ("bite", "workday"):
            continue
        if enriched_count >= max_detail_fetches:
            break
        needs_enrich = job.source_kind == "pdf" or len(job.snippet) < 250
        if not needs_enrich:
            continue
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
            heading = main_el.find("h1") if job.source_kind == "sitemap" else None
            if heading:
                job.title = _clean_text(heading.get_text(" ", strip=True), 260) or job.title
            detail_text = _clean_text(main_el.get_text(" ", strip=True), 3500)
            if len(detail_text) > len(job.snippet):
                job.snippet = detail_text

    # Final strict verification: drop any page that is not a genuine employment job posting
    verified_jobs = [
        job for job in raw_jobs
        if is_genuine_job_posting(job.title, job.url, job.snippet, job.source_kind)
    ]

    if not verified_jobs and status == "ok":
        if "html" in result.content_type and len(result.text) < 4000 and _MAINTENANCE_PAGE_RE.search(result.text):
            status = "site_maintenance"
            note = "Official university website is temporarily offline for maintenance (Wartungsarbeiten)."
        else:
            status = "zero_jobs"

    return verified_jobs, resolved_url, status, note
