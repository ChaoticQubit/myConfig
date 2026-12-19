"""Score a pull request's risk tier and merge eligibility.

Input: JSON on stdin with `files` (list of paths), the optional `base` and
`head` (the PR base and head shas, in full hex), `repo` (a path inside the
repo), and boolean facts
(tests_green, tests_cover_change, blast_outside, shared_state,
destructive_migration, review_tool_missing, touches_money,
unresolved_critical_high, behavior_neutral_proven, ci_steps_only). Output: JSON with tier,
blocked, auto_merge, reasons, files, hand_files, generated_files. The file cap
counts hand-written files; the tier is computed over every path. A file counts
as generated only when it is marked at both the base and the head, so without
`base` every file counts as hand-written.
ci_steps_only is the planner's claim that the PR's workflow changes touch only
test, lint or check steps (no permissions, secrets, release, publish, deploy or
tag steps, no new third-party action, no trigger change). When true, a path
matched only by the .github/workflows/ rule scores medium instead of high; every
other high or critical rule and every fact floor still applies. The scorer reads
paths only, so a file such as release.yml stays medium: the planner owns that call.
Exit 0 on success, 1 on malformed input.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

TIERS = ["low", "medium", "high", "critical"]
MAX_FILES = 10

ATTR = "linguist-generated"
GENERATED_VALUES = ("set", "true")
FULL_SHA = re.compile(r"\A[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")

CRITICAL = re.compile(
    r"(^|/)(auth|oauth|session|secrets?|crypto|payments?|billing|deploy|terraform|k8s|helm|sandbox|permissions)(/|\.|_|-|$)"
    r"|(^|/)\.env|\.pem$|\.tf$|(^|/)settings\.json$"
)
WORKFLOWS = re.compile(r"(^|/)\.github/workflows/")
HIGH_OTHER = re.compile(
    r"(^|/)(package(-lock)?\.json|Cargo\.(toml|lock)|go\.(mod|sum)|pyproject\.toml|uv\.lock|bun\.lockb?|pnpm-lock\.yaml|yarn\.lock|poetry\.lock|Gemfile\.lock|composer\.lock|Pipfile\.lock|deno\.lock|requirements[^/]*\.txt|flake\.(nix|lock))$"
    r"|(^|/)(schema|migrations?)(/|\.|_|-)|\.sql$|\.proto$|openapi"
    r"|(^|/)(Makefile|makefile|GNUmakefile|\.gitattributes)$|\.mk$"
    r"|(^|/)crates/sdk/capgen/|(^|/)scripts/quality/(caps|capgen-coverage)\.mjs$"
)
HIGH = re.compile(WORKFLOWS.pattern + "|" + HIGH_OTHER.pattern)
LOW = re.compile(
    r"\.md$|(^|/)docs/|(^|/)tests?/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$"
)


def path_tier(path, behavior_neutral, ci_steps_only=False):
    """Return the tier a single path implies; order of checks is critical, high, low, medium.

    With ci_steps_only, a path matched only by the workflows rule is medium.
    """
    assert isinstance(path, str) and path, "path must be a non-empty string"
    if CRITICAL.search(path):
        return "critical"
    if HIGH_OTHER.search(path):
        return "high"
    if WORKFLOWS.search(path):
        return "medium" if ci_steps_only else "high"
    if LOW.search(path):
        return "low"
    return "low" if behavior_neutral else "medium"


def raise_to(current, floor):
    """Return the higher of two tiers."""
    return TIERS[max(TIERS.index(current), TIERS.index(floor))]


def objects_dir(repo):
    """Return the absolute path of the repo's shared object store, or None.

    Resolves to the common directory, so a linked worktree reads the same
    objects as its main checkout.
    """
    try:
        found = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-path", "objects"],
            cwd=repo, capture_output=True, text=True,
        )
    except OSError:
        return None
    path = found.stdout.strip()
    return path if found.returncode == 0 and path else None


def marked_paths(files, rev, objects):
    """Return the subset of files marked linguist-generated in one revision's tree.

    Runs check-attr in an empty git directory that borrows the repo's objects,
    so only the revision's own committed .gitattributes count: no local source
    (info/attributes, core.attributesFile, the home or the system file) can add
    a mark, and patterns match case-sensitively. Only a set or true value
    counts. Returns an empty set on any failure, so the caller fails closed.
    """
    if not isinstance(rev, str) or not FULL_SHA.match(rev):
        return set()
    scratch = tempfile.mkdtemp(prefix="pr-score-attr-")
    try:
        empty = os.path.join(scratch, "empty")
        gitdir = os.path.join(scratch, "gitdir")
        os.makedirs(os.path.join(gitdir, "objects", "info"))
        os.makedirs(os.path.join(gitdir, "refs"))
        with open(os.path.join(gitdir, "HEAD"), "w") as f:
            f.write("ref: refs/heads/main\n")
        with open(os.path.join(gitdir, "objects", "info", "alternates"), "w") as f:
            f.write(objects + "\n")
        open(empty, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CONFIG_GLOBAL"] = empty
        env["GIT_CONFIG_SYSTEM"] = empty
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_ATTR_NOSYSTEM"] = "1"
        done = subprocess.run(
            ["git", "--git-dir", gitdir, "-c", "core.attributesFile=" + empty,
             "-c", "core.ignorecase=false",
             "check-attr", "--source", rev, "--stdin", "-z", ATTR],
            input="\0".join(files) + "\0", capture_output=True, text=True, env=env, cwd=scratch,
        )
    except (OSError, UnicodeError, ValueError):
        return set()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if done.returncode != 0:
        return set()
    fields = done.stdout.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 3:
        return set()
    known = set(files)
    marked = set()
    for path, attr, value in zip(fields[::3], fields[1::3], fields[2::3]):
        if path not in known or attr != ATTR:
            return set()
        if value in GENERATED_VALUES:
            marked.add(path)
    return marked


def generated_paths(files, head, repo=None, base=None):
    """Return the subset of files marked linguist-generated at both base and head.

    Reads the mark from the committed trees, so a mark that exists only in the
    working tree or in a local attributes file never counts, and a mark added
    by the PR itself does not exempt the PR's own files. Returns an empty set
    when either revision is not a full sha, git fails, or the output does not
    parse, so every path then counts as hand-written.
    """
    assert isinstance(files, (list, tuple)), "files must be a sequence"
    wanted = [f for f in files if isinstance(f, str) and f and "\0" not in f]
    if not wanted or not isinstance(head, str) or not isinstance(base, str):
        return set()
    objects = objects_dir(repo)
    if objects is None:
        return set()
    marked = marked_paths(wanted, base, objects) & marked_paths(wanted, head, objects)
    assert marked <= set(wanted), "marks must come from the files asked about"
    return marked


def score(facts):
    """Return {tier, blocked, auto_merge, reasons, files, hand_files, generated_files}."""
    files = facts.get("files", [])
    generated = generated_paths(files, facts.get("head"), facts.get("repo"), facts.get("base"))
    assert generated <= set(files), "generated paths must come from the PR's files"
    hand = [f for f in files if f not in generated]
    reasons = []
    blocked = False
    if not files:
        blocked = True
        reasons.append("no files in the PR")
    if len(hand) > MAX_FILES:
        blocked = True
        reasons.append(f"{len(hand)} hand-written files exceeds {MAX_FILES}: split the PR")
    neutral = bool(facts.get("behavior_neutral_proven"))
    ci_steps_only = bool(facts.get("ci_steps_only"))
    tier = "low"
    relaxed = False
    for path in files:
        t = path_tier(path, neutral, ci_steps_only)
        relaxed = relaxed or (ci_steps_only and t == "medium" and bool(WORKFLOWS.search(path)))
        if TIERS.index(t) > TIERS.index(tier):
            tier = t
            reasons.append(f"{path} sets {t}")
    if relaxed:
        reasons.append("ci_steps_only: workflow paths score medium, not high")
    if facts.get("blast_outside"):
        tier = TIERS[min(TIERS.index(tier) + 1, 3)]
        reasons.append("consumers outside the diff raise one step")
    for fact, floor, why in [
        ("shared_state", "high", "shared-state or concurrency code"),
        ("review_tool_missing", "high", "a review tool is missing"),
        ("touches_money", "high", "touches price, cost, spend, budget, billing or money limits"),
        ("destructive_migration", "critical", "destructive data migration"),
    ]:
        if facts.get(fact):
            tier = raise_to(tier, floor)
            reasons.append(why)
    docs_or_tests_only = bool(files) and all(LOW.search(f) and not CRITICAL.search(f) and not HIGH.search(f) for f in files)
    if not facts.get("tests_cover_change") and not docs_or_tests_only:
        tier = raise_to(tier, "high")
        reasons.append("no test covers the change")
    if not facts.get("tests_green"):
        blocked = True
        reasons.append("tests are not green")
    if facts.get("unresolved_critical_high"):
        blocked = True
        reasons.append("unresolved critical or high finding")
    auto_merge = tier in ("low", "medium") and not blocked
    assert tier in TIERS
    assert not (auto_merge and blocked)
    return {
        "tier": tier, "blocked": blocked, "auto_merge": auto_merge, "reasons": reasons,
        "files": len(files), "hand_files": len(hand), "generated_files": len(files) - len(hand),
    }


def main():
    try:
        facts = json.load(sys.stdin)
        if not isinstance(facts, dict) or "files" not in facts:
            raise ValueError("missing files")
    except ValueError as err:
        print(f"pr_score: bad input: {err}", file=sys.stderr)
        return 1
    print(json.dumps(score(facts)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
