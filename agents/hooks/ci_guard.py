"""PreToolUse Write|Edit|MultiEdit hook: gate nuclei and paid-API runs in CI.

Input: hook JSON on stdin (cwd, tool_name, tool_input). For a .yml or .yaml
file under .github/workflows/ the resulting text is computed (Write content,
Edit and MultiEdit applied to the file on disk) and checked. Exit 2 with a
reason on stderr when a uses: or run: value names nuclei, or when a job
references a paid-API secret and either the workflow has a schedule trigger
or that job has no environment: key. Paid names come from CI_GUARD_PAID_SECRETS
(comma separated substrings) or a built-in vendor list. Exit 0 otherwise.
"""
import json
import os
import re
import sys

DEFAULT_PAID = (
    "ANTHROPIC", "OPENAI", "GEMINI", "GOOGLE_AI", "MISTRAL", "COHERE", "GROQ",
    "DEEPSEEK", "XAI", "PERPLEXITY", "REPLICATE", "TOGETHER",
)
SECRET_REF = re.compile(r"secrets\s*(?:\.\s*([A-Za-z0-9_]+)|\[\s*['\"]([A-Za-z0-9_]+)['\"]\s*\])")
STEP_KEY = re.compile(r"(?:^|[\s{,-])(uses|run)\s*:\s*(.*)$")
BLOCK_SCALAR = re.compile(r"^[|>][+-]?\d*\s*(?:#.*)?$")
NUCLEI = re.compile(r"\bnuclei\b", re.I)
KEY_LINE = re.compile(r"^(\s*)(?:-\s+)?(?:\"([^\"]+)\"|'([^']+)'|([^\s:#'\"][^:#]*?))\s*:(?:\s|$)")
EDIT_TOOLS = ("Write", "Edit", "MultiEdit")


def indent_of(line):
    """Return the count of leading spaces on a line."""
    return len(line) - len(line.lstrip(" "))


def is_blank(line):
    """Return True for an empty or comment-only line."""
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def paid_names():
    """Return the upper-case substrings that mark a secret as a paid-API key."""
    raw = os.environ.get("CI_GUARD_PAID_SECRETS")
    if raw is not None and raw.strip():
        return tuple(n.strip().upper() for n in raw.split(",") if n.strip())
    return DEFAULT_PAID


def paid_refs(lines):
    """Return the paid-API secret names referenced in these lines, comments skipped."""
    names = paid_names()
    out = []
    for line in lines:
        if line.lstrip().startswith("#"):
            continue
        code = re.sub(r"\s#.*$", "", line)
        for m in SECRET_REF.finditer(code):
            name = m.group(1) or m.group(2)
            if any(p in name.upper() for p in names):
                out.append(name)
    return out


def uses_nuclei(lines):
    """Return True when a uses: or run: value, block scalar bodies included, names nuclei."""
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.lstrip().startswith("#"):
            continue
        m = STEP_KEY.search(line)
        if not m:
            continue
        value = m.group(2)
        if BLOCK_SCALAR.match(value.strip()):
            base = indent_of(line)
            body = []
            while i < len(lines) and (not lines[i].strip() or indent_of(lines[i]) > base):
                body.append(lines[i])
                i += 1
            value = "\n".join(body)
        if NUCLEI.search(value):
            return True
    return False


def has_schedule(lines):
    """Return True when the top-level on: trigger includes schedule, in any YAML form."""
    for n, line in enumerate(lines):
        m = re.match(r"^[\"']?on[\"']?\s*:(.*)$", line)
        if not m:
            continue
        inline = re.sub(r"\s#.*$", "", m.group(1)).strip()
        if inline:
            return bool(re.search(r"\bschedule\b", inline))
        child = None
        for rest in lines[n + 1:]:
            if is_blank(rest):
                continue
            if indent_of(rest) == 0:
                break
            child = indent_of(rest) if child is None else child
            if indent_of(rest) == child and re.match(r"^\s*(?:-\s*)?[\"']?schedule[\"']?\s*(?::|$)", rest):
                return True
        return False
    return False


def split_jobs(lines):
    """Return (top-level lines, [(job lines)]) with jobs found by indentation under jobs:."""
    start = next((n for n, l in enumerate(lines) if re.match(r"^jobs\s*:\s*(?:#.*)?$", l)), None)
    if start is None:
        return lines, []
    end = len(lines)
    for n in range(start + 1, len(lines)):
        if not is_blank(lines[n]) and indent_of(lines[n]) == 0:
            end = n
            break
    outside = lines[:start] + lines[end:]
    job_indent = None
    jobs = []
    for line in lines[start + 1:end]:
        if is_blank(line):
            if jobs:
                jobs[-1].append(line)
            continue
        job_indent = indent_of(line) if job_indent is None else job_indent
        if indent_of(line) == job_indent and KEY_LINE.match(line):
            jobs.append([line])
        elif jobs:
            jobs[-1].append(line)
    return outside, jobs


def has_environment(job):
    """Return True when a job has a direct environment: key."""
    child = None
    for line in job[1:]:
        if is_blank(line):
            continue
        child = indent_of(line) if child is None else child
        if indent_of(line) == child and re.match(r"^\s*environment\s*:", line):
            return True
    return False


def job_name(job):
    """Return the job's key."""
    m = KEY_LINE.match(job[0])
    return m.group(2) or m.group(3) or m.group(4)


def violation(text):
    """Return the reason this workflow text breaks the CI rules, or None."""
    lines = text.splitlines()
    if uses_nuclei(lines):
        return "a uses: or run: value names nuclei, which does not run in CI"
    outside, jobs = split_jobs(lines)
    scheduled = has_schedule(lines)
    shared = paid_refs(outside)
    if shared and (scheduled or not jobs or any(not has_environment(j) for j in jobs)):
        return "paid-API secret %s is used by the whole workflow without an environment: gate on every job or with a schedule" % shared[0]
    for job in jobs:
        refs = paid_refs(job)
        if refs and scheduled:
            return "job %s uses paid-API secret %s in a workflow with a schedule: trigger" % (job_name(job), refs[0])
        if refs and not has_environment(job):
            return "job %s uses paid-API secret %s without an environment: key" % (job_name(job), refs[0])
    return None


def read_text(path):
    """Return the text of a file, or None when it does not exist."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def apply_edit(text, edit):
    """Apply one old_string to new_string edit, honouring replace_all."""
    old, new = edit.get("old_string"), edit.get("new_string")
    assert isinstance(old, str) and isinstance(new, str), "edit strings must be str"
    if not old or old not in text:
        return text if old else new
    return text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)


def resulting_text(tool, tool_input, path):
    """Return the file text after this tool call, or None when the call cannot change it."""
    if tool == "Write":
        content = tool_input.get("content")
        assert isinstance(content, str), "Write content must be str"
        return content
    current = read_text(path)
    edits = tool_input.get("edits") if tool == "MultiEdit" else [tool_input]
    assert isinstance(edits, list), "MultiEdit edits must be a list"
    if current is None:
        if tool == "Edit" and not tool_input.get("old_string"):
            return tool_input.get("new_string", "")
        return None
    for edit in edits:
        current = apply_edit(current, edit)
    return current


def is_workflow(path):
    """Return True for a .yml or .yaml file under a .github/workflows/ folder."""
    norm = path.replace(os.sep, "/")
    return norm.lower().endswith((".yml", ".yaml")) and "/.github/workflows/" in "/" + norm


def main():
    payload = json.load(sys.stdin, strict=False)
    tool = payload.get("tool_name")
    if tool not in EDIT_TOOLS:
        return 0
    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path", "")
    cwd = payload.get("cwd") or os.getcwd()
    full = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    if not path or not is_workflow(full):
        return 0
    text = resulting_text(tool, tool_input, full)
    why = violation(text) if text is not None else None
    if why:
        print("Blocked: %s (%s). Run it locally or gate the job behind a protected environment." % (why, path), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:
        print("Blocked: the CI check raised %s." % type(err).__name__, file=sys.stderr)
        sys.exit(2)
