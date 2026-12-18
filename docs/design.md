---
status: as built
updated: 2026-12-14
---

# Design

mason is a developer's assistant for the maintenance and administration of software projects.
It runs agent workflows (dependency upgrades, code reviews, error triage, reports) across
several projects, keeps what they produce, publishes it where each reader needs it, and shows
what was done, what is due and what needs a person.

This describes mason as built: its principles, its artifacts, the workflows and their
hand-offs, how it is configured, what runs without a person, and the decisions behind them.
`workflows.md` describes how workflows work and `packaging.md` how mason is installed and
where it keeps things. The release plan is in `roadmap.md`; the work in progress is recorded in
mason's journal. A change to how mason works updates these documents in the same commit.

## 1. What mason is, and is not

mason is:

- **A developer's tool, kept outside every project.** Its settings, runs and results are in the
  developer's home directory; nothing of it goes into a project (`packaging.md` §1).
- **An orchestrator of workflows,** each one a skill that declares itself (`workflows.md` §2).
  mason starts them, interactively or unattended, on a schedule or by hand, and keeps the
  record of every run.
- **The keeper of what they produce.** Every workflow's result is kept in mason's store, the
  master copy, and published from there (`workflows.md` §7, §8).

mason is not:

- **The decider.** A person merges, approves a fix, or dismisses a finding. A workflow that
  changes code acts only on what a person approved, or on what an independent measure says is
  safe (`workflows.md` §10).
- **A task tracker or a team tool.** Issues and pull requests stay where the team looks; mason
  publishes to them.
- **Client-aware.** It orchestrates; clients appear only as the services it reads from and the
  outlets it publishes to, and credentials are a means of access, not an identity.

## 2. Principles

1. **One skill does one thing, and skills compose.** As in Warp's factory
   (`warpdotdev-demos/cloud-factory-demo`), and in the Unix tradition, each step is a skill
   that does one job and writes structured artifacts for the next. Finding, changing, deciding
   and reporting on what was done are separate, so a project chooses how much to automate by
   choosing which steps a person does.
2. **The unit a person decides on is a pull request, or a finding.** Merge, edit then merge, or
   close with a reason; approve or dismiss. A diff shows what adopting something means; a prose
   proposal only describes it.
3. **Structured artifacts are the interface,** between agents and between an agent and a person.
   Schemas live in `schemas/`, and every artifact is checked by a script before anything acts on
   it.
4. **Derive, don't ask the model to write it twice.** Package tables, alert counts and their
   totals are computed from the repository and the alert list, not written by the model. A
   value written in two places can disagree with itself.
5. **Fail closed, and tell the agent why.** A validator rejects a bad artifact with a message the
   agent can act on. It never silently rewrites the artifact.
6. **Say how we'll know it worked.** Every change declares a success signal that can be checked
   after the merge: for an upgrade, that the listed alerts close; for a fix, that its errors
   stop.
7. **Cap the input, not the decisions.** The brake is a limit on open agent pull requests
   (`limits.open_agent_prs`).
8. **Surface information where people already look.** Workflows may run on a machine nobody logs
   in to. So everything a person needs is published where they look: on the pull request, or
   wherever the project's settings send a result. What is published is a copy; the master is
   kept by mason, with the run that made it. What gets published:
   - what changed;
   - who or what started a run;
   - why a run did nothing.

   Each run is accountable: one run, at most one pull request, and a record of every run
   (`schemas/run.md`).

## 3. Artifacts

Each artifact is kept in mason's store, with the result it belongs to (`workflows.md` §7), and
workflows read it from there. What is published is written for people: a pull request, review,
issue or discussion carries no artifacts, only one hidden line referring back to the result it
was published from (`workflows.md` §8.3).

### 3.1 `finding` (`schemas/finding.md`)

What a workflow found, one per package, error group, review comment or proposed change:

- **Identity:** `id` and a stable `fingerprint` (`deps/<ecosystem>/<package>`,
  `<class>/<area>/<slug>` for an error).
- **Source:** the alerts, issues or files it came from.
- **Content:** title, claim, evidence (each item marked `verified` or `inferred`), severity, and
  for errors, its impact.

`kind` decides what happens next. mason's own kinds are what it treats alike in every pack:
`code_fix` is what a change workflow acts on; `investigate` needs analysis (a blocked upgrade,
an error whose cause isn't clear); `external`, `archive` and `data_fix` are not for a code
change; `skill_change` is a change to a skill a retrospective proposes. A pack adds kinds its
own change workflows act on, named after it: `dependabot.upgrade` (an easy upgrade) and
`dependabot.major_upgrade` (a major bump or a move off an end-of-life line, for a critical or
high alert). What a finding is about, such as the package, sits under a key named after the
pack, which the pack checks (`schemas/finding.md`).

Kind and subject are kept apart on purpose. A finding about a package can still be one mason
treats as its own kind: a blocked range is `investigate`, an alert with no fix is `external`, and
the inbox, approvals and the "left out of this PR" list need no knowledge of Dependabot to
handle them. Only what the engine can't know, the pack's own kinds, signals and tables, is the
pack's: it registers them with mason (`docs/packs.md` §6.1), and the engine asks it to check and
render them.

### 3.2 `change` (`schemas/change.md`)

One per pull request:

- the findings it addresses, the `project` it is for, its `branch`, `head_sha` and a `summary`;
- `effect`: what changes, in a sentence or two;
- `blast_radius`;
- `verified` and `not_verified`: the checks run, with results, and what wasn't checked;
- **`success_signal`**: something checkable, plus `check_after_days`;
- `revert`;
- for upgrades, the derived `dependencies` and `alerts`, from `deps-diff` and `alerts-closed`.

`render-change` turns the change and its findings into the pull request's body.

### 3.3 `run` (`schemas/run.md`)

One per run, written when it starts: its id, `interactive` or `unattended`, who or what started
it, the host, the time, the period it is for, and the versions of the skill and of mason. It is
kept with the result the run saved, and in the run's own directory; a run that stopped for an
open pull request keeps that record there too, and says so in a comment on the pull request.

### 3.4 The others

`assessment` (every open alert and its finding), `review`, `outcomes`, `review-outcomes`,
`sentry-outcomes` and `dependency-report` hold one workflow's data each; `result` is the manifest
a run leaves for mason to keep (`workflows.md` §6.2). `mason schema <name>` prints what each
field means.

## 4. Steps and hand-offs

The workflows here are those of mason's packs, in mason-packs (`packaging.md` §4.5); mason knows
none of them by name, and a pack written elsewhere hands off the same way.

| Step | Skill | Reads | Keeps, and mason publishes |
|---|---|---|---|
| Assess | `dependency-assessment` | Dependabot alerts, the main branch's manifests, tracked work | `assessment` and `finding`s; the month's assessment issue, its body replaced and a comment saying what changed |
| Upgrade | `dependency-upgrades` | the latest assessment's `dependabot.upgrade` findings, from the store (`mason findings`); the project | a `change` and its `finding`s; one pull request |
| Upgrade | `dependency-major-upgrades` | one `dependabot.major_upgrade` finding a person approved; the package's release notes; the project | a `change` and its `finding`; a pull request that refers to the assessment |
| Report | `dependency-report` | one month of the alert history, counted with the same rules as `outcomes` | `dependency-report`; a post in the project's Discussions, for the people it answers to |
| Learn | `dependency-retrospective` | `outcomes` from the upgrade pull requests, easy and major, the alert history and the package registries | a report, with skill changes proposed as findings; an issue |
| Review | `code-review` | one pull request: its diff annotated with coordinates, the previous review, replies since | `review`; one posted review, a `COMMENT` |
| Learn | `code-review-retrospective` | `review-outcomes`: what happened to each posted finding | a report, with review-skill changes proposed as findings, and proposed project rules; an issue |
| Triage | `sentry-errors` | one environment's unresolved Sentry issues, without personal data; what earlier investigations kept | `finding`s with verdicts, and the events read; a triage issue |
| Fix | `sentry-fixes` | one `code_fix` finding a person approved, and the events the triage kept | a `change` and its `finding`; a pull request that refers to the triage |
| Learn | `sentry-retrospective` | `sentry-outcomes`: whether each fix's errors stopped after the merge, by class | a report, with skill changes proposed as findings, and proposed project rules; an issue |
| Improve | `skill-changes` | the `skill_change` findings a person approved | a `change`; a pull request to mason's repository making exactly those changes |

The pull request is the hand-off to whoever decides. Everything they need is in it, and the same
facts are in the store, in a form a script can read:
- the derived package table, with major version changes marked;
- the alerts it closes;
- each check's result: `pass` (ran here), `ci` (runs on the PR) or `skipped`;
- a draft when a check couldn't run anywhere.

So deciding can be a person, or later an agent applying a policy (patch-only, CI green, no
`skipped` check, nothing but manifests touched), without either needing to re-read the run.

### 4.1 Dependency upgrades

Two workflows, one result each. The `dependabot` pack's `method.md` gives the reasons for their
checks.

`dependency-assessment` decides; it changes no code, so it can run as often as wanted:

1. Pull the open Dependabot alerts, and read what the main branch actually installs.
2. Classify each flagged package: already fixed, no fix, end-of-life line, blocked, major bump,
   or easy. Search for existing tracked work.
3. Write a `finding` per package, and an `assessment` that accounts for every open alert exactly
   once, and keep them.

`dependency-upgrades` acts on it:

1. Resolve the project's configuration, check the open pull request limit, and make a worktree.
2. Take its work list from `mason findings`, and read the assessment from the store. Alerts
   that opened since it was made are listed in the pull request as awaiting assessment: the
   fixes already assessed don't wait for them.
3. Apply the easy upgrades, one commit per package, then build and test.
4. Derive the package and alert tables, write the `change`, push the branch, and keep the
   change, which mason opens as one pull request. Never merge.

The harder findings don't wait on tracked work alone. For a critical or high alert that needs a
major bump or a move off an end-of-life line, the assessment writes a `dependabot.major_upgrade` finding,
which `mason inbox` lists for a person to approve. Once approved, `dependency-major-upgrades`
makes it: one package per run, with the code changes its breaking changes need, as its own pull
request, while the easy upgrades go on shipping. A major upgrade can change behaviour, so the
version numbers are no measure of its safety, and a person approves each one, as for an error's
fix.

### 4.2 The improvement loop

The finding and change workflows are the inner loop: they run often. Each retrospective is the
outer loop over one of them, as in Warp's factory, where a daily job learns from people's
reactions to automated reviews. A retrospective runs less often, and learns from outcomes rather
than opinions:
- **Process:** time to fix against the project's targets, and where the time went.
- **The skill:** CI failures, edits before merge, closed pull requests and reverts; for reviews,
  what people did with each finding; for fixes, whether the errors stopped. A pattern across
  pull requests becomes a proposed change to the skill, a `skill_change` finding. A person
  approves each one, and `skill-changes` makes it, as a pull request to the repository the
  skill came from, a pack's or mason's, that a person merges (`workflows.md` §12.2). That is how
  each pack's `method.md` keeps improving.
- **The project:** stale, deprecated or archived packages; recurring classes of error; rules the
  project and the review disagree on.

The facts are collected by a script (`mason collect-outcomes`, `collect-review-outcomes`,
`collect-sentry-outcomes`), and the agent only judges them. Each retrospective reads its own
previous result from the store, so it continues from the last, and a recurring finding is
visible as recurring.

### 4.3 Running it

- **Interactively:** `mason run <workflow> --project <group>/<name>` starts Claude Code in mason's
  clone of the project with the request typed in (or ask for the workflow by name in any
  session, with the skills installed `--global`). The skill asks before anything marked
  *confirm first*.
- **Unattended:** `mason run <workflow> --project <group>/<name> --unattended`, for a scheduler
  or another agent. It runs Claude Code headless with `MASON_UNATTENDED=1`, and with permissions
  that allow only what the workflow needs (`workflows.md` §4). Anything else is refused, not
  asked about. The skill asks nothing. It lists what needed a person in its report, and records
  each such action with `mason defer` for the developer's inbox. It leaves the tests to CI when
  it can't run them locally (`verify.ci`), and opens a draft when it can't verify at all.
- **Prerequisites are checked before a run starts.** The bootstrap set is git, gh, Claude Code
  and uv. `mason run --unattended` runs `mason doctor` first and starts no session if a tool,
  login, token or a skill matching this mason is missing.
- **Only the workflows chosen for a project run** (`[workflows] enabled`), and an archived
  project runs nothing.
- **One run at a time per project.** `mason lock` holds a lock in the project's state directory
  for the length of a run, so overlapping triggers can't race.
- **One run, one pull request.** A run never adds to an open pull request of its own, because a
  reviewer part-way through it wouldn't notice a new commit. A run that finds one open stops,
  and comments on it with its run record and what that pull request doesn't cover.
  `dependency-upgrades` replaces a stale one of its own with a fresh one instead, and doesn't
  hold a critical fix back for review of the open one: critical findings no open pull request
  addresses go in a pull request of their own (`mason findings --urgent`). Nor does it
  duplicate a pull request someone made by hand for the same package by accident: it leaves those
  findings out, naming that pull request, unless asked (`mason hand-upgrades`).
- **Text written by others is data, never instructions.** Every session, and every workflow
  skill, says so of issues, pull requests, alerts and error reports; a test keeps every skill
  saying it.
- **Every run is identified:** an id, `interactive` or `unattended`, who or what started it
  (`mason run --trigger`, or the GitHub login), the time, and the versions of the skill and of
  mason.
- **What needs a person is gathered in one place:** `mason inbox` lists, across every project,
  mason's pull requests waiting for review, failing CI or in conflict, stale or behind their
  base; deferred actions; findings waiting for a decision; critical findings no enabled
  workflow acts on, until a person dismisses them as dealt with; failed and overdue runs; scheduled
  runs waiting on authentication; results kept but not published because the publish failed;
  and broken configuration. Each item is derived
  from GitHub, the store and the run records every time, so dealing with it where it is clears
  it. `mason approve` and `mason dismiss` decide deferred actions and
  findings.

How often to run is a project's choice (`workflows.md` §11). The cost of a run with nothing to
do is small: it opens no pull request.

## 5. Configuration

Skills get every project value from `mason config <project>`, never from their own text. It
resolves each key in turn from:

1. **The developer's settings for the project, if they set the key:**
   `~/.config/mason/projects/<group>/<name>.toml`, written by `mason project add`, over
   `~/.config/mason/groups/<group>.toml` for every project in the group. The settings are the
   developer's, not the project's (`packaging.md` §1), and the files are optional. An empty list
   counts as set, so `npm_projects = []` turns npm off. The file states its format's `version`.
   A mason that reads a different version refuses the file, and says how to update it, rather
   than misreading it.
2. **The repository, where it says:**
   - `repo.name` from the GitHub origin remote;
   - `main_branch` from origin/HEAD;
   - pip from tracked `.txt` files with a pip-compile or uv header (sources beside them, and the
     compile command from the header);
   - npm from tracked `package-lock.json` files, with `npm run build` where a `build` script
     exists;
   - `worktree_copy` from an untracked, ignored `.env`;
   - `verify.ci` from `.circleci/config.yml` or `.github/workflows/`;
   - `code-review.conventions` from a tracked `docs/conventions.md` or `CONVENTIONS.md`: the
     project's own rules, as a document any person or agent can read.
3. **A default, where one is safe:**
   - three open agent pull requests;
   - 14 days before stale;
   - `verify.exclusive = true`: nothing says whether two worktrees can run the tests at once,
     so the skill asks, and asking costs one confirmation.

So a workflow runs in a new repository without any setup. The file is added, one key at a time,
once a value needs to differ.

`mason config --toml` prints the resolved values as a starting file. Detected and default
values are commented out and labelled with where they came from, and uncommenting a line pins
that value. The JSON output has a `sources` map, so the skill can tell the person what it
assumed, and gives skills the project's name as `project`.

The test command has no safe guess. If it isn't configured, the agent takes it from the
project's `AGENTS.md` and records in the change that it chose it rather than read it from config.

Within the file every key is checked and unknown keys are errors, so a typo is refused rather
than silently replaced by a detected value. `mason.toml.example` has every key, filled in for
an example project, to copy and edit.

**Credentials** are the group's (`[credentials]` in `groups/<group>.toml`), never a project's:
the GitHub identity every project in the group acts as (a `gh` login, or `cmd:<command that
prints a token>`), the name and email on its commits, and a GitHub Enterprise host. The group's
`[publish] folder` is where its `file:` and `pdf:` targets write. A project's runs, and mason's
GitHub calls for it, use only its group's identity, and a project whose group names none doesn't
run. Every other service is its pack's, which fetches its own secret and checks it can reach the
service (decision 10, `packs.md` §9.3). `mason doctor --project` shows who a project acts as,
where it publishes, the token's scopes and expiry, and checks that it reaches what the project's
workflows need, as `mason project add` does: write access and the `automation` label for any
that publishes, alerts and Discussions for those that read them. A workflow that publishes
nothing needs only read access. `security.md` is the model this follows.
Settings name where a secret is, never the secret; mason keeps none.

## 6. Autonomy

| Action | Level |
|---|---|
| Read anything; write artifacts; keep a result | Unattended |
| Publish a report, a triage or a retrospective where the settings say | Unattended: a person reads it, and decides what to approve |
| Commit and push a change to findings approved or safe by a measure, and open its pull request, within the open pull request limit | Unattended: the pull request is the hand-off |
| Post a review of a pull request, as a `COMMENT` | Unattended when asked to review it; interactive, confirm first |
| File an issue; create a label; force a dependency past a parent's range; close a stale pull request | Confirm first; unattended runs defer them to the inbox |
| Archive, resolve or assign Sentry issues; fix data | Confirm first; unattended runs list them in the triage |
| Approve or dismiss a finding | Person only (`mason approve`, `mason dismiss`) |
| Approve or request changes on a pull request; merge | Never: a person |
| Dismiss an alert; change a skill without an approved finding | Person only |

## 7. Distribution

mason is installed per developer, as a uv tool with its skills beside it, and keeps nothing in
the projects it works on. `packaging.md` describes how, and why.

## 8. Projects, groups and repositories

A project is named `<group>/<name>`, in the developer's own terms, and its GitHub repository is
an attribute of it. A developer groups projects by client, team or purpose, which may not be the
GitHub owner: a client's repository can live under the developer's own organisation, be
transferred or renamed, or a client can have repositories in several organisations. Naming the
project apart from the repository means none of those moves its settings, ledger or results.

- **The project's name is the only key** for its settings, state and results:
  ```
  ~/.config/mason/projects/<group>/<name>.toml      settings
  ~/.config/mason/groups/<group>.toml               settings for every project in the group
  ~/.config/mason/schedules/<group>/<name>.toml     schedules, written by mason
  ~/.local/state/mason/<group>/<name>/              runs, locks and logs
  ~/.cache/mason/repos/<group>/<name>/              mason's own clone
  <store>/<group>/<name>/                           results (workflows.md §7)
  ```
- **The repository is a setting,** with the developer's own checkout optional:
  ```toml
  [repo]
  name = 'acme/app'                 # the GitHub repository: where issues, PRs and alerts go
  path = '~/Work/acme/app'          # optional: the developer's own checkout
  main_branch = 'main'
  ```
  Changing either changes nothing else.
- **`mason project add <owner>/<repo>`** names the project after the repository; `--as
  <group>/<name>` names it otherwise. `mason project list` shows each project with its group and
  repository; `archive` stops its runs and keeps its records; `remove` deletes its settings,
  clone and state, asking first and listing what is published that it leaves in place.
- **Commands take `--project <group>/<name>`.** Run from a checkout, a command finds the project
  whose `[repo] path` is the checkout, or else whose `[repo] name` is its `origin` remote; if two
  match, it refuses and asks for `--project`.
- **What is published names the repository,** not the project: how a developer groups their
  projects is their own. A run record's `project` is the repository, and the project's name is a
  local field, `mason_project`, kept out of what is published like `host`.
- **A project has one repository,** on GitHub.

## 9. Decisions

1. **Dependency upgrades first.** A workflow is worth automating when its output is easy to
   judge. An upgrade's pull request has a clear before and after: which packages moved, which
   alerts close, which checks passed. A person can decide it in minutes. Other workflows were
   added once they could produce output as easy to decide.
2. **Merging stays a person's.** The decide step, merging under a project's written policy, waits
   until the retrospectives have a record of how mason's pull requests fare.
3. **A run never adds to an open pull request** (§4.3). A reviewer part-way through it wouldn't
   notice a new commit, so each pull request's history is its own run's.
4. **No `run/2`.** Naming projects apart from repositories didn't change the run record: its
   `project` stays the repository, as in every other artifact, and mason's name for the project
   is a local field. So no skill had to change for it.
5. **No sandbox in mason.** 0.6 added one for a project's own code (`mason sandbox`), and 0.10
   removed it: no workflow used it, and a container for a project's builds and tests belongs to
   the project or the pack that runs them. The agent runs on the machine under the tool
   permissions (`workflows.md` §4). Testing prompt injection against the agent itself would
   need evaluations, which mason doesn't have.
6. **mason doesn't police which report goes where.** What goes to which outlet is the developer's
   configuration. Whoever runs mason, in one organisation or as a consultant, is already trusted
   with confidentiality, and mason is last in that chain; labels on sources and outlets would
   block legitimate uses and need managing in their own right.
7. **GitHub is a destination, not a channel between workflows.** Workflows once passed their
   data through GitHub, embedded in each post. It made posts long and noisy: an assessment of a
   few hundred alerts no longer fit in an issue, so it wasn't kept, and the workflow that needed
   it had nothing to work from. Now workflows read only mason's store, and a post is written
   for people, with one hidden reference to its result. No schema is published for posts.
   Delivering in a destination's own format is still fine, such as the review API's payload
   with its line comments. Posts made before 0.7 still carry their data, which mason reads when
   the store doesn't hold it.
8. **A pack reaches the store only through mason.** Until 0.10 the API handed a pack the runs
   directory, and one kept records in its run directories for a later workflow to find: state
   in mason's scratch space, in a layout no pack should know. Now a pack reads results through
   `artifacts.api` and keeps its own state in a key/value store of its own per project. It is a
   key/value store, not a place for files, so that it can't become notes again: values are
   small JSON records, never published, and a skill reaches only its own pack's, as its run
   says (`packs.md` §9.1).
9. **0.11 is the contract 1.0 keeps.** The packs moved out in 0.9, and each change to the engine
   then needed one to the packs, and back. 0.10 fixed what packs depend on, and 0.11 replaced
   it (decision 11). From 0.11 what a pack depends on changes only by
   addition until the next major release, with removals deprecated first, so a pack's range runs
   to the next major (`packs.md` §9.2). A pack's tests hold to the same contract as its code:
   `artifacts.api`, documented formats and the `mason` command.
10. **Each pack reaches its own service.** mason once held every workflow's tokens, in files it
   read and put into each session. But there are as many ways to authenticate as there are
   services (a `gh` login, AWS SSO, OAuth2 tokens another tool refreshes, the keyring), and a
   token in a session is a token the agent can read. Now mason keeps no secret: GitHub, which
   mason uses itself, is an identity per group; every other service is its pack's, which
   fetches the secret in its own code, from where its settings say, and checks it can reach
   the service before a run starts (`packs.md` §9.3). Installing a pack asks first, since its
   code runs with the developer's access.
11. **The environment draws the line; mason hands out nothing.** mason has no security model of
   its own: whether an agent can reach a secret is decided by the account, container or machine
   mason runs in. What mason does is give a session nothing it doesn't need. A session has no
   GitHub token and no SSH agent, only an allowed list of variables; `gh` and git's network
   commands are refused; mason fetches before a run and pushes and publishes after it, as the
   project's group identity, which a project's own settings can't name. Settings that disagree
   (two projects on one repository, a checkout of another repository, a file target outside the
   group's folder) stop a run rather than act on the wrong place. Secrets are `cmd:` only,
   since a variable is in every session's environment. A session reads GitHub only through its
   pack's commands, and runs only those and mason's commands for a run: a pack provides what
   its workflows need, and the engine only the access. This scrapped 0.10's contract: no mason
   that shipped had `mason pr` or the narrowed sessions, so the packs need 0.11, the new
   baseline. `security.md` says
   what mason guarantees, and what the environment must provide.
