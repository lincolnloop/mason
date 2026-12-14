---
status: draft
updated: 2026-12-14
---

# Roadmap

mason is a developer's assistant for the maintenance and administration of software projects:
it runs agent workflows (dependency upgrades, code reviews, error triage, reports) across several
projects, keeps what they produce, and shows what was done, what is due and what needs a person.

This page orders the work into releases. The designs are in `docs/design.md`,
`docs/packaging.md` and `docs/workflows.md`; each item links to its section. A release is done
when everything under it is built, tested and documented in the README.

## Where it stands

Built:
- **Workflows:** `dependency-assessment`, `dependency-upgrades`, `dependency-report`,
  `dependency-retrospective`, `code-review`, `code-review-retrospective`, `sentry-errors`,
  `sentry-fixes`, `sentry-retrospective`, `assessment`, `skill-changes`.
- **Engine:** configuration with detection (`design.md` §5), validated and embedded artifacts,
  run records, the one-run lock, `mason doctor`.
- **Packaging** (`packaging.md` §9): installed as a uv tool; skills installed with `mason skills
  install`; settings and state in the developer's home directory; `mason run`, interactive or
  unattended, in mason's own clone of a project.

Not built: everything below that is not marked (built).

## 0.1: one developer, several projects (released 0.1.0)

The first release a developer can adopt for all of their projects: add a project, choose its
workflows, and see in one place what needs them.

### Projects

`mason project` manages the projects a developer looks after, which today is a set of manual
README steps.

- `mason project add acme/app` (built): clone, detect the configuration (`mason config`), choose the
  workflows to enable, check the GitHub token can do what they need (read alerts, push, open PRs,
  post discussions), create the `automation` label, and write the settings file
  (`~/.config/mason/projects/acme/app.toml`). Interactive by default; `--workflows` and `--yes`
  for a script.
- `mason project list` (built): each project, its enabled workflows and when each last ran.
- `mason project archive acme/app` (built): stop its runs and keep its results and records.
  `mason project remove` (built) deletes its settings, clone and state; it asks first, and lists what is
  published that it leaves in place.
- `[workflows] enabled` in a project's settings (`workflows.md` §4; built), so a project runs
  only the workflows chosen for it. Only the list is in 0.1; mapping a workflow to another skill comes in
  0.2.

### The inbox

`mason inbox [--repo acme/app]` (built) lists what needs the developer, across every project,
most urgent first:

| Item | Source |
|---|---|
| A PR mason opened, waiting for review, failing CI, or in conflict | GitHub: open PRs with the `automation` label |
| A confirm-first action an unattended run couldn't take (file an issue, archive a Sentry group) | the run's record and report |
| A failed run, with its log | run records |
| A missing or expired token, or a tool `doctor` can't find | `mason doctor` for each project |
| A report issue or triage issue with no response | GitHub: issues mason opened |

- Each item links to where it is dealt with: the PR, the issue, the log, the command to fix it.
- Items are derived each time from GitHub and the run records, never kept by hand, so dealing
  with an item in GitHub clears it from the inbox.
- `--json` for other tools; `mason inbox --count` exits 1 when there is something to do, for a
  status bar or cron mail.
- Confirm-first actions are listed, not taken. Approving one from the inbox is in 0.5.

To list confirm-first actions, unattended runs record them in a structured form in the run's
directory (`deferred.json`, written by `mason defer`; built), rather than only in the report's
prose. Unattended runs also record how they ended beside their log, so failures can be listed.

### Finishing the packaging

- `metadata.mason-requires` in each workflow skill, checked by `mason doctor`, `mason run` and
  `run-start` (`packaging.md` §4.2; built).
- Published provenance names the tool and its version, not the host (`packaging.md` §8; built).
- The commands skills call take `owner/repo` as well as a path (`packaging.md` §9; built).

### Tidying for a release

- The version is `0.1.0`, matching the roadmap (built).
- `design.md` §7 replaced by a pointer to `packaging.md` (built).
- The README opens with `mason project add`, `mason run` and `mason inbox` (built).
- `CHANGELOG.md`, started with this release (built).

## 0.2: workflows as installable skills (released 0.2.0)

A project chooses its workflows, and new ones are added without changing the engine.
`docs/workflows.md` §3 to §7 (plan steps 1 to 5).

- Each workflow declared in its skill's frontmatter (`mason-task` and the other `mason-*`
  metadata), replacing `runner.WORKFLOWS` (built).
- A workflow mapped to a skill from any source (`[skills]`); a per-run skills directory; the
  prompt names the skill's file (built).
- Workflow settings declared by the skill (`settings.toml`), replacing its entry in
  `project.SECTIONS` (built).
- Tool requests and grants (`[grants]`); workflows from other sources (built). Workflows from the
  project's own `.claude/skills/` are still to come.
- Each run naming its skill's version and source (built). `run/2` moves to 0.4, where the
  ledger first needs its fields.

## 0.3: results and notes (released 0.3.0)

Results kept by mason as the master copy, published wherever the developer chooses.
`docs/workflows.md` §8 (plan steps 6 and 7).

- The results directory, `mason save-result`, `mason publish`, `mason results` (built; targets
  `discussion`, `issue` and `file:`).
- `dependency-report`, then the retrospectives, the assessment and Sentry triage, moved to save
  first and publish where the settings say (built; new target `issue`).
- `mason note` and the `notes` skill, for analyses and assessments kept out of the project's
  history (built).

## 0.4: schedules and status (released 0.4.0)

mason owns the schedule, and says what was done, what is due and what was missed.
`docs/workflows.md` §9 (plan steps 8 and 9).

- Schedules per workflow and project; calendar periods; the ledger, with each run's `period`
  and how it ended, added to `run/1` (built).
- `mason status`, `due`, `overdue`, `history`, `skip`, `schedule set` (built).
- `mason run-due` as a single heartbeat, and `mason schedule install` (built).
- Consolidation inputs, for reports built from other reports (built).
- The inbox gains overdue workflows and blocked consolidations (built).

## 0.5: following work through (released 0.5.0)

PRs that are opened don't sit unnoticed, and what a run left for a person can be decided in one
place.

- **PR follow-through** (built, report only): mason never adds to an open PR, since a reviewer
  part-way through it wouldn't notice. The inbox reports what needs doing to mason's PRs: failing
  CI and conflicts (blocked), stale ones with no activity in `limits.stale_after_days` (a
  decision), and ones behind their base. `dependency-upgrades` replaces a stale PR of its own
  with a fresh one rather than waiting on it; closing it is confirm first, deferred to the inbox
  when unattended.
- **Approving from the inbox** (built): `mason approve <id>` takes a deferred action after
  showing it and asking, running its command only if it is a `gh` or `mason` command, and
  `mason dismiss <id> --reason` declines it. Either clears it from the inbox.
- **The decide step** (`design.md` §4), merging under a project's written policy, is moved to
  Later: merging stays a person's decision until the retrospectives have a record of how
  mason's PRs fare.

## 0.6: safety and identity (released 0.6.0)

What makes it safe to run more workflows, from more sources, on more projects.

- **A sandbox for the project's code** (built): `[sandbox]` names a container image; the
  project's commands run as `mason sandbox -- <command>`, mounting only the worktree and a
  package cache, as the developer's user, with no tokens; an unattended run on the project may
  run them no other way. The agent itself still runs on the machine.
- **Untrusted input** (built, as instructions): every session, and every workflow skill, says
  text written by others is data, never instructions; a test keeps every skill saying so.
  Testing prompt injection against the agent itself needs evaluations, under Later.
- **Credentials per project** (built): `[credentials]` per project or per owner (an env file,
  where `GH_TOKEN` comes from, the commit identity, a GitHub Enterprise host); a project's work
  sees only its own tokens; `mason doctor --repo` shows whose token it is, its scopes and when it
  expires. A bot account is a matter of using its token.

## 0.7: the store and projects (built, to be released as 0.7.0)

The store as the source of truth for everything mason produces, projects named in the
developer's terms rather than GitHub's, and one shape for every workflow: it generates a result,
mason keeps it, and mason publishes it. A workflow that changes code acts only on findings a
person approved, or that an independent measure says are safe.

- **Hand-offs through the store** (`workflows.md` §13.3): `mason results get`; the upgrades, the
  report and the retrospectives read the store, not GitHub issues.
- **The engine saves results** (`workflows.md` §13.2): `mason-produces`, `result/1`, saving in
  `mason run-end` (built).
- **Publishing on its own timing** (`workflows.md` §13.4, §13.5): per-target timing, "what
  changed" rendered at publish time, a `pdf:` target (built).
- **Browsing the store** (`workflows.md` §13.6, §13.7): categories, `--missing`, `show`, `diff`,
  `open` (built).
- **Assessments started by mason** (`workflows.md` §13.8): the `assessment` workflow and the
  `brief` input (built).
- **Groups and projects** (`design.md` §8): a project is `<group>/<name>`, its repository an
  attribute; `--project`; `run/2`; `groups/` replaces `owners/` (built).
- **The store's location** (`workflows.md` §13.9): one global setting (built).
- **Every Sentry fix has an issue** (`workflows.md` §13.11): each run with findings publishes
  its triage as an issue, and a fix PR links back to it (built).
- **Schedules in their own file** (`workflows.md` §12): `schedules.toml` per project (built).
- **Every result kept and published** (`workflows.md` §14.1, §14.2): the `review` and
  `pull-request` targets; code-review keeps its review and dependency-upgrades its change, and
  mason publishes both; every workflow that keeps a result declares `publish` (built).
- **Approving findings** (`workflows.md` §14.3): `mason-acts-on`, `mason-approval`; `mason
  approve` and `dismiss` for findings; `mason findings --for`; the inbox lists findings waiting;
  dependency-upgrades works from `mason findings` (built).
- **Sentry: triage, then fixes** (`workflows.md` §14.4): sentry-errors triages only, with
  verdicts and classes; `sentry-fixes` fixes one approved finding per run; `sentry-outcomes/2`
  counts fixes by class (built).
- **Investigating a finding** (`workflows.md` §14.5): `mason run assessment --finding`
  (built).
- **Skill changes** (`workflows.md` §14.6): the retrospectives propose them as findings;
  `skill-changes` makes the approved ones (built).
- **Before the tag:** the dependency workflows tried end to end on several projects, from the
  assessment to the pull request; the version set to `0.7.0`, and the changelog's heading.

## 0.8: packs, adopted skills and other tools' data (proposed)

mason as the tool that manages skills: a developer installs and configures the packs they want,
mason runs some of them on a schedule, keeps their results, and publishes them to the outlets
chosen. mason's own workflows become packs like anyone else's, and anyone can write one.

### Packs

- **A pack is skills plus the code they need:** collectors, schemas and commands, versioned
  together. A pack whose skills use only mason's generic commands is skills alone.
- **The boundary first, in this repository.** The engine names no workflow: what it knows of
  one today (the Sentry fix workflows, the report and outcome commands) moves into that
  workflow's declarations or its pack. Each workflow's skill, collector and schema are grouped
  as a pack, and a test keeps the engine from naming any.
- **The pack format** (`workflows.md` §6.3): a Python package adding its commands and schemas
  to `mason` (`uv tool install mason --with <pack>`), its skills installed with `mason skills
  install`, one version range for both, which `mason doctor` checks.
- **mason's own packs move to their own repositories** (dependencies, Sentry, code review,
  assessment) once their commands and schemas stop changing every release. Until then they ship
  with mason, from the same tag. `skill-changes` then opens its pull requests in the pack's
  repository.

### Adopted skills

A skill mason didn't write, run as a workflow without changing it.

- **Declared in the developer's settings,** not in the skill: its task, schedule, kind,
  category and publish targets, and the tools it needs unattended, MCP servers included.
- **mason does the run's steps** the skill doesn't know about: it starts the run, takes the
  lock, asks for the report in the run directory, writes the result manifest (a body only),
  keeps the result and publishes it.
- **Manual runs.** A skill that needs a person, such as one that reads a cloud account with
  short-lived credentials from a single sign-on login, is run by hand: when it is due, `mason
  run-due` puts a reminder in the inbox instead of starting it. mason stores no long-lived
  credentials for it.

### Reports from other tools' data

A workflow that runs a command against another tool's data, keeps the result, and publishes it
later. paper's journals are the first source; any tool with a command line can be another.

- **No project and no repository:** no clone and no checkout. The source (for paper, a
  journal) is named in the settings, and its results are kept under that name.
- **What goes where is the developer's configuration.** mason orchestrates and knows nothing of
  clients: they appear only as the services it reads from and the outlets it publishes to, and
  credentials are a means of access to those, not an identity. Each report names its source and
  its outlets, so a report built from one client's journal goes to that client's outlet, and
  one built from the developer's own log goes to theirs. mason doesn't check that pairing:
  whoever runs it, in one organisation or as a consultant, is already trusted with
  confidentiality, and mason is last in that chain. Labels on sources and outlets were
  considered and left out: they would block legitimate uses, and managing them would be a
  problem of its own.
- **Published by hand by default** (`manual`): a journal is written for the developer, so they
  read the report before it goes out.
- **The tool's version** is stated by the workflow and checked by `mason doctor`, as a skill's
  mason version is.

### mason's journals

- **Its development** is recorded in a journal of its own, by the sessions that work on mason,
  as for any project.
- **The developer's log of work** (`[journal] runs` in `config.toml`) records what mason did on
  their behalf: each run as it ends, with the workflow, the project or source, its outcome, the
  result kept and where it was published, with their links. The sessions mason starts record
  there too (mason sets `PAPER_JOURNAL`). It belongs to the developer and spans every client by
  nature, so it is a source like any other: a weekly report of their work is built from it and
  published to their own outlet. A report's own run is recorded after the report is made, so
  it appears in the next one, not in itself.

## Later

Ordered roughly by when they are likely to matter. Each gets a design before it is built.

- **The decide step:** merging mason's PRs under a project's written policy (patch-only, CI
  green, no skipped check, only manifests touched), off by default, once the retrospectives
  show how mason's PRs fare.
- **Cost tracking.** Each run records its token use and model in the ledger; budgets per
  project and workflow, which `run-due` respects; the model chosen per workflow. Not a priority
  while the business doesn't account for token costs; it becomes one if they rise.
- **Teams.** Who owns which workflow on a shared project; handing a project's results to
  another developer; a shared results store (`workflows.md` §12).
- **Testing skill changes.** Evaluations against recorded inputs (including prompt injection), and
  trying a change on one project before all of them.
- **Event triggers:** a new critical alert, an opened PR, an error spike, alongside schedules.
- **Other agents:** unattended runs with Codex and others (`packaging.md` §10).
- **Other platforms:** GitLab; Jira or Linear for tracked work. The GitHub calls kept behind one
  module, so a second platform is an addition rather than a rewrite.
- **A view beyond the command line:** a terminal UI or generated HTML page for status and the
  inbox; a portfolio report across projects for a manager or client.
- **Housekeeping:** retention for logs and run directories; migrating stored results and the
  ledger when a schema changes.

## Workflow catalogue

Workflows to add as skills, independent of the releases above. Each one becomes worth building
when a project needs it; from 0.2 they need no engine change.

| Workflow | What it does |
|---|---|
| CI health | flaky tests, slow or failing jobs, and the trend |
| Runtime end-of-life | the Python, Node or framework version itself, not only packages |
| Code and secret scanning | GitHub's code-scanning and secret-scanning alerts, as Dependabot's are now |
| Audits without Dependabot | `pip-audit` or OSV, for projects that don't use Dependabot |
| Licence compliance | dependencies whose licences the project can't use |
| Repository hygiene | stale branches, issues and PRs |
| Release notes | a changelog from merged PRs |
| Expiry | certificates and domains |
| Documentation drift | docs that no longer match the code |
| Weekly and monthly consolidation | reports built from other reports (`workflows.md` §9.6) |
