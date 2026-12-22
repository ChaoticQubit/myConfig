"""UserPromptSubmit hook: point build, fix and change prompts at pstack poteto-mode.

Input: hook JSON on stdin (prompt). When the pstack model rule is installed
and the prompt asks for work, prints hookSpecificOutput.additionalContext
naming the newest installed poteto-mode SKILL.md. Prints nothing otherwise,
including while the rule file is absent. Always exits 0.
"""
import glob
import json
import os
import re
import sys

INTENT = re.compile(r"\b(fix|build|implement|add|change|refactor|investigate|debug|create|write|update|migrate|optimi[sz]e|rewrite|ship|continue|resume|handoff|work on|finish)\b", re.I)


def newest_skill(cache):
    """Return the poteto-mode SKILL.md of the highest installed pstack version, or None."""
    found = glob.glob(os.path.join(cache, "*", "skills", "poteto-mode", "SKILL.md"))
    key = lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"\D+", p.split(os.sep)[-4])]
    return max(found, key=key) if found else None


def main():
    payload = json.load(sys.stdin)
    prompt = payload.get("prompt", "").strip()
    rules = os.environ.get("PSTACK_RULES", os.path.expanduser("~/.claude/rules/pstack-models.md"))
    cache = os.environ.get("PSTACK_CACHE", os.path.expanduser("~/.claude/plugins/cache/cursor-plugins/pstack"))
    if prompt.startswith("/") or not INTENT.search(prompt) or not os.path.isfile(rules):
        return 0
    skill = newest_skill(cache)
    if skill is None:
        return 0
    text = f"This request is work. Run it through pstack poteto-mode: read {skill} in full and follow it, including its playbook choice and subagent rules."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
