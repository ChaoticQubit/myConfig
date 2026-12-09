---
name: lessons
description: >-
  Turn a mistake made twice into a guard (script, lint or hook), a test that
  fails on the real mistake, and an index entry. Use when the same correction or
  review finding appears a second time, or when adding or retiring a lesson.
---
# Lessons

A mistake made twice is not written as another line in `AGENTS.md`. It becomes a guard and an index entry.

## Where

- Global: `~/myConfig/agents/lessons/` (also reachable as `~/.dotfiles/agents/lessons/`).
- Per repo: `docs/lessons/`.

Each has an `INDEX.md` and one `<id>.md` per lesson. The `lessons_index.py` SessionStart hook loads both indexes every session.

## Index row

`id | trigger | guard | test | status`, one row per line, capped at 50 rows per index.

- `guard`: path of the script, lint or hook, relative to the git root that holds the lessons folder. `-` when prose-only.
- `test`: a shell command that exits 0 when the guard still catches the real past mistake. `-` when prose-only.
- `status`: `guarded` or `prose-only`.

## Flow

1. On the second occurrence, run pstack `reflect` and apply `principle-encode-lessons-in-structure`.
2. Write the guard. Write the test that fails on the real past mistake. Watch it fail without the guard, pass with it.
3. Write `<id>.md`: the two occurrences, the rule, the guard, how to verify it.
4. Add the index row last.
5. A lesson that cannot be encoded is `prose-only`, carries an example of the failure in its file, and stays listed so it can be converted later.

At the cap, merge or retire entries; a retired entry is deleted, not marked.

## Why it is not skippable

`lessons_index.py` puts the index in every session. `lessons_check.py` fails the turn when a changed index has a guarded row whose guard path is missing or whose test fails. The guards are hooks, lints or scripts that run without the agent's choice.
