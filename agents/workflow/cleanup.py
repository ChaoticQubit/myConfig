"""Delete owner-reviewed agent leftovers: backups, scratchpads, temp files, worktrees.

Usage: cleanup.py show <manifest> | cleanup.py apply <manifest> --yes
The manifest holds one absolute path per line; `#` lines and blank lines are skipped,
and `prune <repo>` runs `git worktree prune` there. Only paths inside an allowed root
are touched; a root itself, a git repository root, home and its ancestors are refused.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_ROOTS = [Path.home() / "CrazyAgent", Path.home() / "Library" / "Caches" / "crazyagent", Path("/private/tmp"), Path(tempfile.gettempdir())]


def size_of(path):
    """Return the byte size of a file, or the summed size of a directory tree without following links."""
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    return sum(p.lstat().st_size for p in path.rglob("*") if p.is_symlink() or p.is_file())


def refusal(path, roots):
    """Return why a path may not be deleted, or None when it is safe to delete."""
    if not path.is_absolute():
        return "not an absolute path"
    if ".." in path.parts:
        return "contains .."
    parent = path.parent.resolve()
    target = parent / path.name
    home = Path.home().resolve()
    if target == home or target in home.parents or target == Path("/"):
        return "home or one of its ancestors"
    resolved_roots = [r.resolve() for r in roots]
    if target in resolved_roots:
        return "an allowed root itself"
    if not any(r in target.parents for r in resolved_roots):
        return "outside the allowed roots"
    if not target.is_symlink() and (target / ".git").is_dir():
        return "a git repository root"
    return None


def worktree_common_dir(path):
    """Return the git common dir of a live worktree at path, or None when it is not one."""
    if path.is_symlink() or not (path / ".git").is_file():
        return None
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else None


def handle_path(raw, apply, roots):
    """Check one manifest path and delete it when apply is set; return its report row."""
    path = Path(raw)
    why = refusal(path, roots)
    if why:
        return {"path": raw, "action": f"refused: {why}"}
    target = path.parent.resolve() / path.name
    if not target.exists() and not target.is_symlink():
        return {"path": raw, "action": "missing"}
    common = worktree_common_dir(target)
    linked = not target.is_symlink() and (target / ".git").is_file()
    row = {"path": raw, "bytes": size_of(target), "worktree": linked}
    if common:
        status = subprocess.run(["git", "-C", str(target), "status", "--porcelain"], capture_output=True, text=True)
        row["uncommitted"] = len(status.stdout.splitlines())
    elif linked:
        row["uncommitted"] = "unknown"
    if not apply:
        row["action"] = "would delete"
        return row
    if target.is_symlink() or target.is_file():
        target.unlink()
    else:
        shutil.rmtree(target)
    assert not target.exists() and not target.is_symlink(), f"still present: {target}"
    if common:
        subprocess.run(["git", "--git-dir", common, "worktree", "prune"], check=True)
    row["action"] = "deleted"
    return row


def handle_prune(repo, apply):
    """Prune stale worktree registrations of a repository, or list them when apply is unset."""
    args = ["git", "-C", repo, "worktree", "prune", "-v"] + ([] if apply else ["--dry-run"])
    out = subprocess.run(args, capture_output=True, text=True)
    stale = [line for line in (out.stdout + out.stderr).splitlines() if line.strip()]
    return {"path": f"prune {repo}", "action": ("pruned" if apply else "would prune") if out.returncode == 0 else f"refused: git exit {out.returncode}", "entries": len(stale)}


def run(manifest, apply, roots=None):
    """Process every manifest line in order and return one report row per line."""
    roots = DEFAULT_ROOTS if roots is None else roots
    assert roots, "at least one allowed root"
    report = []
    for line in Path(manifest).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("prune "):
            report.append(handle_prune(line[len("prune "):].strip(), apply))
        else:
            report.append(handle_path(line, apply, roots))
    return report


def main(argv):
    """Parse the command line, run show or apply, print the report; exit 2 on bad usage."""
    if len(argv) < 2 or argv[0] not in ("show", "apply") or (argv[0] == "apply" and "--yes" not in argv[2:]):
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    report = run(argv[1], apply=argv[0] == "apply")
    for row in report:
        print(json.dumps(row))
    total = sum(r.get("bytes", 0) for r in report)
    print(json.dumps({"rows": len(report), "bytes": total, "refused": sum(r["action"].startswith("refused") for r in report)}))
    return 1 if any(r["action"].startswith("refused") for r in report) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
