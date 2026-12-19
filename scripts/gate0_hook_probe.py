#!/usr/bin/env python3
"""Gate-0 PreToolUse hook probe (Python stdlib only).

Logs ONLY safe structural metadata (keys, tool name, arg names — never arg values)
to /tmp/gate0_hook_events.jsonl so we can verify whether workspace .agents/hooks.json
executes inside Antigravity Hosted Remote Agents and capture the exact stdin schema.
Always exits 0 without denying any tool call.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

LOG_PATH = Path("/tmp/gate0_hook_events.jsonl")


def _extract_summary(payload: object) -> dict[str, object]:
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if not isinstance(payload, dict):
        return {"ts": now, "cwd": os.getcwd(), "non_dict_type": type(payload).__name__}

    conv_key = None
    conv_prefix = None
    for key in ("conversationId", "session_id", "conversation_id", "sessionId"):
        if key in payload:
            conv_key = key
            val = payload.get(key)
            conv_prefix = str(val)[:8] if val is not None else None
            break

    tool_name = None
    tool_name_path = None
    arg_keys: list[str] = []

    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        for tk in ("name", "toolName", "tool_name"):
            if tk in tool_call:
                tool_name = str(tool_call[tk])
                tool_name_path = f"toolCall.{tk}"
                break
        args = tool_call.get("args") or tool_call.get("input") or tool_call.get("arguments")
        if isinstance(args, dict):
            arg_keys = sorted(str(k) for k in args.keys())
    else:
        for tk in ("tool_name", "toolName", "name"):
            if tk in payload:
                tool_name = str(payload[tk])
                tool_name_path = tk
                break
        args = payload.get("tool_input") or payload.get("args") or payload.get("input")
        if isinstance(args, dict):
            arg_keys = sorted(str(k) for k in args.keys())

    return {
        "ts": now,
        "hook_cwd": os.getcwd(),
        "agent_cwd": payload.get("cwd"),
        "top_keys": sorted(str(k) for k in payload.keys()),
        "hook_event": payload.get("hookEventName") or payload.get("hook_event_name") or payload.get("event"),
        "model_name": payload.get("modelName"),
        "invocation_num": payload.get("invocationNum"),
        "conv_key": conv_key,
        "conv_prefix": conv_prefix,
        "tool_name_path": tool_name_path,
        "tool_name": tool_name,
        "arg_keys": arg_keys,
    }


def report() -> int:
    if not LOG_PATH.is_file():
        print("HOOK_PROBE_STATUS: NOT_FIRED (no /tmp/gate0_hook_events.jsonl found)")
        return 0
    lines = [ln for ln in LOG_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"HOOK_PROBE_STATUS: FIRED ({len(lines)} event(s))")
    for idx, line in enumerate(lines[:20], start=1):
        print(f"  [{idx}] {line}")
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--report":
        return report()

    try:
        raw = sys.stdin.read()
        if not raw.strip():
            entry: dict[str, object] = {
                "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "cwd": os.getcwd(),
                "empty_stdin": True,
            }
        else:
            try:
                parsed = json.loads(raw)
                entry = _extract_summary(parsed)
            except json.JSONDecodeError as exc:
                entry = {
                    "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "cwd": os.getcwd(),
                    "json_error": str(exc),
                    "raw_len": len(raw),
                }
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        # Never block tool calls during Gate-0 probing
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
