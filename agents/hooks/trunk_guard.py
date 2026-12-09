"""PreToolUse Bash hook: block git commit and git push on trunk.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when the command commits or pushes while the targeted repo is on
main, master or trunk. Honors `git -C <dir>` and `git -c k=v`. The myConfig
repo is exempt. Exit 0 otherwise.
"""
import json
import os
import re
import subprocess
import sys

TRUNK = {"main", "master", "trunk"}
WRITE = re.compile(r"\bgit((?:\s+(?:-C\s+\S+|-c\s+\S+|-\S+))*)\s+(commit|push)\b")


def branch_of(cwd):
    """Return the checked-out branch name for cwd, or None when it is not a repo."""
    p = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def main():
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    m = WRITE.search(command)
    if not m:
        return 0
    cwd = os.path.realpath(payload.get("cwd") or os.getcwd())
    targets = re.findall(r"-C\s+(\S+)", m.group(1))
    if targets:
        cwd = os.path.realpath(os.path.join(cwd, os.path.expanduser(targets[-1])))
    exempt = os.path.realpath(os.environ.get("MYCONFIG_ROOT", os.path.expanduser("~/myConfig")))
    if cwd == exempt or cwd.startswith(exempt + os.sep):
        return 0
    branch = branch_of(cwd)
    if branch in TRUNK:
        print(f"Blocked: never commit or push task work on {branch}. Cut a type/short-slug branch off trunk first.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
