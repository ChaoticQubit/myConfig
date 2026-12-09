"""SessionStart hook: load the lessons indexes into the session context.

Input: hook JSON on stdin (cwd). Prints hookSpecificOutput.additionalContext
with one line per lesson from the global and the repo index. Prints nothing
when no index has rows. Always exits 0.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lessons_lib


def main():
    payload = json.load(sys.stdin)
    lines = []
    for path in lessons_lib.index_files(payload.get("cwd") or os.getcwd()):
        for r in lessons_lib.rows(path):
            lines.append(f"- {r['id']}: {r['trigger']} (guard: {r['guard']}, {r['status']})")
    if lines:
        text = "Lessons index. Each entry is a mistake made twice. Read the lesson file before the matching work.\n" + "\n".join(lines)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
