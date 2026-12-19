"""PreToolUse Bash hook: keep agent files out of commits and pushes.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when a git add or stage names a protected path or force-adds an ignored
one, when a commit would record one, or when a push would send a commit that
adds or modifies one. Protected: CLAUDE.md, AGENTS.md, CLAUDE.local.md at any
depth, and everything under docs/ or graphify-out/. Deleting one passes.
Repos under ~/myConfig or ~/.dotfiles (or MYCONFIG_ROOT) are exempt. Input or
git output that cannot be read blocks. Exit 0 otherwise.
"""
import json
import os
import posixpath
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import no_agent_attribution as parse

PROTECTED_NAMES = ("CLAUDE.md", "AGENTS.md", "CLAUDE.local.md")
PROTECTED_DIRS = ("docs", "graphify-out")
ADD_COMMANDS = ("add", "stage")
WRAPPERS = ("sudo", "command", "exec", "time", "env", "nohup", "(", "{", "!", "then", "do", "else")
COMMIT_SHORT_VALUE = "mFCct"
COMMIT_LONG_VALUE = (
    "--message", "--file", "--reuse-message", "--reedit-message", "--fixup", "--squash",
    "--author", "--date", "--template", "--cleanup", "--trailer",
)
PUSH_LONG_VALUE = ("--repo", "--push-option", "--receive-pack", "--exec")
PUSH_FLAGS_WITH_SHORT_VALUE = "o"
GIT_TIMEOUT = 60


class Block(Exception):
    """Raised with the reason a command is refused."""


def is_protected(rel):
    """Return True when a repo-relative path is an agent file."""
    parts = [p for p in posixpath.normpath(rel).split("/") if p not in ("", ".")]
    if not parts:
        return False
    return parts[-1] in PROTECTED_NAMES or parts[0] in PROTECTED_DIRS


def run_git(cwd, globals_, *args):
    """Run git in cwd with the command's global options; return stdout or raise Block."""
    cmd = ["git", "-C", cwd, *globals_, *args]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as err:
        raise Block(f"git failed ({err}); cannot verify agent files") from err
    if done.returncode != 0:
        raise Block(f"git {' '.join(args[:2])} failed ({done.stderr.strip()[:120]}); cannot verify agent files")
    return done.stdout


def exempt_roots():
    """Return the real paths of the trees this guard leaves alone."""
    roots = [os.environ.get("MYCONFIG_ROOT") or "~/myConfig", "~/.dotfiles"]
    return [os.path.realpath(os.path.expanduser(r)) for r in roots]


def is_exempt(path):
    """Return True when a real path is inside an exempt tree."""
    return any(path == r or path.startswith(r + os.sep) for r in exempt_roots())


def split_git(span, cwd):
    """Return (subcommand, args, global option list, working directory) for a git span."""
    globals_, rest, here = [], span[1:], cwd
    while rest:
        token = rest[0]
        name = parse.flag_name(token)
        if name in parse.GIT_GLOBAL_VALUE and "=" not in token:
            if len(rest) < 2:
                raise Block("git option without a value; cannot verify agent files")
            if name == "-C":
                here = os.path.realpath(os.path.join(here, os.path.expanduser(rest[1])))
            else:
                globals_ += rest[:2]
            rest = rest[2:]
        elif token.startswith("-"):
            if name != "-C" and not token.startswith("-C"):
                globals_.append(token)
            elif token.startswith("-C") and len(token) > 2:
                here = os.path.realpath(os.path.join(here, os.path.expanduser(token[2:])))
            rest = rest[1:]
        else:
            return token, rest[1:], globals_, here
    return None, [], globals_, here


def toplevel(here, globals_):
    """Return the real repo toplevel for a directory, or raise Block."""
    out = run_git(here, globals_, "rev-parse", "--show-toplevel").strip()
    assert out, "rev-parse printed no toplevel"
    return os.path.realpath(out)


def resolve(spec, here, top):
    """Return a repo-relative path for a pathspec, or None when it lies outside the repo."""
    base = here
    if spec.startswith(":"):
        body = spec[1:]
        if body.startswith("("):
            end = body.find(")")
            if end < 0:
                raise Block(f"pathspec {spec} cannot be parsed")
            if "top" in body[1:end].split(","):
                base = top
            body = body[end + 1:]
        elif body.startswith("/"):
            base, body = top, body[1:]
        else:
            body = body.lstrip("!^")
        spec = body
    full = os.path.normpath(os.path.join(base, spec))
    rel = os.path.relpath(full, top)
    return None if rel == ".." or rel.startswith(".." + os.sep) else rel.replace(os.sep, "/")


def first_protected(paths):
    """Return the first protected path in an iterable, or None."""
    return next((p for p in paths if p and is_protected(p)), None)


def split_nul(text):
    """Return the non-empty NUL-separated names in git -z output."""
    return [n for n in text.split("\0") if n]


def check_add(args, here, top, globals_):
    """Refuse an add that names a protected path or force-adds an ignored one."""
    force, specs, literal = False, [], False
    for token in args:
        if literal:
            specs.append(token)
        elif token == "--":
            literal = True
        elif token.startswith("--pathspec-from-file") or token.startswith("--pathspec-file-nul"):
            raise Block("git add --pathspec-from-file cannot be verified; name the paths on the command line")
        elif token == "--force" or (token.startswith("-") and not token.startswith("--") and "f" in token[1:]):
            force = True
        elif not token.startswith("-"):
            specs.append(token)
    rels = [r for r in (resolve(s, here, top) for s in specs) if r is not None]
    hit = first_protected(rels)
    if hit:
        raise Block(f"{hit} is an agent file; agent files are never committed. Leave it untracked or ignored.")
    if force:
        listing = run_git(top, globals_, "ls-files", "-z", "-o", "-i", "--exclude-standard", "--", *rels)
        hit = first_protected(split_nul(listing))
        if hit:
            raise Block(f"git add -f would stage ignored agent file {hit}; agent files are never committed.")


def commit_options(args):
    """Return (all flag, positional paths) parsed from git commit arguments."""
    all_flag, paths, i = False, [], 0
    while i < len(args):
        token = args[i]
        if token == "--":
            paths += args[i + 1:]
            break
        if token.startswith("--"):
            name = parse.flag_name(token)
            if name == "--all":
                all_flag = True
            elif name in COMMIT_LONG_VALUE and "=" not in token:
                i += 1
            elif name.startswith("--pathspec-from-file"):
                raise Block("git commit --pathspec-from-file cannot be verified; name the paths on the command line")
        elif token.startswith("-") and len(token) > 1:
            for pos, char in enumerate(token[1:], start=1):
                if char == "a":
                    all_flag = True
                elif char in COMMIT_SHORT_VALUE:
                    if pos == len(token) - 1:
                        i += 1
                    break
                elif char in "uS":
                    break
        else:
            paths.append(token)
        i += 1
    return all_flag, paths


def check_commit(args, here, top, globals_):
    """Refuse a commit that would record a protected path."""
    all_flag, paths = commit_options(args)
    rels = [r for r in (resolve(p, here, top) for p in paths) if r is not None]
    hit = first_protected(rels)
    if hit:
        raise Block(f"{hit} is an agent file; agent files are never committed.")
    names = split_nul(run_git(top, globals_, "diff", "--cached", "-z", "--name-only", "--diff-filter=ACMR"))
    if all_flag:
        names += split_nul(run_git(top, globals_, "diff", "-z", "--name-only", "--diff-filter=ACMR"))
    hit = first_protected(names)
    if hit:
        raise Block(f"commit would record agent file {hit}. Unstage it (git rm --cached) and keep it ignored.")


def push_plan(args, here, globals_):
    """Return (remote, rev-list selectors, delete-only flag) for git push arguments."""
    flags, positional, i, literal = set(), [], 0, False
    while i < len(args):
        token = args[i]
        if literal or not token.startswith("-") or token == "-":
            positional.append(token)
        elif token == "--":
            literal = True
        elif token.startswith("--"):
            name = parse.flag_name(token)
            flags.add(name)
            if name in PUSH_LONG_VALUE and "=" not in token:
                i += 1
        else:
            flags.add(token)
            if token[1:] == PUSH_FLAGS_WITH_SHORT_VALUE:
                i += 1
            elif "d" in token[1:]:
                flags.add("--delete")
        i += 1
    delete = "--delete" in flags
    remote = positional[0] if positional else default_remote(here, globals_)
    refspecs = positional[1:]
    selectors = []
    if "--mirror" in flags:
        selectors += ["--branches", "--tags"]
    if "--all" in flags:
        selectors.append("--branches")
    if "--tags" in flags:
        selectors.append("--tags")
    for spec in refspecs:
        spec = spec.lstrip("+")
        if spec.startswith("tag "):
            spec = "refs/tags/" + spec[4:]
        src = spec.split(":", 1)[0] if ":" in spec else spec
        if not src or delete:
            continue
        selectors.append(f"--glob={src}" if "*" in src else src)
    if not refspecs and not selectors:
        selectors.append("HEAD")
    return remote, selectors, delete and not selectors


def default_remote(here, globals_):
    """Return the remote a bare git push would use."""
    def config(key):
        try:
            done = subprocess.run(
                ["git", "-C", here, *globals_, "config", "--get", key],
                capture_output=True, text=True, timeout=GIT_TIMEOUT,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""

    branch = run_git(here, globals_, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return config(f"branch.{branch}.pushremote") or config("remote.pushdefault") or config(f"branch.{branch}.remote") or "origin"


def remote_selector(remote, top, globals_):
    """Return the rev-list argument naming the remote's known refs, or None for an unknown remote."""
    names = run_git(top, globals_, "remote").split()
    if remote in names:
        return f"--remotes={remote}"
    for name in names:
        urls = run_git(top, globals_, "remote", "get-url", "--all", name).split()
        if remote in urls:
            return f"--remotes={name}"
    return None


def check_push(args, here, top, globals_):
    """Refuse a push that would send a commit adding or modifying a protected path."""
    remote, selectors, delete_only = push_plan(args, here, globals_)
    if delete_only:
        return
    cmd = [
        "log", "--no-merges", "--reverse", "--diff-filter=ACMR", "--name-only",
        "--format=@@@%H", *selectors, "--not",
    ]
    known = remote_selector(remote, top, globals_)
    if known:
        cmd.append(known)
    cmd.append("--")
    out = run_git(top, ["-c", "core.quotepath=false", *globals_], *cmd)
    sha = None
    for line in out.splitlines():
        if line.startswith("@@@"):
            sha = line[3:]
        elif line and is_protected(line):
            raise Block(
                f"commit {sha[:12]} adds or modifies agent file {line} and the push would send it. "
                "Rewrite the history to drop it before pushing; ask the owner for a yes first."
            )


def check_span(span, cwd, depth=0):
    """Check one git command span; return the directory later commands start in."""
    sub, args, globals_, here = split_git(span, cwd)
    if sub is None:
        return cwd
    if sub not in parse.GIT_BUILTIN and sub not in ADD_COMMANDS:
        alias = parse.alias_of(sub, here)
        if alias and depth < parse.MAX_DEPTH and not alias.startswith("!"):
            return check_span([span[0], *alias.split(), *args], cwd, depth + 1)
        return cwd
    if sub not in (*ADD_COMMANDS, "commit", "push"):
        return cwd
    top = toplevel(here, globals_)
    if is_exempt(top) or is_exempt(here):
        return cwd
    if sub in ADD_COMMANDS:
        check_add(args, here, top, globals_)
    elif sub == "commit":
        check_commit(args, here, top, globals_)
    else:
        check_push(args, here, top, globals_)
    return cwd


def check_tokens(tokens, cwd, depth=0):
    """Check every git add, commit and push in a token list, following cd and shell -c."""
    for stmt in parse.statements(tokens):
        for i, token in enumerate(stmt):
            if token == "cd" and i + 1 < len(stmt):
                cwd = os.path.realpath(os.path.join(cwd, os.path.expanduser(stmt[i + 1])))
        for start, token in enumerate(stmt):
            if parse.program_of(token) != "git":
                continue
            if all(t in WRAPPERS or "=" in t for t in stmt[:start]):
                check_span(stmt[start:], cwd)
    if depth < parse.MAX_DEPTH:
        for script in parse.inner_commands(tokens):
            check_tokens(parse.tokens_of(script), cwd, depth + 1)


def main():
    try:
        payload = json.load(sys.stdin)
        command = payload.get("tool_input", {}).get("command", "")
        cwd = os.path.realpath(payload.get("cwd") or os.getcwd())
    except (ValueError, AttributeError, OSError) as err:
        print(f"Blocked: cannot read hook input ({err}).", file=sys.stderr)
        return 2
    if not parse.HINT.search(command):
        return 0
    try:
        check_tokens(parse.tokens_of(command), cwd)
    except Block as err:
        print(f"Blocked: {err}", file=sys.stderr)
        return 2
    except (ValueError, OSError, IndexError) as err:
        print(f"Blocked: cannot parse the git command ({err}).", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
