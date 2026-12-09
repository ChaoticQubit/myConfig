"""SessionStart and Stop hook: report layout violations of the project the session works in.

Input: hook JSON on stdin (hook_event_name, cwd, stop_hook_active). Finds the
first-level folder of a projects root (env PROJECT_ROOTS, colon-separated,
default ~/CrazyAgent) that holds cwd and runs workflow/project_layout.check on
it. SessionStart adds the violations as context; Stop blocks once. Any error
or a cwd outside every root prints nothing and exits 0.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "workflow"))
import project_layout

FIX = (
    "Fix: worktrees belong in <project>/.claude/worktrees/<name>; folders move inside the project; "
    "push or move unpushed work before removing anything; delete only through workflow/cleanup.py "
    "after the owner reviews `cleanup.py show`."
)


def roots():
    """Return the real paths of the projects roots from PROJECT_ROOTS or the default."""
    raw = os.environ.get("PROJECT_ROOTS") or os.path.expanduser("~/CrazyAgent")
    return [os.path.realpath(os.path.expanduser(r)) for r in raw.split(":") if r]


def find_project(cwd):
    """Return (root, project folder) for the first-level folder of a root holding cwd, or None."""
    real = os.path.realpath(cwd)
    for root in roots():
        if real != root and project_layout.inside(real, root):
            name = os.path.relpath(real, root).split(os.sep)[0]
            assert name not in ("", ".", "..")
            return root, os.path.join(root, name)
    return None


def belongs(v, project):
    """Return True when violation v concerns the project folder."""
    if project_layout.inside(v["path"], project):
        return True
    if project in (v.get("project"), v.get("repo")):
        return True
    if v["rule"] == "sibling":
        name = os.path.basename(project).lower()
        base = os.path.basename(v["path"]).lower()
        return base.startswith(name + "-") or base.startswith(name + "_")
    return False


def report(found):
    """Return the text listing each violation and the fix rule."""
    lines = [f"layout violation [{v['rule']}] {v['path']}: {v['reason']}" for v in found]
    return "\n".join(lines + [FIX])


def main():
    """Print the hook output for the event; return 0 always."""
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name")
    if event not in ("SessionStart", "Stop") or not payload.get("cwd"):
        return 0
    if event == "Stop" and payload.get("stop_hook_active") is True:
        return 0
    hit = find_project(payload["cwd"])
    if hit is None:
        return 0
    root, project = hit
    found = [v for v in project_layout.check([root]) if belongs(v, project)]
    if not found:
        return 0
    text = report(found)
    if event == "SessionStart":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    else:
        print(json.dumps({"decision": "block", "reason": text}))
    return 0


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
