---
name: review-gate
description: >-
  The two local reviews (CodeRabbit CLI and security-audit), severity map, findings
  flow, keeping tests current, and the daily full-suite rounds. Use after a change's
  tests pass and before its PR opens, and when running the release PR.
---
# Review gate

After the change's own tests all pass, run exactly two reviews on the change's frozen base..head diff, both locally in the agent session and before any PR.

1. **CodeRabbit.** The CLI on the committed diff, in a worktree whose HEAD is the tip: `coderabbit review --agent --committed --base-commit <base> --dir <worktree>`. Never the GitHub app on a PR: the free plan reviews about one PR an hour, the CLI three to four. The CLI sign-in lives outside the agent sandbox, so it runs unsandboxed. One queue per account, run by the leader, since the hourly limit is shared. Severity map: critical = critical, major = high, minor = medium, trivial and info = low.
2. **Security.** The `security-audit` skill in focused mode on the same diff.

No other review: no DeepSec, no Codex Security, no `/code-review` track, no third reader. A Fable advisor consult is not a review.

## Findings

- Critical and high are fixed in the same build. After such a fix, only the review that raised it re-checks that fix, once.
- Medium and low go to the backlog for the next patch release; the change merges.
- Tool missing (CLI absent, rate limit, auth): report the gap to the owner. Never substitute another reviewer or call the change reviewed. The PR scorecard then reads high (skill `pr-gate`).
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
