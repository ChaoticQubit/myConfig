"""Cap live subagents per session. Events: PreToolUse, PostToolUse, PostToolUseFailure
on the Agent tool, SubagentStart and SubagentStop.

PreToolUse is the only event that can refuse, so it counts live agents plus spawns
still pending, and exits 2 when one more would pass AGENT_CAP (default 15). A pending
spawn is keyed by tool_use_id; SubagentStart swaps the oldest pending for its agent_id.
State: ${AGENT_CAP_DIR:-~/.cache/agent-cap}/<session_id>.json, edited under flock.
"""
import fcntl
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

DEFAULT_CAP = 15
AGENT_TTL = 24 * 3600
PENDING_TTL = 600
SESSION_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
SPAWN_TOOLS = ("Agent", "Task")


def state_dir():
    return Path(os.environ.get("AGENT_CAP_DIR") or Path.home() / ".cache" / "agent-cap")


def cap():
    raw = os.environ.get("AGENT_CAP", "")
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_CAP


def prune(state, now):
    state["agents"] = {k: t for k, t in state["agents"].items() if now - t < AGENT_TTL}
    state["pending"] = {k: t for k, t in state["pending"].items() if now - t < PENDING_TTL}


def load(path):
    try:
        data = json.loads(path.read_text())
        agents, pending = data["agents"], data["pending"]
        assert isinstance(agents, dict) and isinstance(pending, dict)
        return {"agents": agents, "pending": pending}
    except (OSError, ValueError, KeyError, AssertionError):
        return {"agents": {}, "pending": {}}


def live(state):
    return len(state["agents"]) + len(state["pending"])


def handle(event, payload, state, now):
    """Apply one event to state; return a refusal message or None."""
    if event == "PreToolUse":
        if live(state) >= cap():
            return "agent cap: %d agents already live in this session, the cap is %d" % (live(state), cap())
        state["pending"][str(payload.get("tool_use_id") or uuid.uuid4())] = now
    elif event in ("PostToolUse", "PostToolUseFailure"):
        state["pending"].pop(str(payload.get("tool_use_id")), None)
        response = payload.get("tool_response")
        if event == "PostToolUse" and isinstance(response, dict) and response.get("status") == "completed":
            state["agents"].pop(str(response.get("agentId")), None)
    elif event == "SubagentStart":
        agent_id = str(payload.get("agent_id"))
        if agent_id not in state["agents"]:
            if state["pending"]:
                state["pending"].pop(min(state["pending"], key=state["pending"].get))
            state["agents"][agent_id] = now
    elif event == "SubagentStop":
        state["agents"].pop(str(payload.get("agent_id")), None)
    assert live(state) >= 0
    return None


def main():
    try:
        payload = json.loads(sys.stdin.read())
        assert isinstance(payload, dict)
        event = payload["hook_event_name"]
        session = payload["session_id"]
        assert SESSION_ID.match(session)
    except (ValueError, KeyError, AssertionError, TypeError):
        print("agent_cap: unreadable hook payload", file=sys.stderr)
        return 2
    if event in ("PreToolUse", "PostToolUse", "PostToolUseFailure") and payload.get("tool_name") not in SPAWN_TOOLS:
        return 0
    refusing = event == "PreToolUse"
    try:
        directory = state_dir()
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / (session + ".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = directory / (session + ".json")
            state = load(path)
            now = time.time()
            prune(state, now)
            message = handle(event, payload, state, now)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state))
            os.replace(tmp, path)
    except OSError as error:
        print("agent_cap: state unavailable: %s" % error, file=sys.stderr)
        return 2 if refusing else 0
    if message:
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
