#!/usr/bin/env python3
"""Defense-in-depth Antigravity PreInvocation / PreToolUse guard hook (100% Python stdlib).

Note: Gate-0 verified workspace .agents/hooks.json does not currently execute inside
Hosted Remote Agent Cloud Automations (where security is enforced by GitHub branch
protection + data-only agent-data + main's CI validator). This hook provides strict
local/future-cloud enforcement when hooks are active.

Always exits 0 and emits valid protojson on stdout (fail-closed on unexpected errors).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BUDGET_CFG_PATH = REPO_ROOT / "config" / "agent_budget.json"
WORKTREE_STATE_DIR = (REPO_ROOT / ".state_worktree" / "state").resolve()

ALLOWED_EXACT_COMMANDS = frozenset({
    "python3 scripts/sync_state.py pull",
    "python3 scripts/sync_state.py push",
    "python3 scripts/budget_status.py",
    "python3 -m scraper.publish_agent_run --state-dir .state_worktree",
})
_ALLOWED_BUDGET_RECORD_RE = re.compile(
    r"^python3 scripts/budget_status\.py --record-(?:broken-searches|proactive-turn) [1-9]\d?$"
)
_SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")

WRITE_TOOL_NAMES = frozenset({
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
})
READ_TOOL_NAMES = frozenset({
    "read_file",
    "view_file",
    "view_file_outline",
    "view_code_item",
    "grep_search",
})
EXPLORATION_TOOL_NAMES = frozenset({
    "search_web",
    "google_search",
    "invoke_subagent",
})
ALLOWED_STAGING_FILES = frozenset({
    "agent_decisions.json",
    "discovery_memory.json",
    "config_suggestions.json",
})
SENSITIVE_EXACT_PARTS = frozenset({".git", ".git-credentials"})
SENSITIVE_PREFIXES = (".env",)


def _emit(payload: dict[str, Any]) -> int:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()
    return 0


def _load_budget_cfg() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "soft_max_wall_minutes": 8,
        "hard_max_wall_minutes": 12,
        "soft_max_invocations": 14,
        "hard_max_invocations": 20,
        "max_broken_portal_searches": 4,
        "max_proactive_searches": 10,
    }
    if BUDGET_CFG_PATH.is_file():
        try:
            data = json.loads(BUDGET_CFG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except (OSError, json.JSONDecodeError):
            pass
    return defaults


def _session_state_path(conv_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", conv_id)[:32] or "default"
    return Path(f"/tmp/positionsearch_hook_budget_{safe_id}.json")


def _load_session_state(conv_id: str) -> dict[str, Any]:
    path = _session_state_path(conv_id)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"started_at": time.time(), "search_calls": 0, "tool_calls": 0}


def _save_session_state(conv_id: str, state: dict[str, Any]) -> None:
    path = _session_state_path(conv_id)
    path.write_text(json.dumps(state), encoding="utf-8")


def _extract_path_arg(args: dict[str, Any]) -> str:
    for key in ("Path", "TargetFile", "AbsolutePath", "SearchPath", "path", "file_path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _is_allowed_command(cmd: str) -> bool:
    stripped = cmd.strip()
    if _SHELL_META_RE.search(stripped):
        return False
    if stripped in ALLOWED_EXACT_COMMANDS:
        return True
    return bool(_ALLOWED_BUDGET_RECORD_RE.match(stripped))


def _handle_pre_invocation(payload: dict[str, Any], cfg: dict[str, Any]) -> int:
    inv_num = int(payload.get("invocationNum") or 0)
    hard_inv = int(cfg.get("hard_max_invocations", 20))
    soft_inv = int(cfg.get("soft_max_invocations", 14))

    if inv_num >= hard_inv:
        return _emit({
            "terminationBehavior": "terminate",
            "injectSteps": [{
                "errorMessage": {
                    "userMessage": f"Hard invocation budget reached ({inv_num}/{hard_inv}); stopping run."
                }
            }],
        })
    if inv_num == soft_inv:
        return _emit({
            "injectSteps": [{
                "systemMessage": {
                    "systemMessage": (
                        "SOFT_BUDGET_REACHED: Stop proactive discovery now. Write staging JSON, "
                        "run publish_agent_run, push to agent-data, and summarize."
                    )
                }
            }]
        })
    return _emit({})


def _handle_pre_tool_use(payload: dict[str, Any], cfg: dict[str, Any]) -> int:
    conv_id = str(payload.get("conversationId") or payload.get("session_id") or "default")
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = str(
        tool_call.get("name")
        or tool_call.get("toolName")
        or payload.get("tool_name")
        or ""
    ).strip()
    args = (
        tool_call.get("args")
        or tool_call.get("input")
        or payload.get("tool_input")
        or {}
    )
    if not isinstance(args, dict):
        args = {}

    state = _load_session_state(conv_id)
    state["tool_calls"] = int(state.get("tool_calls") or 0) + 1
    elapsed_min = (time.time() - float(state.get("started_at") or time.time())) / 60.0

    # 1. Strict exact-string allowlist for shell commands
    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        if not _is_allowed_command(cmd):
            return _emit({
                "decision": "deny",
                "reason": f"Command not on PositionSearch automation allowlist: {cmd[:120]}",
            })
        _save_session_state(conv_id, state)
        return _emit({"decision": "allow"})

    # 2. Strict canonical-path allowlist for file writes/edits
    if tool_name in WRITE_TOOL_NAMES:
        raw_path = _extract_path_arg(args)
        if not raw_path:
            return _emit({"decision": "deny", "reason": "Write tool missing target path."})
        real_target = Path(os.path.realpath(raw_path))
        if real_target.parent != WORKTREE_STATE_DIR or real_target.name not in ALLOWED_STAGING_FILES:
            return _emit({
                "decision": "deny",
                "reason": f"Writes restricted to .state_worktree/state staging files (blocked: {raw_path}).",
            })
        _save_session_state(conv_id, state)
        return _emit({"decision": "allow"})

    # 3. Secret-safe read guard
    if tool_name in READ_TOOL_NAMES:
        raw_path = _extract_path_arg(args)
        if raw_path:
            real_target = os.path.realpath(raw_path)
            path_parts = Path(real_target).parts
            if (
                real_target.startswith("/proc/")
                or any(p in SENSITIVE_EXACT_PARTS or p.startswith(SENSITIVE_PREFIXES) for p in path_parts)
            ):
                return _emit({"decision": "deny", "reason": f"Access to sensitive path blocked: {raw_path}"})
            repo_real = os.path.realpath(str(REPO_ROOT))
            if not (real_target == repo_real or real_target.startswith(repo_real + os.sep)):
                return _emit({"decision": "deny", "reason": f"Read outside repository blocked: {raw_path}"})
        _save_session_state(conv_id, state)
        return _emit({"decision": "allow"})

    # 4. Budget gate on web search & subagent exploration
    if tool_name in EXPLORATION_TOOL_NAMES:
        max_searches = int(cfg.get("max_broken_portal_searches", 4)) + int(cfg.get("max_proactive_searches", 10))
        soft_min = float(cfg.get("soft_max_wall_minutes", 8))
        search_calls = int(state.get("search_calls") or 0)
        if elapsed_min >= soft_min or search_calls >= max_searches:
            return _emit({
                "decision": "deny",
                "reason": (
                    "SOFT_BUDGET_REACHED: Stop proactive discovery now. Write staging JSON, "
                    "run python3 -m scraper.publish_agent_run --state-dir .state_worktree, "
                    "and run python3 scripts/sync_state.py push."
                ),
            })
        state["search_calls"] = search_calls + 1
        _save_session_state(conv_id, state)
        return _emit({"decision": "allow"})

    _save_session_state(conv_id, state)
    return _emit({"decision": "allow"})


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            return _emit({"decision": "deny", "reason": "Hook received non-object payload; failing closed."})
        cfg = _load_budget_cfg()
        event = str(payload.get("hookEventName") or payload.get("hook_event_name") or "PreToolUse")
        if event == "PreInvocation":
            return _handle_pre_invocation(payload, cfg)
        return _handle_pre_tool_use(payload, cfg)
    except Exception as exc:
        return _emit({"decision": "deny", "reason": f"Hook internal error ({type(exc).__name__}); failing closed."})


if __name__ == "__main__":
    raise SystemExit(main())
