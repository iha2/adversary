# adversary

A Claude Code plugin that holds a pull request to the document that says what it must deliver: a ticket (GitHub issue, Jira), a [superlite](https://github.com/iha2/superlite) plan, a spec, or a design doc.

It assumes the PR is incomplete until the diff proves otherwise. Each pass it:

1. audits the PR against the contract with a fresh read-only auditor agent,
2. triages new review feedback, including from review-only reviewers (Copilot PR review, CodeRabbit, humans) that leave comments but cannot be told to fix anything,
3. fixes real gaps and valid comments with a regression test each, pushes new commits (never force, never merges),
4. replies in each thread with the fix SHA and resolves it, or answers with a reason when the comment is wrong or out of scope,
5. waits in the background until the PR changes again, and repeats until it merges or closes.

## Install

```
/plugin marketplace add iha2/adversary
/plugin install adversary@adversary
```

Needs `gh` (authenticated), `git`, Python 3.10+. Jira tickets need the Atlassian MCP connector.

## Use

```
/adversary:watch docs/plans/2026-12-14-export.md 42 --push   # superlite plan, PR 42, may push fixes
/adversary:watch ABC-123                                    # Jira ticket, current branch's PR; asks before first push
/adversary:watch #17                                        # GitHub issue
/adversary:check                                            # one pass with the saved contract, no watching
/adversary:status                                           # contract + PR state, read-only
/adversary:stop
```

State lives in `.adversary/` at the repo root (ignored by git): `contract.md` (edit it freely), `source.md`, `state.json`, `ledger.jsonl`.

## With superlite

adversary is a separate plugin; superlite does not need it and it does not need superlite. When both are installed, a superlite plan is a first-class contract (task **Produces** and **Owns**, **Global constraints**), and adversary stays out of an open superlite run's state and agents. The natural flow is `/superlite:finish` → open the PR → `/adversary:watch <plan> <PR>`.

## Develop

```
python3 -m pytest -q tests
```
