"""Tests that shell redirections never change a guard hook's decision."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import agent_files_guard_test as af
import hooks_test as ht
import merge_guard_review_test as mg
from no_agent_attribution import tokens_of

HERE = Path(__file__).parent
SUFFIXES = ("", " 2>&1 | tail -2", " > /dev/null", " 2> /dev/null", " &> /dev/null", " >> out.log 2>&1")


def test_tokens_drop_every_redirection_form():
    base = ["git", "push", "origin", "dev"]
    forms = (
        "2>&1", "2>file", "2> file", ">file", "> file", ">>file", ">> file", "1>>file",
        "&>file", "&> file", "&>>file", "<file", "< file", "<<<word", "<<< word", "3<&0", "0<&3",
        "2>&-", ">|file", "12>&1", "2>/dev/null", "> /dev/null",
    )
    for form in forms:
        assert tokens_of("git push origin dev " + form) == base, (form, tokens_of("git push origin dev " + form))
        assert tokens_of("git push " + form + " origin dev") == ["git", "push", "origin", "dev"], form


def test_tokens_keep_real_arguments_and_heredocs():
    assert tokens_of("git push origin 2 > f") == ["git", "push", "origin", "2"]
    assert tokens_of("git log -2 2>&1") == ["git", "log", "-2"]
    assert tokens_of('git commit -m "a 2>&1 b"') == ["git", "commit", "-m", "a 2>&1 b"]
    assert tokens_of("git add f >out && git add g") == ["git", "add", "f", None, "git", "add", "g"]
    assert tokens_of("cat <<EOF\nx 2>&1\nEOF") == ["cat"]
    assert tokens_of("git commit -F - <<'EOF'\nfeat: x\nEOF") == ["git", "commit", "-F", "-"]
    assert tokens_of("git x <(foo)")[:2] == ["git", "x"]


def test_tokens_unbalanced_quote_fallback_drops_redirections():
    assert tokens_of("git push origin dev 2>&1 'oops") == ["git", "push", "origin", "dev", "'oops"]
    assert tokens_of("git push origin dev 2> /dev/null 'oops") == ["git", "push", "origin", "dev", "'oops"]
    assert tokens_of("git push origin dev > out 'oops") == ["git", "push", "origin", "dev", "'oops"]


def test_agent_files_guard_push_and_add():
    work, bare = af.make_remote_pair()
    af.git(work, "push", "origin", "feat/x")
    af.write(work, "c.txt")
    af.git(work, "add", "c.txt")
    af.git(work, "commit", "-m", "c")
    for suffix in SUFFIXES:
        assert af.hook("git push -u origin feat/x" + suffix, work)[0] == 0, suffix
    af.write(work, "docs/p.md")
    af.git(work, "add", "-f", "docs/p.md")
    af.git(work, "commit", "-m", "docs")
    af.git(work, "rm", "--cached", "docs/p.md")
    af.git(work, "commit", "-m", "drop")
    for suffix in SUFFIXES:
        code, err = af.hook("git push -u origin feat/x" + suffix, work)
        assert code == 2 and "docs/p.md" in err, (suffix, code, err)
    d = af.make_repo()
    af.write(d, ".gitignore", "docs/\n")
    af.write(d, "docs/y.md")
    for suffix in SUFFIXES:
        assert af.hook("git add docs/y.md" + suffix, d)[0] == 2, suffix
        assert af.hook("git add .gitignore" + suffix, d)[0] == 0, suffix
        assert af.hook("git add -f ." + suffix, d)[0] == 2, suffix


def test_merge_guard_merge_pull_cherry_pick_push():
    d = mg.make_repo()
    mg.with_feature(d)
    tip = mg.git(d, "rev-parse", "feat/x")
    blocked, _ = mg.make_stub(1)
    allowed, _ = mg.make_stub(0)
    for suffix in SUFFIXES:
        assert mg.hook("git merge feat/x" + suffix, d, {"REVIEW_RECORD_PY": allowed})[0] == 0, suffix
        assert mg.hook("git merge feat/x" + suffix, d, {"REVIEW_RECORD_PY": blocked})[0] == 2, suffix
        assert mg.hook("git cherry-pick " + tip + suffix, d, {"REVIEW_RECORD_PY": allowed})[0] == 0, suffix
        assert mg.hook("git cherry-pick " + tip + suffix, d, {"REVIEW_RECORD_PY": blocked})[0] == 2, suffix
    bare = Path(os.path.realpath(tempfile.mkdtemp()))
    mg.git(bare, "init", "--bare", "-b", "main")
    mg.git(d, "remote", "add", "origin", str(bare))
    mg.git(d, "push", "origin", "main")
    mg.git(d, "fetch", "origin")
    for suffix in SUFFIXES:
        assert mg.hook("git pull origin main" + suffix, d, {"REVIEW_RECORD_PY": allowed})[0] == 0, suffix
        assert mg.hook("git pull --ff-only origin" + suffix, d, {"REVIEW_RECORD_PY": allowed})[0] == 0, suffix
        assert mg.hook("git push origin feat/x:main" + suffix, d, {"REVIEW_RECORD_PY": allowed})[0] == 0, suffix
        assert mg.hook("git push origin feat/x:main" + suffix, d, {"REVIEW_RECORD_PY": blocked})[0] == 2, suffix
        assert mg.hook("git push origin feat/x" + suffix, d, {"REVIEW_RECORD_PY": blocked})[0] == 0, suffix
    dev = mg.make_repo(branch="dev")
    mg.git(dev, "checkout", "-b", "feat/x")
    mg.commit(dev, "b.txt")
    mg.git(dev, "checkout", "dev")
    for suffix in SUFFIXES:
        assert mg.hook("git push -u origin dev" + suffix, dev, {"REVIEW_RECORD_PY": blocked})[0] == 0, suffix


def test_commit_msg_guard():
    d = Path(tempfile.mkdtemp()).resolve()
    good = d / "good.txt"
    good.write_text("fix(api): handle empty reply\n\nbody\n")
    bad = d / "bad.txt"
    bad.write_text("Fix the thing\n\nbody\n")

    def decide(cmd):
        return ht.run("commit_msg_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": cmd}})[0]

    for suffix in SUFFIXES:
        assert decide("git commit -m 'feat: x'" + suffix) == 0, suffix
        assert decide("git commit -m 'bad subject'" + suffix) == 2, suffix
        assert decide("git commit -F good.txt" + suffix) == 0, suffix
        assert decide("git commit -F bad.txt" + suffix) == 2, suffix
        assert decide("git commit -F - <<< 'feat: x'" + suffix) == 0, suffix
        assert decide("git commit -F - <<< 'bad'" + suffix) == 2, suffix
        assert decide("git merge feat -m 'feat: x'" + suffix) == 0, suffix
        assert decide("git merge feat -m 'bad'" + suffix) == 2, suffix
        assert decide("gh pr create --title 'feat: x' --body b" + suffix) == 0, suffix
        assert decide("gh pr create --title 'Add x' --body b" + suffix) == 2, suffix


def test_advisory_guard():
    d = Path(tempfile.mkdtemp()).resolve()
    (d / "ok.md").write_text("plain body\n")
    (d / "bad.md").write_text("this is an xss in the page\n")

    def decide(cmd):
        return ht.run("advisory_guard.py", {"tool_name": "Bash", "cwd": str(d), "tool_input": {"command": cmd}})[0]

    for suffix in SUFFIXES:
        assert decide("gh issue create --title 'a typo' --body b" + suffix) == 0, suffix
        assert decide("gh issue create --title 'XSS in the form' --body b" + suffix) == 2, suffix
        assert decide("gh issue create --title t --body-file ok.md" + suffix) == 0, suffix
        assert decide("gh issue create --title t --body-file bad.md" + suffix) == 2, suffix


def test_coderabbit_guard():
    def decide(cmd):
        payload = {"tool_name": "Bash", "cwd": "/tmp", "tool_input": {"command": cmd}}
        p = subprocess.run([sys.executable, str(HERE / "coderabbit_guard.py")], input=json.dumps(payload), capture_output=True, text=True)
        return p.returncode

    for suffix in SUFFIXES:
        assert decide("coderabbit review --agent" + suffix) == 2, suffix
        assert decide("cr review" + suffix) == 2, suffix
        assert decide("coderabbit auth status" + suffix) == 0, suffix
        assert decide("git status" + suffix) == 0, suffix


if __name__ == "__main__":
    failed = 0
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f) and f.__module__ == "__main__"]
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as err:
            failed += 1
            print("FAIL", name, repr(err))
    print(f"{len(tests) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
