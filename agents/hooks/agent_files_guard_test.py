"""Tests for agent_files_guard.py against real temporary git repos."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
SCRIPT = HERE / "agent_files_guard.py"


def git(cwd, *args):
    p = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        capture_output=True, text=True,
    )
    assert p.returncode == 0, p.stderr
    return p.stdout


def hook(cmd, cwd, env=None):
    payload = {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}}
    p = subprocess.run(
        [sys.executable, str(SCRIPT)], input=json.dumps(payload),
        capture_output=True, text=True, env={**os.environ, **(env or {})},
    )
    return p.returncode, p.stderr


def write(repo, rel, text="x"):
    path = Path(repo) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_repo():
    d = Path(os.path.realpath(tempfile.mkdtemp()))
    git(d, "init", "-b", "feat/x")
    write(d, "a.txt", "a")
    git(d, "add", "a.txt")
    git(d, "commit", "-m", "init")
    return d


def make_remote_pair():
    bare = Path(os.path.realpath(tempfile.mkdtemp()))
    git(bare, "init", "--bare", "-b", "feat/x")
    work = make_repo()
    git(work, "remote", "add", "origin", str(bare))
    return work, bare


def test_staged_agent_file_blocks_commit():
    d = make_repo()
    for rel in ("CLAUDE.md", "sub/AGENTS.md", "CLAUDE.local.md", "docs/plan.md", "graphify-out/g.json"):
        write(d, rel)
        git(d, "add", "-f", rel)
        code, err = hook("git commit -m 'feat: x'", d)
        assert code == 2 and rel in err, (rel, code, err)
        git(d, "rm", "--cached", "-f", rel)
        (d / rel).unlink()


def test_commit_variants_block():
    d = make_repo()
    write(d, "docs/x.md")
    git(d, "add", "-f", "docs/x.md")
    other = Path(tempfile.mkdtemp())
    assert hook(f"git -C {d} commit -m 'feat: x'", other)[0] == 2
    assert hook("git -c user.name=z commit -m 'feat: x'", d)[0] == 2
    assert hook("cd " + str(d) + " && git commit -am 'feat: x'", other)[0] == 2
    assert hook("bash -c \"git commit -m 'feat: x'\"", d)[0] == 2


def test_clean_commit_and_unrelated_commands_pass():
    d = make_repo()
    write(d, "b.txt")
    git(d, "add", "b.txt")
    assert hook("git commit -m 'feat: x'", d)[0] == 0
    assert hook("git status", d)[0] == 0
    assert hook("echo git commit CLAUDE.md", d)[0] == 0


def test_rm_cached_passes():
    d = make_repo()
    write(d, "docs/x")
    git(d, "add", "-f", "docs/x")
    git(d, "-c", "core.hooksPath=/dev/null", "commit", "-m", "seed")
    git(d, "rm", "--cached", "docs/x")
    assert hook("git rm --cached docs/x", d)[0] == 0
    assert hook("git commit -m 'chore: drop'", d)[0] == 0


def test_commit_all_with_modified_tracked_docs_blocks():
    d = make_repo()
    write(d, "docs/x", "one")
    git(d, "add", "-f", "docs/x")
    git(d, "commit", "-m", "seed")
    write(d, "docs/x", "two")
    code, err = hook("git commit -am 'feat: x'", d)
    assert code == 2 and "docs/x" in err
    assert hook("git commit -m 'feat: x'", d)[0] == 0


def test_commit_with_explicit_protected_path_blocks():
    d = make_repo()
    write(d, "CLAUDE.md")
    assert hook("git commit CLAUDE.md -m 'feat: x'", d)[0] == 2


def test_add_explicit_and_force():
    d = make_repo()
    write(d, ".gitignore", "docs/\nCLAUDE.md\n")
    write(d, "docs/y.md")
    write(d, "CLAUDE.md")
    assert hook("git add docs/y.md", d)[0] == 2
    assert hook("git stage CLAUDE.md", d)[0] == 2
    assert hook("git add -f .", d)[0] == 2
    assert hook("git add --force -- docs", d)[0] == 2
    assert hook("git add -A -f", d)[0] == 2
    assert hook("git add .", d)[0] == 0
    assert hook("git add .gitignore", d)[0] == 0
    write(d, "src/m.py")
    write(d, ".gitignore", "*.log\n")
    write(d, "t.log")
    assert hook("git add -f t.log", d)[0] == 0


def test_push_with_docs_commit_blocks():
    work, bare = make_remote_pair()
    git(work, "push", "origin", "feat/x")
    write(work, "docs/p.md")
    git(work, "add", "-f", "docs/p.md")
    git(work, "commit", "-m", "docs")
    git(work, "rm", "--cached", "docs/p.md")
    git(work, "commit", "-m", "drop")
    for cmd in (
        "git push", "git push origin feat/x", "git push -u origin HEAD", "git push origin feat/x:other",
        "git push --all origin", "git push --mirror origin", f"git push {bare} feat/x",
        "git push origin +feat/x", "git push --force-with-lease origin feat/x",
    ):
        code, err = hook(cmd, work)
        assert code == 2 and "docs/p.md" in err and "rewrite" in err.lower(), (cmd, code, err)


def test_push_when_remote_empty_checks_all_commits():
    work, bare = make_remote_pair()
    write(work, "AGENTS.md")
    git(work, "add", "-f", "AGENTS.md")
    git(work, "commit", "-m", "agents")
    assert hook("git push -u origin feat/x", work)[0] == 2


def test_clean_push_and_delete_pass():
    work, bare = make_remote_pair()
    write(work, "c.txt")
    git(work, "add", "c.txt")
    git(work, "commit", "-m", "c")
    assert hook("git push -u origin feat/x", work)[0] == 0
    assert hook("git push", work)[0] == 0
    assert hook("git push origin --delete feat/x", work)[0] == 0
    assert hook("git push origin :feat/x", work)[0] == 0


def test_already_pushed_agent_file_not_blamed_again():
    work, bare = make_remote_pair()
    write(work, "docs/old.md")
    git(work, "add", "-f", "docs/old.md")
    git(work, "commit", "-m", "old")
    git(work, "push", "origin", "feat/x")
    write(work, "d.txt")
    git(work, "add", "d.txt")
    git(work, "commit", "-m", "d")
    assert hook("git push origin feat/x", work)[0] == 0


def test_myconfig_exempt():
    d = make_repo()
    write(d, "docs/x.md")
    git(d, "add", "-f", "docs/x.md")
    env = {"MYCONFIG_ROOT": str(d)}
    assert hook("git commit -m 'feat: x'", d, env)[0] == 0
    assert hook("git add -f docs/x.md", d, env)[0] == 0
    sub = d / "sub"
    sub.mkdir()
    assert hook("git commit -m 'feat: x'", sub, env)[0] == 0
    assert hook("git commit -m 'feat: x'", d)[0] == 2


def test_failing_or_unparseable_blocks():
    plain = Path(os.path.realpath(tempfile.mkdtemp()))
    code, err = hook("git commit -m 'feat: x'", plain)
    assert code == 2 and "Blocked" in err
    p = subprocess.run([sys.executable, str(SCRIPT)], input="not json", capture_output=True, text=True)
    assert p.returncode == 2


if __name__ == "__main__":
    failed = 0
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as err:
            failed += 1
            print("FAIL", name, repr(err))
    print(f"{len(tests) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
