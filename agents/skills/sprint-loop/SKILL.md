---
name: sprint-loop
description: >-
  Rules for running several agents in parallel: worktrees, slices, DONE routing,
  measuring, usage, parallel-agent verification. Use when a leader runs more than
  one worker or reviewer at once, or when planning a sprint.
---
# Sprint loop

One leader, parallel worker and reviewer agents. A short loop per change, landing in a daily dev release (skill `release-rules`).

**Cap.** At most 15 agents alive at once, workers, reviewers and subagents together, the leader not counted; `agent_cap.py` refuses the 16th. Count before every spawn. At 15, an idle or lowest-ranked agent writes a handoff (branch, base..tip, next step, open runs), stops its own jobs and is closed before a new one starts. Up to 4 agent panes per tab: split an existing tab before opening a new one.

**Tools** in `~/myConfig/agents/workflow/`: `dispatch.sh` (route DONE), `measure-day.sh` (numbers), `watch_events.py` (status events), `st.sh` (status line), `pr_score.py` (PR risk tier). Each needs `WORKFLOW_ROOT` set to the sprint folder; tests sit beside each tool.

1. **Slices.** Independent slices (no shared files or functions) spread across workers. A slice that needs another slice's unmerged code stays with that slice's worker, queued after it. Moving a commit, branch or finding between integration lines is the leader's call, logged with the reason.
2. **DONE.** A worker posts one DONE line: branch, base..tip, verdict word (VERIFIED, NOT VERIFIED, or INCONCLUSIVE = written, not run), the DONE file. No verdict word means not done. Format check on touched files before DONE.
3. **Route by rule.** For each DONE the leader routes its base..tip with `review_route.py` (CodeRabbit goes through `review_queue.py`, otherwise a fresh Claude reviewer), and a dispatcher hands the same base..tip to one free security-audit reviewer at once. The ticket's PR opens after every required review is recorded and the critical and high fixes (skill `pr-gate`). The leader alone handles critical and high findings, conflicts, questions, merges and owner asks. A new router runs dry against the ledger before it goes live.
4. **Tests per change.** Only the tests for that change run until all pass. The full suite runs only on the daily release PR (skill `review-gate`). No batch check per merge batch.
5. **Findings.** Critical and high are fixed in the same build and re-checked once by the review that raised them. Medium and low go to the backlog with branch, tip and findings file, for the next patch release; the branch merges.
6. **Effort by role.** The roles table in `AGENTS.md` sets model and effort. Each agent starts at its role's effort, so a usage limit stops part of the sprint, not all of it.
7. **Usage.** The real meter is `/usage`: read it twice, 10 minutes apart, for the rate, and size live sessions to it. Never trust a token estimate. Read the plan terms before relying on a second account.
8. **Measure each workflow change.** Name its number and baseline before it goes live (gate minutes, DONE-to-merge time, rounds, tokens and findings per merged branch, limit stops). Compare against a day of the same kind; one day is a sample of one. Keep or drop on the number.
9. **Guards over prose.** A rule broken twice goes through skill `lessons`.
10. **Not used:** a hosted merge queue (paid minutes, a reported silent revert; the local merge train does the job), a third review track of any kind, one build output directory shared across worktrees (stale binaries), a model router for now, a new spec layer on top of a short per-slice contract. Allowed: `pstack:poteto-agent`, `swarm` workers and the `Explore` reader as subagents, each in its own worktree where it edits.
11. **Rust projects:** trial cargo-nextest next to cargo test on one gate head; `cargo build --timings` before any build-speed change; `cargo-mutants --in-diff` on a change's own rows.

## Parallel agent work

- One agent per git worktree. Never several agents in one checkout. Disjoint file scopes assigned up front.
- Symlink the gitignored agent files and any code-graph cache into each worktree, or the agent is blind to every project rule.
- Ration shared resources (Docker stack, published port, scratch DB) to one named agent.
- Agents commit, never push, never open a PR.
- An idle notification is not a report. Read the transcript and verify claims against `git log` and `git diff`.
- Verify "nothing was removed" with a count at HEAD, never a count over a diff. A diff of added lines reports zero for the failure that actually happens: content deleted with nothing written in its place.
- Agents may commit and amend the tip. Reset, rebase or drop needs the owner's yes first. `git reflog` in the worktree recovers one that did not.
