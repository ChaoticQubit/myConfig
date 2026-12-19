"""Tests for pr_score: path tiers, fact floors, blockers, auto-merge, the generated-file cap."""
import contextlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pr_score

sys.path.insert(0, str(Path(__file__).parent.parent / "hooks"))
import merge_guard

GREEN = {"tests_green": True, "tests_cover_change": True}

GEN_DIR = "crates/sdk/rust/src/generated"
GEN_ATTR = f"{GEN_DIR}/** linguist-generated\n"
NO_ATTR = "* text=auto eol=lf\n"


def tier(files, **facts):
    return pr_score.score({"files": files, **GREEN, **facts})["tier"]


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True, capture_output=True)


@contextlib.contextmanager
def repo(base_tree, head_tree=None, working_tree_extra=""):
    """Yield (path, base sha, head sha) for a temp repo with one commit per tree.

    A tree maps a path to its text, or is a string standing for that
    .gitattributes text. The head commit holds head_tree, or base_tree again;
    a path in the base tree and not in the head tree is deleted at the head.
    working_tree_extra is appended to .gitattributes after the head commit, so
    it is in the working tree and in neither tree.
    """
    d = tempfile.mkdtemp()
    try:
        git(d, "init", "-q", "-b", "main")
        shas = []
        for tree in (base_tree, base_tree if head_tree is None else head_tree):
            if isinstance(tree, str):
                tree = {".gitattributes": tree}
            for stale in Path(d).iterdir():
                if stale.name == ".git":
                    continue
                if stale.is_dir():
                    shutil.rmtree(stale)
                else:
                    stale.unlink()
            for path, text in tree.items():
                full = Path(d) / path
                full.parent.mkdir(parents=True, exist_ok=True)
                full.write_text(text)
            git(d, "add", "-A")
            git(d, "commit", "-qm", "tree", "--allow-empty")
            shas.append(subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip())
        assert len(shas[1]) in (40, 64) and shas[0] != shas[1], shas
        if working_tree_extra:
            with open(Path(d) / ".gitattributes", "a") as f:
                f.write(working_tree_extra)
        yield d, shas[0], shas[1]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def gen_paths(n):
    return [f"{GEN_DIR}/g{i}.rs" for i in range(n)]


def hand_paths(n):
    return [f"crates/sdk/rust/src/hand{i}.rs" for i in range(n)]


def scored(files, head, repo_path, base=None, **facts):
    return pr_score.score({"files": files, "head": head, "repo": repo_path, "base": base, **GREEN, **facts})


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


def test_build_rule_paths_are_high():
    for p in ["Makefile", "makefile", "GNUmakefile", "sub/dir/rules.mk", ".gitattributes",
              "crates/x/.gitattributes", "tests/Makefile"]:
        assert tier([p]) == "high", p


def test_build_rule_lookalikes_keep_their_tier():
    assert tier(["docs/makefile-notes.md"]) == "low"
    for p in ["foo.mk.bak", "src/Makefile.py", "src/notMakefile", "x.gitattributes"]:
        assert tier([p]) == "medium", p


def test_a_build_rule_with_a_critical_path_stays_critical():
    assert tier(["Makefile", "src/auth/login.py"]) == "critical"


def test_generator_and_its_guard_scripts_are_high():
    for p in ["crates/sdk/capgen/src/main.rs", "crates/sdk/capgen/src/emit.rs",
              "crates/sdk/capgen/tests/cli.rs", "crates/sdk/capgen/fixture/fixture.cap",
              "scripts/quality/caps.mjs", "scripts/quality/capgen-coverage.mjs"]:
        assert tier([p]) == "high", p


def test_generator_lookalikes_keep_their_tier():
    for p in ["scripts/quality/caps.test.mjs", "scripts/quality/capgen-coverage.test.mjs"]:
        assert tier([p]) == "low", p
    for p in ["crates/sdk/capgenx/a.rs", "src/crates/sdk/capgen.rs",
              "scripts/quality/caps-allow.json", "scripts/quality/sleeps.mjs"]:
        assert tier([p]) == "medium", p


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


def test_generated_files_do_not_count_against_the_cap():
    files = gen_paths(11) + hand_paths(9)
    with repo(GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["files"] == 20
    assert r["generated_files"] == 11
    assert r["hand_files"] == 9
    assert not r["blocked"], r["reasons"]


def test_eleven_hand_written_files_fail_the_cap():
    files = gen_paths(11) + hand_paths(11)
    with repo(GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["files"] == 22 and r["generated_files"] == 11 and r["hand_files"] == 11
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def test_marked_permissions_still_scores_critical():
    path = "crates/kernel/plugin_host/src/generated/permissions.rs"
    with repo("crates/kernel/plugin_host/src/generated/** linguist-generated\n") as (d, base, head):
        r = scored([path], head, d, base)
    assert r["generated_files"] == 1 and r["hand_files"] == 0
    assert r["tier"] == "critical" and not r["auto_merge"]


def test_a_mark_only_in_the_working_tree_does_not_count():
    files = hand_paths(11)
    extra = "crates/sdk/rust/src/hand*.rs linguist-generated\n"
    with repo(NO_ATTR, working_tree_extra=extra) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def test_only_a_set_mark_counts_as_generated():
    files = gen_paths(11)
    rows = [
        (GEN_ATTR, 11),
        (f"{GEN_DIR}/** linguist-generated=true\n", 11),
        (f"{GEN_DIR}/** linguist-generated=maybe\n", 0),
        (f"{GEN_DIR}/** linguist-generated=false\n", 0),
        (f"{GEN_DIR}/** -linguist-generated\n", 0),
        (NO_ATTR, 0),
    ]
    for attributes, expected in rows:
        with repo(attributes) as (d, base, head):
            r = scored(files, head, d, base)
        assert r["generated_files"] == expected, attributes
        assert r["hand_files"] == 11 - expected, attributes


def test_marks_resolve_from_a_subdirectory():
    files = gen_paths(11) + hand_paths(9)
    with repo(GEN_ATTR) as (d, base, head):
        sub = Path(d) / "crates" / "sdk"
        sub.mkdir(parents=True)
        r = scored(files, head, str(sub), base)
    assert r["generated_files"] == 11 and r["hand_files"] == 9 and not r["blocked"]


def test_marks_resolve_from_a_linked_worktree():
    files = gen_paths(11) + hand_paths(9)
    with repo(GEN_ATTR) as (d, base, head):
        linked = Path(d) / "linked"
        git(d, "worktree", "add", "-q", "-b", "side", str(linked))
        r = scored(files, head, str(linked), base)
    assert r["generated_files"] == 11 and r["hand_files"] == 9 and not r["blocked"]


def test_without_a_head_every_file_is_hand_written():
    r = pr_score.score({"files": gen_paths(11), **GREEN})
    assert r["files"] == 11 and r["generated_files"] == 0 and r["hand_files"] == 11
    assert r["blocked"]


def test_a_head_that_is_not_a_full_sha_fails_closed():
    files = gen_paths(11)
    with repo(GEN_ATTR) as (d, base, head):
        for bad in ["main", head[:7], "", "--all", "HEAD", None, 7, head.upper()]:
            r = scored(files, bad, d, base)
            assert r["generated_files"] == 0, bad
            assert r["hand_files"] == 11, bad


def test_outside_a_git_repo_every_file_is_hand_written():
    files = gen_paths(11)
    missing = Path(tempfile.gettempdir()) / "pr-score-no-such-dir-9d2f1a"
    assert not missing.exists()
    r = scored(files, "0" * 40, str(missing), "0" * 40)
    assert r["generated_files"] == 0 and r["hand_files"] == 11


def test_an_unknown_head_sha_fails_closed():
    files = gen_paths(11)
    with repo(GEN_ATTR) as (d, base, _head):
        r = scored(files, "0" * 40, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11


def test_a_mark_added_in_the_pr_does_not_exempt():
    files = gen_paths(11)
    with repo(NO_ATTR, GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def test_a_mark_in_both_trees_exempts():
    files = gen_paths(11) + hand_paths(9)
    with repo(GEN_ATTR, GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 11 and r["hand_files"] == 9 and not r["blocked"]


def test_a_mark_removed_in_the_pr_does_not_exempt():
    files = gen_paths(11)
    with repo(GEN_ATTR, NO_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11 and r["blocked"]


def test_a_nested_mark_added_in_the_pr_does_not_exempt():
    files = hand_paths(11)
    head_tree = {".gitattributes": NO_ATTR, "crates/sdk/rust/src/.gitattributes": "* linguist-generated\n"}
    with repo(NO_ATTR, head_tree) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11 and r["blocked"]


def test_a_macro_added_in_the_pr_does_not_exempt():
    files = hand_paths(11)
    macro = "[attr]gen linguist-generated\ncrates/sdk/rust/src/** gen\n"
    with repo(NO_ATTR, macro) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11 and r["blocked"]


def test_a_file_deleted_in_the_pr_still_counts_as_generated():
    """capgen's drift check guards removals, so a marked path deleted by the PR stays exempt."""
    files = gen_paths(11) + hand_paths(9)
    base_tree = {p: "generated\n" for p in gen_paths(11)}
    base_tree[".gitattributes"] = GEN_ATTR
    with repo(base_tree, GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 11 and r["hand_files"] == 9 and not r["blocked"]


def test_without_a_base_nothing_counts_as_generated():
    files = gen_paths(11)
    with repo(GEN_ATTR) as (d, _base, head):
        r = pr_score.score({"files": files, "head": head, "repo": d, **GREEN})
    assert r["generated_files"] == 0 and r["hand_files"] == 11 and r["blocked"]


def test_a_base_that_is_not_a_full_sha_fails_closed():
    files = gen_paths(11)
    with repo(GEN_ATTR) as (d, base, head):
        for bad in ["main", base[:7], "", "--all", "HEAD", None, 7, base.upper(), "0" * 40]:
            r = scored(files, head, d, bad)
            assert r["generated_files"] == 0, bad
            assert r["hand_files"] == 11, bad


def test_generated_paths_only_returns_files_it_was_given():
    with repo(GEN_ATTR) as (d, base, head):
        marked = pr_score.generated_paths(gen_paths(3) + hand_paths(2), head, d, base)
    assert marked == set(gen_paths(3))


LOCAL_MARK = "crates/sdk/rust/src/hand*.rs linguist-generated\n"


@contextlib.contextmanager
def environment(**values):
    """Set environment variables for the block, unsetting those given as None."""
    saved = {k: os.environ.get(k) for k in values}
    try:
        apply_env(values)
        yield
    finally:
        apply_env(saved)


def apply_env(values):
    """Set each environment variable, removing those whose value is None."""
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def test_a_local_info_attributes_file_does_not_count():
    files = hand_paths(11)
    with repo(NO_ATTR) as (d, base, head):
        (Path(d) / ".git" / "info").mkdir(exist_ok=True)
        (Path(d) / ".git" / "info" / "attributes").write_text(LOCAL_MARK)
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def test_a_core_attributes_file_does_not_count():
    files = hand_paths(11)
    with repo(NO_ATTR) as (d, base, head):
        local = Path(d) / "local-attributes"
        local.write_text(LOCAL_MARK)
        git(d, "config", "core.attributesFile", str(local))
        r = scored(files, head, d, base)
        with environment(GIT_CONFIG_GLOBAL=str(local)):
            through_global = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert through_global["generated_files"] == 0 and through_global["hand_files"] == 11


def test_a_home_attributes_file_does_not_count():
    files = hand_paths(11)
    with repo(NO_ATTR) as (d, base, head):
        home = Path(d) / "home"
        (home / ".config" / "git").mkdir(parents=True)
        (home / ".config" / "git" / "attributes").write_text(LOCAL_MARK)
        with environment(HOME=str(home), XDG_CONFIG_HOME=None):
            r = scored(files, head, d, base)
        with environment(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config")):
            through_xdg = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert through_xdg["generated_files"] == 0 and through_xdg["hand_files"] == 11


def test_marks_match_case_sensitively():
    files = [f"crates/sdk/rust/src/Generated/g{i}.rs" for i in range(11)]
    with repo(GEN_ATTR) as (d, base, head):
        r = scored(files, head, d, base)
    assert r["generated_files"] == 0 and r["hand_files"] == 11
    assert r["blocked"] and "split" in " ".join(r["reasons"])


def fake_git(d, check_attr_body):
    """Return a PATH value whose first git answers rev-parse and then the given body."""
    bin_dir = Path(d) / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    make_exe(bin_dir / "git", (
        'case "$*" in\n'
        f'  *rev-parse*) echo "{d}/.git/objects" ;;\n'
        f'  *check-attr*) {check_attr_body} ;;\n'
        'esac\n'
    ))
    return str(bin_dir) + os.pathsep + os.environ["PATH"]


def test_generated_paths_fails_closed_when_git_misbehaves():
    marked = r"printf '%s\0linguist-generated\0set\0'" % gen_paths(1)[0]
    rows = [
        marked + "; exit 3",
        marked + r"; printf 'junk\0'",
        r"printf 'other.rs\0linguist-generated\0set\0'",
        r"printf '%s\0other-attr\0set\0'" % gen_paths(1)[0],
    ]
    with repo(GEN_ATTR) as (d, base, head):
        assert pr_score.generated_paths(gen_paths(1), head, d, base) == set(gen_paths(1))
        for body in rows:
            with environment(PATH=fake_git(d, body)):
                assert pr_score.generated_paths(gen_paths(1), head, d, base) == set(), body


CARD = "## Scorecard\nRisk: medium\nCodeRabbit: cr-1\nsecurity-audit: sa-1\nTests: green\n"


def pr_info(paths, head, base, change="MODIFIED", changed=None, card=CARD):
    info = {
        "body": card,
        "files": [{"path": p, "changeType": change} for p in paths],
        "changedFiles": len(paths) if changed is None else changed,
        "labels": [{"name": "risk:medium"}], "baseRefName": "main",
    }
    if head is not None:
        info["headRefOid"] = head
    if base is not None:
        info["baseRefOid"] = base
    return info


def test_merge_guard_counts_only_hand_written_files():
    with repo(GEN_ATTR) as (d, base, head):
        assert merge_guard.refusal(pr_info(gen_paths(11) + hand_paths(9), head, base), cwd=d) is None
        why = merge_guard.refusal(pr_info(gen_paths(11) + hand_paths(11), head, base), cwd=d)
        assert why and "hand-written" in why, why
        why = merge_guard.refusal(pr_info(gen_paths(11) + hand_paths(9), None, base), cwd=d)
        assert why and "hand-written" in why, why


def test_merge_guard_needs_the_mark_at_the_base_too():
    files = gen_paths(11) + hand_paths(9)
    with repo(GEN_ATTR) as (d, base, head):
        assert merge_guard.refusal(pr_info(files, head, None), cwd=d), "no base must fail closed"
    with repo(NO_ATTR, GEN_ATTR) as (d, base, head):
        why = merge_guard.refusal(pr_info(files, head, base), cwd=d)
        assert why and "hand-written" in why, why


def test_merge_guard_refuses_a_truncated_file_list():
    """gh lists at most 100 files, so a count above the listed paths hides the rest."""
    paths = gen_paths(100)
    with repo(GEN_ATTR) as (d, base, head):
        assert merge_guard.refusal(pr_info(paths, head, base), cwd=d) is None
        why = merge_guard.refusal(pr_info(paths, head, base, changed=101), cwd=d)
        assert why and "full list" in why, why
        info = pr_info(paths, head, base)
        del info["changedFiles"]
        why = merge_guard.refusal(info, cwd=d)
        assert why and "changedFiles" in why, why
        why = merge_guard.refusal(pr_info(paths, head, base, changed=True), cwd=d)
        assert why and "changedFiles" in why, why


def test_merge_guard_counts_a_renamed_file_as_hand_written():
    paths = gen_paths(11)
    with repo(GEN_ATTR) as (d, base, head):
        for change in ["RENAMED", "COPIED", "CHANGED", None]:
            why = merge_guard.refusal(pr_info(paths, head, base, change=change), cwd=d)
            assert why and "hand-written" in why, change
        for change in ["ADDED", "MODIFIED", "DELETED"]:
            assert merge_guard.refusal(pr_info(paths, head, base, change=change), cwd=d) is None, change


def test_merge_guard_floor_reads_marked_paths_too():
    """A marked path still sets the tier, so a critical one may not merge on a medium card."""
    paths = [f"{GEN_DIR}/permissions.rs"] + gen_paths(3)
    with repo(GEN_ATTR) as (d, base, head):
        why = merge_guard.refusal(pr_info(paths, head, base), cwd=d)
    assert why and "critical" in why, why


def test_merge_guard_names_a_sha_it_cannot_read():
    paths = hand_paths(11)
    with repo(NO_ATTR) as (d, base, head):
        why = merge_guard.refusal(pr_info(paths, "0" * 40, base), cwd=d)
        assert why and "not in this checkout" in why, why
        why = merge_guard.refusal(pr_info(paths, head, base), cwd=d)
        assert why and "not in this checkout" not in why, why


def make_exe(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_merge_guard_cli_blocks_on_input_it_cannot_handle():
    """A hook exit other than 2 lets the merge run, so bad PR JSON must still exit 2."""
    with repo(GEN_ATTR) as (d, base, head):
        data = Path(d) / "pr.json"
        gh = make_exe(Path(d) / "fake-gh", f"cat '{data}'\n")
        hook = Path(__file__).parent.parent / "hooks" / "merge_guard.py"

        def run_hook(info):
            data.write_text(json.dumps(info))
            payload = {"tool_name": "Bash", "cwd": d, "tool_input": {"command": "gh pr merge 12 --squash"}}
            return subprocess.run(
                [sys.executable, str(hook)], input=json.dumps(payload), capture_output=True,
                text=True, cwd=tempfile.gettempdir(), env={**os.environ, "GH_BIN": gh, "MYCONFIG_ROOT": str(Path(d).parent)},
            )

        surrogate = pr_info(gen_paths(11) + hand_paths(9), head, base)
        surrogate["files"].append({"path": f"{GEN_DIR}/\ud800.rs", "changeType": "MODIFIED"})
        surrogate["changedFiles"] = len(surrogate["files"])
        out = run_hook(surrogate)
        assert out.returncode == 2, (out.returncode, out.stderr)
        broken = pr_info(hand_paths(2), head, base)
        broken["files"] = "not a list"
        out = run_hook(broken)
        assert out.returncode == 2, (out.returncode, out.stderr)
        out = run_hook(["not", "an", "object"])
        assert out.returncode == 2, (out.returncode, out.stderr)


def test_merge_guard_cli_asks_gh_for_the_shas_and_scores_at_the_payload_cwd():
    """The hook must read the base and head shas through gh and resolve marks at the payload cwd."""
    with repo(GEN_ATTR) as (d, base, head):
        data = Path(d) / "pr.json"
        logged = Path(d) / "args"
        gh = make_exe(Path(d) / "fake-gh", f"echo \"$@\" > '{logged}'\ncat '{data}'\n")
        paths = gen_paths(11) + hand_paths(9)
        hook = Path(__file__).parent.parent / "hooks" / "merge_guard.py"

        def run_hook(head_value, base_value=base):
            data.write_text(json.dumps(pr_info(paths, head_value, base_value)))
            payload = {"tool_name": "Bash", "cwd": d, "tool_input": {"command": "gh pr merge 12 --squash"}}
            return subprocess.run(
                [sys.executable, str(hook)], input=json.dumps(payload), capture_output=True,
                text=True, cwd=tempfile.gettempdir(), env={**os.environ, "GH_BIN": gh, "MYCONFIG_ROOT": str(Path(d).parent)},
            )

        allowed = run_hook(head)
        assert allowed.returncode == 0, allowed.stderr
        asked = logged.read_text()
        for field in ["headRefOid", "baseRefOid", "changedFiles"]:
            assert field in asked, asked
        refused = run_hook(None)
        assert refused.returncode == 2
        assert "hand-written" in refused.stderr, refused.stderr
        no_base = run_hook(head, None)
        assert no_base.returncode == 2
        assert "hand-written" in no_base.stderr, no_base.stderr


def test_ci_steps_only_workflow_scores_medium_and_merges():
    r = pr_score.score({"files": [".github/workflows/ci.yml"], "ci_steps_only": True, **GREEN})
    assert r["tier"] == "medium" and r["auto_merge"], r
    assert any("ci_steps_only" in x for x in r["reasons"]), r["reasons"]


def test_workflow_without_ci_steps_only_stays_high():
    assert tier([".github/workflows/ci.yml"]) == "high"
    assert tier([".github/workflows/ci.yml"], ci_steps_only=False) == "high"


def test_ci_steps_only_keeps_other_high_paths_high():
    for p in ["Cargo.lock", "Cargo.toml", "package.json", "db/schema.sql", "Makefile"]:
        assert tier([".github/workflows/ci.yml", p], ci_steps_only=True) == "high", p


def test_ci_steps_only_keeps_critical_paths_critical():
    assert tier([".github/workflows/ci.yml", "src/auth/login.py"], ci_steps_only=True) == "critical"
    assert tier([".github/workflows/deploy.yml"], ci_steps_only=True) == "critical"


def test_ci_steps_only_still_gets_the_fact_floors():
    wf = [".github/workflows/ci.yml"]
    assert tier(wf, ci_steps_only=True, touches_money=True) == "high"
    assert tier(wf, ci_steps_only=True, shared_state=True) == "high"
    assert tier(wf, ci_steps_only=True, blast_outside=True) == "high"
    assert tier(wf, ci_steps_only=True, tests_cover_change=False) == "high"


def test_ci_steps_only_keeps_the_file_cap():
    files = [f".github/workflows/w{i}.yml" for i in range(11)]
    r = pr_score.score({"files": files, "ci_steps_only": True, **GREEN})
    assert r["blocked"] and not r["auto_merge"], r


def test_ci_steps_only_trusts_the_planner_for_release_named_workflows():
    assert tier([".github/workflows/release.yml"], ci_steps_only=True) == "medium"


def test_lockfile_bun_lock_is_high():
    for p in ["bun.lock", "apps/web/bun.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_bun_lockb_is_high():
    for p in ["bun.lockb", "apps/web/bun.lockb"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_pnpm_lock_yaml_is_high():
    for p in ["pnpm-lock.yaml", "apps/web/pnpm-lock.yaml"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_yarn_lock_is_high():
    for p in ["yarn.lock", "apps/web/yarn.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_poetry_lock_is_high():
    for p in ["poetry.lock", "apps/web/poetry.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_gemfile_lock_is_high():
    for p in ["Gemfile.lock", "apps/web/Gemfile.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_composer_lock_is_high():
    for p in ["composer.lock", "apps/web/composer.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_pipfile_lock_is_high():
    for p in ["Pipfile.lock", "apps/web/Pipfile.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


def test_lockfile_deno_lock_is_high():
    for p in ["deno.lock", "apps/web/deno.lock"]:
        assert pr_score.path_tier(p, False) == "high", p
        assert pr_score.path_tier(p, True) == "high", p


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
