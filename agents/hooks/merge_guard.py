"""PreToolUse Bash hook: allow `gh pr merge` only for a truthfully scored PR.

Input: hook JSON on stdin (cwd, tool_input.command). Reads the PR body, files,
labels, base branch and the base and head shas through gh. Requires a Scorecard
(the `## Scorecard` section only) with Risk low or medium, not below the tier
the changed paths imply, at most 10 files that are not marked
linguist-generated at both the PR base and the PR head, CodeRabbit and
security-audit run IDs, Tests green and a matching risk label. A high PR passes only when the project opts in with
`.claude/merge-policy.json` (`{"high_into": "release/"}`), the base starts with
that prefix and is not main or master, and the card says `Highs re-checked: yes`.
Critical never passes. Exit 2 with the reason on stderr otherwise.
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


def scorecard(body):
    """Return the text of the `## Scorecard` section, or an empty string."""
    m = re.search(r"^## Scorecard[ \t]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1) if m else ""


def field(body, name):
    """Return the value after `name:` on its own line of the scorecard section, or None."""
    m = re.search(rf"^{re.escape(name)}:\s*(\S.*)$", scorecard(body), re.M)
    return m.group(1).strip() if m else None


def high_prefix(cwd):
    """Return the `high_into` branch prefix from the project's merge policy, or None."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True)
    if top.returncode != 0:
        return None
    try:
        with open(os.path.join(top.stdout.strip(), ".claude", "merge-policy.json")) as f:
            prefix = json.load(f).get("high_into")
    except (OSError, ValueError, AttributeError):
        return None
    return prefix if isinstance(prefix, str) and prefix else None


def refusal(info, prefix=None, cwd=None):
    """Return the reason a PR may not be merged by the agent, or None when it may."""
    body = info.get("body", "")
    declared = (field(body, "Risk") or "").split()[:1]
    tier = declared[0] if declared else None
    if tier not in pr_score.TIERS:
        return "no scorecard with a Risk line in the PR body"
    paths = [f.get("path", "") for f in info.get("files", [])]
    generated = pr_score.generated_paths(paths, info.get("headRefOid"), cwd, info.get("baseRefOid"))
    hand = [p for p in paths if p not in generated]
    floor = "low"
    for path in paths:
        floor = pr_score.raise_to(floor, pr_score.path_tier(path, False))
    if pr_score.TIERS.index(tier) < pr_score.TIERS.index(floor):
        return f"scorecard says {tier} but the changed paths imply at least {floor}"
    if tier == "critical":
        return "risk critical needs a human reviewer; do not merge"
    if tier == "high":
        base = info.get("baseRefName") or ""
        if not (prefix and base.startswith(prefix) and base not in ("main", "master")):
            return "risk high needs a human reviewer; do not merge"
        if (field(body, "Highs re-checked") or "").lower() != "yes":
            return "risk high needs a human reviewer unless the scorecard says Highs re-checked: yes"
    if len(hand) > pr_score.MAX_FILES:
        return f"PR changes {len(hand)} hand-written files, more than {pr_score.MAX_FILES}; split it"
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
    cwd = payload.get("cwd") or os.getcwd()
    args = [os.environ.get("GH_BIN", "gh"), "pr", "view"] + ([ref] if ref else []) + ["--json", "body,files,labels,baseRefName,headRefOid,baseRefOid"]
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    try:
        info = json.loads(p.stdout)
    except ValueError:
        print("Blocked: could not read the PR to verify its scorecard.", file=sys.stderr)
        return 2
    why = refusal(info, high_prefix(cwd), cwd)
    if why:
        print(f"Blocked merge: {why}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
