Pinned, reviewed copies. Never auto-update: read the new version in full before replacing any file.

| Skill | Source | Commit | Licence |
|---|---|---|---|
| verification-before-completion | github.com/obra/superpowers | 522986d (2026-12-11) | MIT |
| receiving-code-review | github.com/obra/superpowers | 522986d | MIT |
| systematic-debugging (SKILL.md + 3 guides; find-polluter.sh and the .ts example left out) | github.com/obra/superpowers | 522986d | MIT |
| find-bugs | github.com/getsentry/skills | c6bfe45 (2026-12-11) | Apache-2.0 |

Reviewed 2026-12-18. Considered and not adopted yet: trailofbits differential-review and fp-check (CC BY-SA; security-heavy, Perry's misses so far were not security), sentry code-review (overlaps mr-review), sentry skill-scanner (has a script; read it before use).

## A/B test, 2026-12-18 (blind-judged, 4 real cases, Opus, same prompts; A = without, B = with)
| Case | A | B | Result |
|---|---|---|---|
| Review a real MR (known misses) | 8 | 3 | B worse: reasoned the Back/Forward bug away |
| Review !1235 (control) | 10 | 11 | about a tie |
| Answering a reviewer (a real MR) | 14 | 14 | tie; B backed its pushback with code and a test |
| Fixing a failed pipeline (!1236) | 9 | 10 | B found and fixed a second failing suite hidden past the CI log limit; A's fix would still fail CI |
Cost: A $3.72, B $5.05 (+36%).
Decision: keep verification-before-completion, systematic-debugging and receiving-code-review for fix jobs. find-bugs removed from reviews (moved to plugins/retired/): no gain, one regression. One case each: re-test with more cases before widening.
