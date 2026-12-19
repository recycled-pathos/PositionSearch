"""Main CLI orchestrator for scraping, hybrid scoring, state merging, and static output generation."""

from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from scraper.adapters.html_list import scrape_university
from scraper.feeds import generate_atom_feed
from scraper.fetch import SafeFetcher
from scraper.llm_classifier import (
    MAX_LLM_CALLS_PER_RUN,
    GitHubModelsClassifier,
    apply_cached_llm,
    is_candidate_for_llm,
)
from scraper.models import ScoredJob, UniversityStatus
from scraper.safety import USER_AGENT, sanitize_public_url, sanitize_text_field
from scraper.scorer import score_posting

logger = logging.getLogger("scraper")

TRANSIENT_RETENTION_HOURS = 72
PROACTIVE_DATELESS_TTL_DAYS = 28
SCHEMA_VERSION = 5
SUPPORTED_PREVIOUS_SCHEMA_VERSIONS = frozenset({4, 5})


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_dt(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_previous_jobs(previous_file: Path | None, previous_url: str | None) -> dict[str, dict[str, Any]]:
    """Load previous jobs.json (from local path or live GitHub Pages URL) indexed by job_id."""
    payload: dict[str, Any] | None = None

    if previous_file and previous_file.is_file():
        try:
            payload = json.loads(previous_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not read previous file %s: %s", previous_file, exc)

    if payload is None and previous_url:
        safe_url = sanitize_public_url(previous_url)
        if safe_url:
            try:
                with httpx.Client(
                    timeout=httpx.Timeout(10.0, connect=5.0),
                    headers={"User-Agent": USER_AGENT},
                    follow_redirects=True,
                ) as client:
                    resp = client.get(safe_url)
                    if resp.status_code == 200 and len(resp.content) <= 10 * 1024 * 1024:
                        payload = resp.json()
                        logger.info("Loaded previous state from %s", safe_url)
                    else:
                        logger.info("No previous state at %s (HTTP %s)", safe_url, resp.status_code)
            except Exception as exc:
                logger.info("Previous state unavailable at %s: %s", safe_url, exc)

    if not isinstance(payload, dict):
        return {}
    if payload.get("schema_version") not in SUPPORTED_PREVIOUS_SCHEMA_VERSIONS:
        logger.info("Ignoring prior jobs.json due to schema_version mismatch (clean v%d slate).", SCHEMA_VERSION)
        return {}

    indexed: dict[str, dict[str, Any]] = {}
    for item in payload.get("jobs", []):
        if isinstance(item, dict) and item.get("job_id"):
            indexed[str(item["job_id"])] = item
    return indexed


def retain_cached_university_jobs(
    uni_id: str,
    previous_jobs: dict[str, dict[str, Any]],
    now_dt: datetime,
) -> list[dict[str, Any]]:
    """Retain recent (<72h) non-expired jobs for a university when a scrape fails transiently."""
    retained: list[dict[str, Any]] = []
    cutoff = now_dt - timedelta(hours=TRANSIENT_RETENTION_HOURS)
    today_iso = now_dt.date().isoformat()
    for job in previous_jobs.values():
        if job.get("university_id") != uni_id:
            continue
        last_seen_dt = parse_iso_dt(str(job.get("last_seen", "")))
        if last_seen_dt is None or last_seen_dt < cutoff:
            continue
        deadline = job.get("deadline")
        if deadline and str(deadline) < today_iso:
            continue
        retained.append(dict(job))
    return retained


def retain_active_proactive_jobs(
    previous_jobs: dict[str, dict[str, Any]],
    now_dt: datetime,
) -> list[dict[str, Any]]:
    """Preserve non-expired proactive discovery jobs during deterministic fallback runs."""
    retained: list[dict[str, Any]] = []
    today_iso = now_dt.date().isoformat()
    ttl_cutoff = now_dt - timedelta(days=PROACTIVE_DATELESS_TTL_DAYS)
    for job in previous_jobs.values():
        if job.get("source") != "proactive_discovery":
            continue
        deadline = job.get("deadline")
        if deadline:
            if str(deadline) < today_iso:
                continue
        else:
            first_dt = parse_iso_dt(str(job.get("first_seen", "")))
            if first_dt is not None and first_dt < ttl_cutoff:
                continue
        retained.append(dict(job))
    return retained


def sort_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tier_rank = {"matched": 0, "borderline": 1, "excluded": 2}
    return sorted(
        jobs,
        key=lambda j: (
            tier_rank.get(str(j.get("status_tier")), 9),
            bool(j.get("is_student_role", False)),
            -(int(j.get("llm_confidence") or 0)),
            -(int(j.get("det_score") or 0)),
            str(j.get("first_seen") or ""),
        ),
    )


def write_outputs(
    output_dir: Path,
    jobs: list[dict[str, Any]],
    statuses: list[dict[str, Any]],
    taxonomy: dict[str, Any],
    generated_at: str,
    llm_info: dict[str, Any],
    site_url: str,
    is_seed: bool = False,
) -> None:
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    categories_meta = [
        {"id": c["id"], "label": c["label"]}
        for c in taxonomy.get("categories", [])
    ]

    matched_non_student = sum(
        1 for j in jobs if j.get("status_tier") == "matched" and not j.get("is_student_role")
    )
    matched_student = sum(
        1 for j in jobs if j.get("status_tier") == "matched" and j.get("is_student_role")
    )
    borderline_count = sum(1 for j in jobs if j.get("status_tier") == "borderline")

    countries_meta = [
        {"code": "DE", "label": "Germany"},
        {"code": "DK", "label": "Denmark"},
        {"code": "SE", "label": "Sweden"},
        {"code": "NO", "label": "Norway"},
        {"code": "FI", "label": "Finland"},
        {"code": "CA", "label": "Canada"},
        {"code": "OTHER", "label": "Other / Intl"},
    ]
    proactive_total = sum(1 for j in jobs if j.get("source") == "proactive_discovery")

    sanitized_jobs: list[dict[str, Any]] = []
    for raw_item in jobs:
        item = dict(raw_item)
        for field_name, max_len in (
            ("title", 280),
            ("title_en", 180),
            ("summary_en", 220),
            ("snippet", 600),
            ("university_name", 200),
            ("university_short", 100),
            ("city", 100),
            ("state", 100),
            ("discovery_rationale", 240),
        ):
            if isinstance(item.get(field_name), str):
                item[field_name] = sanitize_text_field(item[field_name], max_len=max_len)
        sanitized_jobs.append(item)

    jobs_payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "is_seed": is_seed,
        "institution_count": len(statuses),
        "countries": countries_meta,
        "summary": {
            "matched_total": matched_non_student + matched_student,
            "matched_non_student": matched_non_student,
            "matched_student": matched_student,
            "borderline_total": borderline_count,
            "proactive_total": proactive_total,
        },
        "llm": llm_info,
        "categories": categories_meta,
        "jobs": sort_jobs(sanitized_jobs),
    }

    status_payload = {
        "generated_at": generated_at,
        "is_seed": is_seed,
        "institution_count": len(statuses),
        "llm": llm_info,
        "summary": {
            "ok": sum(1 for s in statuses if s["status"] == "ok"),
            "zero_jobs": sum(1 for s in statuses if s["status"] == "zero_jobs"),
            "fallback_url_used": sum(1 for s in statuses if s["status"] == "fallback_url_used"),
            "cached_fallback": sum(1 for s in statuses if s["status"] == "cached_fallback"),
            "site_maintenance": sum(1 for s in statuses if s["status"] == "site_maintenance"),
            "http_error": sum(1 for s in statuses if s["status"] == "http_error"),
            "js_shell": sum(1 for s in statuses if s["status"] == "js_shell"),
            "pending_initial_triage": sum(1 for s in statuses if s["status"] == "pending_initial_triage"),
            "not_yet_scraped": sum(1 for s in statuses if s["status"] == "not_yet_scraped"),
        },
        "universities": statuses,
    }

    (data_dir / "jobs.json").write_text(
        json.dumps(jobs_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (data_dir / "status.json").write_text(
        json.dumps(status_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    feed_xml = generate_atom_feed(jobs_payload["jobs"], generated_at, site_url=site_url)
    (output_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")


def run_pipeline(
    config_path: Path,
    taxonomy_path: Path,
    output_dir: Path,
    previous_file: Path | None = None,
    previous_url: str | None = None,
    use_llm: bool = False,
    limit_unis: int | None = None,
    max_detail_fetches: int = 12,
    offline_seed: bool = False,
    site_url: str = "https://github.com",
    fetcher: SafeFetcher | None = None,
    classifier: GitHubModelsClassifier | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    universities_cfg = load_yaml(config_path).get("universities", [])
    taxonomy = load_yaml(taxonomy_path)

    if limit_unis is not None and limit_unis > 0:
        universities_cfg = universities_cfg[:limit_unis]

    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    generated_at = now_dt.isoformat().replace("+00:00", "Z")

    if offline_seed:
        statuses = [
            UniversityStatus(
                university_id=u["id"],
                name=u["name"],
                short_name=u.get("short_name", u["name"]),
                country=u.get("country", "DE"),
                city=u.get("city", ""),
                state=u.get("state", ""),
                tier=u.get("tier", "public_art_uni"),
                focus=u.get("focus", ""),
                jobs_url=u["jobs_url"],
                resolved_url=u["jobs_url"],
                status="not_yet_scraped",
                checked_at=generated_at,
                note="Awaiting first GitHub Actions scheduled scrape.",
            ).to_dict()
            for u in universities_cfg
        ]
        llm_info = {
            "enabled": False,
            "mode": "offline_seed",
            "model": os.environ.get("LLM_MODEL", "gemini-3.5-flash-lite"),
            "calls_made": 0,
            "cache_hits": 0,
            "note": "Initial offline seed state; run GitHub Actions or scraper locally to populate live jobs.",
        }
        write_outputs(output_dir, [], statuses, taxonomy, generated_at, llm_info, site_url, is_seed=True)
        return [], statuses

    previous_jobs = load_previous_jobs(previous_file, previous_url)

    own_fetcher = fetcher is None
    active_fetcher = fetcher or SafeFetcher(min_interval=0.6, max_redirects=4, respect_robots=True)

    own_classifier = False
    active_classifier = classifier
    if use_llm and active_classifier is None:
        active_classifier = GitHubModelsClassifier(max_calls=MAX_LLM_CALLS_PER_RUN, min_interval=4.5)
        own_classifier = True

    all_scored: list[tuple[ScoredJob, dict[str, Any]]] = []
    retained_dicts: list[dict[str, Any]] = []
    uni_status_map: dict[str, UniversityStatus] = {}

    try:
        for uni in universities_cfg:
            uni_id = uni["id"]
            logger.info("Scraping %s (%s)", uni["short_name"], uni["jobs_url"])
            raw_jobs, resolved_url, status_code, note = scrape_university(
                uni, active_fetcher, max_detail_fetches=max_detail_fetches
            )

            uni_status = UniversityStatus(
                university_id=uni_id,
                name=uni["name"],
                short_name=uni.get("short_name", uni["name"]),
                country=uni.get("country", "DE"),
                city=uni.get("city", ""),
                state=uni.get("state", ""),
                tier=uni.get("tier", "public_art_uni"),
                focus=uni.get("focus", ""),
                jobs_url=uni["jobs_url"],
                resolved_url=resolved_url,
                status=status_code,
                total_postings_found=len(raw_jobs),
                checked_at=generated_at,
                note=note,
            )

            if status_code == "http_error":
                cached = retain_cached_university_jobs(uni_id, previous_jobs, now_dt)
                if cached:
                    retained_dicts.extend(cached)
                    uni_status.status = "cached_fallback"
                    uni_status.note = f"{note}; retained {len(cached)} recent cached posting(s)."
                    uni_status.matched_count = sum(1 for j in cached if j.get("status_tier") == "matched")
                    uni_status.borderline_count = sum(1 for j in cached if j.get("status_tier") == "borderline")
                uni_status_map[uni_id] = uni_status
                continue

            for raw in raw_jobs:
                scored = score_posting(raw, uni, taxonomy)
                prev = previous_jobs.get(scored.job_id)
                scored.first_seen = str(prev.get("first_seen") or generated_at) if prev else generated_at
                scored.last_seen = generated_at

                # Reuse cached LLM result if content has not changed
                if prev and apply_cached_llm(scored, prev):
                    if active_classifier is not None:
                        active_classifier.cache_hits += 1

                all_scored.append((scored, uni))

            uni_status_map[uni_id] = uni_status

        # Stage 2: Batch uncached LLM candidates (up to 10 jobs/request) to stay well under RPM limits
        if use_llm and active_classifier is not None and active_classifier.active:
            candidates = [
                (job, uni)
                for job, uni in all_scored
                if not job.llm_classified and is_candidate_for_llm(job, bool(uni.get("context_required", False)))
            ]
            candidates.sort(key=lambda pair: (-pair[0].det_score, pair[0].university_id, pair[0].job_id))
            active_classifier.classify_batch(candidates)
    finally:
        if own_fetcher:
            active_fetcher.close()
        if own_classifier and active_classifier is not None:
            active_classifier.close()

    # Finalize public job list and update per-university match counts
    public_jobs: list[dict[str, Any]] = list(retained_dicts)
    seen_ids: set[str] = {str(j["job_id"]) for j in public_jobs if j.get("job_id")}
    seen_urls: set[str] = {str(j["url"]) for j in public_jobs if j.get("url")}

    for job, _ in all_scored:
        if job.status_tier not in ("matched", "borderline"):
            continue
        if job.job_id in seen_ids:
            continue
        seen_ids.add(job.job_id)
        seen_urls.add(job.url)
        public_jobs.append(job.to_public_dict())
        st = uni_status_map.get(job.university_id)
        if st:
            if job.status_tier == "matched":
                st.matched_count += 1
            elif job.status_tier == "borderline":
                st.borderline_count += 1

    # Carry forward active non-expired proactive discovery jobs so deterministic fallback never wipes them
    for pjob in retain_active_proactive_jobs(previous_jobs, now_dt):
        pjid = str(pjob.get("job_id") or "")
        purl = str(pjob.get("url") or "")
        if not pjid or pjid in seen_ids or (purl and purl in seen_urls):
            continue
        seen_ids.add(pjid)
        if purl:
            seen_urls.add(purl)
        public_jobs.append(pjob)

    statuses_list = [uni_status_map[u["id"]].to_dict() for u in universities_cfg if u["id"] in uni_status_map]

    llm_mode = "deterministic_only"
    if use_llm:
        if active_classifier is not None and active_classifier.disabled_reason is None:
            if "generativelanguage.googleapis.com" in active_classifier.endpoint:
                llm_mode = "hybrid_gemini"
            else:
                llm_mode = "hybrid_llm"
        else:
            llm_mode = "deterministic_fallback"

    llm_info = {
        "enabled": bool(use_llm),
        "mode": llm_mode,
        "model": active_classifier.model if active_classifier else os.environ.get("LLM_MODEL", "gemini-3.5-flash-lite"),
        "calls_made": active_classifier.calls_made if active_classifier else 0,
        "cache_hits": active_classifier.cache_hits if active_classifier else 0,
        "note": (active_classifier.disabled_reason or "Active") if active_classifier else "LLM disabled",
    }

    write_outputs(
        output_dir=output_dir,
        jobs=public_jobs,
        statuses=statuses_list,
        taxonomy=taxonomy,
        generated_at=generated_at,
        llm_info=llm_info,
        site_url=site_url,
        is_seed=False,
    )
    return public_jobs, statuses_list


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape German art, design, film & media universities for tech/media/AI jobs."
    )
    parser.add_argument("--config", type=Path, default=Path("config/universities.yaml"))
    parser.add_argument("--taxonomy", type=Path, default=Path("config/taxonomy.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("site"))
    parser.add_argument("--previous-file", type=Path, default=None)
    parser.add_argument("--previous-url", type=str, default=None)
    llm_group = parser.add_mutually_exclusive_group()
    llm_group.add_argument("--use-llm", action="store_true", help="Enable GitHub Models Stage-2 classifier.")
    llm_group.add_argument("--no-llm", action="store_true", help="Disable LLM classification (deterministic only).")
    parser.add_argument("--limit-unis", type=int, default=None, help="Limit number of universities (for testing).")
    parser.add_argument("--max-detail-fetches", type=int, default=10, help="Max detail/PDF fetches per university.")
    parser.add_argument("--offline-seed", action="store_true", help="Generate valid offline seed JSON/XML files.")
    parser.add_argument("--site-url", type=str, default="https://github.com", help="Public GitHub Pages site URL for Atom feed.")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    use_llm = args.use_llm or (not args.no_llm and os.environ.get("ENABLE_LLM_CLASSIFIER", "").lower() == "true")
    jobs, statuses = run_pipeline(
        config_path=args.config,
        taxonomy_path=args.taxonomy,
        output_dir=args.output_dir,
        previous_file=args.previous_file,
        previous_url=args.previous_url,
        use_llm=use_llm,
        limit_unis=args.limit_unis,
        max_detail_fetches=args.max_detail_fetches,
        offline_seed=args.offline_seed,
        site_url=args.site_url,
    )
    logger.info("Done. Wrote %d public jobs and %d university statuses to %s.", len(jobs), len(statuses), args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
