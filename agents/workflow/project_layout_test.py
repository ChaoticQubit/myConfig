"""Runnable check for project_layout.py: python3 -I -B project_layout_test.py (builds its own temp roots)."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
BASES = []


def git(cwd, *args):
    """Run git in cwd with a fixed identity; raise on failure."""
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True)


def make_root():
    """Return a fresh resolved temp root directory."""
    base = Path(tempfile.mkdtemp()).resolve()
    BASES.append(base)
    return base


def make_repo(root, name):
    """Create a repository with one commit directly in root."""
    d = root / name
    d.mkdir()
    git(d, "init", "-b", "main")
    (d / "a.txt").write_text("a")
    git(d, "add", ".")
    git(d, "commit", "-m", "init")
    return d


def check(*roots):
    """Run the checker on roots; return (exit code, list of violation dicts)."""
    p = subprocess.run([sys.executable, "-I", "-B", str(HERE / "project_layout.py"), *map(str, roots)], capture_output=True, text=True)
    return p.returncode, [json.loads(line) for line in p.stdout.splitlines()]


def rules(found):
    """Return the sorted set of rule names in found."""
    return sorted({v["rule"] for v in found})


def test_clean_root_exits_zero():
    root = make_root()
    repo = make_repo(root, "proj")
    git(repo, "worktree", "add", str(repo / ".claude" / "worktrees" / "w1"), "-b", "w1")
    (repo / "media").mkdir()
    code, found = check(root)
    assert code == 0 and found == [], found


def test_sibling_folder_flagged():
    root = make_root()
    make_repo(root, "proj")
    (root / "proj-wt").mkdir()
    (root / "PROJ_media").mkdir()
    (root / "other").mkdir()
    (root / "projector").mkdir()
    code, found = check(root)
    assert code == 1
    assert {v["path"] for v in found if v["rule"] == "sibling"} == {str(root / "proj-wt"), str(root / "PROJ_media")}


def test_outside_worktree_flagged_by_both_rules():
    root = make_root()
    repo = make_repo(root, "proj")
    git(repo, "worktree", "add", str(root / "elsewhere" / "w"), "-b", "w")
    code, found = check(root)
    assert code == 1
    assert "worktree-location" in rules(found) and "worktree-list" in rules(found), found


def test_broken_worktree_link_flagged():
    root = make_root()
    (root / "x" / "y").mkdir(parents=True)
    (root / "x" / "y" / ".git").write_text("gitdir: /nonexistent/place/.git/worktrees/y\n")
    code, found = check(root)
    assert code == 1
    assert any(v["reason"] == "broken worktree link" for v in found), found


def test_worktree_depth_limit():
    root = make_root()
    deep = root / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    (deep / ".git").write_text("gitdir: /nonexistent/.git/worktrees/d\n")
    assert check(root) == (0, [])


def test_check_is_read_only():
    root = make_root()
    make_repo(root, "proj")
    (root / "proj-wt").mkdir()
    before = sorted(p.name for p in root.iterdir())
    check(root)
    assert sorted(p.name for p in root.iterdir()) == before


def teardown():
    """Remove every temp root created by the tests."""
    for b in BASES:
        shutil.rmtree(b, ignore_errors=True)


if __name__ == "__main__":
    try:
        for name, fn in sorted(globals().items()):
            if name.startswith("test_"):
                fn()
                print("ok", name)
    finally:
        teardown()
