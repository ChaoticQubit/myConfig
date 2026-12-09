"""Shared reader for lessons/INDEX.md files used by the lessons hooks.

An index row is `id | trigger | guard | test | status`. Lines that are blank,
start with `#`, or are the header row are skipped.
"""
import os
import subprocess

FIELDS = ["id", "trigger", "guard", "test", "status"]


def index_files(cwd):
    """Return the existing INDEX.md paths: the global one, then the repo's."""
    global_dir = os.environ.get("LESSONS_GLOBAL", os.path.expanduser("~/.dotfiles/agents/lessons"))
    candidates = [os.path.join(global_dir, "INDEX.md"), os.path.join(cwd, "docs", "lessons", "INDEX.md")]
    return [c for c in candidates if os.path.isfile(c)]


def rows(path):
    """Return the lesson rows of one index as dicts keyed by FIELDS."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or line.lower().startswith("id |"):
                continue
            cells = [c.strip() for c in line.split("|")]
            if len(cells) == len(FIELDS):
                out.append(dict(zip(FIELDS, cells)))
    return out


def repo_root(directory):
    """Return the git top-level for directory, or directory itself outside a repo."""
    p = subprocess.run(["git", "-C", directory, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else directory
