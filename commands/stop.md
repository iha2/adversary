---
description: Stop the adversary watch on this PR and report where it stands.
---

Stop the running `adversary wait` background task (by its task id), or end the `/loop` with ScheduleWakeup `stop: true` if the watch runs under /loop. Then run `bash <adversary skill dir>/scripts/adversary log --event stop` and report in a few lines: contract items met / gap, unresolved threads, failing checks.
