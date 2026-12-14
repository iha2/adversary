#!/usr/bin/env python3
"""adversary helper: contract extraction and PR watching. Stdlib only; talks to GitHub through `gh`.

    adversary contract <source> [--out F]      ticket/plan/doc -> .adversary/contract.md
    adversary state --pr N                      JSON snapshot of the PR plus what is new since `mark`
    adversary mark --pr N                       record the current snapshot as handled
    adversary wait --pr N [--interval S] [--max S]
                                                block until the PR changes (exit 0), closes (3) or time runs out (4)
    adversary reply --pr N --to ID --body TEXT  reply in a review thread (ID = thread node id) or on the PR (ID = "pr")
    adversary resolve --thread ID               resolve a review thread
    adversary log --event E [--data JSON]       append a line to .adversary/ledger.jsonl

<source> is a file path (a superlite plan is detected by `%% taskgraph` or `### T<n>` task
headings), a GitHub issue (`#12`, `owner/repo#12` or an issue URL), or `-` for text on stdin
(use it for Jira tickets or anything fetched by another tool).
State lives in .adversary/ at the git root (override with ADVERSARY_DIR).
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

EXIT_CHANGED, EXIT_CLOSED, EXIT_TIMEOUT, EXIT_ERROR = 0, 3, 4, 2
MARKER = "<!-- adversary -->"  # appended to every comment adversary posts
MAX_FAILURES = 5

THREADS_QUERY = """
query($owner: String!, $repo: String!, $n: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $n) {
      reviewThreads(first: 100) {
        pageInfo { hasNextPage }
        nodes {
          id isResolved isOutdated path line
          comments(first: 50) { pageInfo { hasNextPage } nodes { id author { login } body createdAt url } }
        }
      }
    }
  }
}
"""
REPLY_MUTATION = """
mutation($thread: ID!, $body: String!) {
  addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $thread, body: $body}) { comment { url } }
}
"""
RESOLVE_MUTATION = """
mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { isResolved } } }
"""
PR_FIELDS = "number,title,state,url,isDraft,headRefName,headRefOid,baseRefName,mergeable,reviewDecision,reviews,comments"


# ---------- plumbing ----------

def gh(args, ok_codes=(0,)):  # O(call)
    """Run gh and return stdout. Raises RuntimeError on an unexpected exit code."""
    p = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if p.returncode not in ok_codes:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {p.stderr.strip() or p.returncode}")
    return p.stdout


def gh_json(args, ok_codes=(0,)):
    out = gh(args, ok_codes).strip()
    return json.loads(out) if out else None


def state_dir() -> Path:
    env = os.environ.get("ADVERSARY_DIR")
    if env:
        d = Path(env)
    else:
        try:
            root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                                  text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            root = os.getcwd()
        d = Path(root) / ".adversary"
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")
    return d


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- contract ----------

ISSUE_RE = re.compile(r"^(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<n>\d+)$")
ISSUE_URL_RE = re.compile(r"github\.com/(?P<repo>[\w.-]+/[\w.-]+)/issues/(?P<n>\d+)")
TASK_RE = re.compile(r"^###\s+(T\d+)\s+(.*?)(?:\s+·.*)?$")
FIELD_RE = re.compile(r"^\*\*(Goal|Owns|Produces|Tests|Notes|Done when|Acceptance):\*\*\s*(.*)$", re.I)
CRITERIA_HEAD_RE = re.compile(r"^#{1,6}\s*(acceptance criteria|definition of done|requirements|done when|"
                              r"global constraints|scope|must)\b", re.I)
BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
CHECKBOX_RE = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+(.*\S)\s*$")


def is_superlite_plan(text: str) -> bool:
    return "%% taskgraph" in text or any(TASK_RE.match(l) for l in text.splitlines())


def items_from_superlite(text: str) -> list:  # O(lines)
    """One item per plan goal, global constraint and task (with its Produces/Owns/Notes as detail)."""
    items, lines = [], text.splitlines()
    goal = next((FIELD_RE.match(l).group(2) for l in lines if FIELD_RE.match(l)
                 and FIELD_RE.match(l).group(1).lower() == "goal"), None)
    if goal:
        items.append({"kind": "goal", "text": goal, "detail": []})
    section, task = None, None
    for line in lines:
        if line.startswith("## "):
            section, task = line[3:].strip().lower(), None
            continue
        m = TASK_RE.match(line)
        if m:
            task = {"kind": "task", "text": f"{m.group(1)} {m.group(2).strip()}", "detail": []}
            items.append(task)
            continue
        if task:
            f = FIELD_RE.match(line)
            if f and f.group(1).lower() in ("owns", "produces", "notes", "done when", "acceptance", "tests"):
                task["detail"].append(f"{f.group(1)}: {f.group(2)}")
        elif section == "global constraints":
            b = BULLET_RE.match(line)
            if b:
                items.append({"kind": "constraint", "text": b.group(1), "detail": []})
    return items


def items_from_text(text: str) -> list:  # O(lines)
    """Checkboxes anywhere, plus bullets under criteria-like headings. Falls back to every bullet."""
    items, under, seen = [], False, set()
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            under = bool(CRITERIA_HEAD_RE.match(line.strip()))
            continue
        c = CHECKBOX_RE.match(line)
        b = BULLET_RE.match(line)
        hit = c.group(1) if c else (b.group(1) if (b and under) else None)
        if hit and hit not in seen:
            seen.add(hit)
            items.append({"kind": "criterion", "text": hit, "detail": []})
    if not items:
        for line in text.splitlines():
            b = BULLET_RE.match(line)
            if b and b.group(1) not in seen:
                seen.add(b.group(1))
                items.append({"kind": "criterion", "text": b.group(1), "detail": []})
    return items


def title_of(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def fetch_source(source: str):
    """(title, text, origin) for a source string."""
    if source == "-":
        text = sys.stdin.read()
        return title_of(text, "stdin"), text, "stdin"
    m = ISSUE_RE.match(source) or ISSUE_URL_RE.search(source)
    if m:
        args = ["issue", "view", m.group("n"), "--json", "title,body,url,comments"]
        if m.group("repo"):
            args += ["--repo", m.group("repo")]
        d = gh_json(args)
        body = d.get("body") or ""
        notes = "\n".join(c.get("body", "") for c in d.get("comments") or [])
        return d.get("title", source), body + ("\n\n" + notes if notes else ""), d.get("url", source)
    p = Path(source)
    if not p.is_file():
        raise SystemExit(f"adversary: not a file or issue reference: {source}")
    text = p.read_text(encoding="utf-8")
    return title_of(text, p.name), text, str(p)


def render_contract(title: str, origin: str, kind: str, items: list) -> str:
    out = [f"# Contract: {title}", "", f"Source: {origin}", f"Kind: {kind}", f"Extracted: {now_iso()}", "",
           "Edit this list until it says what the PR must deliver. Each item is checked against the PR",
           "diff on every pass. Status: open | met | gap | n/a.", "", "## Items", ""]
    for i, it in enumerate(items, 1):
        out.append(f"- [ ] C{i} ({it['kind']}) {it['text']}")
        out.extend(f"    - {d}" for d in it["detail"])
    if not items:
        out.append("- [ ] C1 (criterion) <no criteria found: write them from the source>")
    return "\n".join(out) + "\n"


def cmd_contract(a) -> int:
    title, text, origin = fetch_source(a.source)
    kind = "superlite-plan" if is_superlite_plan(text) else "document"
    items = items_from_superlite(text) if kind == "superlite-plan" else items_from_text(text)
    d = state_dir()
    out = Path(a.out) if a.out else d / "contract.md"
    out.write_text(render_contract(title, origin, kind, items), encoding="utf-8")
    (d / "source.md").write_text(text, encoding="utf-8")
    print(f"contract: {len(items)} items ({kind}) -> {out}")
    return 0


# ---------- PR state ----------

def repo_of(pr_url: str):
    m = re.search(r"github\.com/([^/]+)/([^/]+)/pull/\d+", pr_url or "")
    if not m:
        raise SystemExit(f"adversary: cannot read owner/repo from {pr_url!r}")
    return m.group(1), m.group(2)


def fetch_raw(pr: str) -> dict:
    view = gh_json(["pr", "view", pr, "--json", PR_FIELDS])
    owner, repo = repo_of(view["url"])
    threads = gh_json(["api", "graphql", "-f", f"query={THREADS_QUERY}", "-f", f"owner={owner}",
                       "-f", f"repo={repo}", "-F", f"n={view['number']}"])
    # gh pr checks exits 8 while checks are pending and 1 when there are none
    try:
        checks = gh_json(["pr", "checks", pr, "--json", "name,state,bucket,link"], ok_codes=(0, 1, 8)) or []
    except (RuntimeError, ValueError):
        checks = []
    try:
        me = gh(["api", "user", "--jq", ".login"]).strip()
    except RuntimeError:
        me = ""
    return {"view": view, "threads": threads, "checks": checks, "me": me}


def key(c: dict) -> str:
    """Seen-key for a comment: its id plus a hash of its body, so edits read as new."""
    return f"{c['id']}:{hashlib.sha256(c['body'].encode()).hexdigest()[:10]}"


def normalize(raw: dict, seen: set) -> dict:  # O(comments)
    view, me = raw["view"], raw.get("me", "")
    rt = (((raw.get("threads") or {}).get("data") or {}).get("repository") or {})
    rt = (rt.get("pullRequest") or {}).get("reviewThreads") or {}
    nodes = rt.get("nodes") or []
    truncated = bool((rt.get("pageInfo") or {}).get("hasNextPage"))
    threads = []
    for t in nodes:
        truncated = truncated or bool(((t.get("comments") or {}).get("pageInfo") or {}).get("hasNextPage"))
        cs = (t.get("comments") or {}).get("nodes") or []
        threads.append({
            "id": t["id"], "path": t.get("path"), "line": t.get("line"),
            "resolved": bool(t.get("isResolved")), "outdated": bool(t.get("isOutdated")),
            "comments": [{"id": c["id"], "author": (c.get("author") or {}).get("login", ""),
                          "body": c.get("body", ""), "url": c.get("url", "")} for c in cs],
        })
    reviews = [{"id": r.get("id", ""), "author": (r.get("author") or {}).get("login", ""),
                "state": r.get("state", ""), "body": r.get("body", "")}
               for r in view.get("reviews") or []]
    comments = [{"id": c.get("id", ""), "author": (c.get("author") or {}).get("login", ""),
                 "body": c.get("body", ""), "url": c.get("url", "")}
                for c in view.get("comments") or []]
    checks = [{"name": c.get("name"), "bucket": c.get("bucket") or c.get("state"), "link": c.get("link")}
              for c in raw.get("checks") or []]

    def fresh(c):  # an edited comment gets a new key; adversary's own posts never count
        return key(c) not in seen and MARKER not in c["body"]
    all_ids = ({key(c) for t in threads for c in t["comments"]} | {key(r) for r in reviews if r["body"]}
               | {key(c) for c in comments})
    new = []
    for t in threads:
        for c in t["comments"]:
            if fresh(c):
                new.append({"where": "thread", "thread": t["id"], "path": t["path"], "line": t["line"], **c})
    for r in reviews:
        if r["body"] and fresh(r):
            new.append({"where": "review", **r})
    for c in comments:
        if fresh(c):
            new.append({"where": "comment", **c})

    finger_src = json.dumps([view.get("state"), view.get("headRefOid"), sorted(all_ids),
                             sorted((c["name"] or "", c["bucket"] or "") for c in checks),
                             sorted((t["id"], t["resolved"]) for t in threads)])
    return {
        "pr": view.get("number"), "url": view.get("url"), "title": view.get("title"),
        "state": view.get("state"), "draft": view.get("isDraft"), "head": view.get("headRefOid"),
        "branch": view.get("headRefName"), "base": view.get("baseRefName"),
        "mergeable": view.get("mergeable"), "review_decision": view.get("reviewDecision"),
        "checks": {"failing": [c for c in checks if c["bucket"] in ("fail", "cancel")],
                   "pending": [c["name"] for c in checks if c["bucket"] == "pending"],
                   "passing": len([c for c in checks if c["bucket"] == "pass"])},
        "unresolved_threads": [t for t in threads if not t["resolved"]],
        "new_feedback": new, "me": me, "truncated": truncated,
        "fingerprint": hashlib.sha256(finger_src.encode()).hexdigest()[:16],
        "_ids": sorted(all_ids),
    }


def snapshot(pr: str):
    d = state_dir()
    st = load_json(d / "state.json", {})
    snap = normalize(fetch_raw(pr), set(st.get("seen", [])))
    return d, st, snap


def cmd_state(a) -> int:
    _, st, snap = snapshot(a.pr)
    snap["changed_since_mark"] = snap["fingerprint"] != st.get("fingerprint")
    snap.pop("_ids")
    print(json.dumps(snap, indent=2))
    return 0


def cmd_mark(a) -> int:
    d, st, snap = snapshot(a.pr)
    st.update({"pr": snap["pr"], "fingerprint": snap["fingerprint"], "head": snap["head"],
               "seen": sorted(set(st.get("seen", [])) | set(snap["_ids"])), "marked": now_iso()})
    save_json(d / "state.json", st)
    print(f"marked: pr {snap['pr']} head {str(snap['head'])[:8]} fingerprint {snap['fingerprint']}")
    return 0


def cmd_wait(a, sleep=time.sleep, clock=time.monotonic) -> int:
    d = state_dir()
    start, failures = clock(), 0
    while True:
        st = load_json(d / "state.json", {})
        try:
            snap = normalize(fetch_raw(a.pr), set(st.get("seen", [])))
            failures = 0
        except (RuntimeError, ValueError) as e:  # transient gh / network failure: retry
            failures += 1
            print(f"adversary: poll failed ({failures}/{MAX_FAILURES}): {e}", file=sys.stderr)
            if failures >= MAX_FAILURES:
                print(f"error: {failures} polls failed in a row")
                return EXIT_ERROR
            if clock() - start >= a.max:
                print(f"timeout: no change in {a.max}s")
                return EXIT_TIMEOUT
            sleep(a.interval)
            continue
        if snap["state"] in ("MERGED", "CLOSED"):
            print(f"closed: pr {snap['pr']} is {snap['state']}")
            return EXIT_CLOSED
        if snap["fingerprint"] != st.get("fingerprint"):
            why = []
            if snap["head"] != st.get("head"):
                why.append("new commits")
            if snap["new_feedback"]:
                why.append(f"{len(snap['new_feedback'])} new review item(s)")
            if snap["checks"]["failing"]:
                why.append("failing checks: " + ", ".join(c["name"] for c in snap["checks"]["failing"]))
            if not snap["checks"]["pending"] and not why:
                why.append("checks or threads changed")
            if snap["checks"]["pending"] and not snap["new_feedback"] and snap["head"] == st.get("head"):
                pass  # only check churn while CI runs: keep waiting
            else:
                print("changed: " + "; ".join(why))
                return EXIT_CHANGED
        if clock() - start >= a.max:
            print(f"timeout: no change in {a.max}s")
            return EXIT_TIMEOUT
        sleep(a.interval)


def cmd_reply(a) -> int:
    body = f"{a.body}\n\n{MARKER}"
    if a.to == "pr":
        gh(["pr", "comment", a.pr, "--body", body])
        print("replied on the PR")
    else:
        d = gh_json(["api", "graphql", "-f", f"query={REPLY_MUTATION}", "-f", f"thread={a.to}",
                     "-f", f"body={body}"])
        print("replied: " + d["data"]["addPullRequestReviewThreadReply"]["comment"]["url"])
    return 0


def cmd_resolve(a) -> int:
    gh(["api", "graphql", "-f", f"query={RESOLVE_MUTATION}", "-f", f"thread={a.thread}"])
    print(f"resolved: {a.thread}")
    return 0


def cmd_log(a) -> int:
    line = {"at": now_iso(), "event": a.event}
    if a.data:
        line["data"] = json.loads(a.data)
    with open(state_dir() / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="adversary", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("contract"); p.add_argument("source"); p.add_argument("--out")
    for name in ("state", "mark"):
        sub.add_parser(name).add_argument("--pr", required=True)
    p = sub.add_parser("wait"); p.add_argument("--pr", required=True)
    p.add_argument("--interval", type=int, default=90); p.add_argument("--max", type=int, default=3300)
    p = sub.add_parser("reply"); p.add_argument("--pr", required=True); p.add_argument("--to", required=True)
    p.add_argument("--body", required=True)
    sub.add_parser("resolve").add_argument("--thread", required=True)
    p = sub.add_parser("log"); p.add_argument("--event", required=True); p.add_argument("--data")
    a = ap.parse_args(argv)
    try:
        return {"contract": cmd_contract, "state": cmd_state, "mark": cmd_mark, "wait": cmd_wait,
                "reply": cmd_reply, "resolve": cmd_resolve, "log": cmd_log}[a.cmd](a)
    except RuntimeError as e:
        print(f"adversary: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
