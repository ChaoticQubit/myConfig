"""PreToolUse Bash hook: block git commit in a worktree cut from trunk instead of the release branch.

Input: hook JSON on stdin (cwd, tool_input.command). Applies only to a linked
worktree under <main worktree>/.claude/worktrees/ when the main worktree has a
non-trunk branch checked out (the release branch). Exit 2 when the worktree
HEAD has no commit that is on the release branch and not on trunk. Any git
error, the myConfig repo and every other state exit 0.
"""
import json
import os
import re
import subprocess
import sys

TRUNK = ("main", "master", "trunk")
COMMIT = re.compile(r"\bgit((?:\s+(?:-C\s+\S+|-c\s+\S+|-\S+))*)\s+commit\b")


def git(cwd, *args):
    """Run git in cwd; return stripped stdout, or None on any failure."""
    p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def main_worktree(cwd):
    """Return (path, branch or None) of the first worktree entry, or None."""
    out = git(cwd, "worktree", "list", "--porcelain")
    if not out:
        return None
    first = out.split("\n\n")[0].splitlines()
    path = next((l[9:] for l in first if l.startswith("worktree ")), None)
    ref = next((l[7:] for l in first if l.startswith("branch ")), None)
    if path is None:
        return None
    return os.path.realpath(path), (ref[len("refs/heads/"):] if ref else None)


def check(cwd):
    """Return the block message for cwd, or None when the commit may proceed."""
    top = git(cwd, "rev-parse", "--show-toplevel")
    main = main_worktree(cwd)
    if not top or not main:
        return None
    top = os.path.realpath(top)
    root, release = main
    if not top.startswith(os.path.join(root, ".claude", "worktrees") + os.sep):
        return None
    own = git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if not release or release in TRUNK or release == own:
        return None
    trunk = next((t for t in TRUNK if git(cwd, "rev-parse", "--verify", "-q", f"refs/heads/{t}")), None)
    if not trunk:
        return None
    base = git(cwd, "merge-base", "HEAD", f"refs/heads/{release}")
    if not base:
        return None
    anc = subprocess.run(["git", "-C", cwd, "merge-base", "--is-ancestor", base, f"refs/heads/{trunk}"], capture_output=True)
    if anc.returncode != 0:
        return None
    name = own if own != "HEAD" else "<branch>"
    return (f"Blocked: this worktree branch is cut from {trunk}, not from the release branch {release}. "
            f"Run: git checkout -B {name} {release} (or rebase onto it), then commit.")


def main():
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    m = COMMIT.search(command)
    if not m:
        return 0
    cwd = os.path.realpath(payload.get("cwd") or os.getcwd())
    targets = re.findall(r"-C\s+(\S+)", m.group(1))
    if targets:
        cwd = os.path.realpath(os.path.join(cwd, os.path.expanduser(targets[-1])))
    exempt = os.path.realpath(os.environ.get("MYCONFIG_ROOT", os.path.expanduser("~/myConfig")))
    if cwd == exempt or cwd.startswith(exempt + os.sep):
        return 0
    msg = check(cwd)
    if msg:
        print(msg, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
