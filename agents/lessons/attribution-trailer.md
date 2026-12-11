# attribution-trailer

## Rule

No agent name or attribution reaches a commit, a PR title or body, a PR, issue
or review comment, or release notes. That covers a `Co-Authored-By:` trailer
naming claude, anthropic, codex, openai, cursor, copilot, gemini or devin, the
address `noreply@anthropic.com`, a `Generated with Claude` footer and the robot
emoji `Generated` line.

## Why text was not enough

The harness injects a per-session reminder that tells the agent to end commit
messages with `Co-Authored-By: Claude <noreply@anthropic.com>` and PR
descriptions with the robot emoji `Generated with [Claude Code]` footer. That
reminder arrives after `agents/AGENTS.md` and names the exact lines to add, so
the standing rule competes with a fresher, more specific instruction on every
turn. A rule that lives only in text loses that contest sooner or later, which
is what `principle-encode-lessons-in-structure` is for. The owner asked for the
deterministic guard rather than another line of prose.

## The guard

`agents/hooks/no_agent_attribution.py`, a PreToolUse hook on `Bash` registered
in `agents/settings.json` next to `trunk_guard.py`. It exits 2 with a reason
when a publishing command carries one of the banned forms. Publishing commands
are `git commit`, `git tag` with an annotation, `git notes`, the `gh` and
`gh-axi` `pr`, `issue` and `release` writes, and `gh api` with a field or input
flag, found at any token position so an env prefix or a wrapper does not hide
them. It reads the file named by `-F`, `--file`, `--body-file`, `--notes-file`,
`--message-file` or `--input`, resolving a relative path against a leading `cd`
or a `git -C` directory, and blocks when that file cannot be read. Heredoc
bodies are skipped when looking for publish sites and file flags, and bad
quoting falls back to a plain split instead of raising. Product text that names
Claude Code as a harness passes, because only the authorship forms match.

`agents/settings.json` also carries `"attribution": {"commit": "", "pr": ""}`
and `"includeCoAuthoredBy": false`, which stop the harness from composing the
lines in the first place. The hook stands behind them because an agent can
still type the lines by hand.

## What the guard does not see

Body text that reaches the command through a pipe or a redirect, such as
`cat f | gh pr comment -F -`, `--body "$(cat f)"` or `-F - < f`, is not read.
The harness also has a third attribution knob, a `Claude-Session` trailer and
PR-body link for web and Remote Control sessions, which is a separate setting.

## How to verify

From the repo root:

    cd agents/hooks && python3 -c "import hooks_test as t; t.test_no_agent_attribution()"

`test_no_agent_attribution` in `agents/hooks/hooks_test.py` holds the rows:
blocked forms each assert the reason on stderr, and the rows that must pass
include a PR body naming Codex and Claude Code as harnesses, a plain commit, a
clean body file, a trailer naming a human, and read-only greps for the banned
text. Move the hook aside and every row goes red.
