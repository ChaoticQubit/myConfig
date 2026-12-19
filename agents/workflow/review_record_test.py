"""Tests for review_record.py: add validation, storage and range coverage on real git repos."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import review_record as rec

POLICY = {"product": ["apps/**"], "review_into": ["dev"]}
GOOD_CR = '{"type":"review","n":1}\n{"type":"complete"}\n'
PRESERVED = "looks fine\nbehavior: preserved\n"


def git(cwd, *args):
    done = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True, text=True)
    return done.stdout.strip()


def make_repo(policy=POLICY):
    d = Path(tempfile.mkdtemp())
    git(d, "init", "-b", "main")
    (d / "README.txt").write_text("x\n")
    if policy is not None:
        (d / ".claude").mkdir()
        (d / ".claude" / "review-policy.json").write_text(json.dumps(policy))
    git(d, "add", "-A")
    git(d, "commit", "-m", "chore: init")
    return d


def commit(d, files):
    for name, body in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        git(d, "add", name)
    git(d, "commit", "-m", "feat: change")
    return git(d, "rev-parse", "HEAD")


def evidence(d, name, text):
    p = d / ("ev-" + name)
    p.write_text(text)
    return str(p)


def cli(d, *args):
    done = subprocess.run(
        [sys.executable, str(HERE / "review_record.py"), *args, "--repo", str(d)],
        capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def add(d, kind, base, head, text):
    return cli(d, "add", "--kind", kind, "--base", base, "--head", head,
               "--evidence", evidence(d, kind, text))


def check(d, base, head):
    return cli(d, "check", "--base", base, "--head", head)


def review_claude(d, base, head, behavior=PRESERVED):
    assert add(d, "claude", base, head, behavior)[0] == 0
    assert add(d, "security-audit", base, head, "no findings\n")[0] == 0


def stack(d):
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    c2 = commit(d, {"apps/b.ts": "2\n"})
    c3 = commit(d, {"apps/c.ts": "3\n"})
    return c0, c1, c2, c3


def test_stack_reviewed_per_leaf_passes_as_one_range():
    d = make_repo()
    c0, c1, c2, c3 = stack(d)
    review_claude(d, c0, c1)
    review_claude(d, c1, c2)
    review_claude(d, c2, c3)
    code, out, _ = check(d, c0, c3)
    assert code == 0 and "covered" in out
    shutil.rmtree(d)


def test_unreviewed_leaf_in_stack_fails_naming_segment():
    d = make_repo()
    c0, c1, c2, c3 = stack(d)
    review_claude(d, c0, c1)
    review_claude(d, c2, c3)
    code, out, _ = check(d, c0, c3)
    assert code == 1 and c2[:12] in out and "no record" in out
    shutil.rmtree(d)


def test_missing_security_audit_fails():
    d = make_repo()
    c0, c1, c2, c3 = stack(d)
    review_claude(d, c0, c1)
    assert add(d, "claude", c1, c2, PRESERVED)[0] == 0
    review_claude(d, c2, c3)
    code, out, _ = check(d, c0, c3)
    assert code == 1 and "security-audit" in out and c2[:12] in out
    shutil.rmtree(d)


def test_whole_range_record_covers_range():
    d = make_repo()
    c0, c1, c2, c3 = stack(d)
    review_claude(d, c0, c3)
    assert check(d, c0, c3)[0] == 0
    assert check(d, c1, c3)[0] == 0
    shutil.rmtree(d)


def test_base_inside_recorded_segment_is_not_covered():
    d = make_repo()
    c0, c1, c2, c3 = stack(d)
    review_claude(d, c1, c3)
    assert check(d, c0, c3)[0] == 1
    assert check(d, c1, c3)[0] == 0
    assert check(d, c0, c1)[0] == 1
    shutil.rmtree(d)


def test_empty_range_is_covered():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    assert check(d, c0, c0)[0] == 0
    shutil.rmtree(d)


def test_coderabbit_error_event_refused_by_add():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    bad = '{"type":"review"}\n{"type":"error","message":"rate limited"}\n{"type":"complete"}\n'
    code, _, err = add(d, "coderabbit", c0, c1, bad)
    assert code == 1 and "error" in err
    assert not (Path(rec.records_dir(str(d))) / ("%s-%s-coderabbit.json" % (c1, c0))).exists()
    shutil.rmtree(d)


def test_coderabbit_needs_complete_and_json():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    assert add(d, "coderabbit", c0, c1, '{"type":"review"}\n')[0] == 1
    assert add(d, "coderabbit", c0, c1, "plain text\n")[0] == 1
    assert add(d, "coderabbit", c0, c1, "")[0] == 1
    assert add(d, "coderabbit", c0, c1, GOOD_CR)[0] == 0
    shutil.rmtree(d)


def test_other_kinds_need_nonempty_evidence():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    for kind in ("claude", "security-audit", "interrogate"):
        assert add(d, kind, c0, c1, "  \n")[0] == 1
        assert add(d, kind, c0, c1, "ok\n")[0] == 0
    assert cli(d, "add", "--kind", "claude", "--base", c0, "--head", c1,
               "--evidence", str(d / "missing"))[0] == 1
    shutil.rmtree(d)


def test_claude_behavior_changed_requires_coderabbit():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    review_claude(d, c0, c1, "behavior: changed\n")
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "coderabbit" in out
    assert add(d, "coderabbit", c0, c1, GOOD_CR)[0] == 0
    assert check(d, c0, c1)[0] == 0
    shutil.rmtree(d)


def test_claude_without_behavior_line_requires_coderabbit():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    review_claude(d, c0, c1, "all good\nbehavior: preserved-ish\n")
    assert check(d, c0, c1)[0] == 1
    shutil.rmtree(d)


def test_docs_only_claude_needs_no_behavior_line():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"docs/g.md": "hi\n"})
    review_claude(d, c0, c1, "reviewed\n")
    assert check(d, c0, c1)[0] == 0
    shutil.rmtree(d)


def test_coderabbit_route_rejects_claude_evidence():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/%d.ts" % i: "x\n" for i in range(4)})
    review_claude(d, c0, c1)
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "coderabbit" in out
    assert add(d, "coderabbit", c0, c1, GOOD_CR)[0] == 0
    assert check(d, c0, c1)[0] == 0
    shutil.rmtree(d)


def test_high_path_outside_product_requires_coderabbit():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"package.json": "{}\n"})
    review_claude(d, c0, c1, PRESERVED)
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "coderabbit" in out
    shutil.rmtree(d)


def test_branch_cannot_narrow_the_policy_it_is_judged_by():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    files = {".claude/review-policy.json": json.dumps({"product": ["nothing/**"]})}
    files.update({"apps/%d.ts" % i: "x\n" for i in range(4)})
    c1 = commit(d, files)
    review_claude(d, c0, c1, PRESERVED)
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "coderabbit" in out
    shutil.rmtree(d)


def test_high_tier_requires_interrogate():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/package.json": "{}\n"})
    assert add(d, "coderabbit", c0, c1, GOOD_CR)[0] == 0
    assert add(d, "security-audit", c0, c1, "ok\n")[0] == 0
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "interrogate" in out
    assert add(d, "interrogate", c0, c1, "ok\n")[0] == 0
    assert check(d, c0, c1)[0] == 0
    shutil.rmtree(d)


def test_no_policy_repo_treats_every_path_as_product():
    d = make_repo(policy=None)
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"docs/g.md": "hi\n"})
    review_claude(d, c0, c1, "reviewed\n")
    code, out, _ = check(d, c0, c1)
    assert code == 1 and "coderabbit" in out
    review_claude(d, c0, c1, PRESERVED)
    assert check(d, c0, c1)[0] == 0
    shutil.rmtree(d)


def test_add_is_idempotent_and_replaces():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    review_claude(d, c0, c1, "behavior: changed\n")
    assert check(d, c0, c1)[0] == 1
    review_claude(d, c0, c1, PRESERVED)
    assert check(d, c0, c1)[0] == 0
    names = os.listdir(rec.records_dir(str(d)))
    assert len([n for n in names if n.endswith(".json")]) == 2
    shutil.rmtree(d)


def test_editing_evidence_afterwards_does_not_change_record():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    src = evidence(d, "claude", PRESERVED)
    assert cli(d, "add", "--kind", "claude", "--base", c0, "--head", c1, "--evidence", src)[0] == 0
    assert add(d, "security-audit", c0, c1, "ok\n")[0] == 0
    Path(src).write_text("behavior: changed\n")
    assert check(d, c0, c1)[0] == 0
    stored = json.loads((Path(rec.records_dir(str(d))) /
                         ("%s-%s-claude.json" % (c1, c0))).read_text())
    assert len(stored["sha256"]) == 64 and stored["evidence"] != src
    shutil.rmtree(d)


def test_tampered_stored_copy_fails_check():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    review_claude(d, c0, c1)
    copy = Path(rec.records_dir(str(d))) / ("%s-%s-claude.evidence" % (c1, c0))
    copy.write_text("behavior: preserved\nextra\n")
    assert check(d, c0, c1)[0] == 1
    shutil.rmtree(d)


def test_records_are_shared_with_linked_worktree():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    review_claude(d, c0, c1)
    wt = Path(tempfile.mkdtemp()) / "wt"
    git(d, "worktree", "add", "--detach", str(wt), c1)
    assert check(wt, c0, c1)[0] == 0
    shutil.rmtree(wt.parent)
    shutil.rmtree(d)


def test_record_fields():
    d = make_repo()
    c0 = git(d, "rev-parse", "HEAD")
    c1 = commit(d, {"apps/a.ts": "1\n"})
    r = rec.add(str(d), "security-audit", c0[:8], c1[:8], evidence(d, "s", "ok\n"))
    assert (r.base, r.head, r.kind) == (c0, c1, "security-audit")
    assert r.created and r.sha256 and os.path.isfile(r.evidence)
    shutil.rmtree(d)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
