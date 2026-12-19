"""Tests for review_route.py: glob matching and the routing rules on real git repos."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import review_route as rr


def git(cwd, *args):
    done = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True, text=True)
    return done.stdout.strip()


def make_repo(policy=None):
    d = Path(tempfile.mkdtemp())
    git(d, "init", "-b", "main")
    (d / "README.txt").write_text("x\n")
    if policy is not None:
        (d / ".claude").mkdir()
        (d / ".claude" / "review-policy.json").write_text(json.dumps(policy))
    git(d, "add", "-A")
    git(d, "commit", "-m", "chore: init")
    return d


def commit(d, files, message="feat: change"):
    for name, body in files.items():
        p = d / name
        if body is None:
            git(d, "rm", "-q", name)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        git(d, "add", name)
    git(d, "commit", "-m", message)
    return git(d, "rev-parse", "HEAD")


def cli(d, base, head):
    done = subprocess.run(
        [sys.executable, str(HERE / "review_route.py"), "route", "--base", base, "--head", head, "--repo", str(d)],
        capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def test_glob_double_star():
    assert rr.glob_match("apps/**", "apps/web/app/page.tsx")
    assert rr.glob_match("apps/**", "apps")
    assert rr.glob_match("apps/**", "apps/x")
    assert not rr.glob_match("apps/**", "appsx/y")
    assert not rr.glob_match("apps/**", "other/apps/x")
    assert rr.glob_match("**/page.tsx", "page.tsx")
    assert rr.glob_match("**/page.tsx", "a/b/page.tsx")
    assert not rr.glob_match("**/page.tsx", "a/b/xpage.tsx")
    assert rr.glob_match("apps/**/page.tsx", "apps/page.tsx")
    assert rr.glob_match("apps/**/page.tsx", "apps/a/b/page.tsx")
    assert rr.glob_match("src/*.py", "src/a.py")
    assert not rr.glob_match("src/*.py", "src/sub/a.py")
    assert rr.glob_match("a?c", "abc")
    assert not rr.glob_match("a?c", "a/c")
    assert rr.glob_match("a.b", "a.b")
    assert not rr.glob_match("a.b", "axb")


def test_docs_only_change_routes_to_claude():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {"docs/guide.md": "hi\n", "notes/x.txt": "y\n"})
    code, out, _ = cli(d, base, head)
    route = json.loads(out)
    assert code == 0
    assert route["reviewer"] == "claude" and route["product_files"] == []
    assert route["interrogate"] is False and route["security_audit"] is True
    assert route["files"] == 2 and route["tier"] in ("low", "medium")
    shutil.rmtree(d)


def test_no_policy_every_path_is_product():
    d = make_repo()
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {"docs/guide.md": "hi\n"})
    route = rr.compute_route(str(d), base, head)
    assert route.product_files == ["docs/guide.md"]
    assert any("no review policy" in r for r in route.reasons)
    assert route.reviewer == "claude"
    head2 = commit(d, {"a.py": "1\n", "b.py": "1\n", "c.py": "1\n", "d.py": "1\n",
                       "e.py": "1\n", "f.py": "1\n"})
    route2 = rr.compute_route(str(d), head, head2)
    assert route2.reviewer == "coderabbit" and len(route2.product_files) == 6
    shutil.rmtree(d)


def test_product_file_count_boundary():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    five = commit(d, {"apps/%d.ts" % i: "x\n" for i in range(5)})
    assert rr.compute_route(str(d), base, five).reviewer == "claude"
    six = commit(d, {"apps/%d.ts" % i: "y\n" for i in range(5, 11)})
    assert rr.compute_route(str(d), five, six).reviewer == "coderabbit"
    shutil.rmtree(d)


def test_total_file_cap_with_product_file():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    files = {"docs/%d.md" % i: "x\n" for i in range(15)}
    files["apps/a.ts"] = "x\n"
    head = commit(d, files)
    route = rr.compute_route(str(d), base, head)
    assert route.files == 16 and route.reviewer == "coderabbit"
    shutil.rmtree(d)


def test_high_tier_needs_coderabbit_and_interrogate():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {"apps/package.json": "{}\n"})
    route = rr.compute_route(str(d), base, head)
    assert route.tier == "high" and route.reviewer == "coderabbit" and route.interrogate
    head2 = commit(d, {"apps/auth/login.ts": "x\n"})
    route2 = rr.compute_route(str(d), head, head2)
    assert route2.tier == "critical" and route2.interrogate
    shutil.rmtree(d)


def test_high_tier_outside_product_routes_to_coderabbit():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    for name in ("package.json", "package-lock.json", ".github/workflows/ci.yml", "settings.json"):
        head = commit(d, {name: "{}\n"})
        route = rr.compute_route(str(d), base, head)
        assert route.product_files == [] and route.reviewer == "coderabbit", name
        assert route.interrogate and route.tier in ("high", "critical"), name
        base = head
    shutil.rmtree(d)


def test_policy_is_read_from_the_base_not_the_branch():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    narrowed = commit(d, {".claude/review-policy.json": json.dumps({"product": ["nothing/**"]}),
                          **{"apps/%d.ts" % i: "x\n" for i in range(6)}})
    route = rr.compute_route(str(d), base, narrowed)
    assert len(route.product_files) == 6 and route.reviewer == "coderabbit"
    shutil.rmtree(d)


def test_policy_change_alone_routes_to_coderabbit():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {".claude/review-policy.json": json.dumps({"product": ["apps/**", "lib/**"]})})
    route = rr.compute_route(str(d), base, head)
    assert route.reviewer == "coderabbit" and any("policy" in r for r in route.reasons)
    shutil.rmtree(d)


def test_uncommitted_policy_edit_is_ignored():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {"apps/%d.ts" % i: "x\n" for i in range(6)})
    (d / ".claude" / "review-policy.json").write_text(json.dumps({"product": ["nothing/**"]}))
    assert rr.compute_route(str(d), base, head).reviewer == "coderabbit"
    shutil.rmtree(d)


def test_policy_absent_at_base_makes_every_path_product():
    d = make_repo()
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {".claude/review-policy.json": json.dumps({"product": ["nothing/**"]}),
                      "a.py": "1\n", "b.py": "1\n", "c.py": "1\n",
                      "d.py": "1\n", "e.py": "1\n"})
    route = rr.compute_route(str(d), base, head)
    assert len(route.product_files) == 6 and route.reviewer == "coderabbit"
    shutil.rmtree(d)


def test_deleted_files_count():
    d = make_repo({"product": ["apps/**"]})
    first = commit(d, {"apps/gone.ts": "x\n"})
    head = commit(d, {"apps/gone.ts": None})
    route = rr.compute_route(str(d), first, head)
    assert route.files == 1 and route.product_files == ["apps/gone.ts"]
    shutil.rmtree(d)


def test_renames_report_both_paths():
    d = make_repo({"product": ["apps/**"]})
    first = commit(d, {"apps/old.ts": "same content\n"})
    (d / "docs").mkdir()
    git(d, "mv", "apps/old.ts", "docs/new.md")
    git(d, "commit", "-m", "refactor: move")
    head = git(d, "rev-parse", "HEAD")
    route = rr.compute_route(str(d), first, head)
    assert route.files == 2 and route.product_files == ["apps/old.ts"]
    shutil.rmtree(d)


def test_cli_bad_revision_exits_one():
    d = make_repo()
    code, out, err = cli(d, "nosuchrev", "HEAD")
    assert code == 1 and out == "" and "review_route" in err
    shutil.rmtree(d)


def test_bad_policy_is_an_error():
    d = make_repo()
    (d / ".claude").mkdir()
    (d / ".claude" / "review-policy.json").write_text("{not json")
    git(d, "add", "-A")
    git(d, "commit", "-m", "chore: policy")
    head = git(d, "rev-parse", "HEAD")
    code, _, err = cli(d, head, head)
    assert code == 1 and "policy" in err
    shutil.rmtree(d)


def test_bun_lock_only_change_routes_to_coderabbit():
    d = make_repo({"product": ["apps/**"]})
    base = git(d, "rev-parse", "HEAD")
    head = commit(d, {"bun.lock": "{}\n"})
    route = rr.compute_route(str(d), base, head)
    assert route.product_files == [] and route.tier == "high" and route.reviewer == "coderabbit"
    shutil.rmtree(d)


def test_review_into_defaults_and_policy():
    assert "main" in rr.review_into(None) and "release/*" in rr.review_into(None)
    assert rr.review_into({"review_into": ["dev"]}) == ["dev"]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
