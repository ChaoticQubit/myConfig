"""Decide which reviewer a change needs.

Usage: review_route.py route --base REV --head REV [--repo DIR]
Prints a Route as JSON: reviewer (coderabbit or claude), interrogate, tier,
files, product_files, reasons. The route is computed from the changed paths
alone, so no agent can supply facts. Policy lives in
<toplevel>/.claude/review-policy.json; without it every path is product.
Exit 0 on success, 1 on bad input.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pr_score import TIERS, path_tier

CLAUDE_MAX_PRODUCT_FILES = 3
CLAUDE_MAX_FILES = 15
INTERROGATE_FROM = "high"
DEFAULT_REVIEW_INTO = ["main", "master", "trunk", "dev", "release/*"]
POLICY_PATH = os.path.join(".claude", "review-policy.json")


@dataclass
class Route:
    """The reviewer a range needs, with the facts that decided it."""

    reviewer: str
    interrogate: bool
    tier: str
    files: int
    product_files: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    security_audit: bool = True


class RouteError(Exception):
    pass


def git(repo, *args):
    """Run git in repo and return stdout; raise RouteError on failure."""
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise RouteError("git %s failed: %s" % (" ".join(args), done.stderr.strip()))
    return done.stdout


def resolve(repo, rev):
    """Return the full commit sha of rev."""
    return git(repo, "rev-parse", "--verify", rev + "^{commit}").strip()


def changed_files(repo, base, head):
    """Return every path in base..head, deleted files included, renames split."""
    out = git(repo, "diff", "--name-only", "--no-renames", "-z", base + ".." + head)
    return [p for p in out.split("\0") if p]


def glob_to_regex(glob):
    """Translate a policy glob to a regex: ** crosses directories, * and ? do not."""
    out = []
    i = 0
    while i < len(glob):
        c = glob[i]
        if glob.startswith("/**", i) and i + 3 == len(glob):
            out.append("(?:/.*)?")
            i += 3
        elif glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("\\A" + "".join(out) + "\\Z")


def glob_match(glob, path):
    """Return True when path matches the policy glob."""
    return glob_to_regex(glob).match(path) is not None


def load_policy(repo):
    """Return the repo's review policy dict, or None when it has none."""
    top = git(repo, "rev-parse", "--show-toplevel").strip()
    path = os.path.join(top, POLICY_PATH)
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            policy = json.load(f)
    except (OSError, ValueError) as e:
        raise RouteError("unreadable review policy %s: %s" % (path, e))
    if not isinstance(policy, dict):
        raise RouteError("review policy %s must be a JSON object" % path)
    product = policy.get("product", [])
    if not isinstance(product, list) or not all(isinstance(g, str) for g in product):
        raise RouteError("review policy %s: product must be a list of globs" % path)
    return policy


def product_paths(policy, files):
    """Return the files that count as product code under policy."""
    if policy is None:
        return list(files)
    globs = policy.get("product", [])
    return [f for f in files if any(glob_match(g, f) for g in globs)]


def review_into(policy):
    """Return the branch globs whose merges need a review."""
    if policy is None or "review_into" not in policy:
        return list(DEFAULT_REVIEW_INTO)
    return list(policy["review_into"])


def _no_product(ctx):
    return not ctx["product"]


def _small_and_calm(ctx):
    return (
        TIERS.index(ctx["tier"]) < TIERS.index(INTERROGATE_FROM)
        and len(ctx["product"]) <= CLAUDE_MAX_PRODUCT_FILES
        and ctx["count"] <= CLAUDE_MAX_FILES
    )


CLAUDE_RULES = [
    ("no product file changed", _no_product),
    ("small, non-high change: at most %d product files, %d files in all"
     % (CLAUDE_MAX_PRODUCT_FILES, CLAUDE_MAX_FILES), _small_and_calm),
]


def route_for(files, policy):
    """Build the Route for a list of changed paths under policy."""
    assert all(isinstance(f, str) and f for f in files), "paths must be non-empty strings"
    tier = "low"
    for f in files:
        tier = TIERS[max(TIERS.index(tier), TIERS.index(path_tier(f, behavior_neutral=False)))]
    product = product_paths(policy, files)
    ctx = {"tier": tier, "product": product, "count": len(files)}
    matched = [why for why, test in CLAUDE_RULES if test(ctx)]
    reviewer = "claude" if matched else "coderabbit"
    reasons = matched or ["no claude rule matched: tier %s, %d product files, %d files in all"
                          % (tier, len(product), len(files))]
    if policy is None:
        reasons.append("no review policy: every path is product")
    return Route(
        reviewer=reviewer,
        interrogate=TIERS.index(tier) >= TIERS.index(INTERROGATE_FROM),
        tier=tier, files=len(files), product_files=product, reasons=reasons,
    )


def compute_route(repo, base, head):
    """Return the Route for base..head in repo."""
    base, head = resolve(repo, base), resolve(repo, head)
    return route_for(changed_files(repo, base, head), load_policy(repo))


def main(argv):
    ap = argparse.ArgumentParser(prog="review_route.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("route")
    r.add_argument("--base", required=True)
    r.add_argument("--head", required=True)
    r.add_argument("--repo", default=os.getcwd())
    args = ap.parse_args(argv)
    try:
        route = compute_route(args.repo, args.base, args.head)
    except RouteError as e:
        print("review_route: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(asdict(route), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
