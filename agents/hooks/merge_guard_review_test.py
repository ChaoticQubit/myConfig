"""Tests for the review rule of merge_guard.py: real temp git repos, a stub review_record.py, a fake gh."""
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
SCRIPT = HERE / "merge_guard.py"
PR_MERGE = "gh " + "pr " + "merge"


def git(cwd, *args):
    done = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True, text=True)
    return done.stdout.strip()


def commit(d, name, text="x", message=None):
    (Path(d) / name).write_text(text)
    git(d, "add", name)
    git(d, "commit", "-m", message or f"feat: {name}")
    return git(d, "rev-parse", "HEAD")


def make_repo(branch="main"):
    d = Path(os.path.realpath(tempfile.mkdtemp()))
    git(d, "init", "-b", branch)
    commit(d, "a.txt", "a", "feat: init")
    return d


def make_exe(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def make_stub(exit_code=0):
    d = Path(tempfile.mkdtemp())
    log = d / "calls"
    script = d / "review_record.py"
    script.write_text(
        "import sys\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"if {exit_code}:\n    print('aaa..bbb missing: coderabbit, security-audit')\n"
        f"sys.exit({exit_code})\n")
    return str(script), log


def hook(cmd, cwd, env=None):
    payload = {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}
    full = {**os.environ, "MYCONFIG_ROOT": "/nonexistent-myconfig", **(env or {})}
    p = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(payload),
                       capture_output=True, text=True, env=full)
    return p.returncode, p.stderr


def calls(log):
    return log.read_text().splitlines() if log.exists() else []


def with_feature(d):
    git(d, "checkout", "-b", "feat/x")
    sha = commit(d, "b.txt")
    git(d, "checkout", "main")
    return sha


def test_words_inside_a_heredoc_or_quote_do_not_fire():
    d = make_repo()
    gh = make_exe(d / "gh", "exit 1\n")
    env = {"GH_BIN": gh}
    heredoc = f"python3 - <<'EOF'\nprint('{PR_MERGE} 5')\nsubprocess.run(['git', 'merge', 'x'])\nEOF"
    assert hook(heredoc, d, env)[0] == 0
    assert hook(f'echo "{PR_MERGE} 3"', d, env)[0] == 0
    assert hook(f"git commit -m '{PR_MERGE} 3'", d, env)[0] == 0
    assert hook(f"cat <<EOF\n{PR_MERGE} 9\nEOF", d, env)[0] == 0
    assert hook(f"{PR_MERGE} 3", d, env)[0] == 2


def test_merge_into_review_branch_needs_a_record():
    d = make_repo()
    sha = with_feature(d)
    base = git(d, "rev-parse", "HEAD")
    stub, log = make_stub(1)
    code, err = hook("git merge feat/x", d, {"REVIEW_RECORD_PY": stub})
    assert code == 2 and "missing: coderabbit" in err, err
    assert calls(log)[0].endswith(f"--base {base} --head {sha}"), calls(log)
    stub, log = make_stub(0)
    for cmd in ("git merge --ff-only feat/x", "git merge --no-ff feat/x", f"git -C {d} merge feat/x", f"cd {d} && git merge feat/x"):
        assert hook(cmd, d, {"REVIEW_RECORD_PY": stub})[0] == 0, cmd
    assert len(calls(log)) == 4


def test_merge_on_a_feature_branch_is_not_checked():
    d = make_repo()
    with_feature(d)
    git(d, "checkout", "-b", "feat/y")
    stub, log = make_stub(1)
    assert hook("git merge feat/x", d, {"REVIEW_RECORD_PY": stub})[0] == 0
    assert calls(log) == []


def test_merge_through_a_shell_wrapper_is_checked():
    d = make_repo()
    with_feature(d)
    stub, _ = make_stub(1)
    assert hook("bash -c 'git merge feat/x'", d, {"REVIEW_RECORD_PY": stub})[0] == 2


def test_merge_abort_and_unknown_ref():
    d = make_repo()
    stub, _ = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub}
    assert hook("git merge --abort", d, env)[0] == 0
    code, err = hook("git merge nonesuch", d, env)
    assert code == 2 and "cannot resolve" in err


def commit_policy(d, text):
    (d / ".claude").mkdir(exist_ok=True)
    (d / ".claude" / "review-policy.json").write_text(text)
    git(d, "add", ".claude/review-policy.json")
    git(d, "commit", "-m", "chore: policy")


def test_custom_policy_review_into():
    d = make_repo()
    with_feature(d)
    commit_policy(d, json.dumps({"review_into": ["release/*"]}))
    stub, log = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub}
    assert hook("git merge feat/x", d, env)[0] == 0
    git(d, "checkout", "-b", "release/1")
    assert hook("git merge feat/x", d, env)[0] == 2
    commit_policy(d, "{not json")
    assert hook("git merge feat/x", d, env)[0] == 2


def test_uncommitted_policy_edit_cannot_loosen_the_target():
    d = make_repo()
    with_feature(d)
    (d / ".claude").mkdir()
    (d / ".claude" / "review-policy.json").write_text(json.dumps({"review_into": ["release/*"]}))
    stub, log = make_stub(1)
    assert hook("git merge feat/x", d, {"REVIEW_RECORD_PY": stub})[0] == 2


def test_exempt_under_myconfig_root():
    d = make_repo()
    with_feature(d)
    stub, log = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub, "MYCONFIG_ROOT": str(d.parent)}
    assert hook("git merge feat/x", d, env)[0] == 0
    assert calls(log) == []


def test_missing_record_script_blocks():
    d = make_repo()
    with_feature(d)
    code, err = hook("git merge feat/x", d, {"REVIEW_RECORD_PY": "/nonexistent/review_record.py"})
    assert code == 2 and "not found" in err, err


def test_real_review_record_script_is_found_next_to_workflow():
    d = make_repo()
    sha = with_feature(d)
    code, err = hook("git merge feat/x", d)
    assert code == 2 and "no recorded review" in err, err
    assert hook("git merge HEAD", d)[0] == 0
    assert sha


def test_pull_checks_the_remote_tracking_ref():
    d = make_repo()
    bare = Path(os.path.realpath(tempfile.mkdtemp()))
    git(bare, "init", "--bare", "-b", "main")
    git(d, "remote", "add", "origin", str(bare))
    git(d, "push", "origin", "main")
    other = Path(os.path.realpath(tempfile.mkdtemp())) / "c"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True, capture_output=True)
    new = commit(other, "c.txt")
    git(other, "push", "origin", "main")
    stub, log = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub}
    code, err = hook("git pull origin nobranch", d, env)
    assert code == 2 and "cannot resolve" in err and "origin/nobranch" in err, err
    git(d, "fetch", "origin")
    code, err = hook("git pull origin main", d, env)
    assert code == 2 and "missing" in err, err
    assert calls(log)[-1].endswith(f"--head {new}"), calls(log)
    stub, log = make_stub(0)
    assert hook("git pull", d, {"REVIEW_RECORD_PY": stub})[0] == 0
    assert hook("git pull --ff-only origin", d, {"REVIEW_RECORD_PY": stub})[0] == 0


def test_cherry_pick_checks_each_commit_parent_to_commit():
    d = make_repo()
    git(d, "checkout", "-b", "feat/x")
    one = commit(d, "b.txt")
    two = commit(d, "c.txt")
    git(d, "checkout", "main")
    stub, log = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub}
    code, err = hook(f"git cherry-pick {two}", d, env)
    assert code == 2 and "missing" in err, err
    assert calls(log)[0].endswith(f"--base {one} --head {two}"), calls(log)
    stub, log = make_stub(0)
    env = {"REVIEW_RECORD_PY": stub}
    assert hook(f"git cherry-pick {one}..{two}", d, env)[0] == 0
    assert hook("git cherry-pick feat/x~1 feat/x", d, env)[0] == 0
    assert len(calls(log)) == 3
    assert hook("git cherry-pick --abort", d, {"REVIEW_RECORD_PY": make_stub(1)[0]})[0] == 0
    git(d, "checkout", "-b", "feat/y")
    assert hook(f"git cherry-pick {one}", d, {"REVIEW_RECORD_PY": make_stub(1)[0]})[0] == 0


def test_push_to_a_review_branch_is_checked():
    d = make_repo()
    bare = Path(os.path.realpath(tempfile.mkdtemp()))
    git(bare, "init", "--bare", "-b", "main")
    git(d, "remote", "add", "origin", str(bare))
    git(d, "push", "origin", "main")
    git(d, "checkout", "-b", "feat/x")
    tip = commit(d, "b.txt")
    base = git(d, "rev-parse", "main")
    stub, log = make_stub(1)
    env = {"REVIEW_RECORD_PY": stub}
    code, err = hook("git push origin feat/x:main", d, env)
    assert code == 2 and "missing" in err, err
    assert calls(log)[-1].endswith(f"--base {base} --head {tip}"), calls(log)
    assert hook("git push origin HEAD:refs/heads/main", d, env)[0] == 2
    assert hook("git push origin feat/x", d, env)[0] == 0
    assert hook("git push origin :main", d, env)[0] == 0
    assert hook("git push --delete origin main", d, env)[0] == 0
    assert hook("git push -u origin feat/x:feat/z", d, env)[0] == 0
    stub, log = make_stub(0)
    assert hook("git push origin feat/x:main", d, {"REVIEW_RECORD_PY": stub})[0] == 0
    assert hook("git push . feat/x:main", d, {"REVIEW_RECORD_PY": stub})[0] == 0
    assert hook("git push origin feat/x:dev", d, {"REVIEW_RECORD_PY": stub})[0] == 2


def test_push_of_a_branch_to_its_own_name_is_publishing():
    d = make_repo(branch="dev")
    git(d, "checkout", "-b", "feat/x")
    commit(d, "b.txt")
    git(d, "checkout", "dev")
    env = {"REVIEW_RECORD_PY": make_stub(1)[0]}
    for cmd in ("git push origin dev", "git push -u origin dev", "git push origin dev:dev",
                "git push origin dev:refs/heads/dev", "git push origin refs/heads/dev:dev",
                "git push origin HEAD:dev", "git push", "git push -u origin", "git push . dev:dev"):
        assert hook(cmd, d, env)[0] == 0, cmd


def test_push_onto_a_review_branch_from_another_ref_is_gated_without_a_remote():
    d = make_repo(branch="dev")
    git(d, "checkout", "-b", "feat/x")
    commit(d, "b.txt")
    env = {"REVIEW_RECORD_PY": make_stub(1)[0]}
    for cmd in ("git push origin feat/x:dev", "git push origin HEAD:dev", "git push . feat/x:dev",
                "git push origin HEAD:refs/heads/dev", "git push origin +feat/x:dev"):
        assert hook(cmd, d, env)[0] == 2, cmd
    assert hook("git push origin dev", d, env)[0] == 0


def test_publishing_a_review_branch_to_a_new_empty_remote_passes():
    d = make_repo(branch="dev")
    bare = Path(os.path.realpath(tempfile.mkdtemp()))
    git(bare, "init", "--bare", "-b", "dev")
    git(d, "remote", "add", "origin", str(bare))
    env = {"REVIEW_RECORD_PY": make_stub(1)[0]}
    assert hook("git push -u origin dev", d, env)[0] == 0
    git(d, "checkout", "-b", "feat/x")
    assert hook("git push origin feat/x:dev", d, env)[0] == 2
    assert hook("git push origin HEAD:dev", d, env)[0] == 2


def pr_world(threads, base_name="main", gh_threads_fail=False, drop_base=False):
    d = make_repo()
    base = git(d, "rev-parse", "HEAD")
    git(d, "checkout", "-b", "feat/x")
    head = commit(d, "README.md", "r")
    git(d, "checkout", "main")
    info = d / "pr.json"
    doc = {
        "body": "## Scorecard\nRisk: low\nFiles: 1\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: green\n",
        "files": [{"path": "README.md", "changeType": "ADDED"}], "changedFiles": 1,
        "labels": [{"name": "risk:low"}], "baseRefName": base_name,
        "baseRefOid": base, "headRefOid": head, "url": "https://github.com/o/r/pull/7",
    }
    if drop_base:
        del doc["baseRefName"]
    info.write_text(json.dumps(doc))
    graph = d / "threads.json"
    graph.write_text(json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": False}, "nodes": [{"isResolved": r} for r in threads]}}}}}))
    fail = "exit 1" if gh_threads_fail else f"cat '{graph}'"
    gh = make_exe(d / "gh", f"case \"$1 $2\" in\n'pr view') cat '{info}';;\n'api graphql') {fail};;\nesac\n")
    return d, gh


def test_pr_merge_needs_record_and_resolved_threads():
    d, gh = pr_world([True, True])
    stub, log = make_stub(0)
    env = {"GH_BIN": gh, "REVIEW_RECORD_PY": stub}
    assert hook(f"{PR_MERGE} 7 --squash", d, env)[0] == 0
    assert calls(log)
    stub, _ = make_stub(1)
    code, err = hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})
    assert code == 2 and "missing" in err, err


def test_pr_merge_blocks_on_unresolved_threads():
    d, gh = pr_world([True, False])
    stub, _ = make_stub(0)
    code, err = hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})
    assert code == 2 and "unresolved" in err, err


def test_pr_merge_blocks_when_gh_cannot_list_threads():
    d, gh = pr_world([True], gh_threads_fail=True)
    stub, _ = make_stub(0)
    code, err = hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})
    assert code == 2 and "review threads" in err, err


def test_pr_into_a_non_review_branch_skips_the_review_rule():
    d, gh = pr_world([False], base_name="feat/base")
    stub, log = make_stub(1)
    assert hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})[0] == 0
    assert calls(log) == []


def test_pr_in_an_exempt_repo_skips_the_review_rule():
    d, gh = pr_world([False])
    stub, log = make_stub(1)
    env = {"GH_BIN": gh, "REVIEW_RECORD_PY": stub, "MYCONFIG_ROOT": str(d.parent)}
    assert hook(f"{PR_MERGE} 7", d, env)[0] == 0
    assert calls(log) == []


def test_pr_merge_blocks_when_gh_reports_no_base_branch():
    stub, log = make_stub(0)
    d, gh = pr_world([True], drop_base=True)
    code, err = hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})
    assert code == 2 and "baseRefName" in err, err
    d, gh = pr_world([True], base_name="")
    code, err = hook(f"{PR_MERGE} 7", d, {"GH_BIN": gh, "REVIEW_RECORD_PY": stub})
    assert code == 2 and "baseRefName" in err, err
    d, gh = pr_world([True], drop_base=True)
    env = {"GH_BIN": gh, "REVIEW_RECORD_PY": stub, "MYCONFIG_ROOT": str(d.parent)}
    assert hook(f"{PR_MERGE} 7", d, env)[0] == 2


if __name__ == "__main__":
    failed = 0
    names = [n for n in sorted(globals()) if n.startswith("test_")]
    for name in names:
        try:
            globals()[name]()
            print("ok  ", name)
        except AssertionError as e:
            failed += 1
            print("FAIL", name, e)
    print(f"{len(names) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
