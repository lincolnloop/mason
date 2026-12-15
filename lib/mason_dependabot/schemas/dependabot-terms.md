# The dependabot pack's terms

What the dependabot pack adds to mason's `finding/2` and `change/2` (`mason schema finding`,
`mason schema change`): a key named `dependabot` on each, its kinds and its signal. The pack
checks them, so `mason validate` knows them only with the pack installed.

## In a finding

`dependabot` is the package a finding is about. `dependency-assessment` writes one finding per
package:

```json
{
  "schema": "finding/2",
  "project": "example-org/example-app",
  "produced_by": {"skill": "dependency-assessment", "automation_sha": "889bd9b0000000000000000000000000000000aa"},
  "id": "dependabot-2026-11-urllib3",
  "fingerprint": "deps/pip/urllib3",
  "source": {"process": "dependency-assessment", "refs": ["dependabot#640"]},
  "kind": "dependabot.upgrade",
  "title": "urllib3 2.7.0 has a fixed vulnerability",
  "claim": "urllib3 2.8.0 fixes the advisory, and no other package pins it below that.",
  "severity": "important",
  "evidence": [
    {"ref": "requirements/base.txt", "note": "urllib3==2.7.0, via requests", "status": "verified"},
    {"ref": "dependabot#640", "note": "first patched version 2.8.0", "status": "verified"}
  ],
  "dependabot": {
    "ecosystem": "pip",
    "package": "urllib3",
    "installed": "2.7.0",
    "fixed": "2.8.0",
    "manifests": ["requirements/base.txt", "requirements/dev.txt"],
    "classification": "easy"
  }
}
```

| Field | Meaning |
|---|---|
| `ecosystem` | `pip` or `npm`. |
| `package` | Its name, as the manifests spell it. |
| `installed`, `fixed` | The version on the main branch, and the one that fixes every alert the finding covers, or `null` when there is none. |
| `manifests` | Every manifest that installs it. |
| `classification` | What the assessment made of it, in the order it checks: `already_fixed`, `no_fix`, `eol`, `blocked`, `major`, `easy`. |

An end-of-life release line with no critical or high alert is an `investigate` finding, with
the package under `dependabot` all the same:

```json
{
  "schema": "finding/2",
  "project": "example-org/example-app",
  "produced_by": {"skill": "dependency-assessment", "automation_sha": "889bd9b0000000000000000000000000000000aa"},
  "id": "dependabot-2026-11-django",
  "fingerprint": "deps/pip/django",
  "source": {"process": "dependency-assessment", "refs": ["dependabot#212", "dependabot#215"]},
  "kind": "investigate",
  "title": "Django 5.1 is end-of-life; its advisories have no 5.1 fix",
  "claim": "Neither advisory lists a range covering 5.1.x, so no point release will close them.",
  "severity": "important",
  "evidence": [
    {"ref": "requirements/base.txt", "note": "django==5.1.14 pinned in base.in", "status": "verified"}
  ],
  "tracked_by": "https://github.com/example-org/example-app/issues/120",
  "dependabot": {
    "ecosystem": "pip",
    "package": "django",
    "installed": "5.1.14",
    "fixed": null,
    "manifests": ["requirements/base.txt"],
    "classification": "eol"
  }
}
```

The pack enforces what a classification means:

- `no_fix` has `fixed: null`.
- `easy`, `major` and `blocked` name the fixed version.
- `eol` and `major` must have the finding's `tracked_by`: a link to existing tracked work, or
  `null` once you've searched and found none. Without it, a stalled upgrade gets re-described
  as new work.

And which kind each takes:

| Classification | `kind` |
|---|---|
| `easy` | `dependabot.upgrade`, which the next `dependency-upgrades` run applies. Only an easy package can be. |
| `eol`, `major`, with a critical or high alert | `dependabot.major_upgrade`, which `dependency-major-upgrades` makes once a person approves it. `fixed` names the version to move to. |
| `eol`, `major` otherwise, `blocked` | `investigate` |
| `no_fix` | `external` |
| `already_fixed` | no finding |

## In a change

`dependabot` is what an upgrade PR moves and closes, under `dependencies`, `alerts` and
`unassessed`, each optional, and the signal is `dependabot.alerts_closed`: the alerts it names,
as `dependabot#<N>`, close once the PR merges.

### Derived fields: `dependencies` and `alerts`

These are **never written by hand**. A dependency upgrade produces them from the
repository and the alert list:

```sh
mason deps-diff --repo . --base origin/main --pip 'requirements/*.txt' --npm '**/package-lock.json' > deps.json
mason alerts-closed --repo . --base origin/main --alerts alerts.json --pip … --npm … > alerts-closed.json
```

- `deps-diff` reads every compiled requirements file and npm lockfile at both revisions. It
  lists every package whose version moved, transitive ones included, in one row per version
  change, with every manifest it changed in.
- `alerts-closed` decides each open alert from the versions installed before and after:
  - `closed`: vulnerable before, not after;
  - `already_fixed`: not vulnerable before, so this change can't take the credit;
  - `undecided`: a version or range it can't order, to check by hand.

  One vulnerable nested npm copy keeps an alert open.

The pack builds the PR's package and alert tables from these fields. It marks major bumps
itself. `unassessed` lists the alerts that opened after the assessment the change was made
from (`mason check-assessment --unassessed`), as awaiting assessment, so the fixes already
assessed go out without waiting for them.

```json
{
  "schema": "change/2",
  "project": "example-org/example-app",
  "produced_by": {"skill": "dependency-upgrades", "automation_sha": "889bd9b0000000000000000000000000000000aa"},
  "run": "20261111-093000-dependency-upgrades",
  "findings": ["dependabot-2026-11-urllib3"],
  "branch": "dependency-upgrades-20261111-093000",
  "head_sha": "5f3a2c1b9e8d7f6a5b4c3d2e1f0a9b8c7d6e5f4a",
  "summary": "Security upgrades: easy Dependabot fixes (November 2026)",
  "effect": "Closes 2 of the 8 open alerts by moving urllib3, and the certifi it brings, to patched versions.",
  "blast_radius": ["requirements/base.txt and requirements/dev.txt only"],
  "verified": [{"check": "make test", "result": "pass"}],
  "not_verified": [],
  "success_signal": {
    "kind": "dependabot.alerts_closed",
    "refs": ["dependabot#640", "dependabot#641"],
    "check_after_days": 1,
    "description": "The listed alerts are closed by Dependabot once the PR merges"
  },
  "revert": "Revert the PR; each package is its own commit.",
  "dependabot": {
  "dependencies": [
    {"ecosystem": "pip", "package": "urllib3", "before": "2.7.0", "after": "2.8.0", "manifests": ["requirements/base.txt", "requirements/dev.txt"], "direct": true, "via": [], "copy": null},
    {"ecosystem": "pip", "package": "certifi", "before": "2025.1.31", "after": "2026.10.18", "manifests": ["requirements/base.txt", "requirements/dev.txt"], "direct": false, "via": ["requests"], "copy": null}
  ],
  "alerts": {
    "open_before": {"critical": 2, "high": 4, "medium": 2, "low": 0},
    "closed": [
      {"number": 640, "package": "urllib3", "severity": "high"},
      {"number": 641, "package": "certifi", "severity": "critical"}
    ],
    "already_fixed": [],
    "undecided": []
  },
  "unassessed": [{"number": 652, "package": "pillow", "severity": "medium"}]
  }
}
```

