"""PreToolUse Bash hook: allow `gh pr merge` only for a truthfully scored PR.

Input: hook JSON on stdin (cwd, tool_input.command). Reads the PR body, files,
changed-file count, labels, base branch and the base and head shas through gh.
Refuses when gh lists fewer files than it counts, because gh lists at most 100.
Requires a Scorecard (the `## Scorecard` section only) with Risk low or medium,
not below the tier the changed paths imply, at most 10 files that are not
marked linguist-generated at both the PR base and the PR head, CodeRabbit and
security-audit run IDs, Tests green and a matching risk label. A renamed or
copied file never counts as generated. A high PR passes only when the project
opts in with `.claude/merge-policy.json` (`{"high_into": "release/"}`), the base
starts with that prefix and is not main or master, and the card says
`Highs re-checked: yes`.
A commit message in base..head that carries agent attribution refuses the
merge, and so does a range that cannot be read from the checkout.
Critical never passes. Exit 2 with the reason on stderr otherwise.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "workflow"))
import pr_score
import no_agent_attribution

MERGE = re.compile(r"\bgh(?:-axi)?\s+pr\s+merge\b((?:\s+\S+)*)")
EXEMPT_CHANGES = ("ADDED", "MODIFIED", "DELETED")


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


def unreadable(info, cwd):
    """Return a note naming the PR shas this checkout cannot read, or an empty string.

    A missing or unfetched base or head makes every file count as hand-written,
    which reads like a real cap breach without the note.
    """
    missing = []
    for name in ("baseRefOid", "headRefOid"):
        sha = info.get(name)
        if not isinstance(sha, str) or not pr_score.FULL_SHA.match(sha):
            missing.append(f"gh gave no {name}")
            continue
        try:
            found = subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"], cwd=cwd, capture_output=True)
        except OSError:
            return ""
        if found.returncode != 0:
            missing.append(f"{name} {sha[:12]} is not in this checkout")
    if not missing:
        return ""
    return f" (no file counts as generated: {', '.join(missing)}; fetch it and re-run)"


def attributed_commit(info, cwd):
    """Return a note naming attribution found in a base..head commit message, or None."""
    shas = [info.get("baseRefOid"), info.get("headRefOid")]
    if not all(isinstance(s, str) and pr_score.FULL_SHA.match(s) for s in shas):
        return "gh gave no full base and head sha, so the commit messages cannot be checked for attribution"
    try:
        done = subprocess.run(
            ["git", "log", "--format=%B%x00", f"{shas[0]}..{shas[1]}"], cwd=cwd, capture_output=True, text=True
        )
    except OSError as error:
        return f"git log could not read the commit messages: {error}"
    if done.returncode != 0:
        return f"{shas[0][:12]}..{shas[1][:12]} is not readable in this checkout; fetch both shas and re-run"
    for message in done.stdout.split("\0"):
        found = no_agent_attribution.reasons(message.replace("\\n", "\n"))
        if found:
            return f"a commit in {shas[0][:12]}..{shas[1][:12]} carries {found[0]}"
    return None


def refusal(info, prefix=None, cwd=None):
    """Return the reason a PR may not be merged by the agent, or None when it may."""
    body = info.get("body", "")
    declared = (field(body, "Risk") or "").split()[:1]
    tier = declared[0] if declared else None
    if tier not in pr_score.TIERS:
        return "no scorecard with a Risk line in the PR body"
    files = info.get("files", [])
    paths = [f.get("path", "") for f in files]
    changed = info.get("changedFiles")
    if not isinstance(changed, int) or isinstance(changed, bool):
        return "the PR JSON has no changedFiles count, so the file list cannot be trusted"
    if changed != len(paths):
        return f"gh listed {len(paths)} of the PR's {changed} changed files; score it from a full list"
    tainted = attributed_commit(info, cwd)
    if tainted:
        return tainted
    exempt = [f.get("path", "") for f in files if f.get("changeType") in EXEMPT_CHANGES]
    generated = pr_score.generated_paths(exempt, info.get("headRefOid"), cwd, info.get("baseRefOid"))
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
        return f"PR changes {len(hand)} hand-written files, more than {pr_score.MAX_FILES}; split it{unreadable(info, cwd)}"
    if not field(body, "CodeRabbit") or not field(body, "security-audit"):
        return "scorecard lacks a CodeRabbit or security-audit run ID"
    if (field(body, "Tests") or "").lower() != "green":
        return "scorecard does not say Tests: green"
    labels = {label.get("name") for label in info.get("labels", [])}
    if f"risk:{tier}" not in labels:
        return f"PR label risk:{tier} is missing or differs from the scorecard"
    return None


def decide(payload, ref):
    """Return 0 when the agent may merge the PR, or 2 after printing why it may not."""
    cwd = payload.get("cwd") or os.getcwd()
    fields = "body,files,changedFiles,labels,baseRefName,headRefOid,baseRefOid"
    args = [os.environ.get("GH_BIN", "gh"), "pr", "view"] + ([ref] if ref else []) + ["--json", fields]
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    try:
        info = json.loads(p.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        print("Blocked: could not read the PR to verify its scorecard.", file=sys.stderr)
        return 2
    why = refusal(info, high_prefix(cwd), cwd)
    if why:
        print(f"Blocked merge: {why}.", file=sys.stderr)
        return 2
    return 0


def main():
    payload = json.load(sys.stdin)
    m = MERGE.search(payload.get("tool_input", {}).get("command", ""))
    if not m:
        return 0
    try:
        return decide(payload, pr_ref(m.group(1)))
    except Exception as err:
        print(f"Blocked merge: the scorecard check raised {type(err).__name__}.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
