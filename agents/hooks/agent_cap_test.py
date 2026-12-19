"""Tests for agent_cap.py with payload shapes from the Claude Code hooks docs."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def fire(d, payload, cap=None):
    env = {**os.environ, "AGENT_CAP_DIR": d}
    env.pop("AGENT_CAP", None)
    if cap:
        env["AGENT_CAP"] = str(cap)
    p = subprocess.run([sys.executable, str(HERE / "agent_cap.py")], input=json.dumps(payload) if isinstance(payload, dict) else payload,
                       capture_output=True, text=True, env=env)
    return p.returncode, p.stderr


def pre(n, sid="s1"):
    return {"session_id": sid, "cwd": "/x", "hook_event_name": "PreToolUse", "tool_name": "Agent",
            "tool_input": {"prompt": "p", "description": "d", "subagent_type": "Explore"}, "tool_use_id": "toolu_%s" % n}


def start(a, sid="s1"):
    return {"session_id": sid, "cwd": "/x", "hook_event_name": "SubagentStart", "agent_id": a, "agent_type": "Explore"}


def stop(a, sid="s1"):
    return {"session_id": sid, "cwd": "/x", "hook_event_name": "SubagentStop", "stop_hook_active": False, "agent_id": a,
            "agent_type": "Explore", "agent_transcript_path": "/t", "last_assistant_message": "done",
            "background_tasks": [], "session_crons": []}


def post(n, agent, status, sid="s1"):
    return {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "toolu_%s" % n,
            "tool_input": {}, "tool_response": {"status": status, "agentId": agent}}


def state(d, sid="s1"):
    return json.loads((Path(d) / (sid + ".json")).read_text())


def test_sixteenth_refused_with_count_and_cap():
    d = tempfile.mkdtemp()
    for i in range(15):
        assert fire(d, pre(i))[0] == 0
    code, err = fire(d, pre(99))
    assert code == 2 and "15" in err and "cap" in err


def test_start_replaces_pending_so_no_double_count():
    d = tempfile.mkdtemp()
    for i in range(15):
        assert fire(d, pre(i))[0] == 0
        assert fire(d, start("a%d" % i))[0] == 0
    s = state(d)
    assert len(s["agents"]) == 15 and not s["pending"]
    assert fire(d, pre(99))[0] == 2


def test_stop_frees_one_slot_and_repeat_stop_frees_none():
    d = tempfile.mkdtemp()
    for i in range(15):
        fire(d, pre(i))
        fire(d, start("a%d" % i))
    assert fire(d, stop("a0"))[0] == 0
    assert fire(d, stop("a0"))[0] == 0
    assert fire(d, stop("unknown"))[0] == 0
    assert fire(d, pre(100))[0] == 0
    assert fire(d, pre(101))[0] == 2


def test_resumed_start_with_known_id_is_idempotent():
    d = tempfile.mkdtemp()
    fire(d, pre(1))
    fire(d, start("a1"))
    fire(d, start("a1"))
    assert len(state(d)["agents"]) == 1


def test_post_clears_failed_spawn_and_completed_agent():
    d = tempfile.mkdtemp()
    fire(d, pre(1))
    failure = {**pre(1), "hook_event_name": "PostToolUseFailure"}
    assert fire(d, failure)[0] == 0
    assert state(d)["pending"] == {}
    fire(d, pre(2))
    fire(d, start("a2"))
    fire(d, post(2, "a2", "async_launched"))
    assert "a2" in state(d)["agents"]
    fire(d, post(2, "a2", "completed"))
    assert state(d)["agents"] == {}


def test_env_cap_override_and_sessions_isolated():
    d = tempfile.mkdtemp()
    assert fire(d, pre(1), cap=2)[0] == 0
    assert fire(d, pre(2), cap=2)[0] == 0
    code, err = fire(d, pre(3), cap=2)
    assert code == 2 and "cap is 2" in err
    assert fire(d, pre(3, sid="other"), cap=2)[0] == 0


def test_old_entries_dropped():
    d = tempfile.mkdtemp()
    old = {"agents": {"a%d" % i: 1.0 for i in range(15)}, "pending": {"t": 1.0}}
    (Path(d) / "s1.json").write_text(json.dumps(old))
    assert fire(d, pre(1))[0] == 0
    assert list(state(d)["agents"]) == []


def test_other_tools_ignored_and_stop_never_blocks():
    d = tempfile.mkdtemp()
    bash = {**pre(1), "tool_name": "Bash"}
    assert fire(d, bash)[0] == 0 and not (Path(d) / "s1.json").exists()
    assert fire(d, stop("x"))[0] == 0


def test_unreadable_payload_blocks():
    d = tempfile.mkdtemp()
    assert fire(d, "not json")[0] == 2
    assert fire(d, {"hook_event_name": "PreToolUse"})[0] == 2
    assert fire(d, {**pre(1), "session_id": "../x"})[0] == 2


def test_corrupt_state_resets():
    d = tempfile.mkdtemp()
    (Path(d) / "s1.json").write_text("{")
    assert fire(d, pre(1))[0] == 0


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
