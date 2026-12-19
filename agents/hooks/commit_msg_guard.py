"""PreToolUse Bash hook: require Conventional Commits subjects.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when the subject of a message given to git commit (-m, -F, heredoc),
git merge -m or gh pr create --title is not `type(scope)!: subject`. Git's own
Merge and Revert subjects and fixup!, squash! and amend! prefixes pass, and so
do commands that give no message. A message that cannot be read blocks.
"""
import json
import os
import re
import sys

from no_agent_attribution import (
    HINT, alias_commands, base_dir, flag_name, git_subcommand, inner_commands,
    piped_paths, program_of, spans, tokens_of, MAX_DEPTH,
)

TYPES = "feat|fix|chore|docs|refactor|perf|test|build|ci|style|revert"
CONVENTIONAL = re.compile(r"^(?:%s)(?:\([^()\s][^()]*\))?!?:[ \t]+\S" % TYPES)
GIT_OWN = re.compile(r'^(?:Merge |Revert "|(?:fixup|squash|amend)! )')
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n[ \t]*\2[ \t]*(?:\n|$)", re.S)
SUBST_CAT = re.compile(r"^\$\(\s*cat\s+<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n[ \t]*\2\s*\)\s*$", re.S)
SUBST_FILE = re.compile(r"^\$\(\s*cat\s+(\S+)\s*\)$")
VALUE_SHORT = {"commit": "CcSt", "merge": "sX"}
UNKNOWN = object()


def heredoc_bodies(command):
    """Return the body of each heredoc in the command, in order."""
    return [m.group(3) for m in HEREDOC.finditer(command)]


def read_file(path):
    """Return a file's text, or UNKNOWN when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return UNKNOWN


def resolve(value, root):
    """Return the text a -m value stands for, or UNKNOWN when it is a substitution."""
    if not value.startswith("$"):
        return value
    cat = SUBST_CAT.match(value)
    if cat:
        return cat.group(3)
    named = SUBST_FILE.match(value)
    if named:
        return read_file(os.path.join(root, os.path.expanduser(named.group(1))))
    return UNKNOWN


def message_sources(tokens, sub):
    """Return (kind, value) pairs for each -m and -F given in a git token list."""
    out = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        name = flag_name(token)
        if name in ("--message", "--file"):
            kind = "m" if name == "--message" else "F"
            if "=" in token:
                out.append((kind, token.split("=", 1)[1]))
            elif i < len(tokens):
                out.append((kind, tokens[i]))
                i += 1
        elif re.match(r"^-[A-Za-z]+$", token):
            for pos, char in enumerate(token[1:], 1):
                rest = token[pos + 1:]
                if char in "mF":
                    if rest:
                        out.append((char, rest))
                    elif i < len(tokens):
                        out.append((char, tokens[i]))
                        i += 1
                    break
                if char in VALUE_SHORT.get(sub, ""):
                    if not rest and char in "cCsX" and i < len(tokens):
                        i += 1
                    break
    return out


def subject_of(text):
    """Return the first non-empty line of a message."""
    for line in text.split("\n"):
        if line.strip():
            return line.strip()
    return ""


def title_values(tokens):
    """Return the values of --title and -t in a gh token list."""
    out = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if flag_name(token) == "--title" and "=" in token:
            out.append(token.split("=", 1)[1])
        elif token in ("--title", "-t") and i < len(tokens):
            out.append(tokens[i])
            i += 1
        elif re.match(r"^-t.+", token) and not token.startswith("--"):
            out.append(token[2:])
    return out


def check_subject(subject, what):
    """Return a refusal reason when the subject is not acceptable, else None."""
    if GIT_OWN.match(subject) or CONVENTIONAL.match(subject):
        return None
    return "%s subject %r is not Conventional Commits `type(scope)!: subject` (types: %s)" % (
        what, subject[:60], TYPES.replace("|", " "))


def span_refusal(span, command, root, bodies):
    """Return the reason this git or gh span carries a bad subject, or None."""
    program = program_of(span[0])
    if program == "git":
        sub = git_subcommand(span)
        if sub not in ("commit", "merge"):
            return None
        if any(flag_name(t) in ("--fixup", "--squash") for t in span):
            return None
        for kind, value in message_sources(span[1:], sub)[:1]:
            text = value
            if kind == "m":
                text = resolve(value, root)
            elif value == "-":
                if "<<<" in span and span.index("<<<") + 1 < len(span):
                    text = span[span.index("<<<") + 1]
                    text = resolve(text, root)
                elif bodies:
                    text = bodies.pop(0)
                else:
                    paths = piped_paths(command, root)
                    text = read_file(paths[0]) if paths else UNKNOWN
            else:
                text = read_file(os.path.join(root, os.path.expanduser(value)))
            if text is UNKNOWN:
                return "cannot read the commit message; give it as plain -m text or a readable -F file"
            why = check_subject(subject_of(text), "commit" if sub == "commit" else "merge")
            if why:
                return why
        return None
    words = [t for t in span if not t.startswith("-")]
    if ("pr", "create") in set(zip(words, words[1:])):
        for title in title_values(span):
            text = resolve(title, root)
            if text is UNKNOWN:
                return "cannot read the PR title; give it as plain text"
            why = check_subject(subject_of(text), "PR title")
            if why:
                return why
    return None


def refusal(command, cwd, depth=0):
    """Return the reason this command, or a shell or alias form inside it, is refused."""
    tokens = tokens_of(command)
    root = base_dir(command, cwd)
    bodies = heredoc_bodies(command)
    for span in spans(tokens):
        why = span_refusal(span, command, root, bodies)
        if why:
            return why
    if depth >= MAX_DEPTH:
        return None
    for inner in inner_commands(tokens) + alias_commands(tokens, root):
        why = refusal(inner, root, depth + 1)
        if why:
            return why
    return None


def main():
    payload = json.load(sys.stdin, strict=False)
    command = payload.get("tool_input", {}).get("command", "")
    if not command or not HINT.search(command):
        return 0
    why = refusal(command, os.path.realpath(payload.get("cwd") or os.getcwd()))
    if why:
        print("Blocked: %s." % why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print("Blocked: the commit message check raised %s." % type(err).__name__, file=sys.stderr)
        sys.exit(2)
