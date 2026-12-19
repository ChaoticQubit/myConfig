# worker-stale-base

## Rule

A worker commits only on a branch that contains the release branch. A worktree
under `<repo>/.claude/worktrees/` is cut from the repo default branch (`main`),
while the work lives on the release branch checked out in the main checkout. A
commit made on that stale base surfaces only at merge.

## The two occurrences

Twice a worker launched with `isolation: worktree` built and committed on a
branch cut from `main` instead of the release branch (in testos,
`feat/run-workspace`). Both times it showed up at merge. Every brief then
carried a manual `git checkout -B <branch> <release>` check.

## Why text was not enough

The check lives in the brief, so it depends on the planner remembering to write
it and the worker remembering to run it first. The worktree is created by the
harness before the worker reads a word, so only a gate on the commit itself
cannot be skipped.

## The guard

`agents/hooks/stale_base_guard.py`, a PreToolUse hook on `Bash` registered in
`agents/settings.json` right after `trunk_guard.py`. On `git commit` (also with
`git -C <dir>` and `git -c k=v`) it applies only to a linked worktree under
`<main worktree>/.claude/worktrees/`. The release branch is the branch checked
out in the main worktree; detached, a trunk name or the worktree's own branch
skips the check. The worktree is stale when `git merge-base HEAD <release>` is
an ancestor of trunk (`main`, else `master`, else `trunk`): no commit of the
release branch is in it. It exits 2 and names `git checkout -B <branch>
<release>`. Any git error exits 0, and the myConfig repo is exempt.

## How to verify

From the repo root:

    cd agents/hooks && python3 -c "import hooks_test as t; t.test_stale_base_guard()"

`test_stale_base_guard` builds a repo with `main` and `feat/rel`, and worktrees
cut from `main` (blocked), from `feat/rel` (allowed) and from an older release
commit (allowed). Move the hook aside and the blocked rows go red.
