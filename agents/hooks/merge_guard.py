"""PreToolUse Bash hook: allow `gh pr merge` only for a truthfully scored PR.

Input: hook JSON on stdin (cwd, tool_input.command). Reads the PR body, files,
changed-file count, labels, base branch and the base and head shas through gh.
Refuses when gh lists fewer files than it counts, because gh lists at most 100.
Requires a Scorecard (the `## Scorecard` section only) with Risk low or medium,
not below the tier the changed paths imply, at most 10 files that are not
marked linguist-generated at both the PR base and the PR head, CodeRabbit and
security-audit run IDs, Tests green and a matching risk label. A renamed or
copied file never counts as generated. A high PR passes only when the project
opts in with `.claude/merge-policy.json` (`{"high_into": "release/"}`), the base
starts with that prefix and is not main or master, and the card says
`Highs re-checked: yes`.
A project whose owner merges on tests instead of reviews lists its base branches
in the same file, committed at the PR base (`{"tests_only_into": ["develop"]}`).
Such a PR needs no scorecard, review or file cap: every GitHub check must have
finished without a failure and at least one must have passed. main and master
never qualify.
A commit message in base..head that carries agent attribution refuses the
merge, and so does a range that cannot be read from the checkout.
Critical never passes. Exit 2 with the reason on stderr otherwise.

Landing work on a review_into branch (`.claude/review-policy.json`, default
main, master, trunk, dev, release/*) also needs `review_record.py check` to
cover merge-base..incoming. Covered: `git merge`, `git pull` (incoming is the
local remote-tracking ref, nothing is fetched), `git cherry-pick` (each
commit's parent..commit), `git push` whose destination is such a branch and
whose source is not that same-named local branch, and `gh pr merge`, which also
needs every review thread resolved. Pushing local X to remote X (`git push -u
origin dev`, `HEAD:dev` while on dev, a bare `git push` on dev) only publishes
work whose landing on X the checks above already gated, so it passes. Only real command words match,
never heredoc bodies or quoted arguments. Not covered: `update-ref`,
`branch -f`, `reset`, `rebase`, `push --all` and `--mirror`. Repos under
~/myConfig, ~/.dotfiles or MYCONFIG_ROOT are exempt from the review rule.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "workflow"))
import pr_score
import review_route
import no_agent_attribution as parse

EXEMPT_CHANGES = ("ADDED", "MODIFIED", "DELETED")
GH_VALUE_FLAGS = ("-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject", "--match-head-commit", "-A", "--author-email")
MERGE_VALUE = ("-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option", "--into-name")
PICK_VALUE = ("-m", "--mainline", "-s", "--strategy", "-X", "--strategy-option")
PULL_VALUE = MERGE_VALUE + ("--depth", "--deepen", "--shallow-since", "-j", "--jobs", "-o", "--server-option", "--upload-pack", "--refmap", "--negotiation-tip")
PUSH_VALUE = ("--repo", "--receive-pack", "--exec", "-o", "--push-option")
MAX_DEPTH = 3
THREADS_QUERY = (
    "query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p)"
    "{reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}"
)


def positionals(args, value_flags):
    """Return the non-option words of args, skipping the values of value_flags."""
    out = []
    rest = list(args)
    while rest:
        token = rest.pop(0)
        if token == "--":
            out.extend(rest)
            break
        if token.startswith("-") and len(token) > 1:
            if parse.flag_name(token) in value_flags and "=" not in token and rest:
                rest.pop(0)
            continue
        out.append(token)
    return out


def gh_merge_ref(span):
    """Return (True, ref or None) when a gh span is `pr merge`, else (False, None)."""
    words = positionals(span[1:], GH_VALUE_FLAGS)
    if words[:2] != ["pr", "merge"]:
        return False, None
    return True, (words[2] if len(words) > 2 else None)


def git_parts(span, cwd):
    """Return (directory, subcommand, arguments) of a git span, applying -C."""
    rest = span[1:]
    while rest:
        token = rest[0]
        if token == "-C" and len(rest) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(rest[1]))
            rest = rest[2:]
        elif parse.flag_name(token) in parse.GIT_GLOBAL_VALUE and "=" not in token:
            rest = rest[2:]
        elif token.startswith("-"):
            rest = rest[1:]
        else:
            break
    return cwd, (rest[0] if rest else None), rest[1:]


def git_out(repo, *args):
    """Return (exit code, stripped stdout) of a git command in repo."""
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return done.returncode, done.stdout.strip()


def toplevel(cwd):
    """Return the real repository top-level of cwd, or None outside a repository."""
    if not os.path.isdir(cwd):
        return None
    code, out = git_out(cwd, "rev-parse", "--show-toplevel")
    return os.path.realpath(out) if code == 0 and out else None


def is_exempt(top):
    """Return True when the repository lives under ~/myConfig or ~/.dotfiles."""
    roots = [os.environ.get("MYCONFIG_ROOT") or "~/myConfig", "~/.dotfiles"]
    for root in (os.path.realpath(os.path.expanduser(r)) for r in roots):
        if top == root or top.startswith(root + os.sep):
            return True
    return False


def review_globs(top, branch):
    """Return the review_into globs from the policy at branch's tip, raising RouteError if bad."""
    for ref in ("refs/heads/" + branch, "refs/remotes/origin/" + branch):
        if subprocess.run(["git", "-C", top, "rev-parse", "--verify", "-q", ref + "^{commit}"],
                          capture_output=True).returncode == 0:
            return review_route.review_into(review_route.load_policy(top, ref))
    return review_route.review_into(None)


def into_review_branch(top, branch):
    """Return True when branch is one of the repo's review_into branches."""
    return any(review_route.glob_match(g, branch) for g in review_globs(top, branch))


def record_script():
    """Return the review_record.py path, or None when it cannot be found."""
    path = os.environ.get("REVIEW_RECORD_PY") or os.path.join(
        os.path.dirname(os.path.realpath(__file__)), "..", "workflow", "review_record.py")
    return path if os.path.isfile(path) else None


def review_gap(top, base, head, what):
    """Return the reason base..head is not review-covered, or None when it is."""
    script = record_script()
    if script is None:
        return f"review_record.py was not found, so {what} cannot be verified"
    done = subprocess.run(
        [sys.executable, script, "check", "--repo", top, "--base", base, "--head", head],
        capture_output=True, text=True)
    if done.returncode == 0:
        return None
    detail = "; ".join((done.stdout + done.stderr).split("\n")[:5]).strip("; ")
    return f"{what} has no recorded review: {detail}"


def resolve_commit(top, rev):
    """Return the commit sha rev names in top, or None."""
    code, out = git_out(top, "rev-parse", "--verify", "-q", rev + "^{commit}")
    return out if code == 0 and out else None


def land(top, branch, incoming, what):
    """Return the reason incoming may not land on the checked-out branch, or None when reviews cover it."""
    sha = resolve_commit(top, incoming)
    if sha is None:
        return f"{what}: cannot resolve {incoming} without fetching; fetch it first"
    code, base = git_out(top, "merge-base", "HEAD", sha)
    if code != 0 or not base:
        return f"{what}: no merge-base between {branch} and {incoming}"
    return review_gap(top, base, sha, f"{what} onto {branch}")


def current_branch(top):
    """Return the checked-out branch of top, or None when HEAD is detached."""
    code, out = git_out(top, "symbolic-ref", "-q", "--short", "HEAD")
    return out if code == 0 and out else None


def merge_refs(rest):
    """Return the refs a git merge names, or None when it only manages a merge in progress."""
    if any(t in ("--abort", "--continue", "--quit") for t in rest):
        return None
    return positionals(rest, MERGE_VALUE) or ["@{upstream}"]


def pull_ref(top, branch, rest):
    """Return the remote-tracking ref a git pull would merge."""
    words = positionals(rest, PULL_VALUE)
    code, remote = git_out(top, "config", "--get", f"branch.{branch}.remote")
    remote = words[0] if words else (remote if code == 0 and remote else "origin")
    if len(words) > 1:
        name = words[1].split(":")[0].replace("refs/heads/", "", 1)
    else:
        code, merge = git_out(top, "config", "--get", f"branch.{branch}.merge")
        name = merge.replace("refs/heads/", "", 1) if code == 0 and merge else branch
    return f"refs/remotes/{remote}/{name}"


def pick_commits(top, rest):
    """Return the commits a cherry-pick names, expanding ranges, or None when it only manages a pick in progress."""
    if any(t in ("--abort", "--continue", "--quit", "--skip") for t in rest):
        return None
    out = []
    for word in positionals(rest, PICK_VALUE):
        code, listed = git_out(top, "rev-list", "--reverse", word if ".." in word else "-1", *([] if ".." in word else [word]))
        if code != 0 or not listed:
            return [word]
        out.extend(listed.split())
    return out


def push_pairs(top, rest):
    """Return (source, destination) pairs of a git push, destination without refs/heads/."""
    words = positionals(rest, PUSH_VALUE)
    specs = words[1:]
    if not specs:
        branch = current_branch(top)
        return [(branch, branch)] if branch else []
    pairs = []
    for spec in specs:
        spec = spec.lstrip("+")
        src, _, dst = spec.partition(":")
        pairs.append((src, dst if ":" in spec else src))
    return [(s, d.replace("refs/heads/", "", 1)) for s, d in pairs if d]


def same_local_branch(top, src, dst):
    """Return True when src names the local branch dst, which makes the push a publish and not a landing."""
    if src == "HEAD":
        src = current_branch(top) or src
    return src.replace("refs/heads/", "", 1) == dst


def push_reason(top, rest):
    """Return the reason this git push may not send unreviewed work to a review_into branch."""
    if any(t in ("-d", "--delete") for t in rest):
        return None
    words = positionals(rest, PUSH_VALUE)
    remote = words[0] if words else "origin"
    for src, dst in push_pairs(top, rest):
        if not src or not into_review_branch(top, dst):
            continue
        if same_local_branch(top, src, dst):
            continue
        tracking = f"refs/heads/{dst}" if remote == "." else f"refs/remotes/{remote}/{dst}"
        sha = resolve_commit(top, src)
        if sha is None:
            return f"git push {src}: cannot resolve the source"
        base = resolve_commit(top, tracking)
        if base is None:
            return f"git push to {dst}: {tracking} is unknown here; fetch it first"
        code, mb = git_out(top, "merge-base", base, sha)
        if code != 0 or not mb:
            return f"git push to {dst}: no merge-base with {tracking}"
        why = review_gap(top, mb, sha, f"git push {src}:{dst}")
        if why:
            return why
    return None


def git_landing(span, cwd):
    """Return the reason a git span lands unreviewed work on a review_into branch, or None."""
    where, sub, rest = git_parts(span, cwd)
    if sub not in ("merge", "pull", "cherry-pick", "push"):
        return None
    top = toplevel(where)
    if top is None or is_exempt(top):
        return None
    if sub == "push":
        return push_reason(top, rest)
    branch = current_branch(top)
    if branch is None or not into_review_branch(top, branch):
        return None
    if sub == "merge":
        refs = merge_refs(rest)
        for ref in refs or []:
            why = land(top, branch, ref, f"git merge {ref}")
            if why:
                return why
    elif sub == "pull":
        return land(top, branch, pull_ref(top, branch, rest), "git pull")
    else:
        for commit in pick_commits(top, rest) or []:
            sha = resolve_commit(top, commit)
            parent = resolve_commit(top, commit + "^")
            if sha is None or parent is None:
                return f"git cherry-pick {commit}: cannot resolve the commit or its parent"
            why = review_gap(top, parent, sha, f"git cherry-pick {commit} onto {branch}")
            if why:
                return why
    return None


def scan(tokens, cwd, depth=0):
    """Return (landing reason or None, list of (pr ref, cwd) for each gh pr merge) in these tokens."""
    prs = []
    for stmt in parse.statements(tokens):
        if stmt and stmt[0] == "cd" and len(stmt) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(stmt[1]))
            continue
        for span in parse.spans(stmt):
            if parse.program_of(span[0]) == "git":
                why = git_landing(span, cwd)
                if why:
                    return why, prs
            else:
                found, ref = gh_merge_ref(span)
                if found:
                    prs.append((ref, cwd))
    if depth < MAX_DEPTH:
        for inner in parse.inner_commands(tokens):
            why, more = scan(parse.tokens_of(inner), cwd, depth + 1)
            if why:
                return why, prs
            prs.extend(more)
    return None, prs


def threads_gap(info, cwd):
    """Return the reason the PR's review threads are not all resolved, or None."""
    m = re.match(r"https://[^/]+/([^/]+)/([^/]+)/pull/(\d+)", info.get("url") or "")
    if not m:
        return "the PR JSON has no url, so its review threads cannot be read"
    args = [os.environ.get("GH_BIN", "gh"), "api", "graphql", "-f", "query=" + THREADS_QUERY,
            "-f", "o=" + m.group(1), "-f", "n=" + m.group(2), "-F", "p=" + m.group(3)]
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    try:
        node = json.loads(done.stdout)["data"]["repository"]["pullRequest"]["reviewThreads"]
        nodes = node["nodes"]
        more = node["pageInfo"]["hasNextPage"]
    except (ValueError, KeyError, TypeError):
        return "gh could not list the PR's review threads"
    if done.returncode != 0 or not isinstance(nodes, list):
        return "gh could not list the PR's review threads"
    open_count = sum(1 for n in nodes if not isinstance(n, dict) or n.get("isResolved") is not True)
    if open_count:
        return f"{open_count} review thread(s) are unresolved"
    if more:
        return "the PR has more than 100 review threads; resolve them and re-run"
    return None


def pr_review_gap(info, cwd):
    """Return the reason a PR into a review_into branch lacks reviews or resolved threads, or None."""
    name = info.get("baseRefName")
    if not isinstance(name, str) or not name:
        return "gh reported no baseRefName, so the base branch and its review rule cannot be checked"
    top = toplevel(cwd)
    if top is not None and is_exempt(top):
        return None
    if top is None:
        return "the PR cannot be checked for recorded reviews outside a repository"
    if not into_review_branch(top, name):
        return None
    shas = [info.get("baseRefOid"), info.get("headRefOid")]
    if not all(isinstance(s, str) and pr_score.FULL_SHA.match(s) for s in shas):
        return "gh gave no full base and head sha, so recorded reviews cannot be checked"
    code, base = git_out(top, "merge-base", *shas)
    if code != 0 or not base:
        return f"no merge-base for {shas[0][:12]} and {shas[1][:12]} in this checkout; fetch both and re-run"
    why = review_gap(top, base, shas[1], f"the merge into {name}")
    return why or threads_gap(info, cwd)


def scorecard(body):
    """Return the text of the `## Scorecard` section, or an empty string."""
    m = re.search(r"^## Scorecard[ \t]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1) if m else ""


def field(body, name):
    """Return the value after `name:` on its own line of the scorecard section, or None."""
    m = re.search(rf"^{re.escape(name)}:\s*(\S.*)$", scorecard(body), re.M)
    return m.group(1).strip() if m else None


def high_prefix(cwd):
    """Return the `high_into` branch prefix from the project's merge policy, or None."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True)
    if top.returncode != 0:
        return None
    try:
        with open(os.path.join(top.stdout.strip(), ".claude", "merge-policy.json")) as f:
            prefix = json.load(f).get("high_into")
    except (OSError, ValueError, AttributeError):
        return None
    return prefix if isinstance(prefix, str) and prefix else None


def tests_only(info, cwd):
    """Return True when the policy committed at the PR base lets its branch merge on tests alone."""
    name, base = info.get("baseRefName"), info.get("baseRefOid")
    if name in ("main", "master") or not isinstance(base, str) or not pr_score.FULL_SHA.match(base):
        return False
    code, text = git_out(cwd, "show", f"{base}:.claude/merge-policy.json")
    if code != 0:
        return False
    try:
        policy = json.loads(text)
    except ValueError:
        return False
    names = policy.get("tests_only_into") if isinstance(policy, dict) else None
    return isinstance(names, list) and name in names


def checks_gap(info):
    """Return the reason the PR's GitHub checks are not green, or None."""
    rows = info.get("statusCheckRollup")
    if not isinstance(rows, list) or not rows:
        return "the PR has no GitHub checks, and this branch merges on checks alone"
    results = []
    for row in rows:
        if not isinstance(row, dict):
            return "a GitHub check could not be read"
        if row.get("status") not in (None, "COMPLETED"):
            return "a GitHub check is still running"
        results.append(row.get("conclusion") or row.get("state"))
    if any(r not in ("SUCCESS", "SKIPPED", "NEUTRAL") for r in results):
        return "a GitHub check has not passed"
    if "SUCCESS" not in results:
        return "no GitHub check passed, they were all skipped"
    return None


def unreadable(info, cwd):
    """Return a note naming the PR shas this checkout cannot read, or an empty string.

    A missing or unfetched base or head makes every file count as hand-written,
    which reads like a real cap breach without the note.
    """
    missing = []
    for name in ("baseRefOid", "headRefOid"):
        sha = info.get(name)
        if not isinstance(sha, str) or not pr_score.FULL_SHA.match(sha):
            missing.append(f"gh gave no {name}")
            continue
        try:
            found = subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"], cwd=cwd, capture_output=True)
        except OSError:
            return ""
        if found.returncode != 0:
            missing.append(f"{name} {sha[:12]} is not in this checkout")
    if not missing:
        return ""
    return f" (no file counts as generated: {', '.join(missing)}; fetch it and re-run)"


def attributed_commit(info, cwd):
    """Return a note naming attribution found in a base..head commit message, or None."""
    shas = [info.get("baseRefOid"), info.get("headRefOid")]
    if not all(isinstance(s, str) and pr_score.FULL_SHA.match(s) for s in shas):
        return "gh gave no full base and head sha, so the commit messages cannot be checked for attribution"
    try:
        done = subprocess.run(
            ["git", "log", "--format=%B%x00", f"{shas[0]}..{shas[1]}"], cwd=cwd, capture_output=True, text=True
        )
    except OSError as error:
        return f"git log could not read the commit messages: {error}"
    if done.returncode != 0:
        return f"{shas[0][:12]}..{shas[1][:12]} is not readable in this checkout; fetch both shas and re-run"
    for message in done.stdout.split("\0"):
        found = parse.reasons(message.replace("\\n", "\n"))
        if found:
            return f"a commit in {shas[0][:12]}..{shas[1][:12]} carries {found[0]}"
    return None


def refusal(info, prefix=None, cwd=None):
    """Return the reason a PR may not be merged by the agent, or None when it may."""
    body = info.get("body", "")
    declared = (field(body, "Risk") or "").split()[:1]
    tier = declared[0] if declared else None
    if tier not in pr_score.TIERS:
        return "no scorecard with a Risk line in the PR body"
    files = info.get("files", [])
    paths = [f.get("path", "") for f in files]
    changed = info.get("changedFiles")
    if not isinstance(changed, int) or isinstance(changed, bool):
        return "the PR JSON has no changedFiles count, so the file list cannot be trusted"
    if changed != len(paths):
        return f"gh listed {len(paths)} of the PR's {changed} changed files; score it from a full list"
    tainted = attributed_commit(info, cwd)
    if tainted:
        return tainted
    exempt = [f.get("path", "") for f in files if f.get("changeType") in EXEMPT_CHANGES]
    generated = pr_score.generated_paths(exempt, info.get("headRefOid"), cwd, info.get("baseRefOid"))
    hand = [p for p in paths if p not in generated]
    floor = "low"
    for path in paths:
        floor = pr_score.raise_to(floor, pr_score.path_tier(path, False))
    if pr_score.TIERS.index(tier) < pr_score.TIERS.index(floor):
        return f"scorecard says {tier} but the changed paths imply at least {floor}"
    if tier == "critical":
        return "risk critical needs a human reviewer; do not merge"
    if tier == "high":
        base = info.get("baseRefName") or ""
        if not (prefix and base.startswith(prefix) and base not in ("main", "master")):
            return "risk high needs a human reviewer; do not merge"
        if (field(body, "Highs re-checked") or "").lower() != "yes":
            return "risk high needs a human reviewer unless the scorecard says Highs re-checked: yes"
    if len(hand) > pr_score.MAX_FILES:
        return f"PR changes {len(hand)} hand-written files, more than {pr_score.MAX_FILES}; split it{unreadable(info, cwd)}"
    if not field(body, "CodeRabbit") or not field(body, "security-audit"):
        return "scorecard lacks a CodeRabbit or security-audit run ID"
    if (field(body, "Tests") or "").lower() != "green":
        return "scorecard does not say Tests: green"
    labels = {label.get("name") for label in info.get("labels", [])}
    if f"risk:{tier}" not in labels:
        return f"PR label risk:{tier} is missing or differs from the scorecard"
    return None


def decide(payload, ref):
    """Return 0 when the agent may merge the PR, or 2 after printing why it may not."""
    cwd = payload.get("cwd") or os.getcwd()
    fields = "body,files,changedFiles,labels,baseRefName,headRefOid,baseRefOid,url,statusCheckRollup"
    args = [os.environ.get("GH_BIN", "gh"), "pr", "view"] + ([ref] if ref else []) + ["--json", fields]
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    try:
        info = json.loads(p.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        print("Blocked: could not read the PR to verify its scorecard.", file=sys.stderr)
        return 2
    if tests_only(info, cwd):
        why = checks_gap(info) or attributed_commit(info, cwd)
    else:
        why = refusal(info, high_prefix(cwd), cwd) or pr_review_gap(info, cwd)
    if why:
        print(f"Blocked merge: {why}.", file=sys.stderr)
        return 2
    return 0


def main():
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    if not command or not parse.HINT.search(command):
        return 0
    cwd = os.path.realpath(payload.get("cwd") or os.getcwd())
    try:
        why, prs = scan(parse.tokens_of(command), cwd)
        if why:
            print(f"Blocked merge: {why}.", file=sys.stderr)
            return 2
        for ref, where in prs:
            code = decide({"cwd": where}, ref)
            if code:
                return code
        return 0
    except Exception as err:
        print(f"Blocked merge: the merge check raised {type(err).__name__}.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
