# `run/1`

Who or what started a workflow run, where, and when, and how it ended. Every run writes one,
so every run is accountable. It is kept with the result the run saved, and what is published
says, in a line people read, which run made it:

- a run that opens a PR names itself at the end of the PR body;
- a run that stops because an earlier upgrade PR is still open says so in a comment on that PR,
  with the open alerts the PR doesn't cover, and keeps the record below, with `outcome`
  `stopped_pr_open`, in its run directory (`stopped.json`), where the retrospective reads it.
  The PR itself is not changed, so a reviewer part-way through it isn't surprised by new
  commits.

`mason run-start <project> <workflow>` writes it at the start of a run; `mason run-end` records
how it ended.

```json
{
  "schema": "run/1",
  "project": "example-org/example-app",
  "produced_by": {"skill": "dependency-upgrades", "automation_sha": "889bd9b0000000000000000000000000000000aa", "mason_version": "0.11.0", "skill_version": "3.0.0", "skill_source": "installed"},
  "id": "20261111-093000-dependency-upgrades",
  "trigger": "unattended",
  "started_by": "systemd timer dependency-upgrades.timer",
  "started_at": "2026-11-11T09:30:00Z",
  "outcome": "stopped_pr_open",
  "pr": 42,
  "alerts_not_covered": [651, 652]
}
```

| Field | Meaning |
|---|---|
| `id` | `<UTC stamp>-<workflow>`. Also names the run's directory and its branch. |
| `trigger` | `interactive` (a person in a session) or `unattended` (`MASON_UNATTENDED=1`). |
| `started_by` | `MASON_TRIGGER` if the launcher set it (`mason run --trigger`), otherwise the GitHub login of the person running it. |
| `host` | Optional, and only in the local record: the machine that ran it. It is left out of what is published, which names the tool (`produced_by`'s versions), not the machine. |
| `mason_project` | Optional, and only in the local record: the project's name in mason, `<group>/<name>`, when it isn't its repository's (`docs/design.md` §8). `project` is always the GitHub repository. It is left out of what is published, since how a developer groups their projects is their own. |
| `started_at` | When the run started, in UTC. |
| `outcome` | How the run ended, as `mason run-end` records it: `done`, `nothing_to_do` or `failed`; or `stopped_pr_open`, in the record a run that stopped for an open PR keeps. Records posted before 0.7 say what carried them: `pr_opened`, `issue_opened`, `review_posted`, `assessed` or `report_published`. Absent while the run is in progress. |
| `pr`, `alerts_not_covered` | Only for `stopped_pr_open`: the open PR the run stopped for, and the open alerts that PR doesn't account for (not in its change, and not cited by its findings). |

A run that finds nothing to do, or stops for another reason (another run holds the lock, the
open-PR limit is reached), publishes no record: there is no PR for it to go on. Its report says
why, and the alert history still shows how long alerts stay open.
