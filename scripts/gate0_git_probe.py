#!/usr/bin/env python3
"""Gate-0 probe for Antigravity Hosted Remote Agents (Python stdlib only).

Checks:
1. Python runtime version & availability of optional libs (yaml, httpx)
2. Cross-branch `git fetch origin agent-data` + `git push origin HEAD:refs/heads/agent-data`
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

WORKTREE_DIR = Path(".state_worktree")
PING_FILE = WORKTREE_DIR / "state" / "gate0_ping.json"


def _run(args: list[str], cwd: Path | None = None) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def check_env() -> dict[str, object]:
    return {
        "python_version": sys.version.split()[0],
        "has_yaml": importlib.util.find_spec("yaml") is not None,
        "has_httpx": importlib.util.find_spec("httpx") is not None,
        "has_bs4": importlib.util.find_spec("bs4") is not None,
        "cwd": os.getcwd(),
    }


def check_git_sync() -> dict[str, object]:
    result: dict[str, object] = {}

    rc, out, err = _run(["git", "branch", "--show-current"])
    result["current_branch"] = out or f"(rc={rc}: {err})"

    rc, out, err = _run(["git", "fetch", "origin", "agent-data"])
    result["fetch_agent_data_rc"] = rc
    result["fetch_agent_data_msg"] = (out + " " + err).strip()[:300]
    if rc != 0:
        return result

    if WORKTREE_DIR.exists():
        _run(["git", "worktree", "remove", "--force", str(WORKTREE_DIR)])
        if WORKTREE_DIR.exists():
            shutil.rmtree(WORKTREE_DIR, ignore_errors=True)

    rc, out, err = _run(["git", "worktree", "add", "--detach", str(WORKTREE_DIR), "origin/agent-data"])
    result["worktree_add_rc"] = rc
    result["worktree_add_msg"] = (out + " " + err).strip()[:300]
    if rc != 0:
        return result

    try:
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        PING_FILE.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if PING_FILE.is_file():
            try:
                existing = json.loads(PING_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing = {}
        existing["last_cloud_agent_ping"] = now
        existing["ping_count"] = int(existing.get("ping_count") or 0) + 1
        PING_FILE.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")

        _run(["git", "config", "user.name", "PositionSearch Gate-0 Probe"], cwd=WORKTREE_DIR)
        _run(["git", "config", "user.email", "noreply@users.noreply.github.com"], cwd=WORKTREE_DIR)
        _run(["git", "add", "state/gate0_ping.json"], cwd=WORKTREE_DIR)
        rc, out, err = _run(["git", "commit", "-m", f"Gate-0 cloud agent ping ({now})"], cwd=WORKTREE_DIR)
        result["commit_rc"] = rc
        result["commit_msg"] = (out + " " + err).strip()[:300]
        if rc != 0:
            return result

        rc, out, err = _run(["git", "push", "origin", "HEAD:refs/heads/agent-data"], cwd=WORKTREE_DIR)
        result["push_agent_data_rc"] = rc
        result["push_agent_data_msg"] = (out + " " + err).strip()[:300]
    finally:
        _run(["git", "worktree", "remove", "--force", str(WORKTREE_DIR)])
        if WORKTREE_DIR.exists():
            shutil.rmtree(WORKTREE_DIR, ignore_errors=True)

    return result


def main() -> int:
    report: dict[str, object] = {"env": check_env()}
    if "--check-env" not in sys.argv:
        report["git_sync"] = check_git_sync()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
