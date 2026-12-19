"""PreToolUse Bash hook: refuse a direct `coderabbit review` or `cr review`.

Input: hook JSON on stdin. Looks at real command words only, through env,
timeout, nohup, nice, command, exec and time wrappers, `sh -c` and `bash -c`
scripts, and after &&, ;, | separators. Exit 2 with a reason on stderr when a
review would run outside review_queue.py. Unparseable input blocks.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import no_agent_attribution as na

REVIEWERS = ("coderabbit", "cr")
WRAPPERS = ("env", "timeout", "nohup", "nice", "command", "exec", "time", "stdbuf", "sudo")
MAX_DEPTH = 4
REASON = "Blocked: run CodeRabbit through the queue: review_queue.py enqueue ... then review_queue.py run."


def is_assignment(token):
    """Return True for a NAME=value environment assignment."""
    name, eq, _ = token.partition("=")
    return bool(eq) and name.replace("_", "a").isalnum() and not name[0].isdigit()


def command_word(stmt):
    """Return (index, name) of the first real command word in a statement."""
    i = 0
    while i < len(stmt):
        tok = stmt[i]
        name = os.path.basename(tok)
        if is_assignment(tok):
            i += 1
        elif name in WRAPPERS:
            i += 1
            while i < len(stmt) and (stmt[i].startswith("-") or is_assignment(stmt[i]) or (name == "timeout" and stmt[i][:1].isdigit())):
                i += 1
        else:
            return i, name
    return None


def reviews(stmt):
    """Return True when a statement runs `coderabbit review` or `cr review`."""
    found = command_word(stmt)
    if not found:
        return False
    i, name = found
    return name in REVIEWERS and "review" in stmt[i + 1:]


def blocked(command, depth=0):
    """Return True when the command, or a script nested in it, runs a review."""
    assert depth <= MAX_DEPTH
    tokens = na.tokens_of(command)
    if any(reviews(s) for s in na.statements(tokens)):
        return True
    inner = na.inner_commands(tokens)
    if inner and depth == MAX_DEPTH:
        return True
    return any(blocked(i, depth + 1) for i in inner)


def main():
    try:
        payload = json.load(sys.stdin)
        command = payload["tool_input"]["command"]
        assert isinstance(command, str)
    except (ValueError, KeyError, TypeError, AssertionError):
        print("Blocked: coderabbit_guard could not parse the hook input.", file=sys.stderr)
        return 2
    if blocked(command):
        print(REASON, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
