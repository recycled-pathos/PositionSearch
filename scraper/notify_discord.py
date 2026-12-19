"""Send Discord webhook notifications for newly deployed KunstTech Jobs postings.

Stdlib-only module designed to run inside GitHub Actions right after GitHub Pages
deployment succeeds. Reads ``DISCORD_WEBHOOK_URL`` exclusively from the
environment and never logs the webhook URL.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HIGH_FIT_THRESHOLD_DEFAULT = 50
DISCORD_SUPPRESS_NOTIFICATIONS_FLAG = 1 << 12  # 4096
DISCORD_EMBED_DESC_LIMIT = 3800  # headroom below Discord's 4096 limit
DISCORD_TOTAL_CHARS_LIMIT = 5600  # headroom below Discord's 6000 limit
MAX_HIGH_FIT_ITEMS = 8
MAX_OTHER_ITEMS = 10

COLOR_HIGH_FIT = 0x16A34A  # green
COLOR_OTHER = 0x64748B  # slate

ALLOWED_WEBHOOK_HOSTS = {
    "discord.com",
    "discordapp.com",
    "canary.discord.com",
    "ptb.discord.com",
}

ROLE_LABELS = {
    "professorship": "Professorship",
    "academic_artistic_staff": "Staff / Research",
    "workshop_lab": "Workshop / Lab",
    "lecturer": "Lecturer",
    "student_assistant": "Student Role",
    "other": "Other",
}

FALLBACK_FIT_BY_ROLE = {
    "workshop_lab": 68,
    "academic_artistic_staff": 64,
    "lecturer": 58,
    "other": 50,
    "professorship": 28,
    "student_assistant": 18,
}


def is_valid_discord_webhook_url(url: str) -> bool:
    """Return True only for HTTPS Discord webhook endpoints."""
    if not isinstance(url, str):
        return False
    trimmed = url.strip()
    if not trimmed:
        return False
    try:
        parsed = urllib.parse.urlparse(trimmed)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    if (parsed.hostname or "").lower() not in ALLOWED_WEBHOOK_HOSTS:
        return False
    return parsed.path.startswith("/api/webhooks/") and len(parsed.path) > len("/api/webhooks/")


def safe_https_url(url: Any) -> str | None:
    """Return a normalized https:// URL or None."""
    if not isinstance(url, str):
        return None
    trimmed = url.strip()
    if not trimmed.startswith("https://"):
        return None
    try:
        parsed = urllib.parse.urlparse(trimmed)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return trimmed


def normalize_url_key(url: Any) -> str:
    """Normalize a URL for cross-deploy deduplication."""
    if not isinstance(url, str):
        return ""
    return url.strip().rstrip("/").lower()


def get_job_confidence(job: dict[str, Any]) -> int:
    """Mirror site/app.js getJobConfidence()."""
    raw = job.get("llm_confidence")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return max(0, min(100, round(raw)))
    det = job.get("det_score")
    det_val = det if isinstance(det, (int, float)) and not isinstance(det, bool) else 0
    return max(20, min(95, round(det_val * 6)))


def get_job_fit_score(job: dict[str, Any]) -> tuple[int, bool]:
    """Mirror site/app.js getJobFitInfo(). Returns (score, is_estimated)."""
    raw = job.get("fit_score")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return max(0, min(100, round(raw))), False
    role = str(job.get("role_type") or "other")
    est = FALLBACK_FIT_BY_ROLE.get(role, 48)
    if job.get("status_tier") == "borderline":
        est -= 10
    cats = job.get("categories")
    if isinstance(cats, list) and "electronics_workshops" in cats:
        est += 8
    return max(5, min(92, est)), True


def get_combined_score(job: dict[str, Any]) -> int:
    """Mirror site/app.js getCombinedScore()."""
    conf = get_job_confidence(job)
    fit, _ = get_job_fit_score(job)
    if conf <= 0 or fit <= 0:
        return 0
    return round((fit ** 0.6) * (conf ** 0.4))


def is_expired(job: dict[str, Any], today: dt.date | None = None) -> bool:
    """Return True if the job has an ISO YYYY-MM-DD deadline strictly before today."""
    deadline = job.get("deadline")
    if not isinstance(deadline, str) or len(deadline) < 10:
        return False
    try:
        parsed = dt.date.fromisoformat(deadline[:10])
    except ValueError:
        return False
    ref = today or dt.datetime.now(dt.timezone.utc).date()
    return parsed < ref


def find_new_jobs(
    current_jobs: list[dict[str, Any]],
    previous_jobs: list[dict[str, Any]],
    *,
    min_fit: int = 0,
    today: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Return genuinely new, non-expired jobs present in current_jobs but not previous_jobs."""
    prev_ids: set[str] = set()
    prev_urls: set[str] = set()
    for job in previous_jobs:
        if not isinstance(job, dict):
            continue
        jid = job.get("job_id")
        if isinstance(jid, str) and jid:
            prev_ids.add(jid)
        ukey = normalize_url_key(job.get("url"))
        if ukey:
            prev_urls.add(ukey)

    new_items: list[dict[str, Any]] = []
    seen_new_urls: set[str] = set()
    for job in current_jobs:
        if not isinstance(job, dict):
            continue
        jid = job.get("job_id")
        ukey = normalize_url_key(job.get("url"))
        if isinstance(jid, str) and jid in prev_ids:
            continue
        if ukey and (ukey in prev_urls or ukey in seen_new_urls):
            continue
        if is_expired(job, today=today):
            continue
        fit, _ = get_job_fit_score(job)
        if min_fit > 0 and fit < min_fit:
            continue
        if ukey:
            seen_new_urls.add(ukey)
        new_items.append(job)
    return new_items


def _clean_md_text(value: Any, max_len: int = 160) -> str:
    """Strip control/newline chars, raw URLs, and Discord link/mention syntax."""
    if not isinstance(value, str):
        return ""
    stripped = re.sub(r"https?://\S+", "", value, flags=re.IGNORECASE)
    cleaned = " ".join(stripped.replace("\r", " ").replace("\n", " ").split())
    cleaned = (
        cleaned.replace("[", "(")
        .replace("]", ")")
        .replace("`", "'")
        .replace("@", "@\u200b")
    )
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _format_job_link(job: dict[str, Any]) -> str:
    title = _clean_md_text(job.get("title_en") or job.get("title") or "Untitled position", 140)
    url = safe_https_url(job.get("url"))
    if url:
        safe_url = url.replace(")", "%29").replace(" ", "%20")
        return f"[{title}]({safe_url})"
    return title


def _format_high_fit_entry(job: dict[str, Any]) -> str:
    fit, est = get_job_fit_score(job)
    combined = get_combined_score(job)
    country = _clean_md_text(job.get("country") or "", 8).upper()
    uni = _clean_md_text(job.get("university_short") or job.get("university_name") or "", 50)
    role = ROLE_LABELS.get(str(job.get("role_type") or ""), "")
    deadline = _clean_md_text(job.get("deadline") or "", 16)
    fit_note = _clean_md_text(job.get("fit_note") or "", 110)

    prefix = f"[{country}] " if country else ""
    proactive = " · Proactive" if job.get("source_type") == "proactive" else ""
    est_mark = "~" if est else ""
    meta_parts = [f"{prefix}{uni}" if uni else prefix.strip()]
    if role:
        meta_parts.append(role)
    meta_parts.append(f"Fit {est_mark}{fit}% · ★{combined}")
    if deadline:
        meta_parts.append(f"Due {deadline}")
    meta_line = " · ".join(p for p in meta_parts if p) + proactive

    lines = [f"**{_format_job_link(job)}**", meta_line]
    if fit_note:
        lines.append(f"*{fit_note}*")
    return "\n".join(lines)


def _format_compact_entry(job: dict[str, Any]) -> str:
    fit, est = get_job_fit_score(job)
    combined = get_combined_score(job)
    country = _clean_md_text(job.get("country") or "", 8).upper()
    uni = _clean_md_text(job.get("university_short") or job.get("university_name") or "", 40)
    est_mark = "~" if est else ""
    loc = f"[{country}] {uni}".strip() if country else uni
    proactive = " · Proactive" if job.get("source_type") == "proactive" else ""
    return f"• {_format_job_link(job)} — {loc} · Fit {est_mark}{fit}% · ★{combined}{proactive}"


def _join_entries_bounded(entries: list[str], *, sep: str, max_chars: int, total_count: int) -> str:
    """Join formatted entries while staying within max_chars."""
    kept: list[str] = []
    used = 0
    for entry in entries:
        addition = len(entry) + (len(sep) if kept else 0)
        if kept and used + addition > max_chars - 80:
            break
        if not kept and len(entry) > max_chars - 80:
            kept.append(entry[: max_chars - 81].rstrip() + "…")
            used = len(kept[-1])
            break
        kept.append(entry)
        used += addition
    omitted = total_count - len(kept)
    body = sep.join(kept)
    if omitted > 0:
        body += f"{sep}…and **{omitted}** more on KunstTech Jobs."
    return body


def build_discord_payload(
    jobs: list[dict[str, Any]],
    *,
    site_url: str,
    high_fit_threshold: int = HIGH_FIT_THRESHOLD_DEFAULT,
    is_test: bool = False,
) -> dict[str, Any] | None:
    """Build a Discord webhook JSON payload, or None if there is nothing to send."""
    if not jobs:
        return None

    sorted_jobs = sorted(
        jobs,
        key=lambda j: (
            1 if get_job_fit_score(j)[0] > high_fit_threshold else 0,
            get_combined_score(j),
            get_job_fit_score(j)[0],
            get_job_confidence(j),
        ),
        reverse=True,
    )
    high_fit = [j for j in sorted_jobs if get_job_fit_score(j)[0] > high_fit_threshold]
    other_new = [j for j in sorted_jobs if get_job_fit_score(j)[0] <= high_fit_threshold]

    clean_site = safe_https_url(site_url) or "https://recycled-pathos.github.io/PositionSearch"
    clean_site = clean_site.rstrip("/")
    links_line = f"[Open KunstTech Jobs]({clean_site}/) · [Open Fit Map]({clean_site}/?tab=fitmap)"

    embeds: list[dict[str, Any]] = []
    remaining_chars = DISCORD_TOTAL_CHARS_LIMIT

    if high_fit:
        entries = [_format_high_fit_entry(j) for j in high_fit[:MAX_HIGH_FIT_ITEMS]]
        budget = min(DISCORD_EMBED_DESC_LIMIT, remaining_chars - 300)
        desc = _join_entries_bounded(entries, sep="\n\n", max_chars=budget, total_count=len(high_fit))
        if not other_new:
            desc = f"{desc}\n\n{links_line}"
        embed = {
            "title": f"★ High-Fit Positions ({len(high_fit)} with Fit > {high_fit_threshold}%)",
            "description": desc,
            "color": COLOR_HIGH_FIT,
        }
        embeds.append(embed)
        remaining_chars -= len(embed["title"]) + len(embed["description"])

    if other_new and remaining_chars > 300:
        entries = [_format_compact_entry(j) for j in other_new[:MAX_OTHER_ITEMS]]
        budget = min(DISCORD_EMBED_DESC_LIMIT, remaining_chars - 200)
        desc = _join_entries_bounded(entries, sep="\n", max_chars=budget, total_count=len(other_new))
        desc = f"{desc}\n\n{links_line}"
        embed = {
            "title": f"Other New Positions ({len(other_new)})",
            "description": desc,
            "color": COLOR_OTHER,
        }
        embeds.append(embed)
    elif embeds and not embeds[-1]["description"].endswith(links_line):
        embeds[-1]["description"] += f"\n\n{links_line}"

    total = len(sorted_jobs)
    noun = "position" if total == 1 else "positions"
    if is_test:
        content = f"**[TEST] KunstTech Jobs** — Discord webhook connected (preview of top {total} live {noun}):"
    elif high_fit:
        content = f"**KunstTech Jobs** — {total} new {noun} (**{len(high_fit)} high fit**)"
    else:
        content = f"**KunstTech Jobs** — {total} new {noun} (sent quietly; none above {high_fit_threshold}% fit)"

    payload: dict[str, Any] = {
        "content": content,
        "embeds": embeds,
        "allowed_mentions": {"parse": []},
    }
    # Buzz loudly when high-fit roles arrive (or on explicit test); stay quiet otherwise.
    if not high_fit and not is_test:
        payload["flags"] = DISCORD_SUPPRESS_NOTIFICATIONS_FLAG
    return payload


def post_discord_webhook(webhook_url: str, payload: dict[str, Any], timeout: float = 15.0) -> None:
    """POST payload to a validated Discord webhook URL with 1 rate-limit retry."""
    if not is_valid_discord_webhook_url(webhook_url):
        raise ValueError("Invalid Discord webhook URL (must be https://discord.com/api/webhooks/...)")

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "KunstTechJobs-Notifier/1.0 (+https://github.com/recycled-pathos/PositionSearch)",
    }

    for attempt in range(2):
        req = urllib.request.Request(webhook_url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    return
                raise RuntimeError(f"Discord webhook returned HTTP {resp.status}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                retry_after = 2.0
                try:
                    err_data = json.loads(exc.read().decode("utf-8", errors="replace"))
                    val = float(err_data.get("retry_after", 2.0))
                    retry_after = max(0.5, min(5.0, val))
                except Exception:
                    pass
                time.sleep(retry_after)
                continue
            raise RuntimeError(f"Discord webhook failed with HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Discord webhook network error: {exc.reason}") from None


def _load_jobs_list(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("jobs"), list):
        return data["jobs"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Notify Discord about newly deployed KunstTech Jobs postings.")
    parser.add_argument("--current-jobs", required=True, help="Path to newly published jobs.json")
    parser.add_argument("--previous-jobs", default="", help="Path to previously live jobs.json")
    parser.add_argument(
        "--site-url",
        default="https://recycled-pathos.github.io/PositionSearch",
        help="Public GitHub Pages base URL",
    )
    parser.add_argument("--min-fit", type=int, default=0, help="Only notify jobs with fit_score >= min_fit")
    parser.add_argument(
        "--high-fit-threshold",
        type=int,
        default=HIGH_FIT_THRESHOLD_DEFAULT,
        help="Threshold strictly exceeded for high-fit highlight and loud alert (default: 50)",
    )
    parser.add_argument("--test", action="store_true", help="Send a test preview with top 3 current jobs")
    parser.add_argument("--dry-run", action="store_true", help="Print payload JSON to stdout without posting")
    args = parser.parse_args(argv)

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not args.dry_run and not webhook_url:
        print("DISCORD_WEBHOOK_URL is not configured; skipping Discord notification.")
        return 0
    if not args.dry_run and not is_valid_discord_webhook_url(webhook_url):
        print("ERROR: DISCORD_WEBHOOK_URL is not a valid https://discord.com/api/webhooks/... URL.", file=sys.stderr)
        return 1

    current_path = Path(args.current_jobs)
    if not current_path.is_file():
        print(f"Current jobs file not found: {current_path}; skipping notification.")
        return 0
    current_jobs = _load_jobs_list(current_path)

    if args.test:
        active = [j for j in current_jobs if isinstance(j, dict) and not is_expired(j)]
        top_preview = sorted(
            active,
            key=lambda j: (get_combined_score(j), get_job_fit_score(j)[0]),
            reverse=True,
        )[:3]
        if not top_preview:
            print("No active jobs found for test preview; skipping.")
            return 0
        payload = build_discord_payload(
            top_preview,
            site_url=args.site_url,
            high_fit_threshold=args.high_fit_threshold,
            is_test=True,
        )
    else:
        prev_path = Path(args.previous_jobs) if args.previous_jobs else None
        if not prev_path or not prev_path.is_file():
            print("Previous live jobs.json unavailable; skipping Discord notification to avoid spamming existing jobs.")
            return 0
        previous_jobs = _load_jobs_list(prev_path)
        new_jobs = find_new_jobs(current_jobs, previous_jobs, min_fit=max(0, args.min_fit))
        if not new_jobs:
            print("No newly discovered positions in this deploy; skipping Discord notification.")
            return 0
        payload = build_discord_payload(
            new_jobs,
            site_url=args.site_url,
            high_fit_threshold=args.high_fit_threshold,
            is_test=False,
        )

    if not payload:
        print("Empty Discord payload; skipping.")
        return 0

    if args.dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    post_discord_webhook(webhook_url, payload)
    print("Discord notification sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
