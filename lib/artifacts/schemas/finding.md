# `finding/2`

One thing a workflow found, and what should happen to it, with enough evidence for the person
deciding to act on it without re-investigating. A pass writes one for everything that needs
something done, whether or not it goes into a pull request.

```json
{
  "schema": "finding/2",
  "project": "example-org/example-app",
  "produced_by": {"skill": "code-review-retrospective", "automation_sha": "889bd9b0000000000000000000000000000000aa"},
  "id": "retro-2026-11-null-guards",
  "fingerprint": "skills/code-review/null-guards",
  "source": {"process": "code-review-retrospective", "refs": ["#412", "#418", "#431"]},
  "kind": "skill_change",
  "title": "The review flags null guards the type checker already enforces",
  "claim": "In three PRs, people dismissed a missing-guard finding on a value the types make non-null.",
  "severity": "suggestion",
  "evidence": [
    {"ref": "#412", "note": "dismissed: 'mypy covers this'", "status": "verified"},
    {"ref": "#431", "note": "dismissed as noise, same pattern", "status": "verified"}
  ],
  "tracked_by": null
}
```

| Field | Meaning |
|---|---|
| `id` | Unique within the project. A lowercase slug. |
| `fingerprint` | `area/slug`, stable across passes, so the same thing found in two passes is recognised as one. |
| `source.process`, `source.refs` | What found it, and what it cites: alerts, issues, pull requests. |
| `kind` | What happens next (below). |
| `title`, `claim` | One line, then the specific claim the evidence supports. |
| `severity` | `critical`, `important` or `suggestion`. |
| `evidence[]` | Each item has a `ref` (file, alert, URL), a `note`, and a `status` of `verified` (checked) or `inferred`. |
| `impact` | Optional. How often it happens: `events` and `users` over `period_days`, from Sentry. A fix PR's errors table and the triage issue are built from it. |
| `tracked_by` | Optional. The issue or pull request already tracking the work, or `null` once a search found none. A finding tracked elsewhere is not put in front of a person again, and is listed under its link when a PR leaves it out. |
| `<pack>` | Optional. What the finding is about, as the pack named says: `dependabot` holds the package (`mason schema dependabot-terms`). The pack checks it. |

## Kinds

mason's own kinds say how mason treats a finding:

- `code_fix` goes into a fix PR (for an error, once a person approves it).
- `data_fix` (bad data to correct) and `archive` (noise to archive or resolve where it was
  reported) need a person.
- `investigate` needs a person or its own PR: an unclear cause, a blocked upgrade.
- `external` is waiting on someone else, such as an upstream fix. It is not put in front of a
  person.
- `skill_change` is a change to a pack's skills, proposed by a retrospective and made by
  `skill-changes` once a person approves it.

A pack adds kinds its own workflows act on, written `<pack>.<kind>`: `dependabot.upgrade`, an
easy upgrade the next upgrade run applies, and `dependabot.major_upgrade`, which
`dependency-major-upgrades` makes once a person approves it. Its page says what each needs.

`finding/2` replaced `finding/1` in 0.9, when the dependency workflows became a pack: `mason
migrate` rewrites the store's (`docs/workflows.md` §7.6).

## An error from Sentry

A `code_fix` from `sentry-errors`, with the `impact` that ranks it. Its fingerprint starts with
the class of error (`missing-guard`), which the Sentry retrospective counts fixes by. `code_fix`
is the triage's "fixable" verdict: `sentry-fixes` fixes it once a person approves it.

```json
{
  "schema": "finding/2",
  "project": "example-org/example-app",
  "produced_by": {
    "skill": "sentry-errors",
    "automation_sha": "889bd9b0000000000000000000000000000000aa"
  },
  "id": "sentry-2026-11-example-1a2",
  "fingerprint": "missing-guard/shop/cancel-unknown-order-500",
  "source": {
    "process": "sentry-errors",
    "refs": [
      "EXAMPLE-1A2"
    ]
  },
  "kind": "code_fix",
  "title": "Cancelling an unknown order is a 500",
  "claim": "cancel_order uses Order.objects.get, so an unknown number raises DoesNotExist.",
  "severity": "important",
  "evidence": [
    {
      "ref": "EXAMPLE-1A2",
      "note": "DoesNotExist at shop/views.py:90 in cancel_order, 812 events from 97 users in 14 days, production only",
      "status": "verified"
    },
    {
      "ref": "shop/views.py:90",
      "note": "Order.objects.get(number=number), with no 404 for an unknown number",
      "status": "verified"
    }
  ],
  "impact": {
    "period_days": 14,
    "events": 812,
    "users": 97
  }
}
```
