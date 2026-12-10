"""Score a pull request's risk tier and merge eligibility.

Input: JSON on stdin with `files` (list of paths), the optional `head` (the
PR head sha) and `repo` (a path inside the repo), and boolean facts
(tests_green, tests_cover_change, blast_outside, shared_state,
destructive_migration, review_tool_missing, touches_money,
unresolved_critical_high, behavior_neutral_proven). Output: JSON with tier,
blocked, auto_merge, reasons, files, hand_files, generated_files. The file cap
counts hand-written files; the tier is computed over every path.
Exit 0 on success, 1 on malformed input.
"""
import json
import re
import subprocess
import sys

TIERS = ["low", "medium", "high", "critical"]
MAX_FILES = 10

ATTR = "linguist-generated"
GENERATED_VALUES = ("set", "true")
FULL_SHA = re.compile(r"\A[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")

CRITICAL = re.compile(
    r"(^|/)(auth|oauth|session|secrets?|crypto|payments?|billing|deploy|terraform|k8s|helm|sandbox|permissions)(/|\.|_|-|$)"
    r"|(^|/)\.env|\.pem$|\.tf$|(^|/)settings\.json$"
)
HIGH = re.compile(
    r"(^|/)\.github/workflows/|(^|/)(package(-lock)?\.json|Cargo\.(toml|lock)|go\.(mod|sum)|pyproject\.toml|uv\.lock|requirements[^/]*\.txt|flake\.(nix|lock))$"
    r"|(^|/)(schema|migrations?)(/|\.|_|-)|\.sql$|\.proto$|openapi"
)
LOW = re.compile(
    r"\.md$|(^|/)docs/|(^|/)tests?/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$"
)


def path_tier(path, behavior_neutral):
    """Return the tier a single path implies; order of checks is critical, high, low, medium."""
    assert isinstance(path, str) and path, "path must be a non-empty string"
    if CRITICAL.search(path):
        return "critical"
    if HIGH.search(path):
        return "high"
    if LOW.search(path):
        return "low"
    return "low" if behavior_neutral else "medium"


def raise_to(current, floor):
    """Return the higher of two tiers."""
    return TIERS[max(TIERS.index(current), TIERS.index(floor))]


def generated_paths(files, head, repo=None):
    """Return the subset of files marked linguist-generated at a head tree.

    Reads the mark with `git check-attr --source <head>`, so a mark that exists
    only in the working tree never counts. Only a set or true value counts.
    Returns an empty set when head is not a full sha, git fails, or the output
    does not parse, so every path then counts as hand-written.
    """
    assert isinstance(files, (list, tuple)), "files must be a sequence"
    if not isinstance(head, str) or not FULL_SHA.match(head):
        return set()
    wanted = [f for f in files if isinstance(f, str) and f and "\0" not in f]
    if not wanted:
        return set()
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=repo, capture_output=True, text=True)
        if top.returncode != 0 or not top.stdout.strip():
            return set()
        done = subprocess.run(
            ["git", "check-attr", "--source", head, "--stdin", "-z", ATTR],
            cwd=top.stdout.strip(), input="\0".join(wanted) + "\0", capture_output=True, text=True,
        )
    except OSError:
        return set()
    if done.returncode != 0:
        return set()
    fields = done.stdout.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 3:
        return set()
    known = set(wanted)
    marked = set()
    for path, attr, value in zip(fields[::3], fields[1::3], fields[2::3]):
        if path not in known or attr != ATTR:
            return set()
        if value in GENERATED_VALUES:
            marked.add(path)
    return marked


def score(facts):
    """Return {tier, blocked, auto_merge, reasons, files, hand_files, generated_files}."""
    files = facts.get("files", [])
    generated = generated_paths(files, facts.get("head"), facts.get("repo"))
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
    tier = "low"
    for path in files:
        t = path_tier(path, neutral)
        if TIERS.index(t) > TIERS.index(tier):
            tier = t
            reasons.append(f"{path} sets {t}")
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
