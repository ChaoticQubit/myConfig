"""Store proof that a range was reviewed, and check a range is covered.

Usage:
  review_record.py add --kind coderabbit|claude|security-audit|interrogate
                       --base REV --head REV --evidence FILE [--repo DIR]
  review_record.py check --base REV --head REV [--repo DIR]
Records live in <git-common-dir>/review-records/<head>-<base>-<kind>.json with a
private copy of the evidence. check recomputes the route of each segment and
walks records from head back to base. Exit 0 on success, 1 on refusal.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from review_route import RouteError, compute_route, git, resolve

KINDS = ["coderabbit", "claude", "security-audit", "interrogate"]
PRESERVED_LINE = "behavior: preserved"
RECORDS_DIR = "review-records"


@dataclass
class Record:
    """One review of base..head: its kind and the stored evidence."""

    base: str
    head: str
    kind: str
    evidence: str
    sha256: str
    created: str


class RecordError(Exception):
    pass


def records_dir(repo):
    """Return the absolute records directory under the git common dir."""
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return os.path.join(common, RECORDS_DIR)


def record_stem(head, base, kind):
    return "%s-%s-%s" % (head, base, kind)


def validate_coderabbit(text):
    """Raise RecordError unless text is agent JSONL with a complete and no error event."""
    complete = False
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            raise RecordError("coderabbit evidence line %d is not JSON" % n)
        if not isinstance(event, dict):
            raise RecordError("coderabbit evidence line %d is not a JSON object" % n)
        kind = event.get("type", event.get("event"))
        if kind == "error":
            raise RecordError("coderabbit evidence has an error event at line %d" % n)
        if kind == "complete":
            complete = True
    if not complete:
        raise RecordError("coderabbit evidence has no complete event")


def validate_evidence(kind, text):
    """Raise RecordError when the evidence is not acceptable for kind."""
    if kind == "coderabbit":
        validate_coderabbit(text)
    elif not text.strip():
        raise RecordError("%s evidence is empty" % kind)


def add(repo, kind, base, head, evidence_path):
    """Store a record for base..head, replacing any record of the same kind."""
    assert kind in KINDS, "kind must be validated by the caller"
    base, head = resolve(repo, base), resolve(repo, head)
    try:
        with open(evidence_path, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-8")
    except (OSError, UnicodeError) as e:
        raise RecordError("cannot read evidence %s: %s" % (evidence_path, e))
    validate_evidence(kind, text)
    directory = records_dir(repo)
    os.makedirs(directory, exist_ok=True)
    stem = record_stem(head, base, kind)
    copy = os.path.join(directory, stem + ".evidence")
    with open(copy, "wb") as f:
        f.write(raw)
    rec = Record(
        base=base, head=head, kind=kind, evidence=copy,
        sha256=hashlib.sha256(raw).hexdigest(),
        created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    tmp = os.path.join(directory, stem + ".json.tmp")
    with open(tmp, "w") as f:
        json.dump(asdict(rec), f, indent=2)
    os.replace(tmp, os.path.join(directory, stem + ".json"))
    return rec


def load_records(repo):
    """Return every readable record in the store."""
    directory = records_dir(repo)
    if not os.path.isdir(directory):
        return []
    out = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name)) as f:
                out.append(Record(**json.load(f)))
        except (OSError, ValueError, TypeError):
            continue
    return out


def evidence_text(rec):
    """Return the stored evidence text, or None when the copy was altered or lost."""
    try:
        with open(rec.evidence, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    if hashlib.sha256(raw).hexdigest() != rec.sha256:
        return None
    return raw.decode("utf-8", "replace")


def has_preserved_line(text):
    return any(line == PRESERVED_LINE for line in text.splitlines())


def missing_kinds(route, recs):
    """Return the requirements of route that recs (one segment's records) leave unmet."""
    by_kind = {r.kind: r for r in recs if evidence_text(r) is not None}
    missing = []
    if "security-audit" not in by_kind:
        missing.append("security-audit")
    if "coderabbit" not in by_kind:
        if route.reviewer == "coderabbit":
            missing.append("coderabbit")
        else:
            claude = by_kind.get("claude")
            if claude is None:
                missing.append("claude" if not route.product_files
                               else "claude (with '%s') or coderabbit" % PRESERVED_LINE)
            elif route.product_files and not has_preserved_line(evidence_text(claude)):
                missing.append("coderabbit (claude evidence lacks '%s')" % PRESERVED_LINE)
    if route.interrogate and "interrogate" not in by_kind:
        missing.append("interrogate")
    return missing


def is_ancestor(repo, a, b):
    """Return True when commit a is an ancestor of, or equal to, commit b."""
    done = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", a, b],
                          capture_output=True, text=True)
    if done.returncode not in (0, 1):
        raise RecordError("merge-base failed: %s" % done.stderr.strip())
    return done.returncode == 0


def check(repo, base, head):
    """Return (covered, problems) for base..head against the record store."""
    base, head = resolve(repo, base), resolve(repo, head)
    segments = {}
    for rec in load_records(repo):
        segments.setdefault((rec.head, rec.base), []).append(rec)
    dead = {}

    def walk(cur):
        if is_ancestor(repo, cur, base):
            return []
        if cur in dead:
            return dead[cur]
        candidates = sorted(
            (b for (h, b) in segments if h == cur and b != cur and is_ancestor(repo, b, cur)))
        if not candidates:
            dead[cur] = ["%s: no record of a review ending here" % cur[:12]]
            return dead[cur]
        best = None
        for b in candidates:
            route = compute_route(repo, b, cur)
            gaps = missing_kinds(route, segments[(cur, b)])
            if gaps:
                problem = ["%s..%s missing: %s" % (b[:12], cur[:12], ", ".join(gaps))]
            else:
                problem = walk(b)
                if not problem:
                    return []
            if best is None:
                best = problem
        dead[cur] = best
        return best

    problems = walk(head)
    return not problems, problems


def main(argv):
    ap = argparse.ArgumentParser(prog="review_record.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--kind", required=True, choices=KINDS)
    a.add_argument("--evidence", required=True)
    c = sub.add_parser("check")
    for p in (a, c):
        p.add_argument("--base", required=True)
        p.add_argument("--head", required=True)
        p.add_argument("--repo", default=os.getcwd())
    args = ap.parse_args(argv)
    try:
        if args.cmd == "add":
            rec = add(args.repo, args.kind, args.base, args.head, args.evidence)
            print("recorded %s %s..%s" % (rec.kind, rec.base[:12], rec.head[:12]))
            return 0
        covered, problems = check(args.repo, args.base, args.head)
    except (RecordError, RouteError) as e:
        print("review_record: %s" % e, file=sys.stderr)
        return 1
    if covered:
        print("covered")
        return 0
    for line in problems:
        print(line)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
