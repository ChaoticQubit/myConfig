"""PreToolUse Bash and Write hook: keep one project in one folder.

Input: hook JSON on stdin. Exit 2 with a reason on stderr when `git worktree
add` targets a path outside the repository top-level, or when a git clone,
mkdir, cp, mv or Write creates a new top-level folder named <p>-<suffix> or
<p>_<suffix> beside project <p> in a projects root (env PROJECT_ROOTS,
colon-separated, default ~/CrazyAgent). Anything unparsable is allowed.
"""
import json
import os
import re
import shlex
import subprocess
import sys

SEPARATORS = re.compile(r"\s*(?:&&|\|\||;|\||\n)\s*")
OPTS_WITH_VALUE = {"-b", "-B", "--reason"}


def roots():
    """Return the real paths of the projects roots from PROJECT_ROOTS or the default."""
    raw = os.environ.get("PROJECT_ROOTS") or os.path.expanduser("~/CrazyAgent")
    return [os.path.realpath(os.path.expanduser(r)) for r in raw.split(":") if r]


def resolve(path, base):
    """Return the real absolute path of path interpreted relative to base."""
    return os.path.realpath(os.path.join(base, os.path.expanduser(path)))


def repo_top(directory):
    """Return the top-level folder of the repository owning directory (via its common git dir), or None."""
    p = subprocess.run(["git", "-C", directory, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    common = os.path.realpath(p.stdout.strip())
    if os.path.basename(common) != ".git":
        return None
    return os.path.dirname(common)


def positionals(args):
    """Return the non-option arguments of args, skipping values of options that take one."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in OPTS_WITH_VALUE:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def split_git(tokens):
    """Return (git -C dirs, subcommand, remaining args) for a git token list."""
    dirs, i = [], 1
    while i < len(tokens):
        t = tokens[i]
        if t == "-C" and i + 1 < len(tokens):
            dirs.append(tokens[i + 1])
            i += 2
        elif t == "-c" and i + 1 < len(tokens):
            i += 2
        elif t.startswith("-"):
            i += 1
        else:
            break
    return dirs, (tokens[i] if i < len(tokens) else ""), tokens[i + 1:]


def worktree_violation(tokens, cwd):
    """Return a reason when tokens are a git worktree add whose target leaves the repository top-level, else None."""
    dirs, sub, rest = split_git(tokens)
    if sub != "worktree" or not rest or rest[0] != "add":
        return None
    base = cwd
    for d in dirs:
        base = resolve(d, base)
    pos = positionals(rest[1:])
    top = repo_top(base)
    if not pos or top is None:
        return None
    target = resolve(pos[0], base)
    if target == top or target.startswith(top + os.sep):
        return None
    return f"Blocked: worktree {target} is outside the repository folder {top}. Use {top}/.claude/worktrees/<name>."


def destinations(tokens, cwd):
    """Return the absolute destination paths a clone, mkdir, cp or mv command creates."""
    name = os.path.basename(tokens[0])
    if name == "git":
        _, sub, rest = split_git(tokens)
        if sub != "clone":
            return []
        pos = positionals(rest)
        if len(pos) >= 2:
            return [resolve(pos[1], cwd)]
        if len(pos) == 1:
            leaf = pos[0].rstrip("/").split("/")[-1].split(":")[-1]
            return [resolve(leaf[:-4] if leaf.endswith(".git") else leaf, cwd)]
        return []
    if name == "mkdir":
        return [resolve(p, cwd) for p in positionals(tokens[1:])]
    if name in ("cp", "mv"):
        pos = positionals(tokens[1:])
        return [resolve(pos[-1], cwd)] if len(pos) >= 2 else []
    return []


def sibling_violation(path):
    """Return a reason when path creates a new top-level folder named after an existing project in a root, else None."""
    for root in roots():
        if not path.startswith(root + os.sep):
            continue
        top = path[len(root) + 1:].split(os.sep)[0]
        if os.path.exists(os.path.join(root, top)):
            continue
        low = top.lower()
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for p in names:
            q = p.lower()
            if os.path.isdir(os.path.join(root, p)) and len(low) > len(q) + 1 and low.startswith(q) and low[len(q)] in "-_":
                return f"Blocked: {top} would sit beside project {p} in {root}. One project, one folder: put it inside {p}/ (worktrees in {p}/.claude/worktrees/)."
    return None


def check_bash(command, cwd):
    """Return the first violation reason for a Bash command, or None."""
    for segment in SEPARATORS.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        if not tokens:
            continue
        reason = worktree_violation(tokens, cwd) if os.path.basename(tokens[0]) == "git" else None
        if reason:
            return reason
        for dest in destinations(tokens, cwd):
            reason = sibling_violation(dest)
            if reason:
                return reason
    return None


def main():
    """Read the hook payload and exit 2 with the reason when the call breaks the layout."""
    try:
        payload = json.load(sys.stdin)
        tool = payload.get("tool_name")
        args = payload.get("tool_input") or {}
        cwd = os.path.realpath(payload.get("cwd") or os.getcwd())
        if tool == "Bash":
            reason = check_bash(args.get("command") or "", cwd)
        elif tool == "Write":
            reason = sibling_violation(resolve(args.get("file_path") or "", cwd)) if args.get("file_path") else None
        else:
            reason = None
    except Exception:
        return 0
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
