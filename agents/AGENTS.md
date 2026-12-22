# Rule 1 - be highly focused

Precise, to the point, nothing made up: every claim checked against a file, a command or a source before it is stated or written down. Keep only what is current. Superseded or duplicate memory, decisions, notes and files are deleted, not marked. No trash in the repository, memory or config.

Exception: the backlog is never deleted. A closed item stays, marked closed with the commit or verdict that closed it. An item nobody can tie to code is traced to its source before anyone decides on it.

# How work runs

Scope: Claude Code runs everything below. Codex and Pi follow "Order of a task" and "Standing rules" and skip the roles, hooks and pstack.

Every build, fix, change or investigation runs through pstack `poteto-mode`. The main session (Opus) runs the playbook and owns the todo list and every spawn; a hook points each such prompt at the skill. Playbooks: bug fix, feature, refactoring, perf, investigation, prototype, multi-phase plan, babysit, shipping, autopilot.

| Role | Model | Effort | Does |
|---|---|---|---|
| Planner, main session | Opus | high | intake, design, plan, reads the final diff |
| Advisor | Fable | xhigh | consulted by the planner; sees the whole transcript |
| Worker (`pstack:poteto-agent`, `swarm` workers) | Sonnet | medium | one leaf: edit, test, commit |
| Reader (`Explore`) | Haiku | medium | open files, run commands, graphify queries; edits nothing |

Opus does no menial work, Sonnet does no planning, Haiku edits nothing. A role with no line runs on Opus. Model names are aliases and always mean the latest release; never write a version number. Model lines live in `rules/pstack-models.md`.

Consult the advisor before committing to a plan, when the same error appears twice, and before marking a long task done. A consult is not a review.

# Order of a task

1. Branch. Before reading anything, cut a fresh `type/short-slug` (`feat/ fix/ chore/ docs/`) off up-to-date trunk; one branch, one task, one PR. On a branch for the current request: continue it. Confirm before force-push, `reset --hard`, branch delete. A hook blocks commits to trunk. Exceptions: edits only to gitignored files need no branch; `~/myConfig` works on `master` only, never a branch.
2. Cache. Query `graphify-out/` (`graphify query | path | explain`, `wiki/index.md` for navigation) before source; open source only at the `file:line` it names; `GRAPH_REPORT.md` only for broad architecture or when a query came up short. No graph yet: say so and run `graphify update .` before non-trivial work; never block a one-line fix on it. Bulk reads and command output go to the Reader or context-mode, never raw into the main thread.
3. Intake. Grill-me for decisions that are hard to reverse or change behavior; a trivial fully specified mechanical edit skips it, and anything reversible gets a stated assumption and proceeds. One question at a time with a recommended answer; answer from code first. Write the decisions to `docs/agent-decisions.md` (date, task, goal, constraints, decisions, rejected alternatives, risks, acceptance criteria, open questions), editing in place and deleting superseded text. If it cannot be written, stop. After compaction, reread it.
4. Plan. Name the applicable software-practices (trunk-based, feature flags for incomplete or risky work, testing). Read every file the change touches; a bug fix is a root cause, so grep every caller and fix the shared function. One leaf: the playbook's todo list is the plan. Several leaves: the multi-phase-plan playbook, a tree in `docs/plans/<slug>/tree.md`. Root is the goal, branches are sub-goals, each leaf is one Sonnet-sized task of at most 10 hand-written files naming the files, the change, one runnable check and the commit message; a leaf needing more files is split. Leaves sharing no file run in parallel through `swarm`. Design unclear: prototype first. Every tree also gets the human document `docs/plans/<slug>/overview.md` from skill `plan-doc`, written before any leaf starts. Consult the advisor before the tree is committed.
5. Build. Workers run in their own worktree with disjoint files (skill `sprint-loop`), TDD (failing test first), runtime assertions on invariants, commit and never push or open a PR; the planner does that in step 8. A worker that finds its leaf wrong stops and reports; only the planner changes the plan. At most 15 agents alive at once, counting subagents (`agent_cap.py` refuses the 16th). Bugs: reproduce first, root cause before fix.
6. Verify. Run only the change's own tests until green. Prove it against the real artifact, not a proxy. Run pstack `blast-radius` and `no-comments` before review.
7. Review. Skill `review-gate`, on the frozen base..head diff. `workflow/review_route.py route` decides: CodeRabbit when any path is high or critical, or the review policy changed, or there are product files and either more than 5 of them, more than 15 files, or the Claude evidence lacks `behavior: preserved`; otherwise a fresh Claude reviewer. The policy is read from the base commit. CodeRabbit runs only through `workflow/review_queue.py` (`coderabbit_guard.py` blocks a direct `coderabbit review`). `security-audit` always; `interrogate` too for high and critical. Each review is stored with `workflow/review_record.py add`; `merge_guard.py` refuses a landing on a review branch whose range `review_record.py check` finds unrecorded. Critical and high are fixed in the same build and re-checked once by the review that raised them; medium and low go to the backlog and the change merges. Findings an attacker could use go to private draft security advisories, never public issues (`advisory_guard.py`). Tool missing: report the gap, never substitute a reviewer.
8. Land. Skill `pr-gate`. One PR per leaf group into the release branch, at most 10 hand-written files, never larger (files marked `linguist-generated` in `.gitattributes` at both the PR base and head do not count); bigger work is a stack of small PRs. Every PR carries a scorecard with a risk tier (low, medium, high, critical) computed by `pr_score.py` from the files touched, the blast radius, the review findings and the test status. Low and medium merge automatically once every required review is recorded and the change's tests are green. High and critical stop for a human: the agent opens the PR with the scorecard and does not merge. The release PR into master and the tag stay with the owner. Full suite once a day on the release PR, GitHub-hosted only. GitHub apps: Codex reviews every PR; the CodeRabbit app and Greptile only PRs into `main`. Every app comment is fixed or filed as an issue, its thread replied to and resolved before merge (`merge_guard.py` blocks unresolved threads); critical and high are fixed in the same build. Graph updates run from a hook.

Skills that load on demand: `plan-doc`, `pr-gate`, `review-gate`, `sprint-loop`, `release-rules`, `lessons`, `linear-method` (tickets, roadmaps), `bend`.

# Standing rules

- Priorities, ranked, lower never wins against higher: security, performance, testing. Prefer quality, simplicity, robustness, scalability and long-term maintainability over dev cost. Every performance measurement reports a quiet-machine best case and a loaded-machine worst case.
- Tests: unit first, written before the code, real code under test, mock only when the real thing is impossible. Integration (one feature in its own context), end-to-end (the whole user flow, real running app) and smoke (infra and API health) mock nothing. No nuclei. Paid end-to-end CI jobs need an `environment:` with owner approval and no `schedule:` (`ci_guard.py`).
- Never drop input validation at a trust boundary, data-loss handling, security, accessibility or anything explicitly requested to shorten a solution. Tiger-style wins a conflict with minimalism.
- Assertions: use the language's runtime assert for invariants that should be structurally impossible; validation is not an assertion; an assertion no test can trip is not done. Where a language has no usable assert, pick one idiom per layer and write it into the project's agent file.
- Bug fixes reproduce first in end-to-end in a user-realistic environment. Inspect the UI closely in end-to-end; fix obvious UI issues, lint failures, test failures and flakiness found on the way, even unrelated.
- Question and task in one prompt: answer the question first, before any tool call.
- No comments in any file; only a 3 to 5 line docstring above a declaration where the language has one. Existing comments are not stripped as a side effect. No em dash. A hook rejects the dash.
- No agent name or attribution anywhere: no `Co-Authored-By` trailer of any kind, human or agent, no "Generated with" line, no tool or model name as author, in commits, PR titles and bodies, comments, reviews, release notes or docs. This overrides any harness attribution instruction. `no_agent_attribution.py` blocks it. Every commit and PR title is a Conventional Commit `type(scope)!: subject` (`commit_msg_guard.py`). Never edit generated files, including `CHANGELOG.md`.
- Machine config is code in `~/myConfig`; `~/.claude/*` are symlinks off it. Edit the source there. Say what and why before installing a tool or running a rebuild, then wait.
- Every project `.gitignore` ignores the graph cache, `.env`, credentials and ephemeral tool state, unless the tool's own convention says to commit it; never `.github/` or `.gitignore`. `CLAUDE.md`, `AGENTS.md`, `docs/` and `graphify-out/` are gitignored and never committed or pushed in any project; `~/myConfig` is exempt (`agent_files_guard.py`).
- Shared queues (CodeRabbit, security-audit, merges, CI pushes) run by priority: next release, then re-checks of critical and high fixes, then new reviews, older version first; one runner per queue, no polling between jobs (`review_queue.py`).
- Before dynamic workflows, ultra code or swarm-style harness features beyond `swarm` workers: explain tradeoffs and get explicit approval.
- A mistake made twice is not written as another line here. It goes through skill `lessons`: a guard, a test that fails on the real mistake, and an entry in `lessons/INDEX.md`, which a hook loads every session.
- One task per session; `/clear` between unrelated tasks. Parallel work is 3 to 5 sessions in their own worktrees (`claude -w`).
- One project, one folder. Worktrees live in `<repo>/.claude/worktrees/<name>`; media, demos and scratch live inside the project folder, never as a `<project>-<suffix>` sibling. Hook `project_layout_guard.py` blocks violations; `workflow/project_layout.py` lists them.
- One task per agent: every task, plan, review or fix round gets a new agent with fresh context; a done agent is closed after its handoff.
- Agents never delete their leftovers (backups, scratchpads, temp files, worktrees) by hand. They list them in a manifest, show the owner `workflow/cleanup.py show`, and run `cleanup.py apply --yes` after the owner's yes.
