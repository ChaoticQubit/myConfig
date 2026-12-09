"""PreToolUse Bash hook: allow `gh pr merge` only for a truthfully scored low or medium PR.

Input: hook JSON on stdin (cwd, tool_input.command). Reads the PR body,
files and labels through gh. Requires a Scorecard with Risk low or medium that
is not below the tier the changed paths imply (recomputed with pr_score),
at most 10 files, CodeRabbit and security-audit run IDs, Tests green, and a
matching risk label. Exit 2 with the reason on stderr otherwise.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "workflow"))
import pr_score

MERGE = re.compile(r"\bgh(?:-axi)?\s+pr\s+merge\b((?:\s+\S+)*)")


def pr_ref(args):
    """Return the first non-flag token after `pr merge`, or None for the current branch."""
    for token in args.split():
        if not token.startswith("-"):
            return token
    return None


def field(body, name):
    """Return the value after `name:` on its own line of the scorecard, or None."""
    m = re.search(rf"^{re.escape(name)}:\s*(\S.*)$", body, re.M)
    return m.group(1).strip() if m else None


def refusal(info):
    """Return the reason a PR may not be merged by the agent, or None when it may."""
    body = info.get("body", "")
    declared = (field(body, "Risk") or "").split()[:1]
    tier = declared[0] if declared else None
    if tier not in pr_score.TIERS:
        return "no scorecard with a Risk line in the PR body"
    paths = [f.get("path", "") for f in info.get("files", [])]
    floor = "low"
    for path in paths:
        floor = pr_score.raise_to(floor, pr_score.path_tier(path, False))
    if pr_score.TIERS.index(tier) < pr_score.TIERS.index(floor):
        return f"scorecard says {tier} but the changed paths imply at least {floor}"
    if tier in ("high", "critical"):
        return f"risk {tier} needs a human reviewer; do not merge"
    if len(paths) > pr_score.MAX_FILES:
        return f"PR changes more than {pr_score.MAX_FILES} files; split it"
    if not field(body, "CodeRabbit") or not field(body, "security-audit"):
        return "scorecard lacks a CodeRabbit or security-audit run ID"
    if (field(body, "Tests") or "").lower() != "green":
        return "scorecard does not say Tests: green"
    labels = {label.get("name") for label in info.get("labels", [])}
    if f"risk:{tier}" not in labels:
        return f"PR label risk:{tier} is missing or differs from the scorecard"
    return None


def main():
    payload = json.load(sys.stdin)
    m = MERGE.search(payload.get("tool_input", {}).get("command", ""))
    if not m:
        return 0
    ref = pr_ref(m.group(1))
    args = [os.environ.get("GH_BIN", "gh"), "pr", "view"] + ([ref] if ref else []) + ["--json", "body,files,labels"]
    p = subprocess.run(args, cwd=payload.get("cwd") or os.getcwd(), capture_output=True, text=True)
    try:
        info = json.loads(p.stdout)
    except ValueError:
        print("Blocked: could not read the PR to verify its scorecard.", file=sys.stderr)
        return 2
    why = refusal(info)
    if why:
        print(f"Blocked merge: {why}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
