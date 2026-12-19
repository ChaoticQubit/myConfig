"""Tests for coderabbit_guard.py: each case is fed real hook JSON on stdin."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def run(command):
    payload = {"tool_name": "Bash", "cwd": "/tmp", "tool_input": {"command": command}}
    p = subprocess.run([sys.executable, str(HERE / "coderabbit_guard.py")], input=json.dumps(payload), capture_output=True, text=True)
    return p.returncode, p.stderr


BLOCKED = [
    "coderabbit review",
    "cr review --agent --committed",
    "coderabbit review --agent --committed --base-commit abc",
    "/opt/homebrew/bin/coderabbit review",
    "env coderabbit review",
    "env FOO=1 -i cr review",
    "FOO=1 coderabbit review",
    "timeout 600 coderabbit review --agent",
    "timeout -k 5 30 cr review",
    "nohup coderabbit review",
    "sh -c 'coderabbit review'",
    "bash -c \"cd x && cr review --agent\"",
    "bash -lc 'timeout 9 coderabbit review'",
    "sh -c \"bash -c 'cr review'\"",
    "git status && coderabbit review",
    "git status; cr review",
    "echo hi | coderabbit review",
    "cd x && env cr review --agent | tee out",
    "eval 'coderabbit review'",
]
ALLOWED = [
    "coderabbit auth status",
    "coderabbit --help",
    "cr --version",
    "git status",
    "echo coderabbit review",
    "grep 'cr review' notes.md",
    "cat <<'EOF'\ncoderabbit review\nEOF",
    "python3 review_queue.py enqueue --priority new",
    "python3 review_queue.py run",
    "sh -c 'echo coderabbit review'",
    "git commit -m 'run coderabbit review later'",
]


def test_blocked_forms():
    for cmd in BLOCKED:
        code, err = run(cmd)
        assert code == 2, cmd
        assert "review_queue.py enqueue" in err, cmd


def test_allowed_forms():
    for cmd in ALLOWED:
        assert run(cmd)[0] == 0, cmd


def test_unparseable_input_blocks():
    p = subprocess.run([sys.executable, str(HERE / "coderabbit_guard.py")], input="not json", capture_output=True, text=True)
    assert p.returncode == 2
    p = subprocess.run([sys.executable, str(HERE / "coderabbit_guard.py")], input=json.dumps({"tool_input": {}}), capture_output=True, text=True)
    assert p.returncode == 2


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                failed += 1
                print("FAIL", name, e)
    print(f"{failed} failed")
    sys.exit(1 if failed else 0)
