#!/usr/bin/env python3
"""Per-run wall-clock & search-batch budget tracker for Cloud Automations (100% Python stdlib)."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BUDGET_CONFIG_PATH = REPO_ROOT / "config" / "agent_budget.json"
DEFAULT_STATE_PATH = Path("/tmp/positionsearch_run_budget.json")


def _load_config() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "soft_max_wall_minutes": 8,
        "hard_max_wall_minutes": 12,
        "max_broken_portal_searches": 4,
        "max_proactive_search_turns": 2,
        "max_proactive_searches": 10,
    }
    if BUDGET_CONFIG_PATH.is_file():
        try:
            loaded = json.loads(BUDGET_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defaults.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return defaults


def _load_state(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("started_at"):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "started_at": time.time(),
        "broken_portal_searches": 0,
        "proactive_turns": 0,
        "proactive_searches": 0,
    }


def _save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def compute_status(state: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    elapsed_s = max(0.0, time.time() - float(state.get("started_at") or time.time()))
    elapsed_min = round(elapsed_s / 60.0, 2)

    soft_min = float(cfg.get("soft_max_wall_minutes", 8))
    hard_min = float(cfg.get("hard_max_wall_minutes", 12))
    max_p_turns = int(cfg.get("max_proactive_search_turns", 2))
    max_p_searches = int(cfg.get("max_proactive_searches", 10))
    max_b_searches = int(cfg.get("max_broken_portal_searches", 4))

    p_turns = int(state.get("proactive_turns") or 0)
    p_searches = int(state.get("proactive_searches") or 0)
    b_searches = int(state.get("broken_portal_searches") or 0)

    rem_p_turns = max(0, max_p_turns - p_turns)
    rem_p_searches = max(0, max_p_searches - p_searches)
    rem_b_searches = max(0, max_b_searches - b_searches)

    if elapsed_min >= hard_min:
        directive = "STOP_NOW"
        reason = f"Hard wall-clock limit reached ({elapsed_min:.1f}m >= {hard_min:.1f}m)."
    elif elapsed_min >= soft_min or rem_p_turns <= 0 or rem_p_searches <= 0:
        directive = "STOP_PROACTIVE"
        reason = (
            f"Proactive budget exhausted (elapsed={elapsed_min:.1f}m/{soft_min:.1f}m, "
            f"proactive_turns={p_turns}/{max_p_turns}, proactive_searches={p_searches}/{max_p_searches}). "
            "Proceed immediately to publish_agent_run and sync_state push."
        )
    else:
        directive = "CONTINUE"
        reason = (
            f"Surplus budget available: {rem_p_turns} proactive turn(s), "
            f"{rem_p_searches} proactive search(es), {max(0.0, soft_min - elapsed_min):.1f}m left."
        )

    return {
        "directive": directive,
        "reason": reason,
        "elapsed_seconds": int(round(elapsed_s)),
        "elapsed_minutes": elapsed_min,
        "broken_portal_searches_remaining": rem_b_searches,
        "proactive_turns_remaining": rem_p_turns,
        "proactive_searches_remaining": rem_p_searches,
        "total_web_searches_used": b_searches + p_searches,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or update PositionSearch agent run budget.")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--init", action="store_true", help="Reset budget timer for a new run.")
    parser.add_argument("--record-broken-searches", type=int, default=0)
    parser.add_argument("--record-proactive-turn", type=int, default=0, help="Number of searches issued in a proactive turn.")
    args = parser.parse_args(argv)

    cfg = _load_config()
    if args.init:
        state = {
            "started_at": time.time(),
            "broken_portal_searches": 0,
            "proactive_turns": 0,
            "proactive_searches": 0,
        }
        _save_state(args.state_file, state)
    else:
        state = _load_state(args.state_file)
        changed = False
        if args.record_broken_searches > 0:
            state["broken_portal_searches"] = int(state.get("broken_portal_searches") or 0) + args.record_broken_searches
            changed = True
        if args.record_proactive_turn > 0:
            state["proactive_turns"] = int(state.get("proactive_turns") or 0) + 1
            state["proactive_searches"] = int(state.get("proactive_searches") or 0) + args.record_proactive_turn
            changed = True
        if changed or not args.state_file.is_file():
            _save_state(args.state_file, state)

    print(json.dumps(compute_status(state, cfg), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
