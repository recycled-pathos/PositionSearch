"""Bilingual (German + English) deterministic scorer, role classifier, and metadata extractor."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from urllib.parse import urlsplit

from scraper.models import RawJob, ScoredJob
from scraper.safety import host_matches_allowlist, sanitize_text_field

ALLOWED_CATEGORIES = frozenset({
    "new_media_art",
    "creative_tech",
    "electronics_workshops",
    "ai_in_art",
    "tech_and_design",
})

ALLOWED_ROLE_TYPES = frozenset({
    "professorship",
    "academic_artistic_staff",
    "workshop_lab",
    "lecturer",
    "student_assistant",
    "other",
})

_MONTH_MAP = {
    "januar": 1, "january": 1, "jan": 1,
    "februar": 2, "february": 2, "feb": 2,
    "märz": 3, "maerz": 3, "march": 3, "mär": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "december": 12, "dez": 12, "dec": 12,
}

# Context window near explicit deadline wording
_DEADLINE_TRIGGER_RE = re.compile(
    r"(?:bewerbungsfrist|bewerbungsschluss|frist|bis zum|bis einschließlich|"
    r"einsendeschluss|application deadline|closing date|apply by|deadline)"
    r"[^0-9]{0,35}",
    re.IGNORECASE,
)

_NUM_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b")
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_NAMED_DATE_RE = re.compile(
    r"\b(\d{1,2})\.?\s+(" + "|".join(_MONTH_MAP.keys()) + r")\.?\s+(20\d{2})\b",
    re.IGNORECASE,
)
_EN_NAMED_DATE_RE = re.compile(
    r"\b(" + "|".join(_MONTH_MAP.keys()) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b",
    re.IGNORECASE,
)

_PAY_GRADE_W_RE = re.compile(r"\b(?:Besoldungsgruppe\s+)?W\s?[123]\b")
_PAY_GRADE_TV_RE = re.compile(
    r"\b("
    r"(?:TV-L|TVöD|TV-H|TV-BA|Entgeltgruppe|EG)\s*E?\s*\d{1,2}[a-zA-Z]?"
    r"|E\s?(?:9[a-c]?|1[0-5])\s*(?:TV-L|TVöD|TV-H)"
    r")",
    re.IGNORECASE,
)

# Role classification regexes (checked primarily against title, then snippet)
_STUDENT_RE = re.compile(
    r"(studentische[rns]?\s+hilfskraft|wissenschaftliche[rns]?\s+hilfskraft\s*\(stud|"
    r"stud\.\s*hilfskraft|\bshk\b|\bwhk\b|tutor\*?in|tutorin\b|tutor/|werkstudent|"
    r"student\s+assistant|graduate\s+assistant|praktikum\b|praktikant)",
    re.IGNORECASE,
)
_PROF_RE = re.compile(
    r"(professur|professor\*?in|professor\b|professori|professeur|gastprofessur|vertretungsprofessur|"
    r"juniorprofessur|w\s?[123]\s*-?\s*professur|assistant\s+professor|associate\s+professor|full\s+professor|"
    r"førsteamanuensis|universitetslektor)",
    re.IGNORECASE,
)
_WORKSHOP_RE = re.compile(
    r"(werkstattleitung|werkstattleiter|studioleitung|laborleitung|laboringenieur|"
    r"künstlerisch-technische|technische[rns]?\s+mitarbeiter|elektronikwerkstatt|"
    r"medienwerkstatt|medienlabor|digitalwerkstatt|fablab|makerspace|medientechnik|"
    r"workshop\s+(?:lead|manager|technician)|lab\s+(?:manager|technician|coordinator)|"
    r"studio\s+technician|\btechnician\b|werkstattmitarbeiter|verkstedmester|verkstadstekniker|"
    r"työpajamestari|teknikko|tonmeister|sound\s+engineer|veranstaltungstechnik)",
    re.IGNORECASE,
)
_LECTURER_RE = re.compile(
    r"(lehrauftrag|lehrbeauftragte|lehrkraft\s+für\s+besondere\s+aufgaben|\blfba\b|"
    r"dozent\*?in|dozentur|lecturer\b|visiting\s+lecturer|lehrperson|"
    r"sessional\s+(?:instructor|lecturer)|adjunct|instructor\b|\blektor\b|\badjunkt\b|\blehtori\b|chargé\s+de\s+cours)",
    re.IGNORECASE,
)
_STAFF_RE = re.compile(
    r"(künstlerische[rns]?\s+mitarbeiter|wissenschaftliche[rns]?\s+mitarbeiter|"
    r"künstlerisch-wissenschaftliche|akademische[rns]?\s+mitarbeiter|"
    r"research\s+associate|research\s+assistant|research\s+fellow|researcher\b|postdoc|postdoctoral|"
    r"qualifikationsstelle|projektmitarbeiter|projektkoordinator|fellowship|\bwimi\b|\bkümi\b|"
    r"phd\s+(?:position|fellow|candidate)|stipendiat|doktorand|forskare|tutkija|väitöskirjatutkija)",
    re.IGNORECASE,
)


def compute_job_id(university_id: str, url: str) -> str:
    return hashlib.sha256(f"{university_id}|{url}".encode("utf-8")).hexdigest()[:16]


def compute_content_hash(title: str, snippet: str) -> str:
    payload = f"{title.strip()}|{snippet.strip()[:1000]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _term_in_text(term: str, text_lower: str) -> bool:
    """Match short terms on word boundaries and longer phrases as case-insensitive substrings."""
    t = term.lower().strip()
    if not t:
        return False
    if len(t) <= 4 and t.isalnum():
        return bool(re.search(rf"(?<![a-z0-9äöüß]){re.escape(t)}(?![a-z0-9äöüß])", text_lower))
    return t in text_lower


def _parse_single_date(segment: str) -> str | None:
    m = _NUM_DATE_RE.search(segment)
    if m:
        day, month, year_s = int(m.group(1)), int(m.group(2)), m.group(3)
        year = int(year_s) + 2000 if len(year_s) == 2 else int(year_s)
        return _validate_date(year, month, day)

    m = _NAMED_DATE_RE.search(segment)
    if m:
        day = int(m.group(1))
        month = _MONTH_MAP.get(m.group(2).lower(), 0)
        year = int(m.group(3))
        return _validate_date(year, month, day)

    m = _EN_NAMED_DATE_RE.search(segment)
    if m:
        month = _MONTH_MAP.get(m.group(1).lower(), 0)
        day = int(m.group(2))
        year = int(m.group(3))
        return _validate_date(year, month, day)

    m = _ISO_DATE_RE.search(segment)
    if m:
        return _validate_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    return None


def _validate_date(year: int, month: int, day: int) -> str | None:
    if not (2024 <= year <= 2035):
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def extract_deadline(text: str) -> str | None:
    """Extract ISO YYYY-MM-DD application deadline from German or English posting text."""
    if not text:
        return None
    for match in _DEADLINE_TRIGGER_RE.finditer(text):
        window = text[match.start(): match.end() + 45]
        parsed = _parse_single_date(window)
        if parsed:
            return parsed
    return None


def extract_pay_grade(text: str) -> str | None:
    if not text:
        return None
    m = _PAY_GRADE_W_RE.search(text) or _PAY_GRADE_TV_RE.search(text)
    if not m:
        return None
    grade = re.sub(r"\s+", " ", m.group(0)).strip()
    grade = re.sub(r"^Besoldungsgruppe\s+", "", grade, flags=re.IGNORECASE)
    grade = re.sub(r"^Entgeltgruppe\s+", "EG ", grade, flags=re.IGNORECASE)
    return grade.upper() if len(grade) <= 4 else grade


def classify_role(title: str, snippet: str) -> tuple[str, bool]:
    """Return (role_type, is_student_role)."""
    if _STUDENT_RE.search(title):
        return "student_assistant", True
    if _PROF_RE.search(title):
        return "professorship", False
    if _WORKSHOP_RE.search(title):
        return "workshop_lab", False
    if _LECTURER_RE.search(title):
        return "lecturer", False
    if _STAFF_RE.search(title):
        return "academic_artistic_staff", False

    # Fallback check in first 450 chars of snippet
    head = snippet[:450]
    if _STUDENT_RE.search(head):
        return "student_assistant", True
    if _PROF_RE.search(head):
        return "professorship", False
    if _WORKSHOP_RE.search(head):
        return "workshop_lab", False
    if _LECTURER_RE.search(head):
        return "lecturer", False
    if _STAFF_RE.search(head):
        return "academic_artistic_staff", False

    return "other", False


def compute_status_tier(job: ScoredJob) -> str:
    """Compute final visibility tier (`matched`, `borderline`, or `excluded`).

    Tuned for high recall (preferring false positives over false negatives):
    - Matched: Gemini relevant with confidence >= 40 (or deterministic score >= 2 when LLM unavailable)
    - Borderline: Gemini relevant with confidence < 40, OR Gemini uncertain rejection (<= 75),
      OR deterministic keyword hit >= 2 so interesting edge cases remain browsable.
    """
    if job.hard_excluded:
        return "excluded"

    if job.llm_classified and job.llm_relevant is not None:
        conf = job.llm_confidence if job.llm_confidence is not None else 0
        if job.llm_relevant and conf >= 40:
            return "matched"
        if (job.llm_relevant and conf < 40) or (not job.llm_relevant and (conf <= 75 or job.det_score >= 2)):
            return "borderline"
        return "excluded"

    # Deterministic fallback when LLM did not run or was skipped
    if job.det_score >= 2:
        return "matched"
    if job.det_score >= 1:
        return "borderline"
    return "excluded"


def score_posting(raw_job: RawJob, uni_config: dict, taxonomy: dict) -> ScoredJob:
    """Deterministically score a RawJob using the bilingual taxonomy and institution rules."""
    title = sanitize_text_field(raw_job.title, max_len=280)
    snippet = sanitize_text_field(raw_job.snippet, max_len=4000)
    title_l = title.lower()
    body_l = snippet.lower()
    combined_l = f"{title_l} {body_l}"

    categories_cfg = taxonomy.get("categories", [])
    cat_scores: dict[str, int] = {}
    matched_keywords: list[str] = []
    seen_kw: set[str] = set()
    title_high_hit = False

    for cat in categories_cfg:
        cat_id = cat["id"]
        c_score = 0
        for kw in cat.get("keywords_high", []):
            in_title = _term_in_text(kw, title_l)
            in_body = _term_in_text(kw, body_l)
            if in_title:
                c_score += 3
                title_high_hit = True
            elif in_body:
                c_score += 2
            if (in_title or in_body) and kw.lower() not in seen_kw:
                seen_kw.add(kw.lower())
                matched_keywords.append(kw)
        for kw in cat.get("keywords_medium", []):
            in_title = _term_in_text(kw, title_l)
            in_body = _term_in_text(kw, body_l)
            if in_title:
                c_score += 2
            elif in_body:
                c_score += 1
            if (in_title or in_body) and kw.lower() not in seen_kw:
                seen_kw.add(kw.lower())
                matched_keywords.append(kw)
        if c_score > 0:
            cat_scores[cat_id] = c_score

    total_score = sum(cat_scores.values())
    ordered_cats = [cid for cid, _ in sorted(cat_scores.items(), key=lambda kv: (-kv[1], kv[0]))]

    hard_excluded = False

    # 1. Hard administrative exclusions unless title explicitly mentions a high-value target keyword
    for excl in taxonomy.get("hard_exclude_title_terms", []):
        if _term_in_text(excl, title_l) and not title_high_hit:
            hard_excluded = True
            break

    # 2. Traditional non-digital workshops excluded unless paired with tech/digital/electronics signals
    if not hard_excluded:
        trad_hit = any(_term_in_text(t, title_l) for t in taxonomy.get("traditional_workshop_exclusions", []))
        if trad_hit:
            has_digital_tech = any(
                cid in ("new_media_art", "creative_tech", "ai_in_art")
                for cid in ordered_cats
            ) or any(
                kw in combined_l
                for kw in ("elektronik", "digital", "cnc", "3d-druck", "lasercut", "robotik", "sensorik", "mechatronik", "prototyping")
            )
            if not has_digital_tech:
                hard_excluded = True

    # 3. Multi-faculty noise guard (context_required: true) — recall-first:
    # Allow interesting tech/AI/sensing/computer-vision/prototyping/media roles through to Gemini;
    # only hard-exclude unmistakable non-art business/heavy-engineering/care faculties.
    if not hard_excluded and uni_config.get("context_required", False):
        job_host = (urlsplit(raw_job.url).hostname or "").lower()
        art_domains = taxonomy.get("art_specific_domains", [])
        on_art_domain = host_matches_allowlist(job_host, art_domains)

        if not on_art_domain:
            art_signals = taxonomy.get("art_context_signals", [])
            has_art_context = any(_term_in_text(sig, combined_l) for sig in art_signals)
            has_interesting_tech = any(
                cid in ("ai_in_art", "creative_tech", "new_media_art") for cid in ordered_cats
            ) or any(
                kw in combined_l
                for kw in (
                    "fernerkundung", "remote sensing", "computer vision", "deep learning",
                    "machine learning", "robotik", "robotics", "sensorik", "prototyping",
                    "fablab", "makerspace", "xr", "vr", "ar", "interaktiv", "interactive",
                    "akustik", "acoustics", "lichtgestaltung", "lighting design", "biodesign",
                )
            )
            non_art_terms = taxonomy.get("non_art_faculty_exclusions", [])
            has_non_art_faculty = any(_term_in_text(term, combined_l) for term in non_art_terms)

            if not (has_art_context or has_interesting_tech):
                hard_excluded = True
            elif has_non_art_faculty:
                non_art_in_title = any(_term_in_text(term, title_l) for term in non_art_terms)
                strong_art_in_title = any(
                    _term_in_text(sig, title_l)
                    for sig in (
                        "kunst", "medien", "media", "gestaltung", "game", "film", "sound",
                        "kisd", "peter behrens", "interaktion", "mediendesign",
                        "kommunikationsdesign", "produktdesign", "industrial design",
                        "interaction design", "interface design", "game design",
                    )
                )
                if non_art_in_title or not strong_art_in_title:
                    hard_excluded = True

    if hard_excluded:
        total_score = 0

    role_type, is_student_role = classify_role(title, snippet)
    pay_grade = extract_pay_grade(f"{title} {snippet}")
    deadline = extract_deadline(f"{title} {snippet} {raw_job.published_hint}")

    job = ScoredJob(
        job_id=compute_job_id(uni_config["id"], raw_job.url),
        content_hash=compute_content_hash(title, snippet),
        university_id=uni_config["id"],
        university_name=uni_config["name"],
        university_short=uni_config.get("short_name", uni_config["name"]),
        country=uni_config.get("country", "DE"),
        city=uni_config.get("city", ""),
        state=uni_config.get("state", ""),
        tier=uni_config.get("tier", "public_art_uni"),
        title=title,
        url=raw_job.url,
        snippet=snippet[:600],
        det_score=total_score,
        categories=ordered_cats,
        matched_keywords=matched_keywords[:12],
        role_type=role_type,
        is_student_role=is_student_role,
        pay_grade=pay_grade,
        deadline=deadline,
        hard_excluded=hard_excluded,
    )
    job.status_tier = compute_status_tier(job)
    return job
