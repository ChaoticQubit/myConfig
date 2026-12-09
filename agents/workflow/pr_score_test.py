"""Tests for pr_score: path tiers, fact floors, blockers, auto-merge decision."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pr_score

GREEN = {"tests_green": True, "tests_cover_change": True}


def tier(files, **facts):
    return pr_score.score({"files": files, **GREEN, **facts})["tier"]


def test_docs_and_tests_are_low():
    assert tier(["README.md", "docs/a.md", "tests/test_x.py", "src/x_test.go"]) == "low"


def test_plain_source_is_medium():
    assert tier(["src/render.py"]) == "medium"


def test_behavior_neutral_source_is_low():
    assert tier(["src/render.py"], behavior_neutral_proven=True) == "low"


def test_high_paths():
    for p in [".github/workflows/ci.yml", "package.json", "Cargo.lock", "db/schema.sql", "api/openapi.yaml"]:
        assert tier([p]) == "high", p


def test_critical_paths():
    for p in ["src/auth/login.py", "config/secrets.yaml", "src/payments/charge.py", "deploy/prod.yaml", "infra/main.tf", ".env"]:
        assert tier([p]) == "critical", p


def test_highest_file_wins():
    assert tier(["README.md", "src/auth/login.py"]) == "critical"


def test_blast_radius_raises_one_step():
    assert tier(["src/render.py"], blast_outside=True) == "high"
    assert tier(["src/auth/login.py"], blast_outside=True) == "critical"


def test_floors():
    assert tier(["README.md"], shared_state=True) == "high"
    assert tier(["README.md"], review_tool_missing=True) == "high"
    assert tier(["README.md"], destructive_migration=True) == "critical"
    assert tier(["src/run.rs"], touches_money=True) == "high"
    assert not pr_score.score({"files": ["src/run.rs"], **GREEN, "touches_money": True})["auto_merge"]
    r = pr_score.score({"files": ["src/render.py"], "tests_green": True, "tests_cover_change": False})
    assert r["tier"] == "high"


def test_docs_only_without_covering_test_stays_low():
    r = pr_score.score({"files": ["README.md", "docs/a.md"], "tests_green": True, "tests_cover_change": False})
    assert r["tier"] == "low" and r["auto_merge"]
    r = pr_score.score({"files": ["src/render.py"], "tests_green": True, "tests_cover_change": False})
    assert r["tier"] == "high"


def test_blockers():
    r = pr_score.score({"files": ["README.md"], "tests_green": False, "tests_cover_change": True})
    assert r["blocked"] and not r["auto_merge"]
    r = pr_score.score({"files": ["README.md"], **GREEN, "unresolved_critical_high": True})
    assert r["blocked"]
    r = pr_score.score({"files": [f"docs/{i}.md" for i in range(11)], **GREEN})
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def test_auto_merge_only_low_medium_unblocked():
    assert pr_score.score({"files": ["README.md"], **GREEN})["auto_merge"]
    assert pr_score.score({"files": ["src/render.py"], **GREEN})["auto_merge"]
    assert not pr_score.score({"files": ["package.json"], **GREEN})["auto_merge"]


def test_empty_files_is_blocked():
    assert pr_score.score({"files": [], **GREEN})["blocked"]


def test_cli_roundtrip():
    payload = json.dumps({"files": ["src/render.py"], **GREEN})
    out = subprocess.run([sys.executable, str(Path(__file__).parent / "pr_score.py")], input=payload, capture_output=True, text=True)
    assert out.returncode == 0
    assert json.loads(out.stdout)["tier"] == "medium"
    bad = subprocess.run([sys.executable, str(Path(__file__).parent / "pr_score.py")], input="{}", capture_output=True, text=True)
    assert bad.returncode == 1


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
