# `change/2`

What a workflow attaches to the PR it opens. It answers the questions a reader would otherwise
have to work out: what does merging this do, what does it touch, what was checked, and how will
we know it worked?

```json
{
  "schema": "change/2",
  "project": "example-org/example-app",
  "produced_by": {"skill": "sentry-fixes", "automation_sha": "889bd9b0000000000000000000000000000000aa"},
  "run": "20261111-093000-sentry-fixes",
  "findings": ["sentry-2026-11-example-1a2"],
  "branch": "sentry-fixes-20261111-093000",
  "head_sha": "5f3a2c1b9e8d7f6a5b4c3d2e1f0a9b8c7d6e5f4a",
  "summary": "Return 404 when cancelling an unknown order",
  "effect": "Cancelling an order that doesn't exist shows a not-found page instead of an error.",
  "blast_radius": ["shop/views.py cancel_order only; other order views are unchanged"],
  "verified": [
    {"check": "a test reproducing EXAMPLE-1A2 fails before and passes after", "result": "pass"},
    {"check": "make test", "result": "ci"}
  ],
  "not_verified": ["the event rate in production, until it deploys"],
  "success_signal": {
    "kind": "sentry.errors_quiet",
    "refs": ["EXAMPLE-1A2"],
    "check_after_days": 7,
    "description": "EXAMPLE-1A2 gets no new events once the fix is deployed"
  },
  "revert": "Revert the PR; it is one commit."
}
```

| Field | Meaning |
|---|---|
| `run` | The id of the run that opened the PR. Its `run/1` record is kept with the change. |
| `findings` | The ids of the findings this PR addresses. |
| `branch` | The PR's head branch. |
| `head_sha` | The commit the PR was opened at. If the merged head differs, someone changed the PR before merging it, which a retrospective counts. |
| `summary` | One line; also the PR title. |
| `effect` | What changes, for people and for agents, in a sentence or two. |
| `blast_radius` | What the change touches, including the things it deliberately doesn't change. |
| `verified[]` | Each check, with its `result`: `pass` (ran here and passed), `ci` (not run here; CI runs it on the PR, and whoever merges checks it) or `skipped` (didn't run anywhere; needs a `note` saying why). A `fail` is rejected: a change with a failing check isn't ready for a PR. |
| `not_verified` | What wasn't checked. `verified` and `not_verified` can't both be empty. |
| `success_signal` | How we will know it worked, checked `check_after_days` after the merge. |
| `revert` | How to undo it. |
| `<pack>` | Optional. The pack's part of the PR, under its name: `dependabot` holds the packages an upgrade moves and the alerts it closes (`mason schema dependabot-terms`). The pack checks it, and renders its tables in the PR's body. |

## `success_signal.kind`

`manual` is a person checking, as `description` says; `refs` holds anything useful. A pack adds
signals its retrospective checks, written `<pack>.<signal>`, whose `refs` must name what to
check:

| Kind | Checked by | `refs` |
|---|---|---|
| `dependabot.alerts_closed` | the Dependabot alerts are closed | alert numbers, as `dependabot#<N>` |
| `sentry.errors_quiet` | the Sentry issues get no new events after the fix is deployed, for `check_after_days`; the Sentry retrospective checks it | Sentry short ids |
| `manual` | a person, as described | anything useful |

A signal a machine can check is worth more than `manual`. Use `manual` only when nothing else
fits, and make `description` specific enough to judge.

`change/2` replaced `change/1` in 0.9, when the dependency workflows became a pack: `mason
migrate` rewrites the store's (`docs/workflows.md` §7.6).
