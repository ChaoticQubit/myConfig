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
    assert prompt("fix the login bug")[0] == 0


def test_merge_guard():
    d = Path(tempfile.mkdtemp())
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"echo \"$@\" > '{d}/args'\ncat '{data}'\n")
    env = {"GH_BIN": gh}

    def body(tier="medium", files=5, rev=True, tests="green"):
        card = f"## Scorecard\nRisk: {tier}\nFiles: {files}\n"
        card += "CodeRabbit: cr-1\nsecurity-audit: sa-1\n" if rev else "CodeRabbit: cr-1\n"
        return card + f"Tests: {tests}\n"

    def pr(b, nfiles=5, label="risk:medium", changed=None):
        data.write_text(json.dumps({
            "body": b,
            "files": [{"path": f"f{i}", "changeType": "MODIFIED"} for i in range(nfiles)],
            "changedFiles": nfiles if changed is None else changed,
            "labels": [{"name": label}],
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
    data.write_text(json.dumps({
        "body": body("low"), "files": [{"path": "src/auth/login.py", "changeType": "MODIFIED"}],
        "changedFiles": 1, "labels": [{"name": "risk:low"}],
    }))
    code, _, err = merge()
    assert code == 2 and "critical" in err
    data.write_text(json.dumps({
        "body": body("low"), "files": [{"path": "README.md", "changeType": "MODIFIED"}],
        "changedFiles": 1, "labels": [{"name": "risk:low"}],
    }))
    assert merge("gh pr merge --squash 12")[0] == 0
    assert "pr view 12" in (d / "args").read_text()


def test_merge_guard_high_policy():
    d = make_repo()
    (d / ".claude").mkdir()
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh}

    def card(tier="high", rechecked="yes", tests="green"):
        text = f"## Scorecard\nRisk: {tier}\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: {tests}\n"
        return text + (f"Highs re-checked: {rechecked}\n" if rechecked else "")

    def pr(b, base="release/0.5", label="risk:high"):
        data.write_text(json.dumps({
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


def test_merge_guard_scorecard_section():
    d = Path(tempfile.mkdtemp())
    data = d / "pr.json"
    gh = make_exe(d / "gh", f"cat '{data}'\n")
    env = {"GH_BIN": gh}
    merge = lambda: run("merge_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": "gh pr merge 12"}}, env)

    def pr(b):
        data.write_text(json.dumps({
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


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
