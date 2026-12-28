"""Independent CI & pre-push validator + SSRF-safe proactive liveness checker (100% Python stdlib).

Runs both inside scripts/sync_state.py push (Cloud VM) and on protected `main`
inside .github/workflows/deploy-pages.yml before deploying to GitHub Pages.
"""

from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import re
import socket
import ssl
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from scraper.safety import USER_AGENT, is_allowed_url, is_safe_proactive_url

MAX_JSON_BYTES = 10 * 1024 * 1024
MAX_AGENT_LOG_BYTES = 2 * 1024 * 1024
MAX_TOTAL_PROACTIVE = 200
MAX_NEW_PROACTIVE_PER_RUN = 16
MAX_MASS_DELETION_RATIO = 0.60
MIN_JOBS_FOR_DELETION_GUARD = 10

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
ALLOWED_STATUS_TIERS = frozenset({"matched", "borderline"})
ALLOWED_SOURCES = frozenset({"monitored", "proactive_discovery"})

_HTML_OR_CTRL_RE = re.compile(r"[<>]|[\x00-\x1f\x7f]")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TEXT_FIELDS = (
    "title",
    "title_en",
    "summary_en",
    "snippet",
    "university_name",
    "university_short",
    "city",
    "state",
    "discovery_rationale",
    "fit_note",
)


def _load_universities_allowlist(path: Path | None) -> dict[str, list[str]]:
    if not path or not path.is_file():
        return {}
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("universities_meta") if isinstance(data, dict) else None
        if isinstance(meta, dict):
            return {uid: list(u.get("allowed_domains") or []) for uid, u in meta.items() if isinstance(u, dict)}
        return {}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return {
            str(u["id"]): list(u.get("allowed_domains") or [])
            for u in data.get("universities", [])
            if isinstance(u, dict) and u.get("id")
        }
    except ImportError:
        return {}


def _resolve_and_verify_global_ips(hostname: str) -> list[str]:
    """Resolve hostname and require EVERY returned IP to be globally routable (SSRF defense)."""
    infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        ip_str = str(sockaddr[0])
        addr = ipaddress.ip_address(ip_str)
        if not addr.is_global:
            raise ValueError(f"Non-global IP blocked for {hostname}: {ip_str}")
        if ip_str not in ips:
            ips.append(ip_str)
    if not ips:
        raise ValueError(f"No DNS records for {hostname}")
    return ips


def check_proactive_url_liveness(url: str, timeout: float = 5.0, max_redirects: int = 3) -> tuple[bool, str]:
    """SSRF-safe HTTPS liveness check verifying DNS global IPs on every redirect hop."""
    current = url
    ssl_ctx = ssl.create_default_context()

    for _hop in range(max_redirects + 1):
        if not is_safe_proactive_url(current):
            return False, f"unsafe_url: {current}"
        parsed = urlsplit(current)
        host = (parsed.hostname or "").lower()
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        try:
            _resolve_and_verify_global_ips(host)
        except (OSError, ValueError) as exc:
            return False, f"dns_blocked_or_failed: {exc}"

        conn = http.client.HTTPSConnection(host, 443, timeout=timeout, context=ssl_ctx)
        try:
            headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf,*/*;q=0.5"}
            conn.request("HEAD", path, headers=headers)
            resp = conn.getresponse()
            resp.read(1024)
            status = resp.status
            if status == 405:
                conn.close()
                conn = http.client.HTTPSConnection(host, 443, timeout=timeout, context=ssl_ctx)
                conn.request("GET", path, headers={**headers, "Range": "bytes=0-1023"})
                resp = conn.getresponse()
                resp.read(2048)
                status = resp.status
            location = resp.getheader("Location")
        except Exception as exc:
            return False, f"network_error: {exc}"
        finally:
            conn.close()

        if status in (301, 302, 303, 307, 308) and location:
            current = urljoin(current, location.strip())
            continue
        if 200 <= status < 400:
            return True, f"HTTP {status}"
        if status in (401, 403, 429):
            # Many academic/WAF portals block automated HEAD/GET bots while live in browsers
            return True, f"HTTP {status} (bot-protected)"
        return False, f"HTTP {status}"

    return False, "too_many_redirects"


def validate_published_dir(
    published_dir: Path,
    allowlist_source: Path | None = None,
    previous_jobs_path: Path | None = None,
    run_diff_path: Path | None = None,
) -> list[str]:
    """Validate published/data/jobs.json, status.json, and feed.xml. Returns list of error strings."""
    errors: list[str] = []
    jobs_path = published_dir / "data" / "jobs.json"
    status_path = published_dir / "data" / "status.json"
    feed_path = published_dir / "feed.xml"

    for p in (jobs_path, status_path, feed_path):
        if not p.is_file():
            errors.append(f"Missing required published artifact: {p}")
        elif p.stat().st_size > MAX_JSON_BYTES:
            errors.append(f"Artifact exceeds size cap ({MAX_JSON_BYTES} bytes): {p}")

    if errors:
        return errors

    try:
        jobs_doc = json.loads(jobs_path.read_text(encoding="utf-8"))
        status_doc = json.loads(status_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"Malformed JSON in published outputs: {exc}"]

    try:
        ET.fromstring(feed_path.read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        errors.append(f"Invalid Atom XML in feed.xml: {exc}")

    if jobs_doc.get("schema_version") not in (4, 5):
        errors.append(f"Unsupported schema_version: {jobs_doc.get('schema_version')}")

    jobs = jobs_doc.get("jobs")
    unis = status_doc.get("universities")
    if not isinstance(jobs, list):
        errors.append("jobs.json 'jobs' must be a list")
        return errors
    if not isinstance(unis, list) or len(unis) == 0:
        errors.append("status.json 'universities' must be a non-empty list")

    allowlists = _load_universities_allowlist(allowlist_source)

    seen_ids: set[str] = set()
    proactive_count = 0
    proactive_urls: set[str] = set()
    monitored_matched = 0

    for idx, job in enumerate(jobs):
        if not isinstance(job, dict):
            errors.append(f"jobs[{idx}] is not an object")
            continue
        jid = str(job.get("job_id") or "")
        if not jid:
            errors.append(f"jobs[{idx}] missing job_id")
        elif jid in seen_ids:
            errors.append(f"Duplicate job_id: {jid}")
        seen_ids.add(jid)

        source = str(job.get("source") or "monitored")
        if source not in ALLOWED_SOURCES:
            errors.append(f"jobs[{idx}] ({jid}) invalid source: {source}")

        tier_status = str(job.get("status_tier") or "")
        if tier_status not in ALLOWED_STATUS_TIERS:
            errors.append(f"jobs[{idx}] ({jid}) invalid status_tier: {tier_status}")

        role_type = str(job.get("role_type") or "other")
        if role_type not in ALLOWED_ROLE_TYPES:
            errors.append(f"jobs[{idx}] ({jid}) invalid role_type: {role_type}")

        for cat in job.get("categories") or []:
            if cat not in ALLOWED_CATEGORIES:
                errors.append(f"jobs[{idx}] ({jid}) invalid category: {cat}")

        dl = job.get("deadline")
        if dl is not None and (not isinstance(dl, str) or not _ISO_DATE_RE.match(dl)):
            errors.append(f"jobs[{idx}] ({jid}) invalid deadline: {dl}")

        fit_score = job.get("fit_score")
        if fit_score is not None and (
            isinstance(fit_score, bool) or not isinstance(fit_score, int) or not (0 <= fit_score <= 100)
        ):
            errors.append(f"jobs[{idx}] ({jid}) invalid fit_score: {fit_score}")

        url = str(job.get("url") or "")
        if source == "proactive_discovery":
            proactive_count += 1
            proactive_urls.add(url)
            if not is_safe_proactive_url(url):
                errors.append(f"jobs[{idx}] ({jid}) unsafe proactive URL: {url}")
        else:
            if tier_status == "matched":
                monitored_matched += 1
            uid = str(job.get("university_id") or "")
            allowed = allowlists.get(uid)
            if allowed:
                if not is_allowed_url(url, allowed):
                    errors.append(f"jobs[{idx}] ({jid}) monitored URL outside allowlist for {uid}: {url}")
            elif not url.startswith("https://"):
                errors.append(f"jobs[{idx}] ({jid}) non-HTTPS monitored URL: {url}")

        for field_name in _TEXT_FIELDS:
            val = job.get(field_name)
            if isinstance(val, str) and _HTML_OR_CTRL_RE.search(val):
                errors.append(f"jobs[{idx}] ({jid}) unsafe HTML/control chars in {field_name}")

    if proactive_count > MAX_TOTAL_PROACTIVE:
        errors.append(f"Proactive job count {proactive_count} exceeds cap {MAX_TOTAL_PROACTIVE}")

    # Previous-state anti-spam & mass-deletion circuit breakers
    if previous_jobs_path and previous_jobs_path.is_file():
        try:
            prev_doc = json.loads(previous_jobs_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prev_doc = {}
        prev_jobs = prev_doc.get("jobs") if isinstance(prev_doc, dict) else None
        if isinstance(prev_jobs, list):
            prev_proactive_urls = {
                str(j.get("url") or "")
                for j in prev_jobs
                if isinstance(j, dict) and j.get("source") == "proactive_discovery"
            }
            new_proactive = proactive_urls - prev_proactive_urls
            if len(new_proactive) > MAX_NEW_PROACTIVE_PER_RUN:
                errors.append(
                    f"New proactive leads ({len(new_proactive)}) exceed per-run cap ({MAX_NEW_PROACTIVE_PER_RUN})"
                )

            prev_monitored_matched = sum(
                1 for j in prev_jobs
                if isinstance(j, dict)
                and j.get("source", "monitored") == "monitored"
                and j.get("status_tier") == "matched"
            )
            if prev_monitored_matched >= MIN_JOBS_FOR_DELETION_GUARD:
                drop_ratio = (prev_monitored_matched - monitored_matched) / prev_monitored_matched
                if drop_ratio > MAX_MASS_DELETION_RATIO:
                    corroborated = 0
                    if run_diff_path and run_diff_path.is_file():
                        try:
                            rd = json.loads(run_diff_path.read_text(encoding="utf-8"))
                            corroborated = sum(
                                len(ch.get("removed_urls") or [])
                                for ch in (rd.get("changed_universities") or [])
                                if isinstance(ch, dict)
                            )
                        except json.JSONDecodeError:
                            pass
                    uncorroborated_drop = (prev_monitored_matched - monitored_matched) - corroborated
                    if uncorroborated_drop / prev_monitored_matched > MAX_MASS_DELETION_RATIO:
                        errors.append(
                            f"Mass-deletion circuit breaker tripped: monitored matched jobs dropped from "
                            f"{prev_monitored_matched} to {monitored_matched} (corroborated removals: {corroborated})"
                        )

    # Optional agent_log.json validation (present on agentic runs)
    agent_log_path = published_dir / "data" / "agent_log.json"
    if agent_log_path.is_file():
        errors.extend(_validate_agent_log(agent_log_path))

    return errors


def _validate_agent_log(agent_log_path: Path) -> list[str]:
    errs: list[str] = []
    if agent_log_path.stat().st_size > MAX_AGENT_LOG_BYTES:
        errs.append(f"{agent_log_path.name} exceeds {MAX_AGENT_LOG_BYTES} bytes")
        return errs
    try:
        doc = json.loads(agent_log_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errs.append(f"Invalid JSON in agent_log.json: {exc}")
        return errs
    if not isinstance(doc, dict):
        errs.append("agent_log.json root must be an object")
        return errs
    if doc.get("schema_version") != 1:
        errs.append(f"Unexpected agent_log.json schema_version: {doc.get('schema_version')}")
    if not doc.get("generated_at"):
        errs.append("agent_log.json missing generated_at")

    def _check_clean_text(obj: dict[str, Any], fields: tuple[str, ...], label: str) -> None:
        for fn in fields:
            val = obj.get(fn)
            if isinstance(val, str) and _HTML_OR_CTRL_RE.search(val):
                errs.append(f"agent_log.json {label} unsafe HTML/control chars in {fn}")

    for list_key in ("pending_detail_fetch", "recent_rejections"):
        items = doc.get(list_key)
        if items is not None and not isinstance(items, list):
            errs.append(f"agent_log.json {list_key} must be a list")
            continue
        for idx, item in enumerate(items or []):
            if not isinstance(item, dict):
                errs.append(f"agent_log.json {list_key}[{idx}] must be an object")
                continue
            url = str(item.get("url") or "")
            if not url.startswith("https://") or _HTML_OR_CTRL_RE.search(url):
                errs.append(f"agent_log.json {list_key}[{idx}] invalid URL: {url}")
            _check_clean_text(item, ("university_id", "university_short", "title", "reason", "decided_at"), f"{list_key}[{idx}]")

    sugg = doc.get("config_suggestions")
    if isinstance(sugg, dict):
        for idx, item in enumerate(sugg.get("items") or []):
            if isinstance(item, dict):
                _check_clean_text(item, ("university_id", "university_short", "issue", "suggestion"), f"config_suggestions[{idx}]")

    cov = doc.get("discovery_coverage")
    if isinstance(cov, dict):
        for idx, item in enumerate(cov.get("targets") or []):
            if isinstance(item, dict):
                _check_clean_text(item, ("id", "country", "notes", "last_searched"), f"discovery_coverage[{idx}]")

    for idx, run in enumerate(doc.get("recent_runs") or []):
        if isinstance(run, dict):
            _check_clean_text(run, ("ts", "run_diff_id", "run_mode", "model"), f"recent_runs[{idx}]")

    return errs


def prune_dead_proactive_leads(
    published_dir: Path,
    previous_jobs_path: Path | None = None,
    max_checks: int = 10,
) -> list[str]:
    """Run SSRF-safe liveness checks on newly added proactive leads and remove confirmed dead URLs."""
    jobs_path = published_dir / "data" / "jobs.json"
    jobs_doc = json.loads(jobs_path.read_text(encoding="utf-8"))
    prev_urls: set[str] = set()
    if previous_jobs_path and previous_jobs_path.is_file():
        try:
            prev_doc = json.loads(previous_jobs_path.read_text(encoding="utf-8"))
            prev_urls = {
                str(j.get("url") or "")
                for j in (prev_doc.get("jobs") or [])
                if isinstance(j, dict) and j.get("source") == "proactive_discovery"
            }
        except json.JSONDecodeError:
            pass

    dead_urls: list[str] = []
    checks = 0
    kept_jobs: list[dict[str, Any]] = []

    for job in jobs_doc.get("jobs") or []:
        if (
            isinstance(job, dict)
            and job.get("source") == "proactive_discovery"
            and str(job.get("url") or "") not in prev_urls
            and checks < max_checks
        ):
            checks += 1
            ok, reason = check_proactive_url_liveness(str(job.get("url") or ""))
            if not ok:
                dead_urls.append(f"{job.get('url')} ({reason})")
                continue
        kept_jobs.append(job)

    if dead_urls:
        jobs_doc["jobs"] = kept_jobs
        summary = jobs_doc.get("summary") or {}
        summary["matched_non_student"] = sum(
            1 for j in kept_jobs if j.get("status_tier") == "matched" and not j.get("is_student_role")
        )
        summary["matched_student"] = sum(
            1 for j in kept_jobs if j.get("status_tier") == "matched" and j.get("is_student_role")
        )
        summary["matched_total"] = summary["matched_non_student"] + summary["matched_student"]
        summary["borderline_total"] = sum(1 for j in kept_jobs if j.get("status_tier") == "borderline")
        summary["proactive_total"] = sum(1 for j in kept_jobs if j.get("source") == "proactive_discovery")
        jobs_doc["summary"] = summary
        jobs_path.write_text(json.dumps(jobs_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        from scraper.feeds import generate_atom_feed

        feed_xml = generate_atom_feed(kept_jobs, str(jobs_doc.get("generated_at") or ""))
        (published_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")

    return dead_urls


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate published jobs/status/feed artifacts.")
    parser.add_argument("--published-dir", type=Path, required=True)
    parser.add_argument("--allowlist-source", type=Path, default=None)
    parser.add_argument("--previous-jobs", type=Path, default=None)
    parser.add_argument("--run-diff", type=Path, default=None)
    parser.add_argument("--check-proactive-liveness", action="store_true")
    args = parser.parse_args(argv)

    if args.check_proactive_liveness:
        pruned = prune_dead_proactive_leads(args.published_dir, args.previous_jobs)
        if pruned:
            print(f"Pruned {len(pruned)} dead proactive lead(s): {pruned}")

    errors = validate_published_dir(
        published_dir=args.published_dir,
        allowlist_source=args.allowlist_source,
        previous_jobs_path=args.previous_jobs,
        run_diff_path=args.run_diff,
    )
    if errors:
        for err in errors:
            print(f"VALIDATION ERROR: {err}")
        return 1

    print("VALIDATION OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
