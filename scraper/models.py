"""Core data models for the job monitor pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class RawJob:
    university_id: str
    title: str
    url: str
    snippet: str = ""
    published_hint: str = ""
    source_kind: str = "html"  # html | rss | pdf | bite | workday | sitemap
    # Listing-level text used for change detection when `snippet` may also hold fetched detail
    # text or volatile fields. None means `snippet` itself is the listing text.
    index_snippet: str | None = None
    has_detail: bool = False  # True once a full ATS posting body was fetched into `snippet`

    @property
    def listing_text(self) -> str:
        """Text that is identical on every crawl of an unchanged posting."""
        return self.snippet if self.index_snippet is None else self.index_snippet


@dataclass
class ScoredJob:
    job_id: str
    content_hash: str
    university_id: str
    university_name: str
    university_short: str
    country: str
    city: str
    state: str
    tier: str
    title: str
    url: str
    snippet: str
    det_score: int
    categories: list[str] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    role_type: str = "other"
    is_student_role: bool = False
    pay_grade: str | None = None
    deadline: str | None = None
    hard_excluded: bool = False
    # Hybrid LLM classification fields
    llm_classified: bool = False
    llm_relevant: bool | None = None
    llm_confidence: int | None = None
    llm_categories: list[str] = field(default_factory=list)
    title_en: str = ""
    summary_en: str = ""
    # Final status & timestamps
    status_tier: str = "excluded"  # matched | borderline | excluded
    first_seen: str = ""
    last_seen: str = ""
    # Agentic / proactive discovery metadata (schema v5 additive)
    source: str = "monitored"  # monitored | proactive_discovery
    discovery_query: str | None = None
    discovery_rationale: str = ""
    verified_at: str = ""
    fit_score: int | None = None
    fit_note: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("hard_excluded", None)
        return data


@dataclass
class UniversityStatus:
    university_id: str
    name: str
    short_name: str
    country: str
    city: str
    state: str
    tier: str
    focus: str
    jobs_url: str
    resolved_url: str
    status: str  # ok | zero_jobs | fallback_url_used | http_error | cached_fallback
    total_postings_found: int = 0
    matched_count: int = 0
    borderline_count: int = 0
    checked_at: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
