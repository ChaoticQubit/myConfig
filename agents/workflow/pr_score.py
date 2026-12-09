"""Score a pull request's risk tier and merge eligibility.

Input: JSON on stdin with `files` (list of paths) and boolean facts
(tests_green, tests_cover_change, blast_outside, shared_state,
destructive_migration, review_tool_missing, touches_money,
unresolved_critical_high, behavior_neutral_proven). Output: JSON with tier, blocked, auto_merge, reasons.
Exit 0 on success, 1 on malformed input.
"""
import json
import re
import sys

TIERS = ["low", "medium", "high", "critical"]
MAX_FILES = 10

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


def score(facts):
    """Return {tier, blocked, auto_merge, reasons, files} for a facts dict."""
    files = facts.get("files", [])
    reasons = []
    blocked = False
    if not files:
        blocked = True
        reasons.append("no files in the PR")
    if len(files) > MAX_FILES:
        blocked = True
        reasons.append(f"{len(files)} files exceeds {MAX_FILES}: split the PR")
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
    return {"tier": tier, "blocked": blocked, "auto_merge": auto_merge, "reasons": reasons, "files": len(files)}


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
