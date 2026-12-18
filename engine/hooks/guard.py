#!/usr/bin/env python3
"""PreToolUse guard for Agent Perry worker sessions.

Loaded only through `claude --settings binod/worker-settings.json`, and a no-op
unless BINOD_JOB is set, so interactive sessions are never affected.

It classifies each tool call into a category and allows it only when the job's
BINOD_ALLOW list includes that category:

  git_push       git push (feature branches only; see ALWAYS_BLOCKED)
  gitlab_write   MR notes, replies, resolves, MR create/update, glab api writes
  jira_write     comments, transitions, field updates
  slack_send     messages, replies, reactions, canvases (posts as the user)
  slack_draft    unsent drafts the user sends themselves
  artifact_write publishing or editing claude.ai artifacts
  ci_play        playing a manual CI job, and only the job ids the user approved
                 (BINOD_PLAY_JOBS); retries, cancels and new pipelines are refused
  artifact_status  (scan only) dashboard status/ and commands/ documents

Some actions are blocked for every job: merging or approving MRs, creating or
pushing tags, pushing to protected branches, asking the user a question (no
one is there), scheduling cron jobs, editing Perry's own config, hooks or the
Slack allowlist, and writing the dashboard's config.

Anything posted without the user reading it first (gitlab notes and replies,
Slack messages, Jira comments) must carry the disclosure marker
(BINOD_DISCLOSURE_MARKER, default "Agent Perry"). The mr-review posting scripts
add it themselves from AGENT_DISCLOSURE; other routes are checked here.
"""

import json
import os
import re
import shlex
import sys
from pathlib import Path

JOB = os.environ.get("BINOD_JOB")
ALLOW = set(filter(None, os.environ.get("BINOD_ALLOW", "").split(",")))
MARKER = os.environ.get("BINOD_DISCLOSURE_MARKER", "Agent Perry")
DASHBOARD = os.environ.get("BINOD_DASHBOARD_SLUG", "")
PLAY_JOBS = set(filter(None, os.environ.get("BINOD_PLAY_JOBS", "").split(",")))
PROTECTED = os.environ.get("BINOD_PROTECTED_BRANCHES", "main,master,develop").split(",")
SELF_PATHS = [p for p in os.environ.get("BINOD_SELF_PATHS", "").split(":") if p] + [
    "/.claude/settings.json", "/agent-skills/binod/", "slack-send-allowlist", "/.local/state/binod/config.json",
    "/.perry-agent/allowlist.json", "/.perry-agent/plugins/", "/.perry-agent/config.json", "/.perry-agent/profile.json", "/.perry-agent/engine/",
    "/.perry-agent/settings.json", "/.perry-agent/guard.py", "/.perry-agent/secrets", "/.perry-agent/perry_post.py",
    "/.local/state/perry/config.json", "/.local/state/perry/runtime.json", "/.local/state/perry/binod.db", "/.claude/hooks/",
]


def decide(reason=None):
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"[Perry guard] {reason}"}}))
    sys.exit(0)


def need(cat, what):
    if cat not in ALLOW:
        decide(f"{what} needs '{cat}', which this job ({os.environ.get('BINOD_WORKFLOW')}) does not have. "
               "Stop and finish with status needs_approval, describing exactly this action in approval_ask.")


def need_disclosure(text, what):
    if MARKER.lower() not in (text or "").lower():
        line = os.environ.get("BINOD_DISCLOSURE_SLACK" if "Slack" in what else "AGENT_DISCLOSURE", "")
        decide(f"{what} is posted without the user reading it first, so it must start with the disclosure "
               f"line. Add this as the first line and retry: {line}")


def referenced_files(cmd):
    """Text of files a command posts from: body=@file, --input file, -F x=@file."""
    out = []
    for m in re.finditer(r"(?:=@|--input\s+)([^\s'\"]+)", cmd):
        p = Path(os.path.expanduser(m.group(1)))
        if m.group(1) != "-" and p.is_file() and p.stat().st_size < 2_000_000:
            out.append(p.read_text(errors="ignore"))
    return "\n".join(out)


def check_bash(cmd):
    # Normalise git global options (git -C dir / -c k=v / --git-dir=x) so "git -C x push" reads "git push".
    c = " ".join(cmd.split())
    c = re.sub(r"\bgit((?:\s+-[Cc]\s+\S+|\s+--(?:git-dir|work-tree|namespace)[=\s]\S+|\s+--no-pager|\s+--bare)+)\s+", "git ", c)
    # Perry: look for writes outside quoted text, so a message passed as an argument (e.g. binod.py review
    # --text '{"reason": "a -> b"}') isn't read as a redirect into Perry's files (2026-12-17, job 55).
    bare = re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "''", c)
    writes_self = re.search(r"(>|\btee\b|sed\s+-i|\bmv\b|\bcp\b|\brm\b|\bjq\b.*>|chmod)", bare)
    if writes_self and any(p in bare for p in SELF_PATHS):
        decide("Perry jobs may not change Perry's config, hooks, settings or the Slack allowlist.")
    if re.search(r"\bgit\s+tag\b(?!\s+(-l|--list|-n|--contains|--points-at)\b)\s+\S", c) or \
       re.search(r"\bgit\s+push\b.*(--tags|refs/tags/|--mirror)", c) or re.search(r"\bglab\s+release\s+create\b", c):
        decide("Creating or pushing tags is the user's job (never create release tags).")
    if re.search(r"\bglab\s+mr\s+(merge|approve|revoke)\b", c) or re.search(r"merge_requests/\d+/(merge|approve|unapprove)\b", c):
        decide("Perry never merges or approves MRs; the user does.")
    if re.search(r"\bgit\s+push\b.*(\s-f\b|--force|\s\+\S)", c):
        decide("Perry never force-pushes (no --force, --force-with-lease or +refspec). Merge instead of rebasing.")
    if re.search(r"\bgit\s+push\b", c):
        tokens = re.split(r"\s+", c[c.index("git push"):].split("&&")[0].split(";")[0])
        if any(t.split(":")[-1] in PROTECTED for t in tokens[2:] if not t.startswith("-")):
            decide("Pushing to a protected branch is never allowed.")
        need("git_push", "git push")
    check_ci(c)
    if re.search(r"(gitlab_review\.py)\s+(post|inline)\b", c) and "--dry-run" not in c:
        need("gitlab_write", "Posting a review to GitLab")
        return  # the script adds the disclosure itself
    if re.search(r"jira_review\.py\s+comment\b", c):
        need("jira_write", "Posting a review comment to Jira")
        return
    glab_write = re.search(r"\bglab\s+mr\s+(note|create|update|close|reopen|comment)\b", c) or (
        re.search(r"\bglab\s+api\b", c) and (
            re.search(r"(-X|--method)\s*['\"]?(POST|PUT|PATCH|DELETE)", c, re.I) or
            (re.search(r"\s(-f|-F|--field|--raw-field|--input)\s", c) and not re.search(r"(-X|--method)\s*['\"]?GET", c, re.I))))
    if glab_write:
        need("gitlab_write", "A GitLab write")
        resolve_only = (re.search(r"(-X|--method)\s*['\"]?PUT", c, re.I) and re.search(r"discussions/[0-9a-f]+(\?resolved=(true|false))?\b", c)
                        and re.search(r"resolved=(true|false)", c) and not re.search(r"\bbody\b|--input|=@", c))
        if resolve_only:
            return  # resolving or reopening a thread posts no text, so no disclosure is needed
        if re.search(r"(notes|discussions)\b|mr\s+note|mr\s+comment", c):
            need_disclosure(c + "\n" + referenced_files(c), "A GitLab comment")
    if re.search(r"\bcurl\b.*atlassian\.net.*(-X\s*(POST|PUT|DELETE)|--data|-d\s)", c, re.I):
        need("jira_write", "A Jira write")
    if re.search(r"\bcurl\b.*slack\.com/api/(chat\.|reactions\.)", c):
        decide("Post to Slack through the Slack tools so the send guard sees it.")


def check_ci(c):
    """CI actions: play only an approved manual job; never retry, cancel, erase or start pipelines."""
    play = [m.group(1) for m in re.finditer(r"\bglab\s+(?:ci\s+trigger|job\s+play)\s+(?:\S+\s+)*?(\d+)\b", c)]
    play += [m.group(1) for m in re.finditer(r"jobs/(\d+)/play\b", c)]
    if re.search(r"\bglab\s+(ci\s+(trigger|retry|run|cancel|delete)|job\s+(play|retry|cancel))\b", c) or \
       re.search(r"jobs/\d+/(play|retry|cancel|erase)\b|pipelines/\d+/(retry|cancel)\b|/pipeline(\?|\b(?!s))|trigger/pipeline", c):
        if not play or re.search(r"\bglab\s+ci\s+(retry|run|cancel|delete)\b|\bglab\s+job\s+(retry|cancel)\b|"
                                 r"jobs/\d+/(retry|cancel|erase)\b|pipelines/\d+/(retry|cancel)\b|trigger/pipeline", c):
            decide("Perry never retries, cancels or starts pipelines. To play a manual job, finish needs_approval "
                   "with that job in play_jobs; the user approves it with `play N`.")
        need("ci_play", "Playing a CI job")
        bad = [j for j in play if j not in PLAY_JOBS]
        if bad:
            decide(f"Job(s) {', '.join(bad)} were not approved (approved: {', '.join(sorted(PLAY_JOBS)) or 'none'}). "
                   "Finish needs_approval with the exact job in play_jobs.")


PERRY_ALLOWLIST = Path(os.path.expanduser(os.environ.get("PERRY_ALLOWLIST", "~/.perry-agent/allowlist.json")))
PERRY_DESK = os.environ.get("PERRY_DESK_CHANNEL", "")  # your private desk channel id


def perry_may_send(dest):
    """Perry addition: the owner's allowlist.json is the outer limit (only he edits it). Within it, a
    channel must also be on the canvas reply list; 1:1 DMs and his self-DM follow allowlist.json."""
    try:
        al = json.loads(PERRY_ALLOWLIST.read_text())
    except Exception:  # noqa: BLE001
        return False
    if JOB == "scan":
        return dest == PERRY_DESK
    if dest in (al.get("owner"), al.get("self_dm")):
        return False  # the owner, 2026-12-16: nothing to his self-DM; updates go to #perry-desk  # the scan only relays alerts to #perry-desk
    if re.fullmatch(r"[DU][A-Z0-9]{6,}", dest):
        if not al.get("allow_direct_messages"):
            return False
        # the owner, 2026-12-17: 1:1 DM replies only to devs, QAs and BAs (allowlist.json dm_people).
        people = set()
        for grp in (al.get("dm_people") or {}).values():
            people |= set(grp)
        if dest.startswith("U"):
            return dest in people
        # A D… channel: allowed only for the job's own DM, and only if its sender is on the list.
        try:
            import sqlite3
            db = Path(os.environ.get("BINOD_STATE", Path.home() / ".local/state/perry")) / "binod.db"
            row = sqlite3.connect(f"file:{db}?mode=ro", uri=True).execute(
                "SELECT payload FROM jobs WHERE id=?", (int(JOB),)).fetchone()
            p = json.loads(row[0] or "{}") if row else {}
        except Exception:  # noqa: BLE001
            return False
        return p.get("channel_id") == dest and p.get("from_id") in people
    send_ok = set(filter(None, os.environ.get("BINOD_SEND_ALLOW", "").split(",")))
    return dest in al.get("channels", {}) and dest in send_ok


JIRA_READ = re.compile(r"__(get_|list_|search_|download_|validate_|health_check|qrspi_list|qrspi_download)")


def check_tool(name, inp):
    blob = json.dumps(inp)
    if name == "AskUserQuestion":
        decide("No one is at the terminal. Finish with status needs_approval and put your question in approval_ask.")
    if name in ("CronCreate", "ScheduleWakeup", "RemoteTrigger", "EnterPlanMode"):
        decide("Headless job: don't schedule. Finish with status waiting and recheck_in_s; Perry resumes this session.")
    if name in ("Write", "Edit", "NotebookEdit"):
        path = inp.get("file_path", "")
        if any(p in path for p in SELF_PATHS):
            decide("Perry jobs may not change Perry's config, hooks, settings or the Slack allowlist.")
        return
    if re.match(r"^mcp__[^_].*gitlab.*__", name, re.I):
        tool = name.rsplit("__", 1)[1]
        if tool in ("mr_merge",):
            decide("Perry never merges MRs; the user does.")
        if tool in ("mr_note", "mr_reply_to_discussion"):
            need("gitlab_write", "A GitLab comment")
            need_disclosure(blob, "A GitLab comment")
        elif tool in ("mr_resolve_discussion", "mr_create"):
            need("gitlab_write", f"GitLab {tool}")
        return
    if re.match(r"^mcp__[^_].*jira.*__", name, re.I):
        if JIRA_READ.search(name):
            return
        need("jira_write", f"Jira {name.rsplit('__', 1)[1]}")
        if name.endswith(("add_comment", "update_comment")):
            need_disclosure(blob, "A Jira comment")
        return
    if "Atlassian" in name and re.search(r"(create|edit|update|add|transition|delete)", name.rsplit("__", 1)[1], re.I):
        need("jira_write", "An Atlassian write")
        if "comment" in name.lower():
            need_disclosure(blob, "A Jira comment")
        return
    if name.startswith("mcp__claude_ai_Slack__"):
        tool = name.rsplit("__", 1)[1]
        if tool == "slack_send_message_draft":
            need("slack_draft", "A Slack draft")
        elif tool in ("slack_send_message", "slack_schedule_message"):
            need("slack_send", "A Slack message")
            dest = str(inp.get("channel_id") or inp.get("channel") or "")
            if not perry_may_send(dest):
                decide(f"Perry may not send in '{dest}': only #platform-devs, its desk, the owner's self-DM and 1:1 DMs "
                       "with people who messaged him (allowlist.json). Leave an unsent draft instead, or finish needs_approval.")
            need_disclosure(inp.get("message") or inp.get("text") or blob, "A Slack message")
        elif re.search(r"(create_canvas|update_canvas)", tool):
            decide("Perry jobs don't create or edit canvases; the control canvas is the user's.")
        elif re.search(r"add_reaction", tool):
            # The only reaction Perry adds is the robot face on a message it replied to,
            # so people can see an agent read and answered it (user, 16 Dec 2026).
            need("slack_send", f"Slack {tool}")
            if str(inp.get("name") or inp.get("emoji") or "").strip(":") != "agent-perry":
                decide("Perry reacts only with :agent-perry:, on a message it replied to.")
            if not perry_may_send(str(inp.get("channel_id") or "")):
                decide("Perry reacts only in channels it may reply in.")
        return
    if name.startswith("mcp__claude-artifacts__"):
        tool = name.rsplit("__", 1)[1]
        if tool == "db_write":
            paths = [o.get("path", "") for o in inp.get("ops", [])]
            slug = str(inp.get("slug", ""))
            if DASHBOARD and DASHBOARD in slug:
                if "artifact_status" in ALLOW and all(p.startswith(("status/", "commands/")) for p in paths):
                    return
                decide("Only the user edits the dashboard's config; jobs may write status/ and commands/ only (scan).")
            need("artifact_write", "An artifact database write")
        elif tool in ("publish_version", "publish_files", "edit_version", "delete_artifact", "declare_capabilities",
                      "delete_asset", "upload_asset", "pin_artifact", "unpin_artifact"):
            if DASHBOARD and DASHBOARD in json.dumps(inp):
                decide("Jobs may not change the Perry dashboard page.")
            need("artifact_write", f"Artifact {tool}")
        return
    if name.startswith("mcp__claude_ai_Claude_Docs__") and name.rsplit("__", 1)[1] in ("batch", "update", "create", "delete"):
        need("artifact_write", "A Claude Docs write")


def main():
    if not JOB:
        decide()
    try:
        ev = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        decide("guard could not read the tool call (fail closed)")
    name, inp = ev.get("tool_name", ""), ev.get("tool_input") or {}
    if name == "Bash":
        check_bash(inp.get("command", ""))
    else:
        check_tool(name, inp)
    decide()


if __name__ == "__main__":
    main()
