"""Deterministic Cloud-VM publisher (100% Python stdlib-only).

Merges state/agent_decisions.json with state/run_diff.json, prior published jobs,
and state/pending_fetch_snapshots.json to produce:
  - published/data/jobs.json      (schema_version 5)
  - published/data/status.json
  - published/data/agent_log.json (runs, pending detail-fetch, rejections, fix queue, coverage)
  - published/feed.xml
  - updated state/site_snapshots.json (strictly per decided/unchanged items)
  - updated state/seen_ledger.json    (with audit reasons + 90d pruning)
  - appended state/agent_runs.jsonl   (run telemetry)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from scraper.feeds import generate_atom_feed
from scraper.safety import is_allowed_url, sanitize_proactive_url, sanitize_public_url, sanitize_text_field

SCHEMA_VERSION = 5
# How long postings survive a portal that cannot be read (or is only partly readable)
OUTAGE_RETENTION_DAYS = 14
PROACTIVE_DATELESS_TTL_DAYS = 28
LEDGER_RETENTION_DAYS = 90
MAX_NEW_PROACTIVE_PER_RUN = 8
MAX_TOTAL_PROACTIVE = 200
MAX_LOG_RECENT_RUNS = 25
MAX_LOG_PENDING_FETCH = 80
MAX_LOG_RECENT_REJECTIONS = 250
MAX_LOG_CONFIG_SUGGESTIONS = 50
REPO_ROOT = Path(__file__).resolve().parent.parent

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
ALLOWED_TIERS = frozenset({
    "public_art_uni",
    "film_design_uni",
    "private_art_uni",
    "fh_design_media",
    "music_sound_uni",
    "proactive_institute",
})
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2,4}$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso_dt(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _compute_job_id(university_id: str, url: str) -> str:
    return hashlib.sha256(f"{university_id}|{url}".encode("utf-8")).hexdigest()[:16]


def _compute_content_hash(title: str, snippet: str) -> str:
    return hashlib.sha256(f"{title.strip()}|{snippet.strip()[:1000]}".encode("utf-8")).hexdigest()[:16]


def _validate_iso_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()[:10]
    if not _ISO_DATE_RE.match(s):
        return None
    try:
        y, m, d = int(s[:4]), int(s[5:7]), int(s[8:10])
        if not (2024 <= y <= 2035):
            return None
        datetime(y, m, d)
        return s
    except ValueError:
        return None


def _normalize_categories(raw: Any) -> list[str]:
    out: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item in ALLOWED_CATEGORIES and item not in out:
                out.append(item)
    return out


def _normalize_confidence(raw: Any, default: int = 70) -> int:
    try:
        return max(0, min(100, int(raw)))
    except (TypeError, ValueError):
        return default


def _normalize_optional_score(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return max(0, min(100, int(raw)))
    except (TypeError, ValueError):
        return None


def _normalize_country(raw: Any, default: str = "OTHER") -> str:
    if isinstance(raw, str):
        code = raw.strip().upper()
        if _COUNTRY_CODE_RE.match(code):
            return code
    return default


def _sort_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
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


def _is_within_grace(job: dict[str, Any], now_dt: datetime) -> bool:
    cutoff = now_dt - timedelta(days=OUTAGE_RETENTION_DAYS)
    today_iso = now_dt.date().isoformat()
    last_seen_dt = _parse_iso_dt(str(job.get("last_seen", "")))
    if last_seen_dt is None or last_seen_dt < cutoff:
        return False
    deadline = job.get("deadline")
    if deadline and str(deadline) < today_iso:
        return False
    return True


def _is_proactive_alive(job: dict[str, Any], now_dt: datetime) -> bool:
    today_iso = now_dt.date().isoformat()
    deadline = job.get("deadline")
    if deadline:
        return str(deadline) >= today_iso
    first_dt = _parse_iso_dt(str(job.get("first_seen", "")))
    if first_dt is None:
        return True
    return (now_dt - first_dt) <= timedelta(days=PROACTIVE_DATELESS_TTL_DAYS)


def publish_agent_run(
    state_worktree_dir: Path,
    site_url: str = "https://github.com",
    model_label: str = "Gemini Flash (agent)",
) -> dict[str, Any]:
    """Deterministically merge agent decisions into published outputs and advance snapshots."""
    state_dir = state_worktree_dir / "state"
    pub_dir = state_worktree_dir / "published"
    pub_data_dir = pub_dir / "data"
    state_dir.mkdir(parents=True, exist_ok=True)
    pub_data_dir.mkdir(parents=True, exist_ok=True)

    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    generated_at = now_dt.isoformat().replace("+00:00", "Z")

    run_diff = _load_json(state_dir / "run_diff.json", {})
    pending_doc = _load_json(state_dir / "pending_fetch_snapshots.json", {"universities": {}})
    snapshots_doc = _load_json(state_dir / "site_snapshots.json", {"universities": {}})
    ledger_doc = _load_json(state_dir / "seen_ledger.json", {"entries": {}})
    decisions_doc = _load_json(state_dir / "agent_decisions.json", {})
    prev_pub = _load_json(pub_data_dir / "jobs.json", {})

    universities_meta: dict[str, dict[str, Any]] = dict(
        pending_doc.get("universities_meta") or run_diff.get("universities_meta") or {}
    )
    pending_snaps: dict[str, dict[str, Any]] = dict(pending_doc.get("universities") or {})
    site_snaps: dict[str, dict[str, Any]] = dict(snapshots_doc.get("universities") or {})
    ledger_entries: dict[str, dict[str, Any]] = dict(ledger_doc.get("entries") or {})

    prev_jobs_by_id: dict[str, dict[str, Any]] = {}
    prev_jobs_by_url: dict[str, dict[str, Any]] = {}
    if isinstance(prev_pub, dict) and prev_pub.get("schema_version") in (4, 5):
        for item in prev_pub.get("jobs") or []:
            if isinstance(item, dict) and item.get("job_id"):
                prev_jobs_by_id[str(item["job_id"])] = item
                if item.get("url"):
                    prev_jobs_by_url[str(item["url"])] = item

    # Index valid diff items by job_id so monitored decisions cannot invent arbitrary IDs
    diff_items_by_id: dict[str, tuple[str, dict[str, Any]]] = {}
    changed_by_uni: dict[str, dict[str, Any]] = {}
    for ch in run_diff.get("changed_universities") or []:
        if not isinstance(ch, dict) or not ch.get("university_id"):
            continue
        uid = str(ch["university_id"])
        changed_by_uni[uid] = ch
        for item in list(ch.get("full_text_items") or []) + list(ch.get("title_only_items") or []):
            if isinstance(item, dict) and item.get("job_id"):
                diff_items_by_id[str(item["job_id"])] = (uid, item)

    broken_uni_ids = {
        str(b["university_id"])
        for b in (run_diff.get("broken_or_suspicious") or [])
        if isinstance(b, dict) and b.get("university_id")
    }
    unchanged_ids = {str(u) for u in (run_diff.get("unchanged_ids") or [])}
    deferred_ids = {str(u) for u in (run_diff.get("deferred_uni_ids") or [])}

    # Parse agent monitored decisions
    raw_monitored = decisions_doc.get("monitored_decisions") or []
    decided_by_uni: dict[str, set[str]] = {}
    new_or_updated_jobs: dict[str, dict[str, Any]] = {}
    monitored_matched_new = 0
    monitored_rejected_new = 0

    for dec in raw_monitored:
        if not isinstance(dec, dict):
            continue
        jid = str(dec.get("job_id") or "").strip()
        if jid not in diff_items_by_id:
            continue
        uid, src_item = diff_items_by_id[jid]
        uni_meta = universities_meta.get(uid)
        if not uni_meta:
            continue
        allowed_domains = list(uni_meta.get("allowed_domains") or [])
        safe_url = sanitize_public_url(str(src_item.get("url") or ""), allowed_domains)
        if not safe_url:
            continue

        decision = str(dec.get("decision") or "rejected").strip().lower()
        if decision not in ("matched", "borderline", "rejected", "needs_detail_fetch"):
            decision = "rejected"

        reason = sanitize_text_field(dec.get("reason") or "", max_len=240)
        ledger_title = sanitize_text_field(src_item.get("title") or dec.get("title_en") or "", max_len=200)
        index_hash = str(src_item.get("index_hash") or src_item.get("content_hash") or "")
        content_hash = str(src_item.get("content_hash") or "")
        decided_by_uni.setdefault(uid, set()).add(safe_url)

        if decision == "needs_detail_fetch":
            ledger_entries[jid] = {
                "university_id": uid,
                "url": safe_url,
                "title": ledger_title,
                "index_hash": index_hash,
                "content_hash": content_hash,
                "decision": "needs_detail_fetch",
                "reason": reason or "Requested full detail fetch on next pre-fetch cycle.",
                "decided_at": generated_at,
                "needs_detail_fetch": True,
            }
            continue

        ledger_entries[jid] = {
            "university_id": uid,
            "url": safe_url,
            "title": ledger_title,
            "index_hash": index_hash,
            "content_hash": content_hash,
            "decision": decision,
            "reason": reason,
            "decided_at": generated_at,
            "needs_detail_fetch": False,
        }

        if decision == "rejected":
            monitored_rejected_new += 1
            continue

        orig_title = sanitize_text_field(src_item.get("title") or "", max_len=240) or "Untitled Position"
        title_en = sanitize_text_field(dec.get("title_en") or "", max_len=180)
        summary_en = sanitize_text_field(dec.get("summary_en") or "", max_len=220)
        cats = _normalize_categories(dec.get("categories"))
        role_type = str(dec.get("role_type") or "other")
        if role_type not in ALLOWED_ROLE_TYPES:
            role_type = "other"
        is_student = bool(dec.get("is_student_role", role_type == "student_assistant"))
        conf = _normalize_confidence(dec.get("confidence"), default=75 if decision == "matched" else 45)
        fit_score = _normalize_optional_score(dec.get("fit_score"))
        fit_note = sanitize_text_field(dec.get("fit_note") or "", max_len=140)
        pay_grade = sanitize_text_field(dec.get("pay_grade") or "", max_len=40) or None
        deadline = _validate_iso_date(dec.get("deadline"))

        prev_rec = prev_jobs_by_id.get(jid) or prev_jobs_by_url.get(safe_url)
        first_seen = str(prev_rec.get("first_seen") or generated_at) if prev_rec else generated_at
        if prev_rec is None:
            monitored_matched_new += 1

        new_or_updated_jobs[jid] = {
            "job_id": jid,
            "content_hash": content_hash,
            "university_id": uid,
            "university_name": uni_meta["name"],
            "university_short": uni_meta.get("short_name", uni_meta["name"]),
            "country": uni_meta.get("country", "DE"),
            "city": uni_meta.get("city", ""),
            "state": uni_meta.get("state", ""),
            "tier": uni_meta.get("tier", "public_art_uni"),
            "title": orig_title,
            "url": safe_url,
            "snippet": sanitize_text_field(src_item.get("context") or summary_en or orig_title, max_len=600),
            "det_score": int(prev_rec.get("det_score") or 0) if prev_rec else 0,
            "categories": cats,
            "matched_keywords": list(prev_rec.get("matched_keywords") or []) if prev_rec else [],
            "role_type": role_type,
            "is_student_role": is_student,
            "pay_grade": pay_grade,
            "deadline": deadline,
            "llm_classified": True,
            "llm_relevant": True,
            "llm_confidence": conf,
            "llm_categories": cats,
            "title_en": title_en,
            "summary_en": summary_en,
            "status_tier": decision,
            "first_seen": first_seen,
            "last_seen": generated_at,
            "source": "monitored",
            "discovery_query": None,
            "discovery_rationale": reason,
            "verified_at": generated_at,
            "fit_score": fit_score if fit_score is not None else (_normalize_optional_score(prev_rec.get("fit_score")) if prev_rec else None),
            "fit_note": fit_note or (sanitize_text_field(prev_rec.get("fit_note") or "", max_len=140) if prev_rec else ""),
        }

    # Accept domain-allowlisted discoveries found during broken-portal audits
    audited_unis: set[str] = set()
    for audit in decisions_doc.get("broken_portal_audits") or []:
        if not isinstance(audit, dict):
            continue
        uid = str(audit.get("university_id") or "")
        if uid not in broken_uni_ids or uid not in universities_meta:
            continue
        audited_unis.add(uid)
        uni_meta = universities_meta[uid]
        allowed_domains = list(uni_meta.get("allowed_domains") or [])
        for found in audit.get("discovered_jobs") or []:
            if not isinstance(found, dict):
                continue
            safe_url = sanitize_public_url(str(found.get("url") or ""), allowed_domains)
            if not safe_url:
                continue
            title = sanitize_text_field(found.get("title") or "", max_len=240)
            if not title:
                continue
            jid = _compute_job_id(uid, safe_url)
            summary_en = sanitize_text_field(found.get("summary_en") or "", max_len=220)
            cats = _normalize_categories(found.get("categories"))
            role_type = str(found.get("role_type") or "other")
            if role_type not in ALLOWED_ROLE_TYPES:
                role_type = "other"
            is_student = bool(found.get("is_student_role", role_type == "student_assistant"))
            status_tier = str(found.get("status_tier") or "matched")
            if status_tier not in ("matched", "borderline"):
                status_tier = "matched"
            prev_rec = prev_jobs_by_id.get(jid) or prev_jobs_by_url.get(safe_url)
            new_or_updated_jobs[jid] = {
                "job_id": jid,
                "content_hash": _compute_content_hash(title, summary_en),
                "university_id": uid,
                "university_name": uni_meta["name"],
                "university_short": uni_meta.get("short_name", uni_meta["name"]),
                "country": uni_meta.get("country", "DE"),
                "city": uni_meta.get("city", ""),
                "state": uni_meta.get("state", ""),
                "tier": uni_meta.get("tier", "public_art_uni"),
                "title": title,
                "url": safe_url,
                "snippet": summary_en or title,
                "det_score": 0,
                "categories": cats,
                "matched_keywords": [],
                "role_type": role_type,
                "is_student_role": is_student,
                "pay_grade": sanitize_text_field(found.get("pay_grade") or "", max_len=40) or None,
                "deadline": _validate_iso_date(found.get("deadline")),
                "llm_classified": True,
                "llm_relevant": True,
                "llm_confidence": _normalize_confidence(found.get("confidence"), default=75),
                "llm_categories": cats,
                "title_en": sanitize_text_field(found.get("title_en") or "", max_len=180),
                "summary_en": summary_en,
                "status_tier": status_tier,
                "first_seen": str(prev_rec.get("first_seen") or generated_at) if prev_rec else generated_at,
                "last_seen": generated_at,
                "source": "monitored",
                "discovery_query": sanitize_text_field(audit.get("query") or "", max_len=160) or None,
                "discovery_rationale": sanitize_text_field(found.get("rationale") or "Found during broken-portal audit.", max_len=240),
                "verified_at": generated_at,
                "fit_score": _normalize_optional_score(found.get("fit_score")),
                "fit_note": sanitize_text_field(found.get("fit_note") or "", max_len=140),
            }

    # Assemble final monitored jobs + update university statuses & site_snapshots.json strictly
    final_jobs_by_id: dict[str, dict[str, Any]] = {}
    seen_canonical_urls: set[str] = set()
    statuses_out: list[dict[str, Any]] = []

    for uid, uni_meta in universities_meta.items():
        pend = pending_snaps.get(uid) or {}
        prev_snap = site_snaps.get(uid) or {}
        status = str(pend.get("status") or prev_snap.get("status") or "not_yet_scraped")
        resolved_url = str(pend.get("resolved_url") or uni_meta["jobs_url"])
        note = sanitize_text_field(pend.get("note") or "", max_len=260)

        ch = changed_by_uni.get(uid)
        removed_urls = set(ch.get("removed_urls") or []) if ch else set()
        decided_urls = decided_by_uni.get(uid) or set()

        prev_uni_jobs = [
            dict(j) for j in prev_jobs_by_id.values()
            if j.get("university_id") == uid and j.get("source", "monitored") == "monitored"
        ]

        # Sudden 0-link drop on a uni that had active jobs is treated as an outage for two crawls
        sudden_zero_drop = (
            status == "zero_jobs"
            and int(pend.get("total_candidates") or 0) == 0
            and len(prev_uni_jobs) > 0
            and int(pend.get("zero_streak") or 0) <= 2
        )
        transient_outage = status in ("http_error", "site_maintenance", "js_shell") or sudden_zero_drop
        # Absent in pending snapshots written before these fields existed
        listing_complete = pend.get("listing_complete", True)
        still_listed_urls = set(pend.get("still_listed_urls") or [])
        missing_urls = set(pend.get("missing_since") or {})

        uni_final_jobs: list[dict[str, Any]] = []

        # 1. Include newly decided/audited jobs for this university
        for jid, job_rec in new_or_updated_jobs.items():
            if job_rec["university_id"] == uid and job_rec["url"] not in seen_canonical_urls:
                uni_final_jobs.append(job_rec)
                seen_canonical_urls.add(job_rec["url"])

        # 2. Carry forward prior active jobs
        for old_job in prev_uni_jobs:
            ojid = str(old_job.get("job_id") or "")
            ourl = str(old_job.get("url") or "")
            if not ojid or not ourl or ojid in new_or_updated_jobs or ourl in seen_canonical_urls:
                continue
            # If agent explicitly rejected this posting on this run, do not retain it
            led = ledger_entries.get(ojid)
            if isinstance(led, dict) and led.get("decision") == "rejected" and led.get("decided_at") == generated_at:
                continue
            if transient_outage or (not listing_complete and ourl not in still_listed_urls):
                if _is_within_grace(old_job, now_dt):
                    uni_final_jobs.append(old_job)
                    seen_canonical_urls.add(ourl)
            else:
                if ourl in removed_urls:
                    continue
                # Bump last_seen for active jobs on healthy/unchanged universities
                updated_old = dict(old_job)
                if ourl not in missing_urls:
                    updated_old["last_seen"] = generated_at
                updated_old.setdefault("source", "monitored")
                updated_old.setdefault("discovery_query", None)
                updated_old.setdefault("discovery_rationale", "")
                updated_old.setdefault("verified_at", generated_at)
                uni_final_jobs.append(updated_old)
                seen_canonical_urls.add(ourl)

        for job_rec in uni_final_jobs:
            final_jobs_by_id[job_rec["job_id"]] = job_rec

        display_status = status
        if transient_outage and uni_final_jobs and status == "http_error":
            display_status = "cached_fallback"
            note = f"{note}; retained {len(uni_final_jobs)} cached posting(s).".strip("; ")
        elif uid in deferred_ids and not decided_urls:
            display_status = "pending_initial_triage"
            note = "Queued for next agent triage batch."

        statuses_out.append({
            "university_id": uid,
            "name": uni_meta["name"],
            "short_name": uni_meta.get("short_name", uni_meta["name"]),
            "country": uni_meta.get("country", "DE"),
            "city": uni_meta.get("city", ""),
            "state": uni_meta.get("state", ""),
            "tier": uni_meta.get("tier", "public_art_uni"),
            "focus": uni_meta.get("focus", ""),
            "jobs_url": uni_meta["jobs_url"],
            "resolved_url": resolved_url,
            "status": display_status,
            "total_postings_found": int(pend.get("total_candidates") or 0),
            "matched_count": sum(1 for j in uni_final_jobs if j.get("status_tier") == "matched"),
            "borderline_count": sum(1 for j in uni_final_jobs if j.get("status_tier") == "borderline"),
            "checked_at": generated_at,
            "note": note,
        })

        # CRITICAL: Advance site_snapshots.json STRICTLY for decided URLs / unchanged healthy unis
        next_snap = dict(prev_snap)
        next_url_hashes = dict(prev_snap.get("url_hashes") or {})
        pend_url_hashes = dict(pend.get("url_hashes") or {})

        if uid in unchanged_ids and listing_complete and status in ("ok", "fallback_url_used", "zero_jobs"):
            next_url_hashes = pend_url_hashes
            next_snap["main_text_hash"] = pend.get("main_text_hash", "")
            next_snap["main_lines"] = pend.get("main_lines", [])
        elif decided_urls:
            for durl in decided_urls:
                if durl in pend_url_hashes:
                    next_url_hashes[durl] = pend_url_hashes[durl]
            for rurl in removed_urls:
                next_url_hashes.pop(rurl, None)
            if uid not in deferred_ids and pend.get("main_text_hash"):
                next_snap["main_text_hash"] = pend.get("main_text_hash", "")
                next_snap["main_lines"] = pend.get("main_lines", [])
        elif removed_urls and not (ch and (ch.get("full_text_items") or ch.get("title_only_items"))):
            for rurl in removed_urls:
                next_url_hashes.pop(rurl, None)

        next_snap["url_hashes"] = next_url_hashes
        next_snap["resolved_url"] = resolved_url
        next_snap["status"] = status
        next_snap["zero_streak"] = int(pend.get("zero_streak") or 0)
        next_snap["updated_at"] = generated_at
        if uid in audited_unis:
            next_snap["last_audited_at"] = generated_at
        site_snaps[uid] = next_snap

    # Merge existing non-expired proactive discovery jobs + newly added proactive leads
    proactive_jobs: list[dict[str, Any]] = []
    for old_job in prev_jobs_by_id.values():
        if old_job.get("source") != "proactive_discovery":
            continue
        ourl = sanitize_proactive_url(str(old_job.get("url") or ""))
        if not ourl or ourl in seen_canonical_urls:
            continue
        if not _is_proactive_alive(old_job, now_dt):
            continue
        kept = dict(old_job)
        kept["url"] = ourl
        proactive_jobs.append(kept)
        seen_canonical_urls.add(ourl)

    new_proactive_jobs: list[dict[str, Any]] = []
    for lead in decisions_doc.get("proactive_leads") or []:
        if not isinstance(lead, dict):
            continue
        if len(new_proactive_jobs) >= MAX_NEW_PROACTIVE_PER_RUN:
            break
        safe_url = sanitize_proactive_url(str(lead.get("url") or ""))
        if not safe_url or safe_url in seen_canonical_urls:
            continue
        title = sanitize_text_field(lead.get("title") or "", max_len=240)
        if not title:
            continue
        deadline = _validate_iso_date(lead.get("deadline"))
        if deadline and deadline < now_dt.date().isoformat():
            continue

        inst_name = sanitize_text_field(lead.get("institution_name") or lead.get("university_name") or "External Opportunity", max_len=160)
        inst_short = sanitize_text_field(lead.get("institution_short") or lead.get("university_short") or inst_name, max_len=60)
        country = _normalize_country(lead.get("country"), default="OTHER")
        city = sanitize_text_field(lead.get("city") or "", max_len=80)
        state = sanitize_text_field(lead.get("state") or "", max_len=80)
        tier = str(lead.get("tier") or "proactive_institute")
        if tier not in ALLOWED_TIERS:
            tier = "proactive_institute"
        cats = _normalize_categories(lead.get("categories"))
        role_type = str(lead.get("role_type") or "other")
        if role_type not in ALLOWED_ROLE_TYPES:
            role_type = "other"
        is_student = bool(lead.get("is_student_role", role_type == "student_assistant"))
        status_tier = str(lead.get("status_tier") or "matched")
        if status_tier not in ("matched", "borderline"):
            status_tier = "matched"
        title_en = sanitize_text_field(lead.get("title_en") or "", max_len=180)
        summary_en = sanitize_text_field(lead.get("summary_en") or "", max_len=220)
        rationale = sanitize_text_field(lead.get("discovery_rationale") or lead.get("rationale") or "", max_len=240)
        query = sanitize_text_field(lead.get("discovery_query") or "", max_len=160) or None

        uni_slug = "proactive-" + hashlib.sha256(inst_name.lower().encode("utf-8")).hexdigest()[:8]
        jid = _compute_job_id(uni_slug, safe_url)
        proactive_rec = {
            "job_id": jid,
            "content_hash": _compute_content_hash(title, summary_en or rationale),
            "university_id": uni_slug,
            "university_name": inst_name,
            "university_short": inst_short,
            "country": country,
            "city": city,
            "state": state,
            "tier": tier,
            "title": title,
            "url": safe_url,
            "snippet": summary_en or rationale or title,
            "det_score": 0,
            "categories": cats,
            "matched_keywords": [],
            "role_type": role_type,
            "is_student_role": is_student,
            "pay_grade": sanitize_text_field(lead.get("pay_grade") or "", max_len=40) or None,
            "deadline": deadline,
            "llm_classified": True,
            "llm_relevant": True,
            "llm_confidence": _normalize_confidence(lead.get("confidence"), default=75),
            "llm_categories": cats,
            "title_en": title_en,
            "summary_en": summary_en,
            "status_tier": status_tier,
            "first_seen": generated_at,
            "last_seen": generated_at,
            "source": "proactive_discovery",
            "discovery_query": query,
            "discovery_rationale": rationale,
            "verified_at": generated_at,
            "fit_score": _normalize_optional_score(lead.get("fit_score")),
            "fit_note": sanitize_text_field(lead.get("fit_note") or "", max_len=140),
        }
        new_proactive_jobs.append(proactive_rec)
        seen_canonical_urls.add(safe_url)

    proactive_added = len(new_proactive_jobs)
    if len(proactive_jobs) + proactive_added > MAX_TOTAL_PROACTIVE:
        keep_existing = max(0, MAX_TOTAL_PROACTIVE - proactive_added)
        proactive_jobs.sort(
            key=lambda j: (
                int(j["fit_score"]) if isinstance(j.get("fit_score"), (int, float)) else int(j.get("llm_confidence") or 50),
                str(j.get("first_seen") or ""),
            ),
            reverse=True,
        )
        proactive_jobs = proactive_jobs[:keep_existing]
    proactive_jobs.extend(new_proactive_jobs)

    raw_public_jobs = _sort_jobs(list(final_jobs_by_id.values()) + proactive_jobs)
    all_public_jobs: list[dict[str, Any]] = []
    for raw_item in raw_public_jobs:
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
            ("fit_note", 140),
        ):
            if isinstance(item.get(field_name), str):
                item[field_name] = sanitize_text_field(item[field_name], max_len=max_len)
        all_public_jobs.append(item)

    # Prune old ledger entries (> 90 days)
    ledger_cutoff = now_dt - timedelta(days=LEDGER_RETENTION_DAYS)
    pruned_ledger: dict[str, dict[str, Any]] = {}
    for jid, entry in ledger_entries.items():
        if not isinstance(entry, dict):
            continue
        dt = _parse_iso_dt(str(entry.get("decided_at") or ""))
        if dt is None or dt >= ledger_cutoff:
            pruned_ledger[jid] = entry

    categories_meta = run_diff.get("categories") or [
        {"id": "new_media_art", "label": "New Media Art"},
        {"id": "creative_tech", "label": "Creative Technologies"},
        {"id": "electronics_workshops", "label": "Electronics & Tech Workshops"},
        {"id": "ai_in_art", "label": "AI in Art & Design"},
        {"id": "tech_and_design", "label": "Tech & Design"},
    ]
    countries_meta = [
        {"code": "DE", "label": "Germany"},
        {"code": "DK", "label": "Denmark"},
        {"code": "SE", "label": "Sweden"},
        {"code": "NO", "label": "Norway"},
        {"code": "FI", "label": "Finland"},
        {"code": "CA", "label": "Canada"},
        {"code": "OTHER", "label": "Other / Intl"},
    ]

    matched_non_student = sum(
        1 for j in all_public_jobs if j.get("status_tier") == "matched" and not j.get("is_student_role")
    )
    matched_student = sum(
        1 for j in all_public_jobs if j.get("status_tier") == "matched" and j.get("is_student_role")
    )
    borderline_count = sum(1 for j in all_public_jobs if j.get("status_tier") == "borderline")
    proactive_count = sum(1 for j in all_public_jobs if j.get("source") == "proactive_discovery")

    llm_info = {
        "enabled": True,
        "mode": "agentic_helium_cloud",
        "model": sanitize_text_field(decisions_doc.get("model") or model_label, max_len=80),
        "calls_made": int(decisions_doc.get("web_searches_used") or 0),
        "cache_hits": len(unchanged_ids),
        "note": f"Cloud agent run ({run_diff.get('run_diff_id', 'manual')}); {proactive_count} proactive lead(s) active.",
    }

    jobs_payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "is_seed": False,
        "institution_count": len(statuses_out),
        "countries": countries_meta,
        "summary": {
            "matched_total": matched_non_student + matched_student,
            "matched_non_student": matched_non_student,
            "matched_student": matched_student,
            "borderline_total": borderline_count,
            "proactive_total": proactive_count,
        },
        "llm": llm_info,
        "categories": categories_meta,
        "jobs": all_public_jobs,
    }

    status_payload = {
        "generated_at": generated_at,
        "is_seed": False,
        "institution_count": len(statuses_out),
        "llm": llm_info,
        "summary": {
            "ok": sum(1 for s in statuses_out if s["status"] == "ok"),
            "zero_jobs": sum(1 for s in statuses_out if s["status"] == "zero_jobs"),
            "fallback_url_used": sum(1 for s in statuses_out if s["status"] == "fallback_url_used"),
            "cached_fallback": sum(1 for s in statuses_out if s["status"] == "cached_fallback"),
            "site_maintenance": sum(1 for s in statuses_out if s["status"] == "site_maintenance"),
            "http_error": sum(1 for s in statuses_out if s["status"] == "http_error"),
            "js_shell": sum(1 for s in statuses_out if s["status"] == "js_shell"),
            "pending_initial_triage": sum(1 for s in statuses_out if s["status"] == "pending_initial_triage"),
            "not_yet_scraped": sum(1 for s in statuses_out if s["status"] == "not_yet_scraped"),
        },
        "universities": statuses_out,
    }

    (pub_data_dir / "jobs.json").write_text(
        json.dumps(jobs_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (pub_data_dir / "status.json").write_text(
        json.dumps(status_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    feed_xml = generate_atom_feed(all_public_jobs, generated_at, site_url=site_url)
    (pub_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")

    (state_dir / "site_snapshots.json").write_text(
        json.dumps({"updated_at": generated_at, "universities": site_snaps}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (state_dir / "seen_ledger.json").write_text(
        json.dumps({"updated_at": generated_at, "entries": pruned_ledger}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Load prior run history before appending current run telemetry
    runs_log_path = state_dir / "agent_runs.jsonl"
    prior_runs: list[dict[str, Any]] = []
    if runs_log_path.is_file():
        for raw_line in runs_log_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict):
                    prior_runs.append(rec)
            except json.JSONDecodeError:
                continue

    run_diff_id = run_diff.get("run_diff_id")
    prior_had_diff = bool(run_diff_id) and any(r.get("run_diff_id") == run_diff_id for r in prior_runs)
    has_monitored_decisions = bool(decisions_doc.get("monitored_decisions"))
    run_mode = "full_daily" if (has_monitored_decisions or not prior_had_diff) else "proactive_and_fixes_only"

    telemetry = {
        "ts": generated_at,
        "run_diff_id": run_diff_id,
        "run_mode": run_mode,
        "model": llm_info["model"],
        "monitored_matched_new": monitored_matched_new,
        "monitored_rejected_new": monitored_rejected_new,
        "broken_portals_audited": len(audited_unis),
        "proactive_added": proactive_added,
        "proactive_active_total": proactive_count,
        "total_public_jobs": len(all_public_jobs),
        "web_searches_used": int(decisions_doc.get("web_searches_used") or 0),
        "elapsed_seconds": decisions_doc.get("elapsed_seconds"),
    }
    with runs_log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(telemetry, ensure_ascii=False) + "\n")

    agent_log_payload = _build_agent_log_payload(
        generated_at=generated_at,
        now_dt=now_dt,
        all_runs=prior_runs + [telemetry],
        pruned_ledger=pruned_ledger,
        universities_meta=universities_meta,
        state_dir=state_dir,
        discovery_queue_path=REPO_ROOT / "config" / "discovery_queue.json",
    )
    (pub_data_dir / "agent_log.json").write_text(
        json.dumps(agent_log_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return telemetry


def _sanitize_audit_url(raw_url: Any) -> str:
    url = str(raw_url or "").strip()
    if not url.startswith("https://"):
        return ""
    if any(ch in url for ch in ("<", ">", "\r", "\n", "\t", " ")):
        return ""
    return url[:600]


def _build_agent_log_payload(
    *,
    generated_at: str,
    now_dt: datetime,
    all_runs: list[dict[str, Any]],
    pruned_ledger: dict[str, dict[str, Any]],
    universities_meta: dict[str, dict[str, Any]],
    state_dir: Path,
    discovery_queue_path: Path | None = None,
) -> dict[str, Any]:
    recent_runs: list[dict[str, Any]] = []
    last_full_run_at: str | None = None
    for raw in reversed(all_runs[-MAX_LOG_RECENT_RUNS:]):
        if not isinstance(raw, dict):
            continue
        ts = sanitize_text_field(str(raw.get("ts") or ""), max_len=40)
        mode_raw = str(raw.get("run_mode") or "")
        matched_new = int(raw.get("monitored_matched_new") or 0)
        rejected_new = int(raw.get("monitored_rejected_new") or 0)
        if mode_raw in ("full_daily", "proactive_and_fixes_only"):
            mode = mode_raw
        else:
            mode = "full_daily" if (matched_new > 0 or rejected_new > 0) else "proactive_and_fixes_only"
        if mode == "full_daily" and not last_full_run_at and ts:
            last_full_run_at = ts
        elapsed = raw.get("elapsed_seconds")
        elapsed_int = int(elapsed) if isinstance(elapsed, (int, float)) and elapsed >= 0 else None
        recent_runs.append({
            "ts": ts,
            "run_diff_id": sanitize_text_field(str(raw.get("run_diff_id") or ""), max_len=64) or None,
            "run_mode": mode,
            "model": sanitize_text_field(str(raw.get("model") or ""), max_len=80),
            "monitored_matched_new": matched_new,
            "monitored_rejected_new": rejected_new,
            "broken_portals_audited": int(raw.get("broken_portals_audited") or 0),
            "proactive_added": int(raw.get("proactive_added") or 0),
            "proactive_active_total": int(raw.get("proactive_active_total") or 0),
            "total_public_jobs": int(raw.get("total_public_jobs") or 0),
            "web_searches_used": int(raw.get("web_searches_used") or 0),
            "elapsed_seconds": elapsed_int,
        })

    if not last_full_run_at:
        for raw in reversed(all_runs):
            if not isinstance(raw, dict):
                continue
            mode_raw = str(raw.get("run_mode") or "")
            if mode_raw == "full_daily" or int(raw.get("monitored_matched_new") or 0) > 0 or int(raw.get("monitored_rejected_new") or 0) > 0:
                ts = sanitize_text_field(str(raw.get("ts") or ""), max_len=40)
                if ts:
                    last_full_run_at = ts
                    break

    pending_fetch: list[dict[str, Any]] = []
    rejections: list[dict[str, Any]] = []
    for jid, entry in pruned_ledger.items():
        if not isinstance(entry, dict):
            continue
        decision = str(entry.get("decision") or "")
        if decision not in ("needs_detail_fetch", "rejected"):
            continue
        safe_url = _sanitize_audit_url(entry.get("url"))
        if not safe_url:
            continue
        uid = sanitize_text_field(str(entry.get("university_id") or ""), max_len=80)
        uni_meta = universities_meta.get(uid) or {}
        rec = {
            "job_id": sanitize_text_field(str(jid), max_len=64),
            "university_id": uid,
            "university_short": sanitize_text_field(
                str(uni_meta.get("short_name") or uni_meta.get("name") or uid),
                max_len=80,
            ),
            "country": _normalize_country(uni_meta.get("country"), default="DE"),
            "title": sanitize_text_field(str(entry.get("title") or ""), max_len=200),
            "url": safe_url,
            "reason": sanitize_text_field(str(entry.get("reason") or ""), max_len=240),
            "decided_at": sanitize_text_field(str(entry.get("decided_at") or ""), max_len=40),
        }
        if decision == "needs_detail_fetch":
            pending_fetch.append(rec)
        else:
            rejections.append(rec)

    pending_fetch.sort(key=lambda r: (r["decided_at"], r["university_id"], r["job_id"]), reverse=True)
    rejections.sort(key=lambda r: (r["decided_at"], r["university_id"], r["job_id"]), reverse=True)

    raw_sugg_doc = _load_json(state_dir / "config_suggestions.json", {})
    raw_sugg_list = raw_sugg_doc.get("suggestions") if isinstance(raw_sugg_doc, dict) else []
    sugg_items: list[dict[str, Any]] = []
    if isinstance(raw_sugg_list, list):
        for s in raw_sugg_list[:MAX_LOG_CONFIG_SUGGESTIONS]:
            if not isinstance(s, dict):
                continue
            uid = sanitize_text_field(str(s.get("university_id") or ""), max_len=80)
            issue = sanitize_text_field(str(s.get("issue") or ""), max_len=260)
            suggestion = sanitize_text_field(str(s.get("suggestion") or ""), max_len=320)
            if not uid or (not issue and not suggestion):
                continue
            uni_meta = universities_meta.get(uid) or {}
            sugg_items.append({
                "university_id": uid,
                "university_short": sanitize_text_field(
                    str(uni_meta.get("short_name") or uni_meta.get("name") or uid),
                    max_len=80,
                ),
                "country": _normalize_country(uni_meta.get("country"), default="DE"),
                "issue": issue,
                "suggestion": suggestion,
            })

    disc_mem = _load_json(state_dir / "discovery_memory.json", {})
    targets_last = disc_mem.get("targets_last_searched") if isinstance(disc_mem, dict) else {}
    if not isinstance(targets_last, dict):
        targets_last = {}
    seen_ext = disc_mem.get("seen_external_urls") if isinstance(disc_mem, dict) else []
    seen_ext_count = len(seen_ext) if isinstance(seen_ext, list) else 0

    queue_doc = _load_json(discovery_queue_path, {}) if discovery_queue_path else {}
    queue_targets = queue_doc.get("targets") if isinstance(queue_doc, dict) else []
    if not isinstance(queue_targets, list):
        queue_targets = []
    policy = queue_doc.get("selection_policy") if isinstance(queue_doc, dict) else {}
    default_cd = int((policy or {}).get("default_cooldown_days") or 5)

    coverage_targets: list[dict[str, Any]] = []
    known_target_ids: set[str] = set()
    for t in queue_targets:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        tid = sanitize_text_field(str(t["id"]), max_len=80)
        known_target_ids.add(tid)
        cd_days = int(t.get("cooldown_days") or default_cd)
        last_str = sanitize_text_field(str(targets_last.get(tid) or ""), max_len=40) or None
        ready = True
        days_left = 0
        if last_str:
            last_dt = _parse_iso_dt(last_str)
            if last_dt is not None:
                elapsed_days = (now_dt - last_dt).total_seconds() / 86400.0
                if elapsed_days < cd_days:
                    ready = False
                    days_left = max(1, int((cd_days - elapsed_days) + 0.999))
        coverage_targets.append({
            "id": tid,
            "priority": "secondary" if str(t.get("priority") or "") == "secondary" else "primary",
            "country": sanitize_text_field(str(t.get("country") or "OTHER"), max_len=16),
            "cooldown_days": cd_days,
            "english_only": bool(t.get("english_only", False)),
            "notes": sanitize_text_field(str(t.get("notes") or ""), max_len=200),
            "last_searched": last_str,
            "ready": ready,
            "days_until_ready": days_left,
        })

    for tid_raw, last_raw in sorted(targets_last.items()):
        tid = sanitize_text_field(str(tid_raw), max_len=80)
        if not tid or tid in known_target_ids:
            continue
        last_str = sanitize_text_field(str(last_raw or ""), max_len=40) or None
        coverage_targets.append({
            "id": tid,
            "priority": "primary",
            "country": "OTHER",
            "cooldown_days": default_cd,
            "english_only": False,
            "notes": "",
            "last_searched": last_str,
            "ready": True,
            "days_until_ready": 0,
        })

    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "last_full_run_at": last_full_run_at,
        "recent_runs": recent_runs,
        "pending_detail_fetch": pending_fetch[:MAX_LOG_PENDING_FETCH],
        "recent_rejections": rejections[:MAX_LOG_RECENT_REJECTIONS],
        "rejections_total": len(rejections),
        "config_suggestions": {
            "updated_at": sanitize_text_field(str(raw_sugg_doc.get("updated_at") or ""), max_len=40) if isinstance(raw_sugg_doc, dict) else "",
            "items": sugg_items,
        },
        "discovery_coverage": {
            "updated_at": sanitize_text_field(str(disc_mem.get("updated_at") or ""), max_len=40) if isinstance(disc_mem, dict) else "",
            "seen_external_urls_count": seen_ext_count,
            "targets": coverage_targets,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Merge Cloud Agent decisions and publish static JSON/Atom outputs.")
    parser.add_argument("--state-dir", type=Path, default=Path(".state_worktree"))
    parser.add_argument("--site-url", type=str, default="https://github.com")
    parser.add_argument("--model-label", type=str, default="Gemini Flash (agent)")
    args = parser.parse_args(argv)

    telemetry = publish_agent_run(
        state_worktree_dir=args.state_dir,
        site_url=args.site_url,
        model_label=args.model_label,
    )
    print(json.dumps(telemetry, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
