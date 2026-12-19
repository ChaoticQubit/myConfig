---
name: review-gate
description: >-
  The routed local reviews (Claude reviewer or CodeRabbit queue, security-audit, interrogate), severity map, findings
  flow, keeping tests current, and the daily full-suite rounds. Use after a change's
  tests pass and before its PR opens, and when running the release PR.
---
# Review gate

After the change's own tests pass, review the change's frozen base..head diff locally, before any PR. Which reviews run is decided by script, not by the agent.

1. **Route.** `python3 ~/myConfig/agents/workflow/review_route.py route --base <base> --head <head>` prints `reviewer` (`claude` or `coderabbit`), `interrogate`, `tier`, `files`, `product_files`, `reasons`. Rule: `coderabbit` when any path is high or critical, or `.claude/review-policy.json` itself changed, or there are product files and either more than 5 of them or more than 15 files; else `claude`. Product paths come from `.claude/review-policy.json` (`product`, `review_into`) as committed at the base; without it every path is product. `interrogate` is true for tier high or critical.
2. **Claude reviewer** (route `claude`). A fresh agent reads the diff and writes an evidence file whose last line is `behavior: preserved` or `behavior: changed`. "Preserved" means a simple change in non-critical code whose observable behavior stays the same. `changed` or no such line sends the change to CodeRabbit. Record with `review_record.py add --kind claude`.
3. **CodeRabbit** (route `coderabbit`). Only through the queue: `review_queue.py enqueue --priority release|recheck|new [--version V] --base <base> --head <head> --worktree <dir> --out <file>`, then the one runner `review_queue.py run`. It waits out rate limits, retries transient errors twice and records the result itself. `coderabbit_guard.py` blocks a direct `coderabbit review`. The CLI sign-in lives outside the agent sandbox, so the runner runs unsandboxed. Severity map: critical = critical, major = high, minor = medium, trivial and info = low.
4. **Security.** The `security-audit` skill in focused mode on the same diff, always. Record with `review_record.py add --kind security-audit`.
5. **Interrogate.** For tier high or critical, run `interrogate` too and record `--kind interrogate`.
6. **Record and check.** `review_record.py add --kind <kind> --base <base> --head <head> --evidence <file>` for each review (a CodeRabbit file must be `--agent` JSONL with a `complete` event and no `error` event). `review_record.py check --base <base> --head <head>` exits 0 only when every segment holds the kinds its route requires. `merge_guard.py` runs the same check and refuses a landing on a review branch otherwise.

Queue priority, for CodeRabbit and security-audit alike: next release, then re-checks of critical and high fixes, then new reviews; older version first, one runner per queue, no polling between jobs.

No other review: no DeepSec, no Codex Security, no `/code-review` track, no third reader. A Fable advisor consult is not a review.

## Findings

- Critical and high are fixed in the same build. After such a fix, only the review that raised it re-checks that fix, once.
- Medium and low go to the backlog for the next patch release; the change merges.
- Tool missing (CLI absent, rate limit, auth): report the gap to the owner. Never substitute another reviewer or call the change reviewed. The PR scorecard then reads high (skill `pr-gate`).
- A finding an attacker could use goes to a private draft security advisory, never a public issue (`advisory_guard.py` blocks the issue).
- Nothing is edited while a review runs. Record each review's ID or output file on the ticket and in the PR scorecard.

## Severity

- Critical: crash, data loss, security hole, the app does not start or sign in.
- High: a core flow broken.
- Medium: an edge case or slow.
- Low: cosmetic or flaky.

## Keep tests current

When a test fails, first check that the test still states the intended behavior. A stale test is fixed first, with priority in the fix build, so a red always points at the application.

## Daily full suite

Once a day, on the release PR (release branch into master), on GitHub-hosted runners only, never on the local Mac.

1. Round 1 runs the full suite. Each failing test is retried once; a pass on the retry is flaky and goes to the backlog.
2. The result is compared with the base. A test that also fails at the base is an old failure, goes to the backlog and never blocks.
3. Each new failure gets a severity. Critical and high are fixed through the ticket flow and pushed to the release PR; then only the failed tests and the fix's own tests rerun. Medium and low go to the backlog.
4. Round 2 is the final full suite before the tag. Two rounds at most: a critical or high still failing after round 2 goes to the owner to ship or hold.
