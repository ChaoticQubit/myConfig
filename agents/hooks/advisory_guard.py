"""PreToolUse Bash hook: keep exploitable findings out of public issues.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when a `gh issue create`, `gh-axi issue create` or a `gh api` POST to
repos/OWNER/REPO/issues carries a title or body naming an attacker-usable
class (XSS, injection, RCE, SSRF, CSRF, traversal, auth bypass, privilege
escalation, secret leak, open redirect, deserialization, a CVE id). Body
files are read from disk; one that cannot be read blocks. Stdin bodies scan
the whole command. Exit 0 otherwise.
"""
import json
import os
import re
import sys

from no_agent_attribution import (
    MAX_DEPTH, base_dir, flag_name, inner_commands, piped_paths, program_of, spans, tokens_of,
)

HINT = re.compile(r"\b(?:gh|gh-axi)\b", re.I)
SECRET_NOUN = r"(?:secrets?|tokens?|credentials?|api[ -]?keys?|passwords?)"
CLASSES = (
    ("XSS", r"\bxss\b|cross[- ]site[- ]scripting"),
    ("injection", r"\b(?:sql|command|code|template)[- ]injection\b|\bsqli\b"),
    ("RCE", r"\brce\b|remote[- ]code[- ]execution"),
    ("SSRF", r"\bssrf\b|server[- ]side[- ]request[- ]forgery"),
    ("CSRF", r"\bcsrf\b|cross[- ]site[- ]request[- ]forgery"),
    ("path traversal", r"\bpath[- ]traversal\b|\bdirectory[- ]traversal\b"),
    ("auth bypass", r"\bauth(?:entication)?[- ]bypass\b"),
    ("privilege escalation", r"\bprivilege[- ]escalation\b"),
    ("secret leak", r"\b" + SECRET_NOUN + r"[- ](?:leak\w*|expos\w+)"
     r"|\b(?:leak\w*|expos(?:e|es|ed|ing|ure))\s+(?:of\s+)?(?:the\s+|a\s+|an\s+)?" + SECRET_NOUN + r"\b"),
    ("open redirect", r"\bopen[- ]redirect\b"),
    ("deserialization", r"\bdeserializ\w*|\bdeserialis\w*"),
    ("CVE id", r"\bcve-\d{4}-\d{4,}\b"),
)
COMPILED = tuple((name, re.compile(rx, re.I)) for name, rx in CLASSES)
ISSUES_PATH = re.compile(r"^/?repos/[^/\s]+/[^/\s]+/issues/?(?:\?.*)?$")
API_FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field")


def classes_in(text):
    """Return the name of the first attacker-usable class this text names, or None."""
    for name, rx in COMPILED:
        if rx.search(text):
            return name
    return None


def flag_values(tokens, long_names, short_names):
    """Return the values of the given flags, handling =value and attached short values."""
    out = []
    rest = list(tokens)
    while rest:
        token = rest.pop(0)
        name = flag_name(token)
        if name in long_names or name in short_names:
            if "=" in token:
                out.append(token.split("=", 1)[1])
            elif rest:
                out.append(rest.pop(0))
        elif not token.startswith("--") and len(token) > 2 and token[:2] in short_names:
            out.append(token[2:].lstrip("="))
    return out


def is_issue_create(span):
    """Return True when this gh span is `issue create`."""
    words = [t for t in span if not t.startswith("-")]
    return ("issue", "create") in set(zip(words, words[1:]))


def api_issue_post(span):
    """Return True when this gh span is a gh api POST to a repo issues path."""
    words = [t for t in span if not t.startswith("-")]
    if "api" not in words or not any(ISSUES_PATH.match(t) for t in span):
        return False
    methods = flag_values(span, ("--method",), ("-X",))
    if methods:
        return methods[-1].upper() == "POST"
    return any(flag_name(t) in API_FIELD_FLAGS or t == "--input" for t in span)


def read_file(path):
    """Return the text of a file, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def issue_texts(span):
    """Return (inline texts, file paths) of the title and body this span publishes."""
    texts = []
    files = []
    if is_issue_create(span):
        texts += flag_values(span, ("--title", "--body"), ("-t", "-b"))
        files += flag_values(span, ("--body-file",), ("-F",))
    if api_issue_post(span):
        for value in flag_values(span, ("--field", "--raw-field"), ("-f", "-F")):
            key, _, val = value.partition("=")
            if key not in ("title", "body"):
                continue
            if val.startswith("@"):
                files.append(val[1:])
            else:
                texts.append(val)
        files += flag_values(span, ("--input",), ())
    return texts, files


def refusal(command, cwd, depth=0):
    """Return the reason this command may not file a public exploitable issue, or None."""
    tokens = tokens_of(command)
    root = base_dir(command, cwd)
    for span in spans(tokens):
        if program_of(span[0]) == "git":
            continue
        texts, files = issue_texts(span)
        for text in texts:
            hit = classes_in(text)
            if hit:
                return hit
        for path in files:
            if path == "-":
                hit = classes_in(command)
            else:
                body = read_file(os.path.join(root, os.path.expanduser(path)))
                if body is None:
                    return "unreadable:" + path
                hit = classes_in(body)
            if hit:
                return hit
        if texts or files:
            for path in piped_paths(command, root):
                body = read_file(path)
                hit = classes_in(body) if body is not None else None
                if hit:
                    return hit
    if depth < MAX_DEPTH:
        for inner in inner_commands(tokens):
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
    if not why:
        return 0
    if why.startswith("unreadable:"):
        print("Blocked: cannot read the issue body file %s; write it in an earlier call." % why[11:], file=sys.stderr)
        return 2
    print(
        "Blocked: this public issue names an exploitable class (%s). File a private draft advisory instead: "
        "gh api -X POST repos/OWNER/REPO/security-advisories -f summary=... -f description=... -f severity=..." % why,
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print("Blocked: the advisory check raised %s." % type(err).__name__, file=sys.stderr)
        sys.exit(2)
