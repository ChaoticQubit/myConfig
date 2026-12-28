"""Tests for the workflow hooks: each script is fed real hook JSON on stdin."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def run(script, payload, env=None):
    """Run a hook script with a JSON payload; return (exit code, stdout, stderr)."""
    full_env = {**os.environ, **(env or {})}
    p = subprocess.run(
        [sys.executable, str(HERE / script)],
        input=json.dumps(payload), capture_output=True, text=True, env=full_env,
    )
    return p.returncode, p.stdout, p.stderr


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True)


def make_repo(branch="main"):
    d = Path(tempfile.mkdtemp())
    git(d, "init", "-b", branch)
    (d / "a.txt").write_text("a")
    git(d, "add", ".")
    git(d, "commit", "-m", "init")
    return d


def make_exe(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_trunk_guard():
    d = make_repo("main")
    bash = lambda cmd, cwd=d, env=None: run("trunk_guard.py", {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}, env)
    assert bash("git commit -m x")[0] == 2
    assert bash("git push origin main")[0] == 2
    assert bash("git status")[0] == 0
    assert bash("git commit -m x", env={"MYCONFIG_ROOT": str(d)})[0] == 0
    git(d, "checkout", "-b", "feat/x")
    assert bash("git commit -m x")[0] == 0
    assert bash("git push -u origin feat/x")[0] == 0
    git(d, "checkout", "main")
    other = Path(tempfile.mkdtemp())
    assert bash(f"git -C {d} commit -m x", cwd=other)[0] == 2
    assert bash("git -c user.name=x commit -m x")[0] == 2
    assert bash("git --no-pager push origin main")[0] == 2
    assert bash(f"git -C {other} status", cwd=d)[0] == 0


def test_stale_base_guard():
    d = make_repo("main").resolve()
    git(d, "checkout", "-b", "feat/rel")
    (d / "r.txt").write_text("r1")
    git(d, "add", ".")
    git(d, "commit", "-m", "rel1")
    old = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (d / "r.txt").write_text("r2")
    git(d, "commit", "-am", "rel2")
    wt = d / ".claude" / "worktrees"
    git(d, "worktree", "add", "-b", "w/stale", str(wt / "stale"), "main")
    git(d, "worktree", "add", "-b", "w/good", str(wt / "good"), "feat/rel")
    git(d, "worktree", "add", "-b", "w/old", str(wt / "old"), old)
    bash = lambda cmd, cwd, env=None: run("stale_base_guard.py", {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}, env)
    code, _, err = bash("git commit -m x", wt / "stale")
    assert code == 2 and "feat/rel" in err and "git checkout -B w/stale feat/rel" in err, (code, err)
    assert bash("git commit -m x", wt / "good")[0] == 0
    assert bash("git commit -m x", wt / "old")[0] == 0
    assert bash("git status", wt / "stale")[0] == 0
    assert bash(f"git -C {wt / 'stale'} commit -m x", d)[0] == 2
    assert bash("git -c user.name=x commit -m x", wt / "stale")[0] == 2
    assert bash("git commit -m x", d)[0] == 0
    assert bash("git commit -m x", wt / "stale", env={"MYCONFIG_ROOT": str(d)})[0] == 0
    git(d, "checkout", "main")
    assert bash("git commit -m x", wt / "stale")[0] == 0
    assert bash("git commit -m x", Path(tempfile.mkdtemp()))[0] == 0


def test_project_layout_guard():
    root = Path(tempfile.mkdtemp()).resolve()
    repo = root / "proj"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "a.txt").write_text("a")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "init")
    (root / "keep-me").mkdir()
    env = {"PROJECT_ROOTS": str(root)}
    sub = repo / "src"
    sub.mkdir()

    def bash(cmd, cwd=repo):
        return run("project_layout_guard.py", {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}, env)

    def write(path):
        return run("project_layout_guard.py", {"tool_name": "Write", "cwd": str(repo), "tool_input": {"file_path": str(path), "content": "x"}}, env)

    code, _, err = bash(f"git worktree add {root}/proj-wt -b w")
    assert code == 2 and "proj" in err
    assert bash("git worktree add ../elsewhere -b w")[0] == 2
    assert bash("git worktree add -b w ../elsewhere")[0] == 2
    assert bash(f"git -C {repo} worktree add /tmp/zz-wt -b w", cwd=root)[0] == 2
    assert bash("git worktree add .claude/worktrees/w1 -b w1")[0] == 0
    assert bash(f"git worktree add -b w2 {repo}/.claude/worktrees/w2")[0] == 0
    assert bash("git worktree add ../../elsewhere -b w", cwd=sub)[0] == 2
    assert bash("git worktree add ../.claude/worktrees/w3 -b w3", cwd=sub)[0] == 0
    assert bash("git worktree add ../x", cwd=root)[0] == 0
    assert bash("git worktree list")[0] == 0
    assert bash(f"git clone https://example.com/a/proj.git {root}/proj-copy")[0] == 2
    assert bash(f"git clone https://example.com/a/other.git {root}/other")[0] == 0
    assert bash("git clone https://example.com/a/proj_x.git", cwd=root)[0] == 2
    assert bash(f"mkdir -p {root}/PROJ-media/x")[0] == 2
    assert bash("mkdir proj-demo", cwd=root)[0] == 2
    assert bash(f"mkdir -p {repo}/media")[0] == 0
    assert bash(f"mkdir {root}/projector")[0] == 0
    assert bash(f"cp -r {repo}/a.txt {root}/proj_scratch")[0] == 2
    assert bash(f"mv a.txt {root}/proj-old/")[0] == 2
    assert bash(f"cp a.txt {root}/keep-me/")[0] == 0
    assert bash(f"echo hi && mkdir {root}/proj-x")[0] == 2
    assert write(root / "proj-media" / "v.mp4")[0] == 2
    assert write(root / "proj-notes.md")[0] == 2
    assert write(repo / "media" / "v.mp4")[0] == 0
    assert write(root / "keep-me" / "f")[0] == 0
    assert write("/tmp/proj-media/f")[0] == 0
    assert bash("echo 'unterminated")[0] == 0
    assert bash("ls")[0] == 0
    assert run("project_layout_guard.py", {"tool_name": "Read", "tool_input": {}}, env)[0] == 0
    assert run("project_layout_guard.py", {}, env)[0] == 0
    shutil.rmtree(root, ignore_errors=True)


def test_project_layout_session():
    root = Path(tempfile.mkdtemp()).resolve()
    for name in ("proj", "other"):
        (root / name).mkdir()
        git(root / name, "init", "-b", "main")
    (root / "proj-media").mkdir()
    (root / "other_notes").mkdir()
    env = {"PROJECT_ROOTS": str(root)}
    start = {"hook_event_name": "SessionStart", "cwd": str(root / "proj")}
    stop = {"hook_event_name": "Stop", "cwd": str(root / "proj" / "sub"), "stop_hook_active": False}

    code, out, _ = run("project_layout_session.py", start, env)
    ctx = json.loads(out)["hookSpecificOutput"]
    assert code == 0 and ctx["hookEventName"] == "SessionStart"
    assert "proj-media" in ctx["additionalContext"] and "sibling" in ctx["additionalContext"]
    assert "other_notes" not in ctx["additionalContext"]
    assert ".claude/worktrees" in ctx["additionalContext"] and "cleanup.py show" in ctx["additionalContext"]

    code, out, _ = run("project_layout_session.py", {**start, "cwd": str(root / "other")}, env)
    assert code == 0 and "other_notes" in out and "proj-media" not in out

    (root / "proj" / "sub").mkdir()
    code, out, _ = run("project_layout_session.py", stop, env)
    data = json.loads(out)
    assert code == 0 and data["decision"] == "block" and "proj-media" in data["reason"]
    assert run("project_layout_session.py", {**stop, "stop_hook_active": True}, env) == (0, "", "")

    wt = root / "other" / ".claude" / "worktrees"
    wt.mkdir(parents=True)
    git(root / "other", "-c", "user.email=t@t", "commit", "--allow-empty", "-m", "i")
    git(root / "other", "worktree", "add", str(root / "proj" / "wt-out"), "-b", "w")
    code, out, _ = run("project_layout_session.py", start, env)
    assert "[worktree-location] " + str(root / "proj" / "wt-out") in json.loads(out)["hookSpecificOutput"]["additionalContext"]
    code, out, _ = run("project_layout_session.py", {**start, "cwd": str(root / "other")}, env)
    assert "wt-out" in out

    assert run("project_layout_session.py", {**start, "cwd": str(root)}, env) == (0, "", "")
    assert run("project_layout_session.py", {**start, "cwd": tempfile.gettempdir()}, env) == (0, "", "")
    assert run("project_layout_session.py", {"hook_event_name": "Other", "cwd": str(root / "proj")}, env) == (0, "", "")
    assert run("project_layout_session.py", {}, env) == (0, "", "")
    clean = Path(tempfile.mkdtemp()).resolve()
    (clean / "solo").mkdir()
    assert run("project_layout_session.py", {**start, "cwd": str(clean / "solo")}, {"PROJECT_ROOTS": str(clean)}) == (0, "", "")
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(clean, ignore_errors=True)


def test_no_em_dash():
    dash = f"a {chr(0x2014)} b"
    assert run("no_em_dash.py", {"tool_name": "Write", "tool_input": {"file_path": "x", "content": dash}})[0] == 2
    assert run("no_em_dash.py", {"tool_name": "Edit", "tool_input": {"file_path": "x", "old_string": "q", "new_string": dash}})[0] == 2
    assert run("no_em_dash.py", {"tool_name": "Edit", "tool_input": {"file_path": "x", "old_string": dash, "new_string": "a - b"}})[0] == 0
    assert run("no_em_dash.py", {"tool_name": "Write", "tool_input": {"file_path": "x", "content": "plain"}})[0] == 0


def test_graph_update():
    d = make_repo()
    (d / "graphify-out").mkdir()
    marker = d / "marker"
    stub = make_exe(d.parent / f"stub-{d.name}", f"touch '{marker}'\n")
    env = {"GRAPHIFY_BIN": stub}
    payload = {"cwd": str(d), "stop_hook_active": False}
    assert run("graph_update.py", payload, env)[0] == 0 and not marker.exists()
    (d / "a.txt").write_text("changed")
    assert run("graph_update.py", {**payload, "stop_hook_active": True}, env)[0] == 0 and not marker.exists()
    assert run("graph_update.py", payload, env)[0] == 0 and marker.exists()
    marker.unlink()
    assert run("graph_update.py", payload, env)[0] == 0 and not marker.exists()
    (d / "a.txt").write_text("changed again with more lines\nmore\n")
    assert run("graph_update.py", payload, env)[0] == 0 and marker.exists()
    marker.unlink()
    shutil.rmtree(d / "graphify-out")
    assert run("graph_update.py", payload, env)[0] == 0 and not marker.exists()


def test_lessons_index():
    d = Path(tempfile.mkdtemp())
    g = d / "global"
    g.mkdir()
    (g / "INDEX.md").write_text("id | trigger | guard | test | status\nl1 | forgot x | hooks/x.py | true | guarded\n")
    (d / "docs" / "lessons").mkdir(parents=True)
    (d / "docs" / "lessons" / "INDEX.md").write_text("id | trigger | guard | test | status\nr1 | repo thing | s.sh | true | guarded\n")
    code, out, _ = run("lessons_index.py", {"cwd": str(d)}, {"LESSONS_GLOBAL": str(g)})
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert code == 0 and "l1" in ctx and "r1" in ctx
    empty = Path(tempfile.mkdtemp())
    code, out, _ = run("lessons_index.py", {"cwd": str(empty)}, {"LESSONS_GLOBAL": str(empty / "none")})
    assert code == 0 and out.strip() == ""


def test_lessons_check():
    d = make_repo()
    lessons = d / "docs" / "lessons"
    lessons.mkdir(parents=True)
    (d / "guard.sh").write_text("x")
    git(d, "add", ".")
    git(d, "commit", "-m", "base")
    env = {"LESSONS_GLOBAL": str(d / "none")}
    payload = {"cwd": str(d), "stop_hook_active": False}
    head = "id | trigger | guard | test | status\n"
    index = lessons / "INDEX.md"
    index.write_text(head + "ok1 | t | guard.sh | true | guarded\n")
    assert run("lessons_check.py", payload, env)[0] == 0
    index.write_text(head + "bad1 | t | missing.sh | true | guarded\n")
    code, _, err = run("lessons_check.py", payload, env)
    assert code == 2 and "bad1" in err
    index.write_text(head + "bad2 | t | guard.sh | false | guarded\n")
    assert run("lessons_check.py", payload, env)[0] == 2
    assert run("lessons_check.py", {**payload, "stop_hook_active": True}, env)[0] == 0
    index.write_text(head + "prose1 | t | - | - | prose-only\n")
    assert run("lessons_check.py", payload, env)[0] == 0
    git(d, "add", ".")
    git(d, "commit", "-m", "lessons")
    index.write_text(head)
    git(d, "checkout", "--", ".")
    assert run("lessons_check.py", payload, env)[0] == 0


def test_pstack_route():
    d = Path(tempfile.mkdtemp())
    skill = d / "cache" / "pstack" / "0.15.51" / "skills" / "poteto-mode" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("x")
    rules = d / "pstack-models.md"
    env = {"PSTACK_CACHE": str(d / "cache" / "pstack"), "PSTACK_RULES": str(rules)}
    prompt = lambda t: run("pstack_route.py", {"prompt": t, "cwd": str(d)}, env)
    assert prompt("fix the login bug")[1].strip() == ""
    rules.write_text("x")
    out = json.loads(prompt("fix the login bug")[1])
    assert str(skill) in out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert prompt("thanks, that works")[1].strip() == ""
    assert prompt("/clear")[1].strip() == ""
    assert "SKILL.md" in prompt("implement a retry in the uploader")[1]
    assert "SKILL.md" in prompt("Look at the handoff file and continue working on the tasks that we have in the scope.")[1]
    assert "SKILL.md" in prompt("continue with phase two")[1]
    assert "SKILL.md" in prompt("resume the session")[1]
    assert "SKILL.md" in prompt("read the handoff")[1]
    assert "SKILL.md" in prompt("work on the parser")[1]
    assert "SKILL.md" in prompt("finish the migration")[1]
    assert prompt("fix the login bug")[0] == 0


def test_merge_guard():
    d = make_repo()
    sha = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"echo \"$@\" > '{d}/args'\ncat '{data}'\n")
    env = {"GH_BIN": gh, "MYCONFIG_ROOT": str(d)}

    def body(tier="medium", files=5, rev=True, tests="green"):
        card = f"## Scorecard\nRisk: {tier}\nFiles: {files}\n"
        card += "CodeRabbit: cr-1\nsecurity-audit: sa-1\n" if rev else "CodeRabbit: cr-1\n"
        return card + f"Tests: {tests}\n"

    def pr(b, nfiles=5, label="risk:medium", changed=None):
        data.write_text(json.dumps({
            "body": b,
            "files": [{"path": f"f{i}", "changeType": "MODIFIED"} for i in range(nfiles)],
            "changedFiles": nfiles if changed is None else changed,
            "labels": [{"name": label}], "baseRefName": "main", "baseRefOid": sha, "headRefOid": sha,
        }))

    merge = lambda cmd="gh pr merge 12 --squash": run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": cmd}}, env)
    pr(body())
    assert merge()[0] == 0
    assert merge("gh-axi pr merge 12")[0] == 0
    assert merge("gh pr view 12")[0] == 0
    pr(body("high"), label="risk:high")
    code, _, err = merge()
    assert code == 2 and "human" in err
    pr(body("critical"), label="risk:critical")
    assert merge()[0] == 2
    pr(body(files=11), nfiles=11)
    assert merge()[0] == 2
    pr(body(rev=False))
    assert merge()[0] == 2
    pr(body(tests="red"))
    assert merge()[0] == 2
    pr(body("medium"), label="risk:low")
    assert merge()[0] == 2
    pr("no scorecard here")
    assert merge()[0] == 2
    pr(body(), changed=101)
    code, _, err = merge()
    assert code == 2 and "full list" in err, err
    pr(body(), changed="many")
    assert merge()[0] == 2
    data.write_text(json.dumps({"baseRefName": "main", "baseRefOid": sha, "headRefOid": sha,
        "body": body("low"), "files": [{"path": "src/auth/login.py", "changeType": "MODIFIED"}],
        "changedFiles": 1, "labels": [{"name": "risk:low"}],
    }))
    code, _, err = merge()
    assert code == 2 and "critical" in err
    data.write_text(json.dumps({"baseRefName": "main", "baseRefOid": sha, "headRefOid": sha,
        "body": body("low"), "files": [{"path": "README.md", "changeType": "MODIFIED"}],
        "changedFiles": 1, "labels": [{"name": "risk:low"}],
    }))
    assert merge("gh pr merge --squash 12")[0] == 0
    assert "pr view 12" in (d / "args").read_text()


def test_merge_guard_high_policy():
    d = make_repo()
    sha = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (d / ".claude").mkdir()
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh, "MYCONFIG_ROOT": str(d)}

    def card(tier="high", rechecked="yes", tests="green"):
        text = f"## Scorecard\nRisk: {tier}\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: {tests}\n"
        return text + (f"Highs re-checked: {rechecked}\n" if rechecked else "")

    def pr(b, base="release/0.5", label="risk:high"):
        data.write_text(json.dumps({"baseRefOid": sha, "headRefOid": sha, 
            "body": b, "files": [{"path": "f1", "changeType": "MODIFIED"}], "changedFiles": 1,
            "labels": [{"name": label}], "baseRefName": base,
        }))

    def policy(text):
        (d / ".claude" / "merge-policy.json").write_text(text)

    merge = lambda: run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": "gh pr merge 12"}}, env)
    pr(card())
    assert merge()[0] == 2
    policy('{"high_into": "release/"}')
    assert merge()[0] == 0
    pr(card(rechecked="YES"))
    assert merge()[0] == 0
    pr(card(rechecked=""))
    assert merge()[0] == 2
    pr(card(rechecked="no"))
    assert merge()[0] == 2
    pr(card(), base="main")
    assert merge()[0] == 2
    pr(card(), base="feature/x")
    assert merge()[0] == 2
    policy('{"high_into": ""}')
    pr(card())
    assert merge()[0] == 2
    policy('{"high_into": "ma"}')
    pr(card(), base="main")
    assert merge()[0] == 2
    policy("not json")
    pr(card())
    assert merge()[0] == 2
    policy('{"high_into": "release/"}')
    pr(card(tests="red"))
    assert merge()[0] == 2
    pr(card(), label="risk:medium")
    assert merge()[0] == 2
    pr(card("critical"), label="risk:critical")
    assert merge()[0] == 2
    pr(card("medium"), label="risk:medium")
    assert merge()[0] == 0


def test_merge_guard_tests_only_policy():
    d = make_repo()
    git(d, "checkout", "-b", "develop")
    rev = lambda: subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def policy(text):
        (d / ".claude").mkdir(exist_ok=True)
        (d / ".claude" / "merge-policy.json").write_text(text)
        git(d, "add", "-f", ".claude/merge-policy.json")
        git(d, "commit", "-m", "chore: policy")
        return rev()

    bare = rev()
    opted = policy('{"tests_only_into": ["develop", "main"]}')
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh, "MYCONFIG_ROOT": str(d)}
    merge = lambda: run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": "gh pr merge 12"}}, env)
    green = [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}, {"__typename": "StatusContext", "state": "SUCCESS"}]

    def pr(checks, base="develop", sha=opted, head=None):
        data.write_text(json.dumps({"baseRefName": base, "baseRefOid": sha, "headRefOid": head or sha, "body": "plain",
            "files": [{"path": f"f{i}", "changeType": "MODIFIED"} for i in range(14)], "changedFiles": 14, "labels": [],
            "statusCheckRollup": checks}))

    pr(green)
    assert merge()[0] == 0
    for bad in ([], None, "green", green + [{"status": "IN_PROGRESS", "conclusion": ""}], green + [{"status": "COMPLETED", "conclusion": "FAILURE"}],
                green + [{"state": "PENDING"}], [{"status": "COMPLETED", "conclusion": "SKIPPED"}], ["x"]):
        pr(bad)
        code, _, err = merge()
        assert code == 2 and "check" in err, (bad, err)
    pr(green + [{"status": "COMPLETED", "conclusion": "SKIPPED"}])
    assert merge()[0] == 0
    pr(green, base="main")
    assert merge()[0] == 2
    pr(green, sha=bare)
    assert merge()[0] == 2
    broken = policy("not json")
    pr(green, sha=broken)
    assert merge()[0] == 2
    git(d, "checkout", "-q", opted)
    git(d, "commit", "--allow-empty", "-m", "feat: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    pr(green, head=rev())
    assert merge()[0] == 2

def test_merge_guard_scorecard_section():
    d = make_repo()
    sha = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh, "MYCONFIG_ROOT": str(d)}
    merge = lambda: run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": "gh pr merge 12"}}, env)

    def pr(b):
        data.write_text(json.dumps({"baseRefName": "main", "baseRefOid": sha, "headRefOid": sha,
            "body": b, "files": [{"path": "README.md", "changeType": "MODIFIED"}],
            "changedFiles": 1, "labels": [{"name": "risk:low"}],
        }))

    card = "## Scorecard\nRisk: low\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: green\n"
    pr("Tests: fail-first rows\n\n" + card)
    assert merge()[0] == 0
    pr("Tests: green\n\n" + card.replace("Tests: green", "Tests: red"))
    assert merge()[0] == 2
    pr(card + "\n## Notes\nTests: red\n")
    assert merge()[0] == 0
    pr("Risk: low\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: green\n")
    assert merge()[0] == 2


def test_merge_guard_commit_range():
    d = make_repo("main")
    rev = lambda: subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    base = rev()
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh, "MYCONFIG_ROOT": str(d)}
    git(d, "checkout", "-b", "feat/x")
    (d / "README.md").write_text("one")
    git(d, "add", "README.md")
    git(d, "commit", "-m", "docs: one")
    mid = rev()
    (d / "README.md").write_text("two")
    git(d, "commit", "-am", "docs: two\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    tip = rev()
    card = "## Scorecard\nRisk: low\nFiles: 1\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: green\n"

    def pr(head):
        data.write_text(json.dumps({
            "body": card, "files": [{"path": "README.md", "changeType": "MODIFIED"}], "changedFiles": 1,
            "labels": [{"name": "risk:low"}], "baseRefName": "main", "baseRefOid": base, "headRefOid": head,
        }))

    merge = lambda: run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": "gh pr merge 3 --squash"}}, env)
    pr(mid)
    assert merge()[0] == 0
    pr(tip)
    code, _, err = merge()
    assert code == 2 and "Co-Authored-By" in err, err
    pr("0" * 40)
    code, _, err = merge()
    assert code == 2 and "not readable" in err, err
    shutil.rmtree(d, ignore_errors=True)


def test_no_agent_attribution():
    d = Path(tempfile.mkdtemp()).resolve()
    trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
    footer = "\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)"

    def hook(cmd):
        payload = {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": cmd}}
        return run("no_agent_attribution.py", payload)

    def blocked(cmd, note):
        code, _, err = hook(cmd)
        assert code == 2, "allowed: " + cmd
        assert "Blocked" in err and note in err, cmd + " -> " + err

    def allowed(cmd):
        code, _, err = hook(cmd)
        assert code == 0, cmd + " -> " + err

    msg = d / "msg.txt"
    msg.write_text("fix the thing\n\nCo-Authored-By: Codex <codex@openai.com>\n")
    body = d / "body.md"
    body.write_text("## Why\n\nit works.\n\n" + footer + "\n")
    clean_msg = d / "clean-msg.txt"
    clean_msg.write_text("fix the thing\n\nit reads -F notes.txt on the way\n")
    clean_body = d / "clean-body.md"
    clean_body.write_text("## Why\n\n| harness | real Codex and Claude Code over the network |\n")

    blocked('git commit -m "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked("git commit --message='x\\n\\nCo-authored-by: Cursor Agent <agent@cursor.com>'", "Co-Authored-By")
    blocked('git commit -m x --trailer "Co-Authored-By: Gemini <g@gemini.google.com>"', "Co-Authored-By")
    blocked('git commit --amend -m "x\\n\\nCo-Authored-By: Devin <devin@cognition.ai>"', "Co-Authored-By")
    blocked('git commit --amend --no-edit -m "x\\n\\n' + footer + '"', "Generated with")
    blocked('git commit -m x -m "' + footer + '"', "Generated with")
    blocked('git commit -m "thanks to noreply@anthropic.com for the fix"', "noreply@anthropic.com")
    blocked("git commit -F " + str(msg), "Co-Authored-By")
    blocked("git commit -F " + str(msg), str(msg))
    blocked("git commit --file=" + str(msg), "Co-Authored-By")
    blocked("cd " + str(d) + " && git commit -F msg.txt", "Co-Authored-By")
    blocked("git -C " + str(d) + " commit --file msg.txt", "Co-Authored-By")
    blocked("git commit -F - <<'EOF'\nx\n\n" + trailer + "\nEOF", "Co-Authored-By")
    blocked('git commit -m "$(cat <<\'EOF\'\nfeat: x\n\n' + trailer + "\nEOF\n)\"", "Co-Authored-By")
    blocked('git tag -a v1 -m "release\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked("git tag -a v1 -F " + str(msg), "Co-Authored-By")
    blocked('git notes add -m "Generated with Claude"', "Generated with")
    blocked('gh pr create --title "feat: x" --body "why\\n\\n' + footer + '"', "Generated with")
    blocked('gh pr create --title "Generated with Claude Code" --body ok', "Generated with")
    blocked('gh pr edit 12 --body "' + trailer + '"', "Co-Authored-By")
    blocked('gh pr comment 12 -b "Generated with Claude"', "Generated with")
    blocked('gh pr review 12 --approve --body "ship it, noreply@anthropic.com"', "noreply@anthropic.com")
    blocked('gh issue create --title x --body "Co-Authored-By: Copilot <copilot@github.com>"', "Co-Authored-By")
    blocked("gh issue comment 5 --body-file " + str(body), "Generated with")
    blocked('gh release create v1 --notes "' + footer + '"', "Generated with")
    blocked("gh release edit v1 --notes-file " + str(body), "Generated with")
    blocked("gh pr create --title x --body-file " + str(body), str(body))
    blocked("gh pr create --title x -F " + str(body), "Generated with")
    blocked("gh api repos/o/r/issues/1/comments -f body='Generated with [Claude Code]'", "Generated with")
    blocked("gh api graphql -f query='mutation { c(input: {body: \"" + footer + "\"}) }'", "Generated with")
    blocked("gh api repos/o/r/pulls/1 -X PATCH -F body=@" + str(body), "Generated with")
    blocked('gh-axi pr create --title x --body "' + trailer + '"', "Co-Authored-By")
    blocked("gh-axi pr comment 1 --body-file " + str(body), "Generated with")
    blocked("git commit -F " + str(d / "missing.txt"), "missing.txt")
    blocked("gh pr create --title x --body-file " + str(d / "absent.md"), "absent.md")
    blocked('git add -A\ngit commit -m "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked('HUSKY=0 git commit -m "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked('env GH_TOKEN=x gh pr create --title x --body "' + footer + '"', "Generated with")
    blocked('rtk git commit -m "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked('git tag -am "release\\n\\n' + trailer + '" v1', "Co-Authored-By")
    blocked('gh -R o/r pr create --title x --body "' + trailer + '"', "Co-Authored-By")
    blocked("git status\ngit commit -F " + str(msg), "Co-Authored-By")
    blocked("git commit -F" + str(msg), "Co-Authored-By")
    blocked("gh api repos/o/r/issues -X POST --input " + str(body), "Generated with")
    blocked("git commit -F - <<'EOF'\ndo not ship it, it don't work\n\n" + trailer + "\nEOF", "Co-Authored-By")
    blocked('gh issue create --label api --title x --body "' + trailer + '"', "Co-Authored-By")
    blocked("gh pr create --repo owner/git --title x --body-file " + str(body), "Generated with")
    blocked("/opt/homebrew/bin/gh pr comment 1 --body-file " + str(body), "Generated with")

    code, _, err = run("no_agent_attribution.py", {"tool_name": "Bash", "tool_input": "oops"})
    assert code == 2 and "Blocked" in err, err

    allowed('gh pr create --title "feat: harness parity" --body-file ' + str(clean_body))
    allowed('gh pr create --title "feat: parity" --body "| real Codex and Claude Code over the network |"')
    allowed('git commit -m "hooks: block agent attribution in commits, PRs and comments"')
    allowed("git commit -F " + str(clean_msg))
    allowed('git commit -m "$(cat <<\'EOF\'\nfeat: x\n\nit reads -F notes.txt and \'quoted\' words\nEOF\n)"')
    blocked('git commit -m "x\\n\\nCo-Authored-By: Jane Doe <jane@example.com>"', "Co-Authored-By")
    blocked('git commit -m "x\\n\\nco_authored_by : Someone <a@b.c>"', "Co-Authored-By")
    blocked('gh pr create --title x --body "Co-authored-by: A Human <h@example.org>"', "Co-Authored-By")
    allowed('grep -rn "Co-Authored-By: Claude <noreply@anthropic.com>" .')
    allowed("gh api repos/o/r/commits --jq '.[].commit.message' | grep -i 'Co-Authored-By: Claude'")
    allowed('git log -1 --format=%B | grep "noreply@anthropic.com"')
    allowed("git tag v1")
    allowed("git status")
    allowed("gh pr list --json title")
    allowed("cat " + str(d / "missing.txt"))
    allowed("echo 'unterminated")
    allowed("git commit -F - <<'EOF'\nfix: don't crash on an empty reply\nEOF")
    allowed("cat > notes.md <<'EOF'\ndon't run git push yet\nEOF")
    allowed("git commit -m \"$(cat <<'EOF'\nfix the \"can't open\" error\nEOF\n)\"")
    allowed("git commit -F - <<'EOF'\nfix: x\n\nsee --body-file " + str(d / "absent.md") + " for notes\nEOF")
    allowed("git tag -l -n9")
    allowed("gh pr list --json title,body")
    allowed("git push origin HEAD\ngit log --oneline -1")
    blocked('gh pr merge 5 --squash --body "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked('gh pr merge 5 --squash --subject "' + footer + '"', "Generated with")
    blocked('gh-axi pr merge 5 --body "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked("gh pr merge 5 --body-file " + str(msg), "Co-Authored-By")
    blocked('git merge feat -m "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked('git merge --no-ff --message="' + footer + '" feat', "Generated with")
    blocked("git merge feat -F " + str(msg), "Co-Authored-By")
    allowed('gh pr merge 5 --squash --body "clean"')
    allowed("git merge feat")
    allowed("git merge --no-ff -m 'merge feat' feat")
    blocked("cat " + str(msg) + " | git commit -F -", "Co-Authored-By")
    blocked("cd " + str(d) + " && cat msg.txt | git commit -F -", "Co-Authored-By")
    blocked("git commit -F - < " + str(msg), "Co-Authored-By")
    blocked("gh pr create --title t --body-file - < " + str(body), "Generated with")
    blocked('git commit -m "$(cat ' + str(msg) + ')"', "Co-Authored-By")
    blocked('gh pr create --title t --body "$(cat ' + str(body) + ')"', "Generated with")
    blocked('git commit -F - <<< "$(cat ' + str(msg) + ')"', "Co-Authored-By")
    allowed("cat " + str(clean_msg) + " | git commit -F -")
    allowed("git commit -F - < " + str(clean_msg))
    allowed("git commit -F - < " + str(d / "missing.txt"))
    allowed('git commit -m "$(cat ' + str(d / "missing.txt") + ')"')
    allowed("cat " + str(msg) + " | wc -l")
    blocked("bash -c 'git commit -m \"x\\n\\n" + trailer + "\"'", "Co-Authored-By")
    blocked("sh -c 'gh pr create --title t --body \"" + footer + "\"'", "Generated with")
    blocked("bash -lc 'git commit -F " + str(msg) + "'", "Co-Authored-By")
    blocked("eval 'git commit -m \"x\\n\\n" + trailer + "\"'", "Co-Authored-By")
    blocked("zsh -c \"sh -c 'git commit -F " + str(msg) + "'\"", "Co-Authored-By")
    allowed("bash -c 'git commit -m \"fine\"'")
    allowed("bash -c 'echo hi'")
    allowed("eval 'git status'")
    git(d, "init", "-q")
    for name, value in (
        ("cc", "commit -m"),
        ("sig", 'commit -m "x\\n\\n' + trailer + '"'),
        ("sh", "!git commit -m"),
        ("st", "status"),
    ):
        git(d, "config", "alias." + name, value)
    blocked('git cc "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked("git sig", "Co-Authored-By")
    blocked('git sh "x\\n\\n' + trailer + '"', "Co-Authored-By")
    blocked("git -C " + str(d) + ' cc "' + footer + '"', "Generated with")
    allowed('git cc "fine"')
    allowed("git st")
    allowed("git nosuchalias")
    assert run("no_agent_attribution.py", {})[0] == 0
    shutil.rmtree(d, ignore_errors=True)


def test_commit_msg_guard():
    d = Path(tempfile.mkdtemp()).resolve()

    def hook(cmd):
        return run("commit_msg_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": cmd}})

    def blocked(cmd):
        code, _, err = hook(cmd)
        assert code == 2 and "Blocked" in err, "allowed: " + cmd + " -> " + err

    def allowed(cmd):
        code, _, err = hook(cmd)
        assert code == 0, cmd + " -> " + err

    good = d / "good.txt"
    good.write_text("fix(api): handle empty reply\n\nbody\n")
    bad = d / "bad.txt"
    bad.write_text("Fix the thing\n\nbody\n")
    for subject in ("feat: x", "fix(scope): x", "chore!: x", "refactor(a-b)!: big change", "revert: x", "ci: x", "style: x", "build: x", "perf: x", "test: x", "docs: x"):
        allowed('git commit -m "%s"' % subject)
    for subject in ("Fix the thing", "feat x", "feat:", "feat: ", "feature: x", "feat(): x", "Feat: x", "wip", ""):
        blocked('git commit -m "%s"' % subject)
    blocked("git commit -m 'update stuff' -m 'feat: body'")
    allowed("git commit -m 'feat: a' -m 'free-form body'")
    allowed("git commit -am 'feat: x'")
    blocked("git commit -am 'bad subject'")
    allowed("git commit -mfeat:\\ x")
    blocked("git commit -mbad")
    blocked("git commit --message='bad subject'")
    allowed("git commit --message='fix: ok'")
    blocked("git commit --amend -m 'bad subject'")
    allowed("git commit -F " + str(good))
    blocked("git commit -F " + str(bad))
    blocked("git commit --file=" + str(bad))
    allowed("cd " + str(d) + " && git commit -F good.txt")
    blocked("git -C " + str(d) + " commit -F bad.txt")
    blocked("git commit -F " + str(d / "missing.txt"))
    allowed("git commit -F - <<'EOF'\nfeat: x\n\nbody\nEOF")
    blocked("git commit -F - <<'EOF'\nbad subject\n\nfeat: body\nEOF")
    allowed('git commit -m "$(cat <<\'EOF\'\nfix(x): y\n\nit says -F nothing\nEOF\n)"')
    blocked('git commit -m "$(cat <<\'EOF\'\nbad subject\n\nbody\nEOF\n)"')
    allowed("cat " + str(good) + " | git commit -F -")
    blocked("cat " + str(bad) + " | git commit -F -")
    blocked("echo hi | git commit -F -")
    allowed('git commit -F - <<< "feat: x"')
    blocked('git commit -F - <<< "bad"')
    blocked('git commit -m "$(date)"')
    allowed("git commit -m \"$(cat " + str(good) + ")\"")
    blocked("git commit -m \"$(cat " + str(bad) + ")\"")
    allowed('git commit -m "Merge branch \'x\' into dev"')
    allowed('git commit -m \'Revert "feat: x"\'')
    allowed("git commit -m 'fixup! feat: x'")
    allowed("git commit -m 'squash! feat: x'")
    allowed("git commit -m 'amend! feat: x'")
    blocked("git commit -m 'Reverted the thing'")
    allowed("git commit --amend --no-edit")
    allowed("git commit")
    allowed("git commit --amend")
    allowed("git commit --fixup HEAD")
    allowed("git commit -C HEAD")
    allowed("git cherry-pick abc123")
    allowed("git status")
    allowed("git log --format=%s -m")
    allowed("grep -rn \"git commit -m 'bad'\" .")
    allowed("echo 'git commit -m bad'")
    allowed("git add -A\ngit commit -m 'feat: x'")
    blocked("git add -A\ngit commit -m 'bad'")
    blocked("git add -A && git commit -m bad")
    blocked("HUSKY=0 git commit -m bad")
    blocked("rtk git commit -m bad")
    blocked("bash -c \"git commit -m 'bad subject'\"")
    allowed("bash -c \"git commit -m 'fix: ok'\"")
    blocked("eval 'git commit -m \"bad subject\"'")
    allowed("git merge feat -m 'feat: merge it'")
    allowed("git merge feat -m \"Merge branch 'feat' into dev\"")
    blocked("git merge feat -m 'merge it'")
    blocked("git merge feat --message='merge it'")
    allowed("git merge feat")
    allowed("git merge --no-edit feat")
    allowed("git merge --ff-only feat")
    allowed("git merge -s ours -X theirs feat")
    blocked("git merge -s ours feat -m 'oops'")
    allowed("git merge feat -F " + str(good))
    blocked("git merge feat -F " + str(bad))
    allowed('gh pr create --title "feat(x): y" --body b')
    allowed("gh pr create --title='fix: y'")
    allowed("gh pr create -t 'fix: y'")
    allowed("gh-axi pr create --title 'chore: y'")
    blocked('gh pr create --title "Add a thing" --body b')
    blocked("gh pr create --title='Add a thing'")
    blocked("gh pr create -t 'Add a thing'")
    blocked("gh -R o/r pr create --title 'Add a thing'")
    blocked("gh pr create --title \"$(date)\"")
    allowed("gh pr create --fill")
    allowed('gh pr create --title \'Revert "feat: x"\'')
    allowed("gh pr list --json title")
    allowed("gh pr edit 3 --title 'whatever'")
    allowed("gh issue create --title 'Bug report'")
    git(d, "init", "-q")
    git(d, "config", "alias.cc", "commit -m")
    git(d, "config", "alias.st", "status")
    blocked("git cc 'bad subject'")
    allowed("git cc 'feat: x'")
    allowed("git st")
    code, _, err = run("commit_msg_guard.py", {"tool_name": "Bash", "tool_input": "oops"})
    assert code == 2 and "Blocked" in err, err
    assert run("commit_msg_guard.py", {})[0] == 0
    shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
