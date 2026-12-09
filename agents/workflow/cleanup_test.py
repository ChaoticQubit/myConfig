"""Runnable check for cleanup.py: python3 -I -B cleanup_test.py (builds its own temp roots)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cleanup


def make_tree():
    base = Path(tempfile.mkdtemp()).resolve()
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


def test_cli_refuses_apply_without_yes():
    base, root, _ = make_tree()
    manifest = base / "m.txt"
    manifest.write_text(f"{root / 'notes.tmp'}\n")
    out = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).parent / "cleanup.py"), "apply", str(manifest)], capture_output=True, text=True)
    assert out.returncode == 2
    assert (root / "notes.tmp").exists()


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
