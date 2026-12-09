"""Check that every project lives in one folder under a projects root.

Usage: project_layout.py [root ...] (default ~/CrazyAgent). Prints one JSON
line per violation and exits 1 when any exist, 0 otherwise. Read-only: it
never moves or deletes anything.
"""
import json
import os
import subprocess
import sys

MAX_DEPTH = 3
SKIP = {".git", "node_modules", "target", ".venv", "__pycache__"}


def inside(path, folder):
    """Return True when path equals folder or lies below it."""
    return path == folder or path.startswith(folder + os.sep)


def subdirs(path):
    """Return the real subdirectories of path, sorted; empty when unreadable."""
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return []
    return [n for n in names if os.path.isdir(os.path.join(path, n)) and not os.path.islink(os.path.join(path, n))]


def siblings(root):
    """Yield violations for root children named <p>-<suffix> or <p>_<suffix> beside project <p>."""
    names = subdirs(root)
    for name in names:
        low = name.lower()
        for other in names:
            o = other.lower()
            if other != name and len(low) > len(o) + 1 and low.startswith(o) and low[len(o)] in "-_":
                yield {"rule": "sibling", "path": os.path.join(root, name), "project": os.path.join(root, other), "reason": "folder beside a project instead of inside it"}
                break


def toplevel_of_worktree(path):
    """Return (toplevel, None) of the repository a linked worktree belongs to, (None, None) for a submodule, or (None, reason) when broken."""
    gitfile = os.path.join(path, ".git")
    try:
        text = open(gitfile).read()
    except OSError:
        return None, "broken worktree link"
    if not text.startswith("gitdir:"):
        return None, "broken worktree link"
    gitdir = text[len("gitdir:"):].strip()
    gitdir = os.path.realpath(os.path.join(path, gitdir))
    if not os.path.isdir(gitdir):
        return None, "broken worktree link"
    commondir = os.path.join(gitdir, "commondir")
    if not os.path.isfile(commondir):
        return None, None
    common = os.path.realpath(os.path.join(gitdir, open(commondir).read().strip()))
    assert os.path.isabs(common)
    if os.path.basename(common) != ".git":
        return None, None
    return os.path.dirname(common), None


def worktree_dirs(root):
    """Yield violations for linked worktrees up to depth 3 under root that sit outside their repository folder."""
    stack = [(os.path.realpath(root), 0)]
    while stack:
        path, depth = stack.pop()
        if depth >= MAX_DEPTH:
            continue
        for name in subdirs(path):
            if name in SKIP:
                continue
            child = os.path.join(path, name)
            if os.path.isfile(os.path.join(child, ".git")):
                top, reason = toplevel_of_worktree(child)
                if reason:
                    yield {"rule": "worktree-location", "path": child, "reason": reason}
                elif top and not inside(child, top):
                    yield {"rule": "worktree-location", "path": child, "repo": top, "reason": "worktree outside its repository folder"}
                continue
            stack.append((child, depth + 1))


def worktree_list(root):
    """Yield violations for git worktree entries of repositories directly in root that lie outside the repository folder."""
    base = os.path.realpath(root)
    for name in subdirs(base):
        repo = os.path.join(base, name)
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        p = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"], capture_output=True, text=True)
        if p.returncode != 0:
            continue
        entries = [line[len("worktree "):] for line in p.stdout.splitlines() if line.startswith("worktree ")]
        for entry in entries[1:]:
            real = os.path.realpath(entry)
            if not inside(real, repo):
                yield {"rule": "worktree-list", "path": real, "repo": repo, "reason": "registered worktree outside its repository folder"}


def check(roots):
    """Return all violations for the given roots; missing roots are skipped."""
    found = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        found.extend(siblings(os.path.realpath(root)))
        found.extend(worktree_dirs(root))
        found.extend(worktree_list(root))
    return found


def main(argv):
    """Print violations as JSON lines; return 1 when any exist, else 0."""
    roots = [os.path.expanduser(a) for a in argv] or [os.path.expanduser("~/CrazyAgent")]
    found = check(roots)
    for v in found:
        print(json.dumps(v, sort_keys=True))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
