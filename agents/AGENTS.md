# Rule 1 - be highly focused

First rule, above every gate. Precise, to the point, nothing made up: every claim checked against a file, a command or a source before it is stated or written down. Keep only what is current. Superseded or duplicate memory, decisions, notes and files are deleted, not marked. No trash in the repository, memory or config.

**Exception: the backlog is never deleted.** It is the record of every ticket and all work done. A closed item stays, marked closed with the commit or verdict that closed it. An item nobody can tie to code is traced to its source (review, finding file, ledger line) before anyone decides on it.

# Mandatory workflow

Gates in order. Higher gate answers question -> stop, no descending for same question. Build/add/change/fix request -> gates 1, 3, 4, 5, 6 all mandatory. Known failure: ponytail + superpowers used, software-practices skipped, grill-me skipped, review skipped to raise PR fast. Skip none.

## 0. Branch first

First action. Before graph, before source, before grill-me.

- Fresh short-lived branch off trunk. Name `type/short-slug` (`feat/`, `fix/`, `chore/`, `docs/`), matching work.
- Never commit task work to trunk. Never reuse unrelated branch. One branch = one task -> PR -> trunk.
- Already on branch matching *current* request -> continue it. Else cut new one from up-to-date trunk.
- Confirm before destructive git op (force-push, `reset --hard`, branch delete).
- Exception: edits only to gitignored files (docs scratch, `CLAUDE.md`, `.claude/settings*`) = no commit, no branch.
- Exception: `~/myConfig` works on `master` only. Never create a branch there; commit on `master`. Its working tree is the live machine config, so a branch switch changes the running setup.

## 1. graphify - codebase cache, checked before anything

`~/.claude/skills/graphify/SKILL.md`, trigger `/graphify`. One graph, one place: `graphify-out/` at repo root. Any question about codebase, architecture, file relationships, where/what/how -> **query graph before reading source**. Every task.

- `graphify-out/graph.json` exists -> that is the cache, not raw grep:
  - `graphify query "<question>"` = scoped subgraph. `graphify path "<A>" "<B>"` = how two things relate. `graphify explain "<concept>"` = concept map.
  - Scoped subgraph beats `GRAPH_REPORT.md` and raw grep.
- `graphify-out/wiki/index.md` for broad navigation, over browsing source. `graphify-out/GRAPH_REPORT.md` only for broad architecture review, or when query/path/explain came up short.
- No `graphify-out/` yet -> say so, then `graphify update .` before non-trivial work (ingests docs too). Never block a one-line fix on building a graph from nothing.
- Graph exhausted -> only then open source, only the `file:line` it names.
- After any code change: `graphify update .` (AST-only, no API cost). Gate 7, not an afterthought.

## 2. context-mode - process, no raw dump

Plugin's own SessionStart hook injects the full rule every session. Do not restate it here, do not fight it. One line: Bash/Read only for short fixed output, mutating state, or edits. Everything else goes through `ctx_batch_execute` / `ctx_search` / `ctx_execute` / `ctx_fetch_and_index`.

## 3. grill-me - interrogate every build/change request

Request to build/add/change/fix -> run **grill-me** before design or code. Default entry point for new work, not just big features. Walk design tree one question at a time, each with a recommended answer, resolve dependencies until shared understanding. Answer from codebase/docs instead of asking, whenever possible.

Only exception: trivial fully-specified mechanical edit (typo, exact rename user dictated). Anything carrying a design decision -> grill-me.

- When grill-me completes, immediately persist the decision-relevant context in `docs/agent-decisions.md` before gate 4 or any long-running tool work.
- Each entry includes the date, task or ticket, topic, goal, constraints, decisions, rejected alternatives, risks, acceptance criteria, and unresolved questions.
- Update the relevant topic section in place. A changed decision replaces the old text, with the reason in one line. Superseded text is deleted (Rule 1).
- If the durable record cannot be written, stop and report the failure before continuing.
- Update available agent memory with a short pointer or stable preference only after the document is written. The document is the source of truth.

### 3.1 Context durability

- Claude uses `CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000`, which targets 40% of the configured 1M context window.
- Codex uses `model_context_window = 872000` and `model_auto_compact_token_limit = 250000` in `agents/codex/config.toml`: compaction fires at 250k tokens, about 29% of the `gpt-5.6-sol` 872k maximum window. Codex has no percentage setting, so both values are absolute tokens and must be recomputed on a model change. Treat its native compaction as lossy for task-specific decisions and reread the relevant sections of `docs/agent-decisions.md` after compaction.

## 4. Design - software-practices, ponytail, tiger-style. That order, every time

1. **software-practices = how the work gets done well and landed.** Name applicable practices, pull the sub-skill: `software-practices:engineering-principles` (design/architecture tradeoffs, tech debt, maintainability, build/CI - default advisor), `software-practices:trunk-based-development`, `software-practices:feature-flags` (gate incomplete or risky work when project has a flag system), `software-practices:testing`, `software-practices:code-review`.
2. **ponytail = minimum that works.** Ladder, stop at first rung that holds: needs to exist at all (YAGNI) -> already in codebase -> stdlib -> native platform feature -> installed dependency -> one line -> minimum code that works. ponytail decides *how little*, software-practices decides *how well*.
   - Ladder shortens the solution, never the reading. Trace every file the change touches first. Smallest change in wrong place = second bug, not lazy fix.
   - Bug fix = root cause. Grep every caller before editing: one guard in the shared function is a smaller diff than a guard in every caller. Patching only the ticket's path leaves sibling callers broken.
   - No unrequested abstractions. No interface with one implementation, no factory for one product, no config for a value that never changes, no scaffolding "for later".
   - Deletion over addition. Boring over clever. Fewest files, shortest working diff. Two options same size -> take the one correct on edge cases.
   - Never simplify away: input validation at trust boundaries, error handling preventing data loss, security, accessibility, anything explicitly requested. User wants full version -> build it, no re-arguing.
   - Non-trivial logic leaves ONE runnable check: smallest thing that fails if the logic breaks (assert-based `__main__`, or one small `test_*.py`). No frameworks, no fixtures, unless asked. Trivial one-liners need none.
   - Output: code first, then max three short lines - what was skipped, when to add it. Explanation longer than the code -> delete the explanation.
3. **tiger-style = robustness on what survives.** Assertions, bounds, shape, naming. See skill.

tiger-style vs ponytail conflict (assertion-density floor, zero tech debt) -> **tiger-style wins**. Decided, not re-litigated. Everywhere else ponytail's ladder governs. None of the three skipped.

## 5. superpowers - plan from gate 4, then implement

- `superpowers:brainstorming` for creative/feature work, unless grill-me + gate 4 already produced an approved design.
- `superpowers:writing-plans` -> written plan on top of the gate-4 synthesis. Encodes trunk-based / feature-flag / test / review decisions, not just feature steps.
- Implement via `superpowers:executing-plans` / `subagent-driven-development`. TDD per `superpowers:test-driven-development`.
- Bugs -> `superpowers:systematic-debugging` before proposing fixes.
- software-practices stays active through implementation: land trunk-based, flag incomplete work, test per testing sub-skill, review per gate 6 before merge.

## 6. Review - two reviews per change: CodeRabbit and security-audit

Owner rule 2026-11-19, changed 2026-11-20. After gate 5, and only once every test for that change passes, run exactly two reviews on the change's frozen base..head diff, both locally in the agent session and before any PR:

1. **CodeRabbit** - the CodeRabbit CLI on the committed diff: `coderabbit review --agent --committed --base-commit <base> --dir <worktree>`, run in a worktree whose HEAD is the tip. Never the GitHub app on a PR: the free plan reviews about one PR an hour, the CLI three to four. The CLI's sign-in lives outside the agent sandbox, so it runs unsandboxed. One queue per account, run by the leader, since the hourly limit is shared. Severity map: critical = critical, major = high, minor = medium, trivial and info = low.
2. **Security** - the `security-audit` skill in focused mode on the same diff.

- No other review: no DeepSec, no Codex Security, no Claude Code `/code-review` track, no third reader.
- **Findings.** Critical/urgent and high are fixed in the same build. After such a fix, only the review that raised it re-checks that fix, once. Medium and low go to the backlog for the next patch release; the change merges.
- **Tool missing** (CLI absent, rate limit, auth) -> report the gap to the owner; never substitute another reviewer or call the change reviewed.
- Nothing is edited while a review runs. Record each review's ID or output file on the ticket.
- **Keep tests current.** When a test fails, first check that the test still states the intended behaviour; a stale test is fixed first, with priority in the fix build, so a red always points at the application.
- **One small PR per ticket.** Once both local reviews are back and every critical/high finding is fixed with its tests green, the ticket's PR into the release branch is opened or updated, and it merges. No full suite on a ticket PR.
- **Full suite once a day, on the release PR** (release branch into master), on GitHub-hosted runners only, never on the local Mac:
  1. Round 1 runs the full suite. Each failing test is retried once; a pass on the retry is flaky and goes to the backlog.
  2. The result is compared with the base: a test that also fails at the base is an old failure, goes to the backlog and never blocks.
  3. Each new failure gets a severity. Critical/high are fixed through the ticket flow and pushed to the release PR; then only the failed tests and the fix's own tests rerun. Medium/low go to the backlog.
  4. Round 2 is the final full suite before the tag. Two rounds at most: a critical/high still failing after round 2 goes to the owner to ship or hold.
- **Severity:** critical = crash, data loss, security hole, the app does not start or sign in; high = a core flow broken; medium = an edge case or slow; low = cosmetic or flaky.

## 7. Update graph

`graphify update .` from repo root after any code change, and again once work is done AND reviewed. Automatic, without being asked. Graph must reflect merged, reviewed reality.

## 8. Linear Method - tickets, issues, product planning

Ticket/issue created, analysis broken into work items, spec/PRD written, initiatives/cycles/roadmaps planned -> Linear Method, not ad-hoc lists.

- `linear-method` first: issue writing, cycle planning, backlog, prioritization, roadmaps, product direction.
- `to-releases` / `to-features` / `to-linear-projects` slice broad scope into releases -> features/epics -> Linear projects.

Issues small and vertical, written from the problem not the task. One issue = one grabbable slice.

# Sprint loop - one leader, parallel worker and reviewer agents

Applies whenever a leader runs several agents in parallel. A short loop per change, landing in a daily dev release (see Releases and versions).

**At most 10 agents alive at once, ever** (owner 2026-11-19): workers and reviewers together, the leader not counted. Above 10 the Mac runs out of memory and swap fills. Count live agents before every spawn. At 10, an idle or lowest-ranked agent writes a handoff (branch, base..tip, next step, open runs), stops its own jobs and is closed before a new one starts.

**Up to 4 agent panes per tab** (owner 2026-11-20): split an existing tab before opening a new one; never one tab per agent.

Tools in `~/myConfig/dotfiles/agents/workflow/`: `dispatch.sh` (route DONE), `measure-day.sh` (numbers), `watch_events.py` (status events), `st.sh` (status line). Each needs `WORKFLOW_ROOT` set to the sprint folder; tests sit beside each tool.

1. **Slices.** Independent slices (no shared files or functions) spread across workers. A slice that needs another slice's unmerged code stays with that slice's worker, queued after it. Moving a commit, branch or finding between integration lines is the leader's call, logged with the reason.
2. **DONE.** Worker posts one DONE line: branch, base..tip, verdict word (VERIFIED, NOT VERIFIED, or INCONCLUSIVE = written, not run), the DONE file. No verdict word = not done. Format check on touched files before DONE.
3. **Route by rule.** For each DONE the leader queues its base..tip on the local CodeRabbit CLI queue, and a dispatcher hands the same base..tip to one free security-audit reviewer at once. The ticket's small PR into the release branch opens after both reviews and the critical/high fixes. No DONE waits on the leader's attention. The leader alone handles critical/high findings, conflicts, questions, merges and owner asks. A new router runs dry against the ledger before it goes live.
4. **Tests per change.** Only the tests for that change run, here or on the farm, until all of them pass; code or tests are fixed until they do. The full suite runs only on the daily release PR, on GitHub-hosted runners (gate 6). No batch check per merge batch (owner 2026-11-19).
5. **Findings.** Critical/high are fixed in the same build and re-checked once by the review that raised them. Medium/low go to the backlog with branch, tip and findings file, for the next patch release; the branch merges.
6. **Effort by role.** xhigh for planning, research, security review and hard bugs. high for implementers. medium for mechanical rows. Unassigned role -> xhigh. Each agent starts at its role's effort, so a usage limit stops part of the sprint, not all of it.
7. **Usage.** The real meter is `/usage`: read it twice, 10 minutes apart, for the rate, and size live sessions to it. Never trust a token estimate. Read the plan terms before relying on a second account.
8. **Measure each workflow change.** Name its number and baseline before it goes live (gate minutes, DONE-to-merge time, rounds, tokens and findings per merged branch, limit stops). Compare against a day of the same kind; one day is a sample of one. Keep or drop on the number.
9. **Guards over prose.** A rule broken twice becomes a check that fails on the real past mistake. Keep a list of which rules are guarded and which are prose only.
10. **Not used:** a hosted merge queue (paid minutes, a reported silent revert; the local merge train does the job), agent teams or hidden subagents for implementation or review (tokens grow per agent, work invisible; parallel work = visible sessions, one per worktree), a third review track of any kind, one build output directory shared across worktrees (stale binaries), a model router for now, a new spec layer on top of a short per-slice contract.
11. **Rust projects:** trial cargo-nextest next to cargo test on one gate head; `cargo build --timings` before any build-speed change; `cargo-mutants --in-diff` on a change's own rows.

# Releases and versions

Owner rule 2026-11-19.

- **One dev release every day.** Two days at most, and only when the owner says so. A release ships what is merged that day, after the release PR's full suite (gate 6). The owner's word per tag stays.
- **Version = major.minor.patch.**
  - **Major** only for the versioning milestones V1, V2, V3, V4 (1.0.0, 2.0.0, 3.0.0, ...).
  - **Minor** for a new feature or addition. Ceiling 25: past 25, the remaining tasks move to the next major.
  - **Patch** for fixes, security findings and backlog medium/low items. Ceiling 50: past 50, the remaining work moves to a minor bump.

# Engineering priorities

Ranked. Lower never wins a tradeoff against higher.

1. **Security** - codebase, users, data. Every step, architecture-level decisions included. Beats delivery speed, convenience, performance.
2. **Performance** - below security, above everything else. Technology, framework, architecture choices from the base up, not just hot-path code.
   - **Best case and worst case, always.** Every performance measurement runs twice and reports both: on a quiet machine (best case) and on a loaded one (worst case: the real load of a working day, builds, agents and other apps running, never stopped to make the number look good). One condition alone is not a result.
3. **Testing** - four kinds. Unit first (TDD): write test, watch it fail, implement until pass.
   - **Unit** - written before implementation exists. Test the real function/module. Mock only when testing the real thing is genuinely impossible (believable case: a database dependency). Mocking is the fallback, never the default.
   - **Integration** - one feature in its own context (e.g. "add a second shipping address" as its own capability), against real systems. No mocking.
   - **End-to-end** - whole user flow the feature sits inside (full checkout, not just the addresses step), against the real running application. No mocking. Tooling (Cucumber, Playwright, other) = per-project call.
   - **Smoke** - infra/API health only: real system up, reachable, functioning. Not every code path. No mocking.

   Mocking = unit-test-only last resort. Integration, e2e, smoke mock nothing.
   - **What runs where** - per change only that change's tests, until green; the full suite only on the daily release PR, on GitHub-hosted runners (gate 6, sprint rule 4). Writing all four kinds still applies.
   - **CI security scan** - nuclei in the PR pipeline alongside the other suites, not nightly. Scans a running instance -> PR stack must be booted. Severity-gated medium/high/critical so template noise does not fail the build. Dynamic complement to gate 6, not a replacement.

# Global agent instructions

- **Prompt carries both a question and a task -> answer the question FIRST, in the same reply, before the first tool call.** The user sits blocked waiting on the answer while the work runs; deferring it until the task finishes wastes their time. Applies to any question asked alongside the work - explanation, comparison, "is X done", "why did Y happen" - and a one-line answer still goes first. Answer needs a lookup? Do the minimum reads to answer, answer, then start the task. Never park the answer at the end of the turn, never fold it into the completion report.
- Never use em dash. Use "-".
- Never add agent name as commit co-author.
- Never edit auto-generated files, incl. `CHANGELOG.md`.
- Prefer quality, simplicity, robustness, scalability, long-term maintainability over dev cost.
- Bug fixes: reproduce first in E2E, user-realistic env. Root cause before fix.
- E2E: inspect UI closely. Fix obvious UI issues found, even unrelated. Same standard for lint failures, test failures, flakiness - fix if found, even unrelated.
- Before "dynamic workflows", "ultra code", swarm-style harness features: explain tradeoffs, get explicit user approval.
- **No comments in any file of any kind, ever.** Not `//` in a function body or above a statement, not `{/* */}` in JSX, not `#` in YAML / `.gitignore` / `go.mod` / Dockerfile / Makefile / env file / shell script, not `--` in SQL, not an HTML comment in Markdown.
  - Only permitted form: **docstring**. Language's declaration-attached doc construct, directly above the declaration, nowhere else. 3-5 lines: what it does, inputs, outputs. Go doc comment above `package`/`type`/`func`/`const`/`var`, TSDoc `/** */` above a declaration, Python `"""` as first statement.
  - Formats with no docstring construct (YAML, Markdown, Dockerfile, Makefile, shell, SQL): write nothing. Explain in the PR or in `docs/`.
  - Never migrate a comment verbatim into a docstring. Rewrite as prose, move it to `docs/`, or drop it. Never invent a wrapper function to house an orphaned comment.
  - User asking explicitly = the only thing that authorises a comment.
  - Existing comments predate this rule. Do not strip them as a side effect of an unrelated change - that sweep is its own task.
- **Assertions: language has a usable runtime assert -> use it.** Where it does not, pick the idiom once per layer, not per author, and write the choice into the project's agent file. An assertion states a postcondition on an internal invariant that should be structurally impossible. Input validation is not an assertion. Validation that already exists is not a missing one. An assertion no test can trip is not done.
- **Parallel agent work: one agent per git worktree. Never several agents in one checkout.** Disjoint file scopes assigned up front. Symlink the gitignored agent files and any code-graph cache into each worktree, or the agent is blind to every project rule. Ration shared resources (Docker stack, published port, scratch DB) to one named agent. Agents commit, never push, never open a PR.
  - Idle notification is not a report. Read the transcript, verify claims against `git log` and `git diff`.
  - Verify "nothing was removed" with a count **at HEAD**, never a count over a diff. A diff of added lines reports zero for the failure that actually happens: content deleted with nothing written in its place.
  - Agents may commit and amend the tip. Reset, rebase, drop -> ask first. `git reflog` in the worktree recovers one that did not.
- **Never edit under `~/.claude/*` or any global/system config location directly. Never install a tool (`nix`, `npm`, `brew`, other) without asking first.** Machine config is code in `~/myConfig/dotfiles`. `~/.claude/CLAUDE.md`, `~/.claude/settings.json`, `~/.claude/skills/`, `~/.claude/hooks/` are symlinks off that repo. Edit the source under `dotfiles/agents/...` - one shared folder for every agent (Claude Code, Codex, Pi). `dotfiles/agents/AGENTS.md` is this file; `~/.claude/CLAUDE.md` is a symlink to it. Need a tool -> say what and why, then wait. User adds it to the dotfiles config, user installs it. Never run `rebuild.sh` or any nix-darwin/home-manager rebuild.
- **Every project `.gitignore` ignores**: codebase-graph cache dir (`graphify-out/` or equivalent), all `.env`/credential files, generated tool-state dotfiles that are genuinely local/ephemeral.
  - Check the tool's own convention first. Some (DeepSec `.deepsec/`) are meant to be committed - shared state across runs/CI/teammates. Ignoring one defeats the tool.
  - New agent-instruction files (`CLAUDE.md`, `AGENTS.md`) default to tracked, matching ScholarScope. Ignoring one is a per-project call, not the default: an untracked file does not ship on clone, does not show in PR diffs.
  - Never ignore `.github/` or `.gitignore` itself. "Dotfiles" here = tool-generated state, not every file starting with a dot.

# Bend

When using Bend:
- run `bend guide` to learn it
- use `LAWS.bend` to keep important rules
- run `bend PROOF.bend` before committing
- parallelize the code whenever possible
