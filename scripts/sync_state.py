#!/usr/bin/env python3
"""Cross-branch git state sync for Antigravity Cloud Automations (100% Python stdlib).

Commands:
  python3 scripts/sync_state.py pull
      Fetches origin/agent-data via FETCH_HEAD, mounts .state_worktree, initializes
      the run budget timer, and prints a compact status summary of run_diff.json.

  python3 scripts/sync_state.py push
      Runs scraper.validate_publish on .state_worktree/published, verifies only
      allowed state/ & published/ files changed (never run_diff.json or
      pending_fetch_snapshots.json), commits, pushes strictly to
      HEAD:refs/heads/agent-data (retrying once on non-fast-forward), and removes
      .state_worktree.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKTREE_DIR = REPO_ROOT / ".state_worktree"

ALLOWED_PUSH_PATHS = frozenset({
    "state/site_snapshots.json",
    "state/seen_ledger.json",
    "state/agent_decisions.json",
    "state/discovery_memory.json",
    "state/config_suggestions.json",
    "state/agent_runs.jsonl",
    "published/data/jobs.json",
    "published/data/status.json",
    "published/data/agent_log.json",
    "published/feed.xml",
})
FORBIDDEN_AGENT_PATHS = frozenset({
    "state/run_diff.json",
    "state/pending_fetch_snapshots.json",
})


def _run(args: list[str], cwd: Path | None = None, *, strip_stdout: bool = True) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    stdout = proc.stdout.strip() if strip_stdout else proc.stdout
    return proc.returncode, stdout, proc.stderr.strip()


def _cleanup_worktree() -> None:
    if WORKTREE_DIR.exists():
        _run(["git", "worktree", "remove", "--force", str(WORKTREE_DIR)])
        if WORKTREE_DIR.exists():
            shutil.rmtree(WORKTREE_DIR, ignore_errors=True)
    _run(["git", "worktree", "prune"])


def _load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def cmd_pull() -> int:
    _cleanup_worktree()

    rc, out, err = _run(["git", "fetch", "origin", "agent-data"])
    if rc != 0:
        print(json.dumps({"ok": False, "step": "fetch", "rc": rc, "error": err or out}))
        return 1

    rc, out, err = _run(["git", "worktree", "add", "--detach", str(WORKTREE_DIR), "FETCH_HEAD"])
    if rc != 0:
        print(json.dumps({"ok": False, "step": "worktree_add", "rc": rc, "error": err or out}))
        return 1

    # Initialize run budget timer automatically on pull
    budget_script = REPO_ROOT / "scripts" / "budget_status.py"
    if budget_script.is_file():
        _run([sys.executable, str(budget_script), "--init"])

    state_dir = WORKTREE_DIR / "state"
    run_diff = _load_json(state_dir / "run_diff.json", {})
    run_diff_id = run_diff.get("run_diff_id")

    already_processed = False
    runs_log = state_dir / "agent_runs.jsonl"
    if run_diff_id and runs_log.is_file():
        for line in runs_log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if rec.get("run_diff_id") == run_diff_id:
                    already_processed = True
                    break
            except json.JSONDecodeError:
                continue

    site_snaps = (_load_json(state_dir / "site_snapshots.json", {"universities": {}}).get("universities") or {})
    now_dt = datetime.now(timezone.utc)
    unaudited_broken: list[dict[str, Any]] = []
    for item in run_diff.get("broken_or_suspicious") or []:
        if not isinstance(item, dict) or not item.get("university_id"):
            continue
        uid = str(item["university_id"])
        snap = site_snaps.get(uid) or {}
        audited_at = str(snap.get("last_audited_at") or "")
        recently_audited = False
        if audited_at:
            try:
                dt = datetime.fromisoformat(audited_at.replace("Z", "+00:00"))
                if (now_dt - dt).total_seconds() < 14 * 86400:
                    recently_audited = True
            except ValueError:
                pass
        if not recently_audited:
            unaudited_broken.append(item)

    summary = {
        "ok": True,
        "worktree": str(WORKTREE_DIR),
        "run_diff_present": bool(run_diff),
        "run_diff_id": run_diff_id,
        "run_diff_generated_at": run_diff.get("generated_at"),
        "already_processed": already_processed,
        "run_mode": "proactive_and_fixes_only" if already_processed else "full_daily",
        "diff_summary": run_diff.get("summary") or {},
        "unaudited_broken_portals_count": len(unaudited_broken),
        "unaudited_broken_portals": unaudited_broken[:12],
    }
    print(json.dumps(summary, indent=2))
    return 0


def _parse_porcelain_z(raw_output: str) -> list[str]:
    """Parse `git status --porcelain -z` output without corrupting leading spaces or filenames."""
    paths: list[str] = []
    entries = raw_output.split("\x00")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        status_xy = entry[:2]
        path = entry[3:]
        if status_xy[0] in ("R", "C") or status_xy[1] in ("R", "C"):
            # In -z mode, rename/copy puts destination first, followed by NUL + source path
            i += 1
        if path:
            paths.append(path)
    return paths


def _changed_paths_in_worktree() -> list[str]:
    rc, out, _err = _run(["git", "status", "--porcelain", "-z"], cwd=WORKTREE_DIR, strip_stdout=False)
    if rc != 0:
        return []
    return _parse_porcelain_z(out)


def cmd_push() -> int:
    if not WORKTREE_DIR.is_dir():
        print(json.dumps({"ok": False, "error": ".state_worktree does not exist; run pull first."}))
        return 1

    pub_dir = WORKTREE_DIR / "published"
    run_diff_path = WORKTREE_DIR / "state" / "run_diff.json"
    pending_path = WORKTREE_DIR / "state" / "pending_fetch_snapshots.json"

    # Run independent validator before committing anything
    val_cmd = [
        sys.executable,
        "-m",
        "scraper.validate_publish",
        "--published-dir",
        str(pub_dir),
    ]
    if pending_path.is_file():
        val_cmd.extend(["--allowlist-source", str(pending_path)])
    elif run_diff_path.is_file():
        val_cmd.extend(["--allowlist-source", str(run_diff_path)])
    if run_diff_path.is_file():
        val_cmd.extend(["--run-diff", str(run_diff_path)])

    rc, out, err = _run(val_cmd, cwd=REPO_ROOT)
    if rc != 0:
        print(json.dumps({"ok": False, "step": "validate_publish", "stdout": out, "stderr": err}))
        return 1

    changed = _changed_paths_in_worktree()
    if not changed:
        _cleanup_worktree()
        print(json.dumps({"ok": True, "pushed": False, "note": "No changes to push."}))
        return 0

    disallowed = [p for p in changed if p not in ALLOWED_PUSH_PATHS or p in FORBIDDEN_AGENT_PATHS]
    if disallowed:
        print(json.dumps({"ok": False, "step": "path_allowlist", "disallowed_paths": disallowed}))
        return 1

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    for rel_path in sorted(changed):
        if (WORKTREE_DIR / rel_path).exists():
            _run(["git", "add", "--", rel_path], cwd=WORKTREE_DIR)

    # Pass author/committer per-invocation (-c) instead of `git config` so worktree
    # pushes never mutate the shared repository .git/config, and use the RFC 2606
    # .invalid TLD so GitHub never maps the bot email to any real GitHub account.
    rc, out, err = _run(
        [
            "git",
            "-c",
            "user.name=PositionSearch Cloud Agent",
            "-c",
            "user.email=positionsearch-agent@users.noreply.invalid",
            "commit",
            "-m",
            f"Cloud agent run update ({now_iso})",
        ],
        cwd=WORKTREE_DIR,
    )
    if rc != 0:
        print(json.dumps({"ok": False, "step": "commit", "error": err or out}))
        return 1

    # Push strictly to refs/heads/agent-data, with 1 retry if prefetch updated agent-data concurrently
    for attempt in range(2):
        rc, out, err = _run(["git", "push", "origin", "HEAD:refs/heads/agent-data"], cwd=WORKTREE_DIR)
        if rc == 0:
            _cleanup_worktree()
            print(json.dumps({"ok": True, "pushed": True, "files": sorted(changed), "msg": err or out}))
            return 0
        if attempt == 0:
            rc_f, _, _ = _run(["git", "fetch", "origin", "agent-data"], cwd=WORKTREE_DIR)
            if rc_f == 0:
                rc_r, _, _ = _run(["git", "rebase", "FETCH_HEAD"], cwd=WORKTREE_DIR)
                if rc_r == 0:
                    continue
                _run(["git", "rebase", "--abort"], cwd=WORKTREE_DIR)

    print(json.dumps({"ok": False, "step": "push", "error": err or out}))
    return 1


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1 or args[0] not in ("pull", "push"):
        print("Usage: python3 scripts/sync_state.py <pull|push>")
        return 2
    return cmd_pull() if args[0] == "pull" else cmd_push()


if __name__ == "__main__":
    raise SystemExit(main())
