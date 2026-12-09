"""Stop hook: refresh the graphify cache after a turn that changed files.

Input: hook JSON on stdin (cwd, stop_hook_active). Runs `graphify update .`
only when graphify-out/ exists, the git tree has changes outside it, and that
state differs from the one recorded after the previous update. Always exits 0;
a failed update never blocks the turn.
"""
import hashlib
import json
import os
import subprocess
import sys


def git_out(cwd, *args):
    """Return the stdout of a git command run in cwd."""
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True).stdout


def tree_state(cwd):
    """Return a digest of the changed-file state outside graphify-out, or None when clean."""
    status = [line for line in git_out(cwd, "status", "--porcelain").splitlines() if "graphify-out" not in line]
    if not status:
        return None
    raw = "\n".join(status) + git_out(cwd, "rev-parse", "HEAD") + git_out(cwd, "diff", "HEAD", "--shortstat")
    return hashlib.sha1(raw.encode()).hexdigest()


def main():
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return 0
    cwd = payload.get("cwd") or os.getcwd()
    out = os.path.join(cwd, "graphify-out")
    state = tree_state(cwd) if os.path.isdir(out) else None
    stamp = os.path.join(out, ".stop-stamp")
    if state is None or (os.path.isfile(stamp) and open(stamp).read() == state):
        return 0
    binary = os.environ.get("GRAPHIFY_BIN", "graphify")
    try:
        subprocess.run([binary, "update", "."], cwd=cwd, capture_output=True, timeout=120)
        with open(stamp, "w") as fh:
            fh.write(state)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
