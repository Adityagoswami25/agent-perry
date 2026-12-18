#!/usr/bin/env python3
"""Perry's control dashboard as a Slack canvas: render config -> canvas Markdown,
and parse the canvas back -> config, deterministically and with validation.

The canvas is edited by hand, often on a phone, so the parser is forgiving
about spacing, case, yes/no/true/✅ spellings and Slack's id embeds
(`![](@U123)` / `![](#C123)`), and strict about values that matter
(workflow names, autonomy, permission categories). Any error keeps the last
good config and is reported line by line.

  python3 canvas.py render [config.json]   # print canvas markdown
  python3 canvas.py parse FILE.md          # print parsed config JSON + errors
"""

from __future__ import annotations

import json
import re
import sys

CATS = {"git_push", "gitlab_write", "jira_write", "slack_send", "slack_draft", "artifact_write", "ci_play"}
AUTONOMY = {"auto", "approve", "notify"}
MODELS = {"opus", "sonnet", "haiku", "fable"}
PURPOSES = {"review-requests", "questions", "all"}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
YES = {"yes", "y", "true", "on", "1", "✅", ":white_check_mark:", "x", "[x]"}
NO = {"no", "n", "false", "off", "0", "❌", ":x:", "", "[ ]", "-"}
ID_RE = re.compile(r"\b([UWCDG][A-Z0-9]{6,})\b")


# ───────── render ─────────

def _esc(c):
    t = str(c).replace("|", "/").replace("\n", " ").strip()
    # Canvas reads #, >, -, +, * and "1." as Markdown at the start of a cell.
    t = re.sub(r"^([#>+*-])", r"\\\1", t)
    return re.sub(r"^(\d+)\.", r"\1\\.", t)


def _row(cells):
    return "| " + " | ".join(_esc(c) for c in cells) + " |"


def _table(head, rows):
    out = [_row(head), "| " + " | ".join(["---"] * len(head)) + " |"]
    out += [_row(r) for r in rows] or [_row([""] * len(head))]
    return "\n".join(out)


def render(cfg: dict) -> str:
    wh = cfg.get("work_hours", {})
    days = ", ".join(DAYS[d - 1].capitalize() for d in wh.get("days", []))
    g, p = cfg.get("gitlab", {}), cfg.get("people", {})
    sl = cfg.get("slack_allowlist") or {}
    parts = [
        "::: {.callout}\nEdit the tables and lists below; Perry reads this canvas at every scan (5 min in work hours). "
        "Keep the headings and column order. Bad lines are reported in the agent desk and the last good settings stay "
        "in force. Pause, mode and approvals are commands in the channel: `pause`, `resume`, `mode live`, `approve 12`, `play 12`, `status`.\n:::",
        "# Schedule and limits",
        "\n".join(f"- {k}: {v}" for k, v in [
            ("Time zone", wh.get("tz", "UTC")), ("Work days", days), ("Work starts", wh.get("start", "09:00")),
            ("Work ends", wh.get("end", "19:00")), ("Scan every (min)", cfg.get("scan_interval_min", 5)),
            ("Scan off hours every (min)", cfg.get("scan_interval_off_hours_min", 30)),
            ("GitLab poll every (min)", cfg.get("gitlab_interval_min", 3)), ("Jobs at once", cfg.get("max_workers", 3)),
            ("Daily budget USD", cfg.get("daily_budget_usd", 250)),
            ("Jira projects", ", ".join(cfg.get("jira", {}).get("projects", []))),
            ("Jira mentions", "yes" if cfg.get("jira", {}).get("enabled", True) else "no")]),
        "# Watched channels",
        "Purpose: review-requests (MR review asks start a review), questions (likely-for-you messages get a draft), all.",
        _table(["Channel id", "Name", "Purpose"], [[c.get("id", ""), c.get("name", ""), c.get("purpose", "")]
                                                    for c in cfg.get("watch_channels", [])]),
        "# Perry may reply in",
        "The only channels or DMs where Perry may send a message itself (posts carry the 🤖 Agent Perry line). "
        "Everywhere else it leaves unsent drafts for you. Perry's alerts to the agent desk use the bot and are separate.",
        _table(["Id", "Name"], [[c.get("id", ""), c.get("name", "")] for c in cfg.get("binod_send", [])]),
        "# People",
        f"- Handle: {p.get('mode', 'allowlist')}",
        "Whose DMs (and @mentions outside watched channels) Perry investigates and drafts replies to. "
        "allowlist = only the people under Allow (empty = no DMs); everyone = everybody except Deny. "
        "Messages in watched channels are handled for anyone not under Deny.",
        "## Allow", _table(["Slack user id", "Name"], [[x.get("id", ""), x.get("name", "")] for x in p.get("allow", [])]),
        "## Deny", _table(["Slack user id", "Name"], [[x.get("id", ""), x.get("name", "")] for x in p.get("deny", [])]),
        "# GitLab",
        "\n".join([f"- Skip draft MRs: {'yes' if g.get('skip_drafts', True) else 'no'}",
                   f"- Projects allowed: {', '.join(g.get('projects_allow', [])) or 'all'}",
                   f"- Projects ignored: {', '.join(g.get('projects_deny', [])) or 'none'}",
                   f"- Authors ignored: {', '.join(g.get('authors_deny', [])) or 'none'}"]),
        "# Workflows",
        "Autonomy: auto (runs and acts), approve (prepares, waits for `approve N`), notify (only tells you). "
        "Permissions: git_push, gitlab_write, jira_write, slack_send, slack_draft, artifact_write, ci_play (play an approved manual job). Merging, approving, "
        "tags, prod and editing Perry are never allowed; unreviewed posts carry the 🤖 Agent Perry line.",
        _table(["Workflow", "Enabled", "Autonomy", "Model", "Timeout min", "Allowed", "On approval"],
               [[n, "yes" if w.get("enabled", True) else "no", w.get("autonomy", "notify"), w.get("model", "opus"),
                 w.get("timeout_min", 60), ", ".join(w.get("allow", [])), ", ".join(w.get("approve_allow", []))]
                for n, w in sorted(cfg.get("workflows", {}).items())]),
        "# Slack send allowlist",
        "Not used by Perry (it uses allowlist.json, which only the owner edits; other Claude sessions ask before every send). Leave these tables empty.",
        "## Always", _table(["Id", "Name", "Reason"], [[e.get("id", ""), e.get("name", ""), e.get("reason", "")] for e in sl.get("always", [])]),
        "## Drafts", _table(["Id", "Name", "Reason"], [[e.get("id", ""), e.get("name", ""), e.get("reason", "")] for e in sl.get("drafts", [])]),
    ]
    return "\n\n".join(parts) + "\n"


# ───────── parse ─────────

def _sections(md: str) -> dict:
    """{'schedule and limits': [lines], 'people': [...], 'people/allow': [...]}"""
    out, h1, key = {}, None, None
    for line in md.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*?)\s*$", line)
        if m:
            name = re.sub(r":[a-z0-9_+-]+:", "", m.group(2)).strip().lower()
            if len(m.group(1)) == 1:
                h1, key = name, name
            else:
                key = f"{h1}/{name}"
            out.setdefault(key, [])
            continue
        if key:
            out[key].append(line)
    return out


def _cell(s: str) -> str:
    s = s.strip()
    s = re.sub(r"!\[\]\([@#]([A-Z0-9]+)\)", r"\1", s)  # Slack embeds -> raw id
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)       # links -> text
    return s.strip("`* ").replace("\\", "")


def _table_rows(lines):
    rows = [ln for ln in lines if ln.strip().startswith("|")]
    out = []
    for ln in rows[1:]:  # skip header
        cells = [_cell(c) for c in ln.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) or not c for c in cells):
            continue
        out.append(cells)
    return out


def _kv(lines):
    out = {}
    for ln in lines:
        m = re.match(r"^\s*[-*•]\s*([^:]+):\s*(.*)$", ln)
        if m:
            out[m.group(1).strip().lower()] = _cell(m.group(2))
    return out


def _bool(v, where, errs):
    t = (v or "").strip().lower()
    if t in YES:
        return True
    if t in NO:
        return False
    errs.append(f"{where}: '{v}' is not yes/no")
    return None


def _int(v, where, errs, lo=1, hi=10_000):
    try:
        n = int(float(str(v).strip()))
        if lo <= n <= hi:
            return n
    except ValueError:
        pass
    errs.append(f"{where}: '{v}' should be a number between {lo} and {hi}")
    return None


def _list(v):
    t = (v or "").strip()
    if t.lower() in ("", "none", "all", "-"):
        return []
    return [x.strip() for x in re.split(r"[,\n]", t) if x.strip()]


def _cats(v, where, errs):
    vals = [x.lower() for x in _list(v)]
    bad = [x for x in vals if x not in CATS]
    if bad:
        errs.append(f"{where}: unknown permission {', '.join(bad)} (use {', '.join(sorted(CATS))})")
    return [x for x in vals if x in CATS]


def _hhmm(v, where, errs):
    if re.fullmatch(r"\d{2}:\d{2}", v or ""):
        return v
    errs.append(f"{where}: '{v}' should be HH:MM")
    return None


def _unwrap(md: str) -> str:
    """Undo a model copying the canvas as a JSON string literal (escaped newlines, stray quotes)."""
    if md.count("\n") < 3 and "\\n" in md:
        start, end = md.find('"'), md.rfind('"')
        if 0 <= start < end:
            try:
                return json.loads(md[start:end + 1])
            except ValueError:
                pass
        return md.replace("\\n", "\n").replace('\\"', '"')
    return md


def parse(md: str, known_workflows=None) -> tuple[dict, list[str]]:
    errs: list[str] = []
    md = _unwrap(md)
    S = _sections(md)
    need = ["schedule and limits", "watched channels", "perry may reply in", "people", "gitlab", "workflows", "slack send allowlist"]
    missing = [n for n in need if n not in S]
    if missing:
        return {}, [f"missing heading(s): {', '.join(missing)}"]
    cfg: dict = {}

    kv = _kv(S["schedule and limits"])
    days = []
    for d in _list(kv.get("work days", "")):
        rng = re.match(r"(\w{3})\w*\s*-\s*(\w{3})", d.lower())
        if rng and rng.group(1) in DAYS and rng.group(2) in DAYS:
            a, b = DAYS.index(rng.group(1)), DAYS.index(rng.group(2))
            days += list(range(a + 1, b + 2))
        elif d[:3].lower() in DAYS:
            days.append(DAYS.index(d[:3].lower()) + 1)
        else:
            errs.append(f"Work days: '{d}' is not a day")
    cfg["work_hours"] = {"tz": kv.get("time zone") or "UTC", "days": sorted(set(days)),
                         "start": _hhmm(kv.get("work starts"), "Work starts", errs),
                         "end": _hhmm(kv.get("work ends"), "Work ends", errs)}
    for key, label, lo, hi in [("scan_interval_min", "scan every (min)", 2, 120),
                               ("scan_interval_off_hours_min", "scan off hours every (min)", 5, 720),
                               ("gitlab_interval_min", "gitlab poll every (min)", 1, 120),
                               ("max_workers", "jobs at once", 1, 8), ("daily_budget_usd", "daily budget usd", 1, 100000)]:
        if label in kv:
            cfg[key] = _int(kv[label], label, errs, lo, hi)
    cfg["jira"] = {"projects": [x.upper() for x in _list(kv.get("jira projects", ""))],
                   "enabled": _bool(kv.get("jira mentions", "yes"), "Jira mentions", errs)}

    cfg["watch_channels"] = []
    for r in _table_rows(S["watched channels"]):
        r += [""] * 3
        if not any(r[:3]):
            continue
        cid = ID_RE.search(r[0])
        purpose = r[2].lower() or "review-requests"
        if not cid:
            errs.append(f"Watched channels: '{r[0]}' is not a channel id"); continue
        if purpose not in PURPOSES:
            errs.append(f"Watched channels {r[0]}: purpose '{r[2]}' (use {', '.join(sorted(PURPOSES))})"); continue
        cfg["watch_channels"].append({"id": cid.group(1), "name": r[1], "purpose": purpose})

    cfg["binod_send"] = []
    for r in _table_rows(S["perry may reply in"]):
        r += [""] * 2
        if not any(r[:2]):
            continue
        did = ID_RE.search(r[0])
        if not did:
            errs.append(f"Perry may reply in: '{r[0]}' is not a channel or DM id"); continue
        cfg["binod_send"].append({"id": did.group(1), "name": r[1]})

    pkv = _kv(S["people"])
    mode = (pkv.get("handle") or "allowlist").lower()
    if mode not in ("everyone", "allowlist"):
        errs.append(f"People handle: '{mode}' (use everyone or allowlist)"); mode = "everyone"
    people = {"mode": mode, "allow": [], "deny": []}
    for k in ("allow", "deny"):
        for r in _table_rows(S.get(f"people/{k}", [])):
            r += [""] * 2
            if not any(r[:2]):
                continue
            uid = ID_RE.search(r[0])
            if not uid:
                errs.append(f"People {k}: '{r[0]}' is not a Slack user id"); continue
            people[k].append({"id": uid.group(1), "name": r[1]})
    cfg["people"] = people

    gkv = _kv(S["gitlab"])
    cfg["gitlab"] = {"skip_drafts": _bool(gkv.get("skip draft mrs", "yes"), "Skip draft MRs", errs),
                     "projects_allow": _list(gkv.get("projects allowed", "")),
                     "projects_deny": _list(gkv.get("projects ignored", "")),
                     "authors_deny": _list(gkv.get("authors ignored", ""))}

    wfs = {}
    for r in _table_rows(S["workflows"]):
        r += [""] * 7
        name = r[0].strip().lower()
        if not name:
            continue
        if known_workflows and name not in known_workflows:
            errs.append(f"Workflows: unknown workflow '{name}'"); continue
        w = {"enabled": _bool(r[1], f"{name} enabled", errs), "autonomy": r[2].lower(), "model": r[3].lower(),
             "timeout_min": _int(r[4], f"{name} timeout", errs, 5, 600),
             "allow": _cats(r[5], f"{name} allowed", errs), "approve_allow": _cats(r[6], f"{name} on approval", errs)}
        if w["autonomy"] not in AUTONOMY:
            errs.append(f"{name}: autonomy '{r[2]}' (use auto, approve or notify)")
        if w["model"] not in MODELS:
            errs.append(f"{name}: model '{r[3]}' (use {', '.join(sorted(MODELS))})")
        wfs[name] = w
    cfg["workflows"] = wfs

    sl = {}
    for k in ("always", "drafts"):
        sl[k] = []
        for r in _table_rows(S.get(f"slack send allowlist/{k}", [])):
            r += [""] * 3
            if not any(r[:3]):
                continue
            did = ID_RE.search(r[0])
            if not did:
                errs.append(f"Slack {k}: '{r[0]}' is not a channel, DM or user id"); continue
            sl[k].append({"id": did.group(1), "name": r[1], "reason": r[2]})
    cfg["slack_allowlist"] = sl
    return cfg, errs


if __name__ == "__main__":
    if sys.argv[1] == "render":
        print(render(json.load(open(sys.argv[2])) if len(sys.argv) > 2 else {}))
    elif sys.argv[1] == "parse":
        c, e = parse(open(sys.argv[2]).read())
        print(json.dumps({"config": c, "errors": e}, indent=2, ensure_ascii=False))
