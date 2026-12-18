#!/usr/bin/env python3
"""Post Perry's GitLab MR comments safely (no shell quoting, disclaimer always added).

  perry_post.py inline <iid> <path> <line> <body_file> [--old]   inline thread on a diff line
  perry_post.py note   <iid> <body_file>                         general MR note (summary)
  perry_post.py reply  <iid> <discussion_id> <body_file>         reply in an existing thread
  perry_post.py resolve <iid> <discussion_id>                    resolve a thread Perry started,
                                                                 only after Perry replied "Accepted:" in it

<line> is the new-file line (use --old for a removed line). The body file holds only the
comment itself; the Perry icon + disclaimer line is prepended here. Prints JSON with the
result, including "inline": true only when GitLab made a real DiffNote.
"""
import os, json, pathlib, subprocess, sys

HOME = pathlib.Path(__file__).resolve().parent
REPO = pathlib.Path(os.path.expanduser(os.environ.get("PERRY_REPO", "~/dev/repos/your-monorepo")))
PROJECT = os.environ.get("PERRY_GITLAB_PROJECT", "")  # numeric GitLab project id
DISCLAIMER = ("_Sent by Agent Perry, the owner’s AI assistant. This message has not been personally "
              "reviewed by the owner, who may step in to clarify or respond as needed._")


def header():
    icon = (HOME / "gitlab-icon.md").read_text().strip() if (HOME / "gitlab-icon.md").exists() else "🤖"
    return f"{icon} {DISCLAIMER}"


def body_from(path):
    text = pathlib.Path(path).expanduser().read_text().strip()
    if "Sent by Agent Perry" in text.splitlines()[0] if text else False:
        text = "\n".join(text.splitlines()[1:]).strip()  # drop a disclaimer the caller added
    if not text:
        sys.exit("empty body")
    return f"{header()}\n\n{text}"


def api(method, path, payload=None):
    args = ["glab", "api", "--method", method, path]
    if payload is not None:
        args += ["-H", "Content-Type: application/json", "--input", "-"]
    p = subprocess.run(args, cwd=REPO, input=json.dumps(payload) if payload else None,
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        print(json.dumps({"ok": False, "error": (p.stderr or p.stdout).strip()[:500]}))
        sys.exit(1)
    return json.loads(p.stdout or "{}")


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    kind, iid = argv[0], argv[1]
    if not iid.isdigit():
        sys.exit("iid must be a number")
    base = f"projects/{PROJECT}/merge_requests/{iid}"
    if kind == "inline" and len(argv) >= 5:
        path, line, body_file = argv[2], int(argv[3]), argv[4]
        refs = api("GET", base)["diff_refs"]
        pos = {"position_type": "text", "base_sha": refs["base_sha"], "start_sha": refs["start_sha"],
               "head_sha": refs["head_sha"], "old_path": path, "new_path": path}
        pos["old_line" if "--old" in argv else "new_line"] = line
        r = api("POST", f"{base}/discussions", {"body": body_from(body_file), "position": pos})
        note = (r.get("notes") or [{}])[0]
        print(json.dumps({"ok": True, "discussion_id": r.get("id"), "note_id": note.get("id"),
                          "type": note.get("type"), "inline": note.get("type") == "DiffNote"}))
    elif kind == "note" and len(argv) >= 3:
        r = api("POST", f"{base}/notes", {"body": body_from(argv[2])})
        print(json.dumps({"ok": True, "note_id": r.get("id")}))
    elif kind == "reply" and len(argv) >= 4:
        r = api("POST", f"{base}/discussions/{argv[2]}/notes", {"body": body_from(argv[3])})
        print(json.dumps({"ok": True, "note_id": r.get("id")}))
    elif kind == "resolve" and len(argv) >= 3:
        d = api("GET", f"{base}/discussions/{argv[2]}")
        notes = d.get("notes") or []
        mine = lambda n: n.get("author", {}).get("username") == os.environ.get("PERRY_GITLAB_USER", "") and "Sent by Agent Perry" in n.get("body", "")
        if not notes or not mine(notes[0]):
            print(json.dumps({"ok": False, "error": "refused: Perry did not start this thread"})); sys.exit(1)
        if not any(mine(n) and "**Accepted:**" in n.get("body", "") for n in notes[1:]):
            print(json.dumps({"ok": False, "error": "refused: post an 'Accepted:' reply in the thread first"})); sys.exit(1)
        r = api("PUT", f"{base}/discussions/{argv[2]}?resolved=true")
        print(json.dumps({"ok": True, "resolved": (r.get("notes") or [{}])[0].get("resolved")}))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
