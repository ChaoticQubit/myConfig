"""Stop hook: fail the turn when a changed lessons index has a broken guard.

Input: hook JSON on stdin (cwd, stop_hook_active). For each INDEX.md with
uncommitted changes, every guarded row must name an existing guard path and
its test command must exit 0. Exit 2 lists the broken rows; exit 0 otherwise.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lessons_lib


def has_changes(index_path):
    """Return True when git shows uncommitted changes in the index's directory."""
    directory = os.path.dirname(index_path)
    p = subprocess.run(["git", "-C", directory, "status", "--porcelain", "--", "."], capture_output=True, text=True)
    return bool(p.stdout.strip())


def broken_rows(index_path):
    """Return a message per guarded row whose guard is missing or whose test fails."""
    root = lessons_lib.repo_root(os.path.dirname(index_path))
    problems = []
    for r in lessons_lib.rows(index_path):
        if r["status"] != "guarded":
            continue
        if not os.path.exists(os.path.join(root, r["guard"])):
            problems.append(f"{r['id']}: guard {r['guard']} does not exist")
            continue
        try:
            ok = subprocess.run(r["test"], shell=True, cwd=root, capture_output=True, timeout=60).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        if not ok:
            problems.append(f"{r['id']}: test `{r['test']}` fails")
    return problems


def main():
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return 0
    problems = []
    for path in lessons_lib.index_files(payload.get("cwd") or os.getcwd()):
        if has_changes(path):
            problems += broken_rows(path)
    if problems:
        print("Lessons index has broken guards:\n" + "\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
