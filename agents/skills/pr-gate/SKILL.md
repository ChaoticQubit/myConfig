---
name: pr-gate
description: >-
  PR size cap, risk scorecard, tier rules and merge policy. Use when opening,
  scoring or merging a pull request, and when slicing a plan into leaves.
---
# PR gate

One PR per leaf group, into the release branch. At most 10 hand-written files, never larger: a PR over the cap is split before it is scored, and bigger work is a stack of small PRs each reviewable on its own by a human.

A file marked `linguist-generated` in `.gitattributes` at both the PR base and the PR head does not count against the cap, because regenerating it is not review work. Both trees must carry the mark, so a PR cannot exempt its own files by adding one: a mark added in a PR counts from the next PR on, after that PR is reviewed and merged. A marked file the PR deletes stays exempt, because the generator's drift check guards removals. The tier is still computed over every path, so a generated `permissions.rs` keeps its PR critical. The mark is read from the committed trees with `git check-attr --source <sha>`, run in an empty git directory that borrows the repo's objects, so only a committed `.gitattributes` counts: a mark in the working tree, in `.git/info/attributes`, in `core.attributesFile` or in the home or system attributes file never lifts the cap, and patterns match case-sensitively. Only a set or `true` value counts; any other value counts as hand-written. `merge_guard.py` counts a renamed or copied file as hand-written whatever its mark, because gh reports only its new path; `pr_score.py` is given paths alone, so count a rename by hand when you score one.

Gather the file list with `gh pr view --json files,changedFiles`: gh lists at most 100 files, so compare `changedFiles` with the listed count and score from a full list when they differ. `merge_guard.py` refuses the merge when they differ, because a truncated list hides both files and tier.

## Tier

The tier is the highest tier any input produces, not a sum. Compute it with `python3 ~/.dotfiles/agents/workflow/pr_score.py < facts.json`. Facts: `files` (list of paths), `base` and `head` (the PR base and head shas, in full hex), `repo` (any path inside the repo, default the working directory) and the booleans `tests_green`, `tests_cover_change`, `blast_outside`, `shared_state`, `destructive_migration`, `review_tool_missing`, `touches_money` (price, cost, spend, budget, billing or money limits: floor high), `unresolved_critical_high`, `behavior_neutral_proven`. Output: `tier`, `blocked`, `auto_merge`, `reasons`, `files` (the total), `hand_files`, `generated_files`.

Leave `base` or `head` out and every file counts as hand-written, which is the stricter reading. Give both whenever the PR touches a generated file: `base` is `gh pr view --json baseRefOid` and `head` is `headRefOid`, and both commits must be fetched locally.

| Input | low | medium | high | critical |
|---|---|---|---|---|
| Paths touched | docs, tests only, renames or dead-code removal proven behavior-neutral | behavior change inside one module with its tests | public API or contract, schema, dependency add or upgrade, CI or workflow files, build rules (a makefile at any depth, `*.mk`, `.gitattributes`), a code generator whose output CI drift-checks or a guard that enforces the check (`crates/sdk/capgen/`, `scripts/quality/caps.mjs`, `scripts/quality/capgen-coverage.mjs`), shared-state or concurrency code | auth, secrets, crypto, payments, destructive data migration, production deploy config, permission or sandbox settings |
| Blast radius | no consumers outside the diff | | consumers outside the diff move the tier up one step, capped at critical | |
| Review findings | none unresolved | medium and low go to the backlog, tier unchanged | a review tool missing: high | unresolved critical or high: blocked, fixed first |
| Tests | the change's tests green | | no test covers the change: high | any red: blocked |

Run pstack `blast-radius` before scoring and set `blast_outside` from its result. The path patterns live in `pr_score.py`; when a real PR is mis-scored, the miss goes through skill `lessons` and the patterns change.

## Scorecard

The PR body ends with this block, one field per line. `merge_guard.py` reads it.

```
## Scorecard
Risk: medium
Files: 7 (7 hand-written)
Blast radius: none outside the diff
CodeRabbit: <run id>
security-audit: <run id>
Tests: green
```

`Files` gives the total and, in brackets, the count the cap applies to. Label the PR `risk:<tier>`. For autonomous runs, attach the pstack `show-me-your-work` decision log.

## Merge policy

- Low and medium: the planner merges after every required review is recorded, the change's tests are green and no critical or high finding is unresolved.
- High and critical: the planner opens the PR with the scorecard and stops. A human reviews and merges.
- The release PR into master and the tag stay with the owner.
- PR titles are Conventional Commits `type(scope)!: subject` (`commit_msg_guard.py`).
- GitHub apps: Codex reviews every PR; the CodeRabbit app and Greptile only PRs into `main` (templates in `review-gate/templates/`). Every app comment is fixed or filed as an issue, and its thread is replied to and resolved before merge; critical and high are fixed in the same build.
- `merge_guard.py` also requires `review_record.py check` to pass for the range before a landing on a `review_into` branch, and blocks the merge while any review thread is unresolved.
- `merge_guard.py` blocks `gh pr merge` unless the scorecard allows it. It runs locally and does not stop a merge made outside the agent.
