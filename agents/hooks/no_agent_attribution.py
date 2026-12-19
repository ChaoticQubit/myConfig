"""PreToolUse Bash hook: block agent attribution in commits, PRs and comments.

Input: hook JSON on stdin (cwd, tool_input.command). Exit 2 with a reason on
stderr when a publishing command carries any co-author trailer, whatever name it carries,
the noreply@anthropic.com address, a "Generated with Claude" footer or a robot
emoji Generated line. Publishing commands are git commit, git tag with an
annotation, git notes, git merge with a message, the gh and gh-axi pr, issue
and release writes (pr merge included), and gh api with a field or input
flag. Message and body files named with -F, --file, --body-file or
--notes-file are read, and one that cannot be read blocks the command. Files
fed by `cat f |`, `$(cat f)` or `< f` are read when they exist and skipped
when they do not. The script of `sh -c`, `bash -c`, `zsh -c` and `eval` is
checked as a command of its own, and so is the expansion of a git alias.
Exit 0 otherwise.
"""
import json
import os
import re
import shlex
import subprocess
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
    ("pr", "create"), ("pr", "edit"), ("pr", "comment"), ("pr", "review"), ("pr", "merge"),
    ("issue", "create"), ("issue", "comment"), ("issue", "edit"),
    ("release", "create"), ("release", "edit"),
)
GH_API_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
FILE_FLAGS = ("-F", "--file", "--body-file", "--notes-file", "--message-file", "--input")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
SHELL_C = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
MAX_DEPTH = 3
REDIRECT_OP = re.compile(r"^(?:&>>?|>>?&?|>\||<&?|<>|<<<)$")
REDIRECT_WORD = re.compile(r"^(?:\d*(?:>>?&?|<&?|>\|)|&>>?)")
FD = re.compile(r"^\d+$")
PIPED_NAME = r"[^\s;&|<>()$`\"']+"
CAT_READ = re.compile(r"\bcat\s+(?:-\S+\s+)*(" + PIPED_NAME + ")")
REDIRECT_READ = re.compile(r"(?<![<\d])<(?![<(])\s*(" + PIPED_NAME + ")")
GIT_BUILTIN = frozenset((
    "commit notes tag merge push pull fetch status log diff show add rm mv checkout switch branch "
    "rebase reset restore stash remote clone init config worktree rev-parse rev-list cherry-pick "
    "revert apply am bisect blame describe grep ls-files ls-tree cat-file show-ref fsck gc clean "
    "submodule reflog format-patch shortlog archive bundle help version symbolic-ref update-ref "
    "for-each-ref merge-base diff-tree name-rev read-tree write-tree commit-tree hash-object "
    "maintenance sparse-checkout range-diff"
).split())


def lexed(command):
    """Return (token, end offset) pairs of the command, one per shell word or operator."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    out = []
    for token in lex:
        out.append((token, lex.instream.tell() - len(lex._pushback_chars)))
    return out


def lex_tokens(command):
    """Return the command's tokens, with heredoc bodies, redirections and separators dropped."""
    out = []
    delimiter = None
    pending = False
    skip = False
    items = lexed(command)
    for i, (token, end) in enumerate(items):
        if pending:
            delimiter, pending = token, False
        elif delimiter is not None:
            if token == delimiter:
                delimiter = None
        elif skip:
            skip = False
        elif token.startswith("<<") and token != "<<<":
            pending = True
        elif REDIRECT_OP.match(token):
            nxt = items[i + 1][0] if i + 1 < len(items) else ""
            skip = not nxt.startswith("(")
            if out and out[-1] is not None and FD.match(out[-1]) and fd_adjacent(command, items, i, out[-1]):
                out.pop()
        else:
            out.append(None if token in SEPARATORS else token)
    return out


def here_strings(command):
    """Return the word after each <<< in the command, skipping heredoc bodies; [] on bad quoting."""
    out = []
    delimiter = None
    pending = False
    take = False
    try:
        items = lexed(command)
    except ValueError:
        return out
    for token, _ in items:
        if pending:
            delimiter, pending = token, False
        elif delimiter is not None:
            if token == delimiter:
                delimiter = None
        elif take:
            out.append(token)
            take = False
        elif token == "<<<":
            take = True
        elif token.startswith("<<"):
            pending = True
    return out


def fd_adjacent(command, items, i, fd):
    """Return True when the descriptor word fd sits directly against the operator items[i]."""
    op, end = items[i]
    start = end - len(op) - (1 if command[end - 1].isspace() else 0)
    return start >= len(fd) and command[start - len(fd):start] == fd


def strip_redirects(words):
    """Drop redirections from whitespace-split words, for input the lexer cannot read."""
    out = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif REDIRECT_WORD.match(word):
            skip = REDIRECT_OP.match(word.lstrip("0123456789")) is not None
        else:
            out.append(word)
    return out


def tokens_of(command):
    """Return the command's tokens, falling back to a plain split on bad quoting."""
    try:
        return lex_tokens(command)
    except ValueError:
        return [None if t in SEPARATORS else t for t in strip_redirects(command.split())]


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
    if sub == "merge":
        return any(flag_name(t) in ("--message", "--file") or re.match(r"^-[mF]", t) for t in tokens)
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


def spans(tokens):
    """Return the argument span of each git, gh or gh-axi command in these tokens."""
    out = []
    for stmt in statements(tokens):
        starts = [i for i, t in enumerate(stmt) if program_of(t)]
        for n, start in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(stmt)
            out.append(stmt[start:end])
    return out


def publish_sites(tokens):
    """Return the argument span of each command in these tokens that publishes text."""
    sites = []
    for span in spans(tokens):
        if program_of(span[0]) == "git":
            if git_publishes(span):
                sites.append(span)
        elif gh_publishes(span):
            sites.append(span)
    return sites


def inner_commands(tokens):
    """Return the script string of each shell -c and eval wrapper in these tokens."""
    out = []
    for stmt in statements(tokens):
        for i, token in enumerate(stmt):
            name = os.path.basename(token)
            if name == "eval" and i + 1 < len(stmt):
                out.append(" ".join(stmt[i + 1:]))
            elif name in SHELLS:
                for j in range(i + 1, len(stmt) - 1):
                    if SHELL_C.match(stmt[j]):
                        out.append(stmt[j + 1])
                        break
    return out


def alias_of(name, root):
    """Return the git alias expansion of a name in this directory, or None."""
    if not os.path.isdir(root):
        return None
    try:
        done = subprocess.run(
            ["git", "-C", root, "config", "--get", "alias." + name],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def alias_commands(tokens, root):
    """Return each git alias call in these tokens rewritten as the command it expands to."""
    out = []
    for span in spans(tokens):
        if program_of(span[0]) != "git":
            continue
        sub = git_subcommand(span)
        if sub is None or sub in GIT_BUILTIN:
            continue
        expansion = alias_of(sub, root)
        if not expansion:
            continue
        rest = shlex.join(span[span.index(sub) + 1:])
        if expansion.startswith("!"):
            out.append(expansion[1:] + " " + rest)
        else:
            out.append("git " + expansion + " " + rest)
    return out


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
    if TRAILER.search(text):
        out.append("a Co-Authored-By trailer")
    if NOREPLY.search(text):
        out.append("the address noreply@anthropic.com")
    if GENERATED.search(text):
        out.append("a Generated with Claude footer")
    if ROBOT.search(text):
        out.append("a robot emoji Generated line")
    return out


def piped_paths(command, root):
    """Return the files a cat or a < redirect in this command names."""
    names = CAT_READ.findall(command) + REDIRECT_READ.findall(command)
    return [os.path.join(root, os.path.expanduser(n)) for n in names if n != "-"]


def refusal(command, cwd, depth=0):
    """Return the reason this command, or a shell or alias form inside it, may not publish."""
    tokens = tokens_of(command)
    why = direct_refusal(command, cwd, tokens)
    if why or depth >= MAX_DEPTH:
        return why
    root = base_dir(command, cwd)
    for inner in inner_commands(tokens) + alias_commands(tokens, root):
        why = refusal(inner, root, depth + 1)
        if why:
            return why
    return None


def direct_refusal(command, cwd, tokens):
    """Return the reason this command's own publishing sites carry attribution, or None."""
    sites = publish_sites(tokens)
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
    for path in piped_paths(command, root):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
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
