"""PreToolUse Bash hook: block agent attribution in commits, PRs and comments.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when a publishing command carries a co-author trailer naming an agent,
the noreply@anthropic.com address, a "Generated with Claude" footer or a robot
emoji Generated line. Publishing commands are git commit, git tag with an
annotation, git notes, the gh and gh-axi pr, issue and release writes, and
gh api with a field or input flag. Message and body files named with -F,
--file, --body-file or --notes-file are read, and one that cannot be read
blocks the command. Exit 0 otherwise.
"""
import json
import os
import re
import shlex
import sys

HINT = re.compile(r"\b(?:git|gh|gh-axi)\b", re.I)
TRAILER = re.compile(r"co[-_ ]?authored[-_ ]?by[ \t]*:[^\r\n]*", re.I)
AGENT = re.compile(r"\b(?:claude|anthropic|codex|openai|cursor|copilot|gemini|devin)\b", re.I)
NOREPLY = re.compile(r"noreply@anthropic\.com", re.I)
GENERATED = re.compile(r"generated[ \t]+with[ \t]+\[?[ \t]*claude", re.I)
ROBOT = re.compile("\U0001f916[ \t]*generated", re.I)

SEPARATORS = ("&&", "||", ";", "|", "&")
PROGRAMS = ("git", "gh", "gh-axi")
GIT_GLOBAL_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path")
GIT_ANNOTATE = ("--annotate", "--sign", "--message", "--file")
GIT_ANNOTATE_SHORT = "asmF"
GH_SUBCOMMANDS = (
    ("pr", "create"), ("pr", "edit"), ("pr", "comment"), ("pr", "review"),
    ("issue", "create"), ("issue", "comment"), ("issue", "edit"),
    ("release", "create"), ("release", "edit"),
)
GH_API_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
FILE_FLAGS = ("-F", "--file", "--body-file", "--notes-file", "--message-file", "--input")


def lex_tokens(command):
    """Return the command's tokens, with heredoc bodies and separators dropped."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    out = []
    delimiter = None
    pending = False
    for token in lex:
        if pending:
            delimiter, pending = token, False
        elif delimiter is not None:
            if token == delimiter:
                delimiter = None
        elif token.startswith("<<") and token != "<<<":
            pending = True
        else:
            out.append(None if token in SEPARATORS else token)
    return out


def tokens_of(command):
    """Return the command's tokens, falling back to a plain split on bad quoting."""
    try:
        return lex_tokens(command)
    except ValueError:
        return [None if t in SEPARATORS else t for t in command.split()]


def flag_name(token):
    """Return the flag part of a token, dropping any =value tail."""
    return token.split("=", 1)[0]


def git_subcommand(tokens):
    """Return the git subcommand of a token list, or None when there is none."""
    rest = tokens[1:]
    while rest:
        token = rest[0]
        if flag_name(token) in GIT_GLOBAL_VALUE and "=" not in token:
            rest = rest[2:]
        elif token.startswith("-"):
            rest = rest[1:]
        else:
            return token
    return None


def annotates(tokens):
    """Return True when a git tag token list carries an annotation flag."""
    for token in tokens:
        if flag_name(token) in GIT_ANNOTATE:
            return True
        if re.match(r"^-[A-Za-z]+$", token) and any(c in token[1:] for c in GIT_ANNOTATE_SHORT):
            return True
    return False


def git_publishes(tokens):
    """Return True when this git token list writes a message that gets published."""
    sub = git_subcommand(tokens)
    if sub in ("commit", "notes"):
        return True
    return sub == "tag" and annotates(tokens)


def gh_publishes(tokens):
    """Return True when this gh token list writes a title, body or comment."""
    words = [t for t in tokens if not t.startswith("-")]
    if set(zip(words, words[1:])) & set(GH_SUBCOMMANDS):
        return True
    return "api" in words and any(flag_name(t) in GH_API_FLAGS for t in tokens)


def program_of(token):
    """Return the program a token names, or None when it is not a bare name or path."""
    name = os.path.expanduser(token)
    if name != token and os.path.basename(name) in PROGRAMS:
        return os.path.basename(name)
    if os.path.isabs(name) and os.path.basename(name) in PROGRAMS:
        return os.path.basename(name)
    return token if token in PROGRAMS else None


def statements(tokens):
    """Return the token lists between the command's shell separators."""
    out = [[]]
    for token in tokens:
        if token is None:
            out.append([])
        else:
            out[-1].append(token)
    return out


def publish_sites(tokens):
    """Return the argument span of each command in these tokens that publishes text."""
    sites = []
    for stmt in statements(tokens):
        starts = [i for i, t in enumerate(stmt) if program_of(t)]
        for n, start in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(stmt)
            span = stmt[start:end]
            if program_of(span[0]) == "git":
                if git_publishes(span):
                    sites.append(span)
            elif gh_publishes(span):
                sites.append(span)
    return sites


def base_dir(command, cwd):
    """Return the directory a relative message-file path resolves against."""
    lead = re.match(r"\s*cd\s+([^\s;&|]+)\s*(?:&&|;)", command)
    if lead:
        cwd = os.path.join(cwd, os.path.expanduser(lead.group(1).strip("'\"")))
    inner = re.search(r"\bgit\s+-C\s+([^\s;&|]+)", command)
    if inner:
        cwd = os.path.join(cwd, os.path.expanduser(inner.group(1).strip("'\"")))
    return cwd


def file_values(tokens):
    """Return the values of this span's message and body file flags."""
    out = []
    rest = list(tokens)
    while rest:
        token = rest.pop(0)
        if token.startswith("-F") and len(token) > 2 and token[2] != "=":
            out.append(token[2:])
        elif flag_name(token) not in FILE_FLAGS:
            continue
        elif "=" in token:
            out.append(token.split("=", 1)[1])
        elif rest:
            out.append(rest.pop(0))
    return out


def file_paths(tokens, cwd):
    """Return the paths this span's file flags name, skipping inline values."""
    out = []
    for value in file_values(tokens):
        if value == "-":
            continue
        field = re.match(r"^[A-Za-z_][\w.\[\]-]*=(.*)$", value)
        if field:
            if not field.group(1).startswith("@") or field.group(1) == "@-":
                continue
            value = field.group(1)[1:]
        out.append(os.path.join(cwd, os.path.expanduser(value)))
    return out


def reasons(text):
    """Return a label per banned attribution form this text carries."""
    out = []
    for match in TRAILER.finditer(text):
        if AGENT.search(match.group(0)):
            out.append("a Co-Authored-By trailer naming an agent")
            break
    if NOREPLY.search(text):
        out.append("the address noreply@anthropic.com")
    if GENERATED.search(text):
        out.append("a Generated with Claude footer")
    if ROBOT.search(text):
        out.append("a robot emoji Generated line")
    return out


def refusal(command, cwd):
    """Return the reason this command may not publish its text, or None."""
    sites = publish_sites(tokens_of(command))
    if not sites:
        return None
    found = reasons(command.replace("\\n", "\n"))
    if found:
        return "%s in the command" % found[0]
    root = base_dir(command, cwd)
    for tokens in sites:
        for path in file_paths(tokens, root):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                return "cannot read the message file %s; write it in an earlier call" % path
            found = reasons(text)
            if found:
                return "%s in %s" % (found[0], path)
    return None


def main():
    payload = json.load(sys.stdin, strict=False)
    command = payload.get("tool_input", {}).get("command", "")
    if not command or not HINT.search(command):
        return 0
    why = refusal(command, os.path.realpath(payload.get("cwd") or os.getcwd()))
    if why:
        print("Blocked: %s. No agent name or attribution goes into a commit, PR or comment." % why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print("Blocked: the attribution check raised %s." % type(err).__name__, file=sys.stderr)
        sys.exit(2)
