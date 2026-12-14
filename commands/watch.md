---
description: Hold a PR to a ticket, superlite plan or doc, fix gaps and review comments, and keep watching until it merges or closes. Args - <contract source> [PR number] [--push]
---

Load the `adversary:adversary` skill and run it with: $ARGUMENTS

The first argument is the contract source (path, `#12`, issue URL, Jira key such as `ABC-123`, or URL). A bare number after it is the PR; with no PR number use the current branch's PR. `--push` grants consent to push fix commits to the PR branch for this watch. Run the contract step, one pass, then watch.
