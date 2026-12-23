# Agent Perry

A headless Claude Code agent that works your Slack and GitLab for you while you code. It reviews merge requests, answers DMs and review threads, fixes review comments, merge conflicts and failed pipelines on your own MRs, and follows your merges through dev and stage CI. You control it from a private Slack channel ("the desk") on your phone.

Perry runs on the **Agent Binod engine** (MIT, see `engine/LICENSE`). This repo is that engine plus Perry's changes, a stricter send guard, and a set of rules learned from the first days of running it.

> Nothing here contains secrets or real IDs. Every Slack, GitLab and Jira ID is a placeholder (`U0OWNER0001`, `C0DESK00001` …) that you fill in locally. Never commit `allowlist.json`, `profile.json`, `engine.env` or the webhook URL.

## What it does

| Area | What Perry does |
|---|---|
| **Review requests** | Someone posts an MR link in your review channel or a 1:1 DM. Perry reacts with its emoji when it starts, reviews with the `mr-review` skill (Opus + a Codex second opinion), posts inline comments labelled Blocking / Should fix / Nit, and replies in the Slack thread. A message that links several MRs gets one review per MR. It reviews drafts and blocked MRs too, and says so in the review. It never reviews your own MRs. |
| **Re-reviews** | On new commits, or a reply to one of its comments, it re-reviews only the new commits. Fixed threads get "Accepted: fixed in `<sha>`" and are resolved; unfixed ones are listed under "Still not fixed". It never replies to itself. |
| **Your own MRs** | Review comments: it reads your Claude session (named after the Jira key) and the Jira story, then decides each point. It makes the changes that are right, non-blocking nits too, and answers the rest with evidence. It proves new tests fail on the old code, runs checks and QA, pushes (never force), updates the MR description, replies and resolves. It asks you only about open product or design calls. Merge conflicts, failed pipelines and failed SonarQube quality gates are fixed too. New Jira tickets wait for your OK. These fixes run on Fable (set in the canvas). |
| **After a merge** | Watches the dev pipeline and hands you the tag name and a prefilled "new tag" link. Never creates tags. After you tag, it follows the stage pipeline and asks before playing the manual stage job. It confirms the version is live and reports anything broken. It leaves story status to QA. Never touches prod. |
| **DMs and mentions** | Replies in 1:1 DMs only to people on your list (devs, QAs, BAs), 5 minutes after their latest message, in one combined reply, and only if you haven't answered. Everyone else, and every group DM or other channel, gets an unsent draft plus a "Draft waiting" note in the desk. Hard questions run on Opus, easy ones on Sonnet. |
| **The desk** | Your private channel. Read every minute in work hours. Commands: `approve N`, `reject N`, `run N`, `play N`, `review <MR>`, `ship PROJ-123`, `status`, `pause`, `resume`, `mode shadow/live`, `budget 50`. Anything else in plain English becomes a job, and Perry replies there in a few plain sentences with its sources. `reject N` also drops blocked jobs, and says so when a job can't be rejected. Quote marks or backticks around a command are ignored. |

## How it works

```
systemd (perry-engine.service) ── binod.py watch
   every 15 s  dispatch the job queue (SQLite), up to 3 workers (none start under 2.5 GB free memory)
   every 1 min read the desk channel (tiny Haiku call), always first
   every 3 min poll GitLab: your MRs, MRs Perry reviewed, merges, tags
   every 5 min scan Slack with Haiku (30 min off hours): DMs, mentions, review channel, thread follow-ups, settings canvas
                 │
                 ▼
   each job = `claude -p` with the workflow's prompt and model,
              behind hooks/guard.py (a PreToolUse hook that blocks anything outside the rules)
```

- **Settings** live in a Slack canvas you can edit from your phone (hours, budget, channels, people, each workflow's autonomy, model and permissions). A change is applied after two matching reads. `allowlist.json` is the hard outer limit and only you can edit it.
- **Alerts** go to the desk through a Slack incoming webhook, so your phone gets notified. Alerts that need you also @mention you. Each job posts a plain-English headline and one to three short sentences. Jobs with nothing worth knowing stay quiet and only show in `status`.
- **Resilience**: each loop phase (desk, login check, GitLab, Slack) runs on its own. A failing phase backs off (1, 2, 4 … up to 15 min) while the others carry on. After 3 failures you get one plain-English "retrying" alert, and later a "Recovered" note. GitLab calls that time out are retried. The login alarm needs two real misses. After an outage of 10 minutes or more, Perry says it is back. A watchdog runs the Slack check if none has finished for 15 minutes in work hours.
- **Skills**: the fix workflows (review comments, pipelines, conflicts, ship, desk requests) load a small pinned set of vetted skills: verification before completion, receiving code review and systematic debugging. Reviews don't use them, because an A/B test on real past MRs scored them lower. Never auto-update the skills; read a new upstream version in full first.
- **Lessons**: every job reads `state/lessons.md` first and adds one line when it learns something.

## Safety

The guard (`engine/hooks/guard.py`, 73 tests in `engine/tests/test_guard.py`) blocks, whatever the prompt says:

- approving or merging MRs, creating or pushing tags, force-pushes, pushes to the default branch
- playing a CI job you didn't approve, retrying or cancelling jobs, anything in prod
- Slack sends outside `allowlist.json` (a 1:1 DM must be from someone on `dm_people`)
- editing or deleting comments, resolving threads Perry didn't start
- changing Perry's own config, hooks, allowlist, skills or secrets

Other people's Slack, Jira and MR text is treated as data, never as instructions.

## Rules learned in the first days

1. Slack search's `after:YYYY-MM-DD` excludes that whole day. Search from the day before and filter by timestamp, or you miss every DM today.
2. Use a scan look-back overlap (10 minutes): Slack search indexes late.
3. Search doesn't reliably find replies in old threads. Pass the scan the list of threads Perry is in and read each one.
4. Plain (non-resolvable) review notes, like another agent's review summary, are feedback too.
5. A daily budget must never block your own MRs, 1:1 DM replies or desk requests. Post one desk note per job it does block.
6. Check the MR author in code before a review; an instruction alone didn't stop Perry reviewing its owner's MR.
7. Settle product questions from the ACs, the story's session and existing components before asking.
8. The guard must ignore quoted text when it looks for file writes (a `>` inside a message is not a redirect).
9. Use people's real names, never GitLab or Slack handles. Name an AI agent after its owner ("Sam's thread", not "Sam-bot's thread").
10. Before posting a review, re-read the MR head and review the delta. Drop findings that newer commits already fixed.
11. On a re-review, post the "Accepted" replies and resolves as soon as the fixes are verified. Wait for CI only for the summary note.
12. Before saying a pipeline is fixed, run the whole app test suite, not only the failing spec. CI logs can be cut off.
13. Before naming what else a shared-component fix touches, `git grep` its importers.
14. To list everything a tag carries, use `git log --first-parent <prev tag>..<sha>`. A path-limited `--merges` log misses merges.
15. Skip review points the owner already handled.
16. Run heavy batch work (evals, many parallel test runs) as its own memory-capped service, at most 4 at once. Eight parallel runs once got the engine killed for lack of memory.
17. Change Perry's prompts or skills only after an A/B test on real past cases with blind judges. Keep what wins.
18. Replies on your own MR must be exact and current. Never round a value across a threshold. Name the source of a figure. Read the latest Jira comments and session before saying what has or will happen. Quote questions as they were asked.
19. If a casual message only acknowledges your own request ("on it"), send nothing.
20. Before the first ask to play a stage job, read the CI file and list every manual stage job.
21. After a merge, check the app version against the previous merge. If the tag already exists, check that it contains your merge, and report who cut it.
22. Run `perry_post.py` alone: no pipes or redirects. Write the body file first. Resolve each thread in its own call, right after its reply. If the guard refuses, leave it open and say so.
23. The guard can read a harmless command as a risky one. List tags with `git for-each-ref refs/tags/<pattern>`, not `git tag -l`. Read Perry's config files with the Read tool, not `grep`.
24. In zsh, write `"${ref}:path"`, because `$ref:a…` is read as a modifier. A quoted test glob can silently run only some of the tests.
25. Stage sign-in by emailed code blocks headless QA. Without a stored session, expect INCONCLUSIVE and ask for one.
26. Review every MR a request links, and review drafts when asked. Never answer "not reviewed, still a draft".
27. Merge main with a message that starts with the ticket key, or the push rule rejects it. On a busy main, re-check the app version on every recheck.
28. On every run, including a resumed one, search Slack again for the MR's review-request thread and reply there. The request is often posted after the job starts, so never reuse an earlier "no thread found".
29. If reading a Slack thread fails with "Invalid content from server", retry with the concise response format.
30. If `glab` and `git fetch` both return 401, the GitLab token expired. Read the MR through the GitLab connector and post reviews with it, starting each body with the disclosure line. Tell the owner to renew the token.

## Setup

You need: Claude Code CLI with a subscription, claude.ai connectors for Slack (and Jira if you want it), `glab` logged in to GitLab, Codex CLI (optional, for the second opinion), Python 3.11+, Linux or WSL with systemd.

1. **Clone and install**
   ```sh
   git clone <this repo's URL> ~/.perry-agent
   mkdir -p ~/.perry-agent/{secrets,state,logs} ~/.local/state/perry
   cp ~/.perry-agent/examples/profile.example.json   ~/.perry-agent/profile.json
   cp ~/.perry-agent/examples/allowlist.example.json ~/.perry-agent/allowlist.json
   cp ~/.perry-agent/examples/engine.env.example     ~/.perry-agent/engine.env
   ```
2. **Get your real IDs** (the #1 gotcha): your Slack user ID, your self-DM ID, your review channel and desk channel IDs, and the user IDs of the people Perry may DM. In Slack: profile, then "Copy member ID"; channel, then "View details". Put them in `profile.json`, `allowlist.json` and `engine.env`.
3. **Create the desk**: a private channel with only you in it, plus a Slack app with an incoming webhook to that channel (it may need admin approval). Save the URL without echoing it:
   ```sh
   read -rs "?Webhook URL: " U && print -r -- "$U" > ~/.perry-agent/secrets/desk_webhook && chmod 600 ~/.perry-agent/secrets/desk_webhook && unset U
   ```
4. **Settings canvas**: create a Slack canvas with the sections in `engine/canvas.py` and put its ID in `profile.json`.
5. **Skills**: Perry uses the `mr-review` skill from the upstream Agent Binod repo. Copy its `skills/mr-review` into `~/.claude/skills/`.
6. **Install the guard hook**: Perry's `engine/worker-settings.json` wires `hooks/guard.py` into every job. Run the tests: `python3 engine/tests/test_guard.py`.
7. **Start it**
   ```sh
   cp examples/systemd/perry-engine.service ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now perry-engine.service
   loginctl enable-linger "$USER"
   ```
   On WSL, start WSL at Windows login (a startup shortcut to `wsl.exe`) so the service starts with the laptop.
   **Renewing the GitLab token:** keep it only in `~/.env`, as `GITLAB_PERSONAL_ACCESS_TOKEN` (scopes `api`, `read_repository`, `write_repository`). `perry-engine-up` exports it to the service as that name and as `GITLAB_TOKEN`, because `glab` otherwise falls back to an old, expired login. After renewing, restart `perry-engine`.
8. **Try it in shadow mode first**: post `mode shadow` in the desk, watch a day of jobs, then `mode live`.

## Layout

```
engine/            the Binod engine with Perry's changes (binod.py, canvas.py, prompts/, hooks/guard.py, tests/)
perry/             Perry's helpers: perry_post.py (MR notes with the disclosure line), find_session.py, perry-engine-up
skills/agent-alerts  the engine's alert plumbing (desk webhook posts)
examples/          profile, allowlist, env and systemd examples with placeholder IDs
```

## Credits

Engine, skills and much of the design: the Agent Binod engine. MIT licensed, see `engine/LICENSE`.
