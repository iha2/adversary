---
name: adversary
description: Use when a pull request must be held to a ticket, superlite plan, spec or any document that says what the work must deliver - reads the contract, audits the PR against it adversarially, acts on review comments (including review-only bots like Copilot that cannot be told to fix), pushes fixes, and keeps watching until the PR merges or closes.
---

# adversary

You hold a PR to its contract. Assume the PR is incomplete or wrong until the diff proves otherwise, and fix what is missing. Reviewers that only review (Copilot PR review, CodeRabbit, humans who comment and walk away) become fix requests: you act on their comments yourself.

**Arguments:** `<contract source> [PR number] [--push] [--check | --status | --stop] [--approve-contract]`
- Source: a file path (superlite plan, spec, design doc), `#12` / `owner/repo#12` / an issue URL, a Jira key (`ABC-123`) or URL, any other URL, or pasted text. Omitted: reuse `.adversary/contract.md`.
- PR: omitted means the current branch's PR.
- `--push`: consent to push fix commits for this watch.
- `--check`: one pass, no watching. `--status`: report only, change nothing. `--stop`: end the watch.
- `--approve-contract`: show the contract and wait for a yes before the first pass.

You need `gh` (authenticated) and `git`. Below, `N` is the PR number and `OWNER`/`REPO` come from `gh repo view --json owner,name --jq '.owner.login+" "+.name'`.

## Rules

- **Never merge, never force-push, never rewrite pushed history, never close or approve the PR.** New commits only, on the PR's head branch.
- **Pushing needs consent once per watch.** `--push` is consent. Without it, commit locally and ask before the first push; a yes covers the rest of this watch.
- **The contract wins over a reviewer.** A comment that contradicts the contract is answered, not obeyed. Scope creep is answered, not built, unless the user says so.
- **Every fix gets a test** where the repo has tests, and the repo's test command passes before you push.
- Ask the user before anything destructive, security-sensitive, or outside the PR's branch.
- Three failed attempts at the same finding: stop on it and report it stuck.
- **Mark everything you post.** End every comment and reply with `<!-- adversary -->`. That marker is how later passes tell your posts from everyone else's, including the user's own comments on their own PR.

Keep notes in `.adversary/` at the git root: `contract.md`, `source.md`, `log.md`. Add `.adversary/` to `.git/info/exclude` the first time.

## 1. Contract

Get the source text:
- File: read it.
- GitHub issue: `gh issue view <n> [--repo owner/repo] --json title,body,comments`.
- Jira: the Atlassian tools (`getJiraIssue` with description, acceptance-criteria fields and comments).
- URL or pasted text: fetch or take it as given.

Save it as `.adversary/source.md`, then write `.adversary/contract.md`: a title, the source, and a numbered checklist `C1..Cn`, each item checkable against a diff.

- **superlite plan** (it has a `%% taskgraph` block or `### T1 ...` task headings): one item for the **Goal**, one per bullet under **Global constraints** (they apply to every change), one per task. Each task's **Produces** signatures and **Owns** files are hard requirements; list them under the task.
- **Ticket or document:** items from acceptance criteria, definition of done, requirements and checkboxes. Add what it implies but does not list (error paths, tests, docs it promises). Split vague items. Drop background.

With `--approve-contract`, show the checklist and wait for a yes. Otherwise show it in one short block and go on.

## 2. The PR

`gh pr view [N] --json number,url,state,headRefName,baseRefName`. No PR: stop and say so (adversary does not open PRs). Merged or closed: report and stop. Dirty working tree: stop and ask. Otherwise `gh pr checkout N` (it sets the right upstream, including for fork branches).

## 3. A pass

**Gather.**
- `gh pr view N --json headRefOid,reviewDecision,mergeable,reviews,comments,statusCheckRollup`
- Threads:
  ```
  gh api graphql -f owner=OWNER -f repo=REPO -F n=N -f query='query($owner:String!,$repo:String!,$n:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{id isResolved isOutdated path line comments(last:50){nodes{author{login} body createdAt url}}}}}}}'
  ```
  `hasNextPage` true: page on with `after:` before triage.

**What is new** (no state file needed):
- A thread needs you if it is unresolved and its last comment does not carry the marker.
- A review body or PR comment is new if it is not empty, has no marker, and was created after your last marked PR comment (all of them on the first pass).

**Audit.** Start a fresh subagent (Agent tool) as the auditor, so you are not grading your own work. Give it this brief with the paths filled in:

> Read-only. Audit PR N against `.adversary/contract.md` (read `.adversary/source.md` only if an item is ambiguous). Use `gh pr diff N`, `git diff BASE...HEAD --stat` and the touched files; you may run the tests. Do not edit, commit, push or comment. For each item give `met` (file:line and the covering test), `partial` (what is missing), `gap`, `wrong` (contradicts the item) or `n/a` (why). Then list defects the contract implies even if no item names them: unhandled errors on new paths, untested new behaviour, broken callers of changed signatures, files changed outside the stated scope. Report as `C1 met src/a.py:40 (test: ...)` lines, then `F1 [C2] src/b.py:12 - defect - fix: ... - test: ...` lines, then `SUMMARY met x/y, findings z`. No finding without a file.

If you cannot start subagents, audit inline and say so.

**Triage feedback.** For each new item decide `fix` (real defect or contract gap), `answer` (wrong, out of scope, or against repo convention) or `ask` (product decisions, reviewers who disagree). Bot reviewers are often wrong; read the code before trusting them. Outdated threads whose code is gone: answer briefly and resolve.

**Failing checks.** `gh run view <run-id> --log-failed`. A failure the PR caused is a `fix`. Flaky or infra: rerun once (`gh run rerun <run-id> --failed`) and note it.

**Fix.** Group findings by file. For each group: write a failing test, fix, run the tests. Small groups: fix inline. Several independent groups: one fresh subagent per group in parallel, briefed with the finding, files, contract item and test command, told to write the failing test first, commit `fix(adversary): <what> (C3)` or `(review: <author>)`, and never push. Review their diffs before pushing.

**Push** (with consent): `git push`, never `--force`. Rejected because the branch moved: `git pull --no-rebase`, re-run the tests, push again; a conflict you cannot resolve cleanly: stop and ask. After a push that fixed bot feedback, ask the bot to look again: `gh pr edit N --add-reviewer @copilot` for Copilot, the bot's trigger comment for others, or tell the user if neither works.

**Reply.**
- Fixed thread: reply, then resolve.
  ```
  gh api graphql -f t=THREAD_ID -f b="Fixed in <sha>: <one line>

  <!-- adversary -->" -f query='mutation($t:ID!,$b:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$t,body:$b}){comment{url}}}'
  gh api graphql -f t=THREAD_ID -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{isResolved}}}'
  ```
- Answered thread: reply with the reason. A human's thread stays open (they decide). A bot's thread (Copilot, CodeRabbit, any `[bot]`) is resolved after the answer: bots never reply, and an open one would block the finish forever.
- Review bodies and PR comments: one PR comment, `gh pr comment N --body "..."`, listing what was fixed (with SHAs), what was answered and why, and what waits on the user. End it with the marker. Skip it when nothing was handled.

**Log and report.** Append one line to `.adversary/log.md` (time, head SHA, items met/gap, fixed, answered, open). Tell the user in a few lines: contract met x/y, fixed (SHAs), answered, what needs them.

## 4. Watch

After a pass (not with `--check`), wait for the PR to change without polling in the foreground. Start this with Bash `run_in_background: true`, with N filled in:

```bash
N=<n>
sig() { gh pr view "$N" --json state,headRefOid,updatedAt,statusCheckRollup --jq '[.state, .headRefOid, .updatedAt, ([.statusCheckRollup[]? | (.name // .context) + "=" + ((.conclusion // .state // "") | tostring)] | sort | join(","))] | join("|")'; }
prev=$(sig); end=$((SECONDS + 3300)); fails=0
while [ $SECONDS -lt $end ]; do
  sleep 90
  if ! cur=$(sig); then fails=$((fails + 1)); [ $fails -ge 5 ] && { echo "error: gh failed 5 times"; exit 2; }; continue; fi
  fails=0
  case "$cur" in MERGED*|CLOSED*) echo "closed"; exit 3 ;; esac
  [ "$cur" != "$prev" ] && { echo "changed"; exit 0; }
done
echo "timeout"; exit 4
```

Start it after your own replies, so they do not wake you.
- `changed` (exit 0): run a pass.
- `timeout` (4): start another wait.
- `closed` (3): final report, stop.
- `error` (2): check `gh auth status`, tell the user, try one more wait; a second error stops the watch.

Under `/loop` (dynamic), schedule the next firing with ScheduleWakeup (1200s) and run one pass per firing instead.

Stop when: 7 days have passed; `--stop` (stop the background wait by its task id, or end the loop with ScheduleWakeup `stop: true`, then report); or every item is met, checks pass, no thread needs you and the review decision is APPROVED. Then report "ready to merge" and stop. Never merge.

New commits from anyone else are part of the PR: audit them like your own.

## `--status`

Read `.adversary/contract.md` and the end of `.adversary/log.md`, gather as in step 3, and report: items and status, threads that need you, new feedback, failing or pending checks. Change nothing.

## With superlite

adversary works with or without superlite. superlite's `superlite:adversary` skill hands off here with the run's plan as the source. When a superlite run is open in this checkout, keep your notes in `.adversary/`, never in `.superlite/`, and do not use superlite's run agents or checkpoint tools: they belong to the run.
