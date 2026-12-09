"""Runnable check for cleanup.py: python3 -I -B cleanup_test.py (builds its own temp roots)."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASES = []

sys.path.insert(0, str(Path(__file__).parent))
import cleanup


def make_tree():
    base = Path(tempfile.mkdtemp()).resolve()
    BASES.append(base)
    root = base / "root"
    (root / "backup-a").mkdir(parents=True)
    (root / "backup-a" / "f.txt").write_text("x")
    (root / "notes.tmp").write_text("y")
    (root / "repo" / ".git").mkdir(parents=True)
    outside = base / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("z")
    return base, root, outside


def test_apply_deletes_only_listed_paths():
    base, root, outside = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"# reviewed\n{root / 'backup-a'}\n{root / 'notes.tmp'}\n")
    report = cleanup.run(manifest, apply=True, roots=[root])
    assert not (root / "backup-a").exists()
    assert not (root / "notes.tmp").exists()
    assert (outside / "keep.txt").exists()
    assert [r["action"] for r in report] == ["deleted", "deleted"]


def test_show_deletes_nothing():
    base, root, _ = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"{root / 'backup-a'}\n")
    report = cleanup.run(manifest, apply=False, roots=[root])
    assert (root / "backup-a").exists()
    assert report[0]["action"] == "would delete" and report[0]["bytes"] == 1


def test_refuses_unsafe_paths():
    base, root, outside = make_tree()
    for bad in ["relative/path", str(outside / "keep.txt"), str(root), "/", str(Path.home()), str(root / "repo"), str(root / "backup-a" / ".." / ".." / "outside")]:
        manifest = base / "m.txt"
        manifest.write_text(bad + "\n")
        report = cleanup.run(manifest, apply=True, roots=[root])
        assert report[0]["action"].startswith("refused"), (bad, report)
    assert (outside / "keep.txt").exists()
    assert (root / "repo" / ".git").exists()


def test_symlink_is_unlinked_not_followed():
    base, root, outside = make_tree()
    link = root / "link"
    os.symlink(outside, link)
    manifest = base / "m.txt"
    manifest.write_text(f"{link}\n")
    cleanup.run(manifest, apply=True, roots=[root])
    assert not link.is_symlink()
    assert (outside / "keep.txt").exists()


def test_missing_path_is_reported():
    base, root, _ = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"{root / 'gone'}\n")
    assert cleanup.run(manifest, apply=True, roots=[root])[0]["action"] == "missing"


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True)


def test_live_worktree_reports_uncommitted_and_is_pruned():
    base, root, _ = make_tree()
    repo = base / "main"
    repo.mkdir()
    git("init", "-q", cwd=repo)
    (repo / "a.txt").write_text("a")
    git("add", "a.txt", cwd=repo)
    git("commit", "-qm", "a", cwd=repo)
    wt = root / "wt"
    git("worktree", "add", "-q", "-b", "side", str(wt), cwd=repo)
    (wt / "new.txt").write_text("n")
    manifest = base / "m.txt"
    manifest.write_text(f"{wt}\n")
    row = cleanup.run(manifest, apply=False, roots=[root])[0]
    assert row["worktree"] and row["uncommitted"] == 1, row
    cleanup.run(manifest, apply=True, roots=[root])
    listed = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout
    assert str(wt) not in listed and not wt.exists()


def test_broken_worktree_link_reports_unknown():
    base, root, _ = make_tree()
    wt = root / "broken"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: /nonexistent/.git/worktrees/broken\n")
    manifest = base / "m.txt"
    manifest.write_text(f"{wt}\n")
    assert cleanup.run(manifest, apply=False, roots=[root])[0]["uncommitted"] == "unknown"


def test_default_roots_refuse_the_temp_dir_itself():
    base, _, _ = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"{Path(tempfile.gettempdir()).resolve()}\n/private/var/folders\n")
    assert all(r["action"].startswith("refused") for r in cleanup.run(manifest, apply=False))


def test_default_roots_allow_build_caches_only_below_their_root():
    base, _, _ = make_tree()
    caches = Path.home() / "Library" / "Caches"
    manifest = base / "m.txt"
    manifest.write_text(f"{caches / 'crazyagent' / 'targets' / 'no-such-worktree'}\n{caches / 'crazyagent'}\n{caches / 'other-app'}\n")
    actions = [r["action"] for r in cleanup.run(manifest, apply=False)]
    assert not actions[0].startswith("refused"), actions
    assert actions[1].startswith("refused") and actions[2].startswith("refused"), actions


def test_cli_refuses_apply_without_yes():
    base, root, _ = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"{root / 'notes.tmp'}\n")
    out = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).parent / "cleanup.py"), "apply", str(manifest)], capture_output=True, text=True)
    assert out.returncode == 2
    assert (root / "notes.tmp").exists()


if __name__ == "__main__":
    try:
        for name, fn in sorted(globals().items()):
            if name.startswith("test_"):
                fn()
    finally:
        for base in BASES:
            shutil.rmtree(base)
    print("ok")
