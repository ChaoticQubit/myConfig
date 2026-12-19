"""Tests for review_queue.py: a fake CodeRabbit binary emits canned JSONL."""
import fcntl
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import review_queue as rq

COMPLETE = json.dumps({"type": "complete", "findings": 0})
RATE = json.dumps({"type": "error", "errorType": "rate_limit", "metadata": {"waitTime": "28 minutes"}})
WS = json.dumps({"type": "error", "errorType": "unknown", "message": "Connection failed: WebSocket closed"})
CAPTURE = {}


def exe(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True, text=True).stdout.strip()


def setup(outputs):
    """Make a queue dir, a git worktree, a fake binary replaying outputs, and a fake recorder."""
    root = Path(tempfile.mkdtemp())
    wt = root / "wt"
    wt.mkdir()
    git(wt, "init", "-b", "x")
    (wt / "a").write_text("a")
    git(wt, "add", ".")
    git(wt, "commit", "-m", "one")
    base = git(wt, "rev-parse", "HEAD")
    (wt / "a").write_text("b")
    git(wt, "commit", "-am", "two")
    head = git(wt, "rev-parse", "HEAD")
    fake = root / "fake"
    fake.mkdir()
    for n, text in enumerate(outputs, 1):
        (fake / f"out.{n}").write_text(text + "\n")
    binary = exe(root / "cr", f'''D={fake}
n=$(cat $D/n 2>/dev/null || echo 0); n=$((n+1)); echo $n > $D/n
echo "$PWD $*" >> $D/calls
f=$D/out.$n; [ -f $f ] || f=$D/out.{len(outputs)}
cat $f
''')
    here = root / "bin"
    here.mkdir()
    (here / "review_record.py").write_text(
        "import sys\nopen(sys.argv[0] + '.log', 'a').write(' '.join(sys.argv[1:]) + '\\n')\nsys.exit(0)\n")
    os.environ["REVIEW_QUEUE_DIR"] = str(root / "q")
    os.environ["REVIEW_QUEUE_CODERABBIT"] = binary
    rq.HERE = here
    slept = []
    rq.sleep = slept.append
    return root, wt, base, head, slept, fake


def enqueue(root, wt, base, head, priority="new", version=None, name="o"):
    argv = ["enqueue", "--priority", priority, "--base", base, "--head", head, "--worktree", str(wt), "--out", str(root / name)]
    if version:
        argv += ["--version", version]
    with redirect_stdout(io.StringIO()):
        assert rq.main(argv) == 0


def run_all():
    with redirect_stdout(io.StringIO()) as buf:
        assert rq.main(["run"]) == 0
    return buf.getvalue()


def states():
    return [j["state"] for _, j in rq.load_jobs(rq.queue_dir())]


def test_parse_wait():
    assert rq.parse_wait("28 minutes") == 1680
    assert rq.parse_wait("45 seconds") == 45
    assert rq.parse_wait("1 hour") == 3600
    assert rq.parse_wait("1 hour 5 minutes") == 3900
    assert rq.parse_wait("soon") == rq.DEFAULT_WAIT


def test_priority_and_version_order():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    enqueue(root, wt, base, head, "new", "1.10.0", "a")
    enqueue(root, wt, base, head, "recheck", "2.0.0", "b")
    enqueue(root, wt, base, head, "new", "1.9.0", "c")
    enqueue(root, wt, base, head, "release", "9.0.0", "d")
    enqueue(root, wt, base, head, "new", None, "e")
    enqueue(root, wt, base, head, "new", "1.9.0", "f")
    order = []
    while (picked := rq.next_job(rq.queue_dir())):
        path, job = picked
        order.append(Path(job["out"]).name)
        job["state"] = "done"
        rq.write_job(path, job)
    assert order == ["d", "b", "c", "f", "a", "e"], order


def test_done_records_review():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    enqueue(root, wt, base, head)
    run_all()
    assert states() == ["done"]
    calls = (fake / "calls").read_text().splitlines()
    assert len(calls) == 1 and f"review --agent --committed --base-commit {base}" in calls[0]
    assert os.path.realpath(calls[0].split()[0]) == os.path.realpath(wt)
    log = (rq.HERE / "review_record.py.log").read_text()
    assert f"add --kind coderabbit --base {base} --head {head} --evidence {root / 'o'}" in log
    assert "complete" in (root / "o").read_text()


def test_rate_limit_waits_then_retries_same_job():
    root, wt, base, head, slept, fake = setup([RATE, RATE, COMPLETE])
    enqueue(root, wt, base, head)
    run_all()
    assert slept == [1680, 1680]
    assert states() == ["done"]
    assert len((fake / "calls").read_text().splitlines()) == 3


def test_transient_retries_twice_then_fails():
    root, wt, base, head, slept, fake = setup([WS])
    enqueue(root, wt, base, head)
    run_all()
    assert states() == ["failed"]
    assert len((fake / "calls").read_text().splitlines()) == 3
    assert slept == []
    assert not (rq.HERE / "review_record.py.log").exists()


def test_transient_then_success():
    root, wt, base, head, slept, fake = setup([WS, COMPLETE])
    enqueue(root, wt, base, head)
    run_all()
    assert states() == ["done"]


def test_head_mismatch_refused():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    enqueue(root, wt, base, base)
    run_all()
    assert states() == ["failed"]
    assert not (fake / "calls").exists()


def test_missing_recorder_fails_job():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    (rq.HERE / "review_record.py").unlink()
    enqueue(root, wt, base, head)
    out = run_all()
    assert states() == ["failed"]
    assert "review_record.py missing" in out


def test_second_runner_exits_at_once():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    enqueue(root, wt, base, head)
    with open(rq.queue_dir() / "runner.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = run_all()
    assert "another runner" in out
    assert states() == ["queued"]
    assert not (fake / "calls").exists()
    run_all()
    assert states() == ["done"]


def test_enqueue_rejects_bad_version_and_status_lists():
    root, wt, base, head, slept, fake = setup([COMPLETE])
    with redirect_stdout(io.StringIO()):
        assert rq.main(["enqueue", "--priority", "new", "--version", "v1", "--base", base, "--head", head, "--worktree", str(wt), "--out", "x"]) == 2
    enqueue(root, wt, base, head, "release", "1.0.0")
    with redirect_stdout(io.StringIO()) as buf:
        rq.main(["status"])
    assert "queued release v=1.0.0" in buf.getvalue()


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except Exception as e:
                failed += 1
                print("FAIL", name, repr(e))
    print(f"{failed} failed")
    sys.exit(1 if failed else 0)
