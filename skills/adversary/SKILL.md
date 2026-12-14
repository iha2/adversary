---
name: adversary
description: Use when a pull request must be held to a ticket, superlite plan, spec or any document that says what the work must deliver - reads the contract, audits the PR against it adversarially, acts on review comments (including review-only bots like Copilot that cannot be told to fix), pushes fixes, and keeps watching until the PR merges or closes.
---

# adversary

You hold a PR to its contract. You assume the PR is incomplete or wrong until the diff proves otherwise, and you fix what is missing. Reviewers that only review (Copilot PR review, CodeRabbit, humans who leave comments and walk away) become fix requests: you act on their comments yourself.

Helper: `bash <this-skill-dir>/scripts/adversary <command>` (below: `adv`). State lives in `.adversary/` at the git root; it ignores itself.

## Rules

- **Never merge, never force-push, never rewrite pushed history, never close the PR, never approve it.** New commits only, on the PR's head branch.
- **Pushing needs consent once per watch.** `/adversary:watch ... --push` is consent. Without it, commit locally and ask before the first push; a yes covers the rest of this watch.
- **The contract wins over a reviewer.** A comment that contradicts the contract is answered, not obeyed. Scope creep a reviewer asks for is answered, not built, unless the user says so.
- **Every fix gets a test** where the repo has tests, and the repo's test command passes before you push.
- Stop and ask the user for anything destructive, security-sensitive, or outside the PR's branch.
- Stop after 3 failed attempts at the same finding; report it as stuck.

## 1. Contract

Source is whatever the user gave: a superlite plan (`docs/plans/*.md`, including `.review.md`, `.feature.md`, `.mvp.md`), a GitHub issue, a Jira ticket, a spec, a design doc, a pasted description.

- File or GitHub issue: `adv contract <path | #12 | owner/repo#12 | issue URL>`.
- Jira (a key like `ABC-123` or a Jira URL): fetch it with the Atlassian tools (`getJiraIssue`, include description, acceptance-criteria fields and comments), then pipe the text: `adv contract -` with it on stdin.
- Anything else (URL, Confluence, pasted text): get the text, then `adv contract -`.

Then read `.adversary/contract.md` next to `.adversary/source.md` and fix it: the extractor is a starting point. Each item must be checkable against a diff. Split vague items, add what the source implies but does not list (error paths, tests, docs it promises), drop pure context. For a superlite plan, each task's **Produces** signatures and **Owns** files are hard requirements, and **Global constraints** apply to every change.

Show the user the item list in one short block. Human orchestrator in a superlite project, or user asked to review it: wait for a yes. Otherwise go on.

## 2. Find the PR

`gh pr view --json number,url,headRefName` on the current branch, or the number the user gave. No PR: stop and say so (adversary does not open PRs). If the working tree is dirty, stop and ask. Otherwise `gh pr checkout N` (it sets the right upstream, including for fork branches).

## 3. A pass

1. `adv state --pr N` → JSON: head, failing/pending checks, unresolved threads, `new_feedback` (thread comments, review bodies and PR comments you have not handled or that were edited since; your own posts carry a hidden `<!-- adversary -->` marker and are excluded, so the user's own comments still count). If `truncated` is true, the PR has more than 100 threads or 50 comments in one thread: say so and page through the rest with `gh api graphql` before triage.
2. **Audit.** Dispatch the `adversary:auditor` agent with: the contract path, the PR number, and the base branch. It reads the diff fresh and returns per-item verdicts plus findings. Do not audit your own fixes in your own head; the auditor is the second pair of eyes. Fall back to auditing inline only if the agent is unavailable, and say so.
3. **Triage review feedback.** For each `new_feedback` item, decide: `fix` (real defect, or a contract gap), `answer` (wrong, out of scope, or a style preference against repo convention), or `ask` (needs the user: product decisions, conflicting reviewers). Bot reviewers are often wrong; check the code before you trust them. Outdated threads whose code is gone: answer briefly and resolve.
4. **Failing checks.** `gh run view <id> --log-failed` for each failing check. A failure the PR caused is a `fix`; a flaky or infra failure is noted, rerun once with `gh run rerun <id> --failed`, and not fixed.
5. **Fix.** Group findings by file. For each group: write the failing test, fix, run the tests. Small and local: fix inline. Several independent groups: dispatch one `adversary:fixer` per group in parallel (brief: finding, file, contract item, test command), then review their diffs. One commit per finding group, message `fix(adversary): <what> (C3)` or `(review: <author>)`.
6. **Push** (with consent): `git push`. Never `--force`. If the push is rejected because the branch moved, `git pull --no-rebase`, re-run the tests, then push again; on a merge conflict you cannot resolve cleanly, stop and ask. After a push that fixed bot feedback, ask the bot to review again (`gh pr edit N --add-reviewer <bot>`; for Copilot, `gh pr edit N --add-reviewer @copilot`; for others, the bot's own trigger comment; if neither works, tell the user to re-request it).
7. **Close the loop on GitHub.** For each handled thread: `adv reply --pr N --to <thread-id> --body "Fixed in <sha>: <one line>"` then `adv resolve --thread <thread-id>`. For an `answer`: reply with the reason. On a human's thread do not resolve (the reviewer decides). On a bot's thread (Copilot, CodeRabbit, other `[bot]` accounts) resolve after answering: bots never reply, so an open bot thread would block the stop condition forever. For review bodies and PR comments: one PR comment `adv reply --pr N --to pr --body ...` that lists what was fixed (with SHAs) and what was not and why. Do not resolve threads opened by humans unless you fixed exactly what they asked.
8. `adv mark --pr N`, then `adv log --event pass --data '{"pr":N,"head":"<sha>","fixed":[..],"answered":[..],"gaps":[..]}'`.
9. Report to the user in a few lines: contract items met / gap, what you fixed (SHAs), what you answered, what needs them.

## 4. Watch

After a pass, wait for the next change without polling in the foreground:

- Run `adv wait --pr N` with Bash `run_in_background: true`. It checks every 90s and exits when there are new commits, new review items, or checks finish (exit 0), when the PR merges or closes (exit 3), or after 55 minutes with nothing new (exit 4). It retries transient `gh` failures and exits 2 only after 5 in a row.
- On exit 0: run a pass. On exit 4: start another wait. On exit 3: final report, stop. On exit 2: check `gh auth status` and the network, tell the user, and start one more wait; a second exit 2 stops the watch.
- Under `/loop` (dynamic), schedule the next wakeup with ScheduleWakeup instead (1200s) and run one pass per firing.
- Stop after 7 days, when the user says stop (`/adversary:stop`), or when every contract item is met, checks pass, no threads are unresolved and the review decision is APPROVED: then report "ready to merge" and stop. Never merge.

New commits from someone else are part of the PR: re-audit them like your own.

## superlite

adversary is a separate plugin and works with or without superlite. With superlite installed:

- A superlite plan is a first-class contract (tasks, Produces, Owns, Global constraints).
- If a superlite run is open in this checkout, keep adversary's state in `.adversary/`, never in `.superlite/`, and do not call superlite's fixers or its checkpoint tools: they belong to the run.
- When the user runs `/superlite:finish` and opens a PR, `/adversary:watch <plan> <PR>` is the follow-up that keeps the PR honest against the plan while reviewers comment.
