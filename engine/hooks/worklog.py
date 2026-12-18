#!/usr/bin/env python3
"""Work log for Agent Perry's weekly review.

Registered in the user's settings for UserPromptSubmit and PostToolUse(Skill).
Appends one JSON line per prompt you type and per skill that runs, to
$BINOD_STATE/worklog.jsonl (default ~/.local/state/binod). Local only; never
blocks, never prints. Jobs Perry runs itself are tagged with their job id.
"""

import datetime as dt
import json
import os
import sys
from pathlib import Path


def main():
    try:
        ev = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        return
    state = Path(os.environ.get("BINOD_STATE", Path.home() / ".local/state/binod"))
    state.mkdir(parents=True, exist_ok=True)
    rec = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "session": ev.get("session_id"), "cwd": ev.get("cwd"),
           "by": f"binod#{os.environ['BINOD_JOB']}" if os.environ.get("BINOD_JOB") else "user"}
    kind = ev.get("hook_event_name")
    if kind == "UserPromptSubmit":
        p = ev.get("prompt", "")
        if p.startswith("<") or not p.strip():
            return
        rec.update(type="prompt", text=p[:600])
    elif kind == "PostToolUse" and ev.get("tool_name") == "Skill":
        inp = ev.get("tool_input") or {}
        rec.update(type="skill", skill=inp.get("skill"), args=str(inp.get("args", ""))[:200])
    else:
        return
    with open(state / "worklog.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        pass
    sys.exit(0)
