"""Single prioritized queue for CodeRabbit reviews.

`enqueue` writes one job file, `run` is the only runner (exclusive flock) that
executes jobs by priority, then older version, then enqueue time, waits out
rate limits, retries transient errors twice and records the result through
review_record.py. `status` lists jobs. Binary: env REVIEW_QUEUE_CODERABBIT.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIORITY = {"release": 0, "recheck": 1, "new": 2}
VERSION = re.compile(r"^\d+(\.\d+)*$")
UNIT = {"hour": 3600, "minute": 60, "second": 1}
DURATION = re.compile(r"(\d+)\s*(hour|minute|second)s?", re.I)
DEFAULT_WAIT = 60
TRANSIENT_RETRIES = 2
MAX_RATE_WAITS = 24
sleep = time.sleep


def queue_dir():
    """Return the coderabbit queue directory, creating it."""
    root = os.environ.get("REVIEW_QUEUE_DIR") or os.path.expanduser("~/.cache/review-queue")
    d = Path(root) / "coderabbit"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_job(path, job):
    """Write a job atomically."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(job, indent=2) + "\n")
    os.replace(tmp, path)


def load_jobs(d):
    """Return (path, job) pairs for every readable job file."""
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append((p, json.loads(p.read_text())))
        except (OSError, ValueError):
            continue
    return out


def version_key(version):
    """Sort key: numeric dotted versions ascending, a missing version last."""
    if not version:
        return (1, ())
    return (0, tuple(int(x) for x in version.split(".")))


def job_key(job):
    """Sort key for the next job: priority, older version, enqueue time."""
    return (PRIORITY[job["priority"]], version_key(job.get("version")), job["enqueued_ns"])


def next_job(d):
    """Return the (path, job) pair to run next, or None."""
    queued = [(p, j) for p, j in load_jobs(d) if j.get("state") == "queued"]
    return min(queued, key=lambda pj: job_key(pj[1])) if queued else None


def parse_wait(text):
    """Return seconds in a wait text like '1 hour 5 minutes'; a default when unreadable."""
    total = sum(int(n) * UNIT[u.lower()] for n, u in DURATION.findall(str(text or "")))
    return total if total > 0 else DEFAULT_WAIT


def parse_events(text):
    """Return the JSON object events in a JSONL text, skipping other lines."""
    events = []
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            events.append(ev)
    return events


def classify(events):
    """Return ('complete', None), ('rate_limit', seconds) or ('error', message)."""
    for ev in events:
        if ev.get("type") != "error":
            continue
        meta = ev.get("metadata") or {}
        kind = ev.get("errorType") or meta.get("errorType")
        if kind == "rate_limit":
            return "rate_limit", parse_wait(meta.get("waitTime") or ev.get("waitTime"))
        return "error", str(ev.get("message") or ev.get("error") or kind or "error event")
    if any(ev.get("type") == "complete" for ev in events):
        return "complete", None
    return "error", "no complete event in output"


def head_of(worktree):
    """Return HEAD of a worktree, or None."""
    p = subprocess.run(["git", "-C", worktree, "rev-parse", "HEAD"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def run_review(job):
    """Run the CodeRabbit binary for a job and return (exit code, stdout)."""
    binary = os.environ.get("REVIEW_QUEUE_CODERABBIT", "coderabbit")
    p = subprocess.run(
        [binary, "review", "--agent", "--committed", "--base-commit", job["base"]],
        cwd=job["worktree"], capture_output=True, text=True,
    )
    return p.returncode, p.stdout


def record(job):
    """Call review_record.py add; return an error message or None."""
    script = HERE / "review_record.py"
    if not script.is_file():
        return f"review_record.py missing at {script}"
    p = subprocess.run(
        [sys.executable, str(script), "add", "--kind", "coderabbit", "--base", job["base"],
         "--head", job["head"], "--evidence", job["out"]],
        cwd=job["worktree"], capture_output=True, text=True,
    )
    if p.returncode != 0:
        return f"review_record.py add failed: {(p.stderr or p.stdout).strip()}"
    return None


def finish(path, job, state, message=""):
    """Persist a job's final state."""
    job["state"], job["message"] = state, message
    write_job(path, job)
    print(f"{job['id']} {state} {message}".rstrip())


def execute(path, job):
    """Run one job to done or failed, sleeping on rate limits and retrying transients."""
    job["state"] = "running"
    write_job(path, job)
    if head_of(job["worktree"]) != job["head"]:
        return finish(path, job, "failed", "worktree HEAD does not match the job head")
    waits = 0
    while True:
        job["attempts"] = job.get("attempts", 0) + 1
        write_job(path, job)
        try:
            code, stdout = run_review(job)
        except OSError as e:
            return finish(path, job, "failed", f"cannot run coderabbit: {e}")
        Path(job["out"]).write_text(stdout)
        kind, detail = classify(parse_events(stdout))
        if kind == "complete":
            err = record(job)
            return finish(path, job, "failed", err) if err else finish(path, job, "done")
        if kind == "rate_limit":
            waits += 1
            if waits > MAX_RATE_WAITS:
                return finish(path, job, "failed", "rate limit did not clear")
            sleep(detail)
            continue
        job["transient"] = job.get("transient", 0) + 1
        if job["transient"] > TRANSIENT_RETRIES:
            return finish(path, job, "failed", detail)


def cmd_enqueue(a):
    """Write one job file and print its path."""
    if a.version and not VERSION.match(a.version):
        print(f"bad version {a.version!r}: use dotted numbers", file=sys.stderr)
        return 2
    if not os.path.isdir(a.worktree):
        print(f"worktree {a.worktree} is not a directory", file=sys.stderr)
        return 2
    ns = time.time_ns()
    job = {
        "id": f"{ns}-{uuid.uuid4().hex[:8]}", "priority": a.priority, "version": a.version,
        "base": a.base, "head": a.head, "worktree": os.path.abspath(a.worktree),
        "out": os.path.abspath(a.out), "enqueued_ns": ns, "state": "queued", "attempts": 0, "message": "",
    }
    path = queue_dir() / f"{job['id']}.json"
    write_job(path, job)
    print(path)
    return 0


def cmd_run(a):
    """Take the runner lock and drain the queue."""
    d = queue_dir()
    with open(d / "runner.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another runner holds the queue lock; exiting")
            return 0
        while True:
            picked = next_job(d)
            if not picked:
                return 0
            execute(*picked)


def cmd_status(a):
    """List every job and its state."""
    for _, j in sorted(load_jobs(queue_dir()), key=lambda pj: pj[1]["enqueued_ns"]):
        print(f"{j['id']} {j['state']} {j['priority']} v={j.get('version') or '-'} head={j['head'][:12]} attempts={j.get('attempts', 0)} {j.get('message', '')}".rstrip())
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="review_queue.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enqueue")
    e.add_argument("--priority", choices=sorted(PRIORITY), required=True)
    e.add_argument("--version")
    e.add_argument("--base", required=True)
    e.add_argument("--head", required=True)
    e.add_argument("--worktree", required=True)
    e.add_argument("--out", required=True)
    e.set_defaults(fn=cmd_enqueue)
    sub.add_parser("run").set_defaults(fn=cmd_run)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
