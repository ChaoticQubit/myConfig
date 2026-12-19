"""Decide which reviewer a change needs.

Usage: review_route.py route --base REV --head REV [--repo DIR]
Prints a Route as JSON: reviewer (coderabbit or claude), interrogate, tier,
files, product_files, reasons. The route is computed from the changed paths
alone, so no agent can supply facts. Policy lives in
<toplevel>/.claude/review-policy.json as committed at the base commit, so the
branch under review cannot loosen it; without it every path is product.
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


def parse_policy(text, origin):
    """Return the policy dict in text, raising RouteError when it is malformed."""
    try:
        policy = json.loads(text)
    except ValueError as e:
        raise RouteError("unreadable review policy %s: %s" % (origin, e))
    if not isinstance(policy, dict):
        raise RouteError("review policy %s must be a JSON object" % origin)
    product = policy.get("product", [])
    if not isinstance(product, list) or not all(isinstance(g, str) for g in product):
        raise RouteError("review policy %s: product must be a list of globs" % origin)
    return policy


def load_policy(repo, rev):
    """Return the review policy committed at rev, or None when rev has none."""
    spec = "%s:%s" % (rev, POLICY_PATH.replace(os.sep, "/"))
    present = subprocess.run(["git", "-C", repo, "cat-file", "-e", spec], capture_output=True)
    if present.returncode != 0:
        return None
    return parse_policy(git(repo, "show", spec), spec)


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


def route_for(files, policy):
    """Build the Route for a list of changed paths under policy."""
    assert all(isinstance(f, str) and f for f in files), "paths must be non-empty strings"
    tier = "low"
    for f in files:
        tier = TIERS[max(TIERS.index(tier), TIERS.index(path_tier(f, behavior_neutral=False)))]
    product = product_paths(policy, files)
    reasons = []
    if TIERS.index(tier) >= TIERS.index(INTERROGATE_FROM):
        reasons.append("a %s-tier path changed" % tier)
    if POLICY_PATH.replace(os.sep, "/") in files:
        reasons.append("the review policy itself changed")
    if product and len(product) > CLAUDE_MAX_PRODUCT_FILES:
        reasons.append("%d product files, more than %d" % (len(product), CLAUDE_MAX_PRODUCT_FILES))
    if product and len(files) > CLAUDE_MAX_FILES:
        reasons.append("%d files in all, more than %d" % (len(files), CLAUDE_MAX_FILES))
    if reasons:
        reviewer = "coderabbit"
    else:
        reviewer = "claude"
        reasons.append("low-effect change: no high path, at most %d product files, %d files in all"
                       % (CLAUDE_MAX_PRODUCT_FILES, CLAUDE_MAX_FILES))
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
    return route_for(changed_files(repo, base, head), load_policy(repo, base))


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
