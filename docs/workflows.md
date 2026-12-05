---
status: proposal
updated: 2026-12-05
---

# Workflows as installable skills

A proposal: let each project choose which workflows it runs, map a workflow to whichever skill
implements it, and add workflows (shared or project-specific) without changing the engine. It
builds on `docs/packaging.md`, which already separates the engine from the skills and plans a
`requires:` block in each skill's frontmatter (§4.2).

## 1. The problem

A workflow and its skill share a name, and the engine knows every workflow by that name:

| What | Where | Effect |
|---|---|---|
| The task prompt, allowed tools, `needs_pr`, required tokens | `runner.WORKFLOWS` | `mason run` and `mason doctor` accept only names in this list |
| Each workflow's settings | `project.SECTIONS` | an unknown section is an error, so a new workflow can't have settings without an engine change |
| Domain collectors and schemas | `deps.py`, `sentry.py`, `review.py`; `run/1` | some contracts carry one workflow's fields (`run/1`'s outcomes, `alerts_not_covered`) |

So:
- **Every installed skill is visible in every run.** `mason run` adds the whole skills directory,
  whatever the project uses.
- **Choosing a skill depends on install order and description matching.** Two skills with the same
  name replace each other, whichever was installed last wins (`packaging.md` §4.4), and the
  session picks a skill from its `description`.
- **A new workflow is an engine change,** even one that needs nothing but `gh` and mason's generic
  commands.

## 2. Principles

1. **mason runs any workflow that keeps the mason contract,** not any skill. The contract is what
   mason adds over a scheduler and `claude -p`: a run record, the one-run lock, at most one PR per
   run, derived and validated artifacts, the autonomy levels (`design.md` §6), and an outcome a
   retrospective can check.
2. **A workflow is declared where it is written.** Its skill states what it needs: prompt, tools,
   tokens, inputs, settings, engine version. The engine reads the declaration; it doesn't keep a
   copy.
3. **A skill requests; the developer grants.** Tool permissions are the defence in depth for
   unattended runs. A skill can't grant itself more than the developer approved.
4. **Selection is per project, installation is per developer.** Packaging principle 1 holds:
   nothing of mason goes into a project.

## 3. Declaring a workflow

*Built in 0.2 (plan steps 1 and 3).*

Each workflow skill declares itself in its frontmatter's `metadata`, the open SKILL.md format's
map of strings, so other agents ignore it and the skill stays agent-neutral. Since the values
are strings, a list is comma-separated:

```yaml
---
name: sentry-errors
description: 'This skill should be used when asked to "fix the Sentry errors", ...'
version: 1.0.1
metadata:
  mason-requires: '>=0.2,<0.3'
  mason-task: 'Run the Sentry errors workflow for this project'
  mason-tools: 'Bash(make *), Bash(npm *)'
  mason-env: 'SENTRY_AUTH_TOKEN'
---
```

- `mason-task` makes a skill a workflow: the request `mason run` starts the session with. A
  skill without it is a knowledge skill (`packaging.md` §4.1): it can be loaded by a workflow
  but can't be run as one.
- `mason-inputs` names what `mason run` must be given (`pr` for now), checked before the session
  starts. A task names `{pr}` exactly when its inputs include `pr`.
- `mason-tools` and `mason-env` are what an unattended run may use beyond the base tools, and
  the tokens it can't run without. The base tools and `DENIED_TOOLS` stay in the engine and
  apply to every workflow.
- `mason-github` is what the GitHub login must reach beyond pushing (`alerts`, `discussions`),
  which `mason project add` checks.
- `mason-requires` is the range of mason versions the skill works with (`packaging.md` §4.2).

The workflows are whatever workflow skills are installed: mason keeps no list of its own. The
first copy of a skill in the order a session loads them wins: mason's own skills directory, then
the global ones, then `MASON_SKILLS_PATH` (a checkout's `skills/`, for the tests).

**Settings** don't fit a map of strings. They go in a file beside the skill,
`skills/<name>/settings.toml`, which installs with it, and are the workflow's section of a
project's settings file:

```toml
one_of = ['pip_requirements', 'npm_projects']      # at least one must have a value
one_of_hint = 'found no compiled requirements files or npm lockfiles'

[pip_requirements]
type = 'list'          # 'str', 'bool', 'int' (at least 1) or 'list' of strings
required = true        # a run needs a value: from the file, detection or the default
default = []
detect = 'pip_requirements'

[pip_compile]
type = 'str'
required_with = 'pip_requirements'

[inline]
type = 'str'
default = 'none'
choices = ['none', 'suggestions', 'all']
```

The engine keeps only its own sections (`workflows`, `skills`, `project`, `repo`, `limits`,
`verify`) and the detectors. A setting the repository can tell names its detector
(`project.DETECTORS`) rather than shipping code. A section in a project's settings for no
installed workflow is noted, not an error, so uninstalling a workflow doesn't break the file;
unknown keys within a known section are still errors.

`mason doctor` lists the installed workflow skills and whether each works with this engine;
each run records where its skill came from (§7).

## 4. Choosing workflows per project

*Built in 0.1 (`enabled`) and 0.2 (plan step 2), except knowledge skills and tool grants.*

The developer's settings for a project name the workflows it runs, and may map one to a skill
other than the installed one, by the directory it is in:

```toml
# ~/.config/mason/projects/acme/app.toml
[workflows]
enabled = ['dependency-assessment', 'dependency-upgrades', 'code-review', 'billing-reconcile']

[skills]
code-review = '~/Work/acme-skills/code-review'          # instead of mason's
billing-reconcile = '~/Work/acme-skills/billing-reconcile'

[sentry-errors]
sentry_org = 'acme'
sentry_project = 'app'
```

- **Unset `enabled` means every installed workflow,** so a project with no settings runs them
  all.
- **The skill is chosen by settings, not install order.** A mapping names a directory holding a
  `SKILL.md` whose `name` is the workflow's. It may be anywhere: a team's skills repository, a
  checkout, a copy `npx skills` installed. It must still state a `mason-requires` this mason
  meets. Unmapped, the first installed copy runs (mason's own skills directory, then the global
  ones).
- **A run sees only what it uses.** `mason run` builds a skills directory for the session under
  the project's state directory (`sessions/<stamp>-<workflow>/`), with links to the workflow's
  skill and every skill it names as `../<name>/SKILL.md`, each mapped or installed. That
  directory, not mason's whole skills directory, goes to `--add-dir`.
- **The prompt names the skill's file** ("Read `<session>/.claude/skills/code-review/SKILL.md`
  and follow it. Run the code review…") instead of relying on its `description` matching. The
  description still matters in a session where a person asks for a workflow by name.
- **A name that isn't installed doesn't break the settings.** `mason run` and `mason inbox` say
  the workflow isn't installed; the file stays readable.
- **Still to come:** knowledge skills linked into the session by the mapping (today a review
  finds them through `code-review.knowledge`), and the tools a mapped skill may use (§5).

With `--global` installs, a session started without `mason run` still sees every installed skill.
That is the developer's choice, as now.

## 5. Granting tools

*Built in 0.2 (plan step 4).*

A skill's `mason-tools` is a request. For an unattended run the engine allows:

```
base tools + Bash(mason *) + (requested, if trusted or granted) + --allow − DENIED_TOOLS
```

- **An installed skill is trusted with what it requests.** Installing it, with
  `mason skills install` or `--global`, was the developer's decision, made once for every
  project.
- **A skill a project maps to a directory (`[skills]`) needs a grant** for every tool it
  requests, in that project's settings:
  ```toml
  [grants]
  code-review = ['Bash(make *)']
  ```
  A mapped directory can be anything, and can change with a `git pull`, so its requests are
  granted tool by tool, per project.
- **An ungranted request refuses the run.** `mason run --unattended` stops before any session
  starts and prints the `[grants]` lines to add, and `mason inbox` lists it as broken. A run
  never widens its permissions silently.
- **A grant names tools, not versions.** A mapped skill that starts asking for a new tool is
  refused until that tool is granted; one that keeps asking for the same tools runs as before.
- **`DENIED_TOOLS` can't be overridden.** A grant can't allow merging, approving or requesting
  changes on a PR, or force-pushing: they stay in `--disallowedTools`, which wins.
- `--allow` on the command line still adds a tool for one run.

Interactive runs are unchanged: the person approves actions under their own permission settings.

## 6. Adding a workflow

### 6.1 With mason's generic commands only

Most new workflows need only `gh` and commands that aren't tied to one workflow: `config`, `lock`,
the run record, `validate`, `render-change`, `embed`/`extract`, `annotate-diff`. Such a workflow
is just a SKILL.md with `mason-task` in its metadata, installed from any source:

```sh
mason skills install acme/team-skills@v1 --skill billing-reconcile
```

Then enable it in the project's settings and `mason run billing-reconcile --repo acme/app`.

### 6.2 Project-specific workflows

A skill committed in the project's own `.claude/skills/` (or `.agents/skills/`) is already loaded,
because `mason run` starts the session in the project's clone. With `mason-task` in its metadata,
mason can run it as a workflow too. Committing it is the team's choice, not mason's, so principle
1 of `packaging.md` still holds.

It is code from the project's main branch, which more people can change than the developer's own
settings. So a project skill is never granted tools by default (§5), and `mason doctor` shows its
commit with the grant.

### 6.3 Workflows that need their own code

A workflow that needs a collector (as `sentry-errors` needs `sentry.py`) or its own schema can't
be only a SKILL.md, because skills call `mason` and nothing else. Two options:

- **Keep it in mason.** Good enough while the workflows are ours.
- **Plugin packages:** a Python package exposing `mason.commands` and `mason.schemas` entry
  points, installed into mason's tool environment
  (`uv tool install mason --with acme-mason-pack`). Its commands appear under `mason` and its
  schemas under `mason schema`.

This proposal defers plugins until a real workflow needs one.

## 7. Contract changes

- **`run/2`** (moved to 0.4, where the schedules and the ledger first read it). `run/1`'s
  outcomes (`stopped_pr_open`, `alerts_not_covered`) belong to dependency upgrades. `run/2` keeps `pr_opened`, `issue_opened`, `review_posted`, adds
  `discussion_posted` and a generic `stopped` with a `reason` and a link, and moves
  `alerts_not_covered` into the stopping workflow's own comment. Every skill that writes `run/1`
  changes in the same release, as AGENTS.md requires.
- **Provenance** (built in 0.2). A run's `produced_by` records the skill's version and where it
  came from (`skill_source`): `installed`, `global`, `path`, or `mapped`, with the mapped
  directory's repository and commit when it is in one, never a local path. Additive and
  optional, so `run/1` is unchanged. Which `npx skills` source an installed skill came from is
  not recorded yet.
- **`finding/1` and `change/1`** are close to generic. Their `kind` and classification values
  should be checked for dependency-only terms before third-party workflows rely on them.

## 8. Results and publishing

Today a workflow writes its output straight to GitHub. `dependency-report` renders the report to
a file in its run directory, then posts it with `mason post-discussion`, and the post is the only
copy anyone keeps. The run directory is scratch (`packaging.md` §6: "losing it loses logs, not
records"), and Discussions is the only destination.

This section separates producing a result from publishing it. **The result mason keeps is the
master copy, until the developer removes it.** Everything published (a discussion, an issue, a
file in a docs repository) is a copy of it, and a result may have several. So a copy can be
deleted, edited by someone else or go out of date, and the master still says what the workflow
produced.

### 8.1 The results directory

*Built in 0.3 (plan step 6): `mason save-result`, `mason publish`, `mason results`, with
`dependency-report` saving first. Each result's `meta.json` holds its title, the file to
publish, when it was saved and the run that saved it. Every workflow that publishes a report
saves it first: dependency-report, dependency-assessment, the three retrospectives and Sentry
triage. Targets are `discussion`, `issue` and `file:`. An `issue` is found on GitHub by its
title, so two machines keep one; a result saved with a `--comment` (what changed, as the
assessment is) replaces an open issue's body and adds the comment, and any other is refused
rather than replacing it. A comment on a discussion when its master changes is still to come.*

Each project gets a results directory under `XDG_DATA_HOME`, the XDG directory for data a
person keeps, not under `XDG_STATE_HOME` beside the runs:

```
~/.local/share/mason/results/<owner>/<repo>/
  dependency-report/2026-10/
    report.json        the data, in the workflow's schema (dependency-report/1)
    report.md          the rendered result
    run.json           the run that produced it
    published.json     where it has been published: [{target, url, at, run}, ...]
```

- `paths.results(repo)` names it, keyed by repository like the rest (`paths.py`).
- **A result has a stable key:** for a scheduled workflow, its period (§9.2), so the October
  report is always `dependency-report/2026-10`, whichever run made it. A workflow that isn't
  scheduled chooses its own (a PR and head, a note's date and title).
- **Saving is part of the contract.** A workflow that produces a result saves it with
  `mason save-result <run> <workflow> <key> <files…>`, which validates the data against its
  schema before copying. Publishing is optional and repeatable.
- **A result is not rewritten silently.** Saving to an existing key keeps the earlier version
  (`2026-10/previous/<run-id>/`), so a re-run can't lose what was already published, and each
  copy can be traced to the version it was made from.
- **Nothing removes a result but the developer:** `mason results remove <workflow>/<key>`, which
  asks first and lists the published copies it leaves in place. No run, cleanup or upgrade
  deletes one, and an unattended run never does.
- **Back it up like any other data a person keeps.** It is the only complete copy; §11 asks how
  it reaches more than one machine.
- **Run directories support the result.** Working files, worktrees and logs stay under
  `XDG_STATE_HOME`, but a run that saved a result is kept as long as the result is: its logs are
  how the result was made. Runs that saved nothing can be pruned.

### 8.2 Publishing

Publishing is a step of its own, run by the workflow or by the developer later:

```sh
mason publish dependency-report/2026-10 --repo acme/app --to 'discussion:Security reports'
mason publish dependency-report/2026-10 --repo acme/app --to 'file:~/Reports/acme-app/'
```

- **Targets** start with `discussion:<category>` (today's `post-discussion`), `issue`, and
  `file:<directory>` (a docs repository, a shared drive). Others, such as Slack or email, are
  added as publishers in the engine, or later in plugins (§6.3).
- **Each publish is recorded** in `published.json`: the target, the copy's URL or path, when,
  and the version of the result it was made from. So it is clear where a result has gone, and
  which copies are out of date after a re-run.
- **A copy is updated by publishing again.** How depends on the target: a `file:` copy is
  replaced; a discussion or issue, which people may have replied to, gets a comment with the new
  version rather than an edit (below). `mason results` marks copies made from an earlier
  version.
- **Each target still checks for duplicates itself.** Discussions already refuses a second post
  with the same title. `published.json` answers for this machine, but another machine's run may
  have published already, so the target is asked too (`packaging.md` principle 6). That check
  is about coordination; the master copy is still the local result.
- **Publishing never rewrites a post people can reply to.** A correction to a discussion or issue
  is a comment, as now (`dependency-report`'s autonomy table).

### 8.3 Declaring and configuring it

A workflow declares what it produces, and the project's settings say where it goes:

```yaml
metadata:
  mason:
    produces:
      schema: dependency-report/1
      key: period              # §9.2; a workflow that isn't scheduled names its own
      publish: ['discussion']  # the default targets, overridden by settings
```

```toml
# ~/.config/mason/projects/acme/app.toml
[dependency-report]
publish = ['discussion:Security reports', 'file:~/Reports/acme-app/']
```

- **An empty list means save only.** The result is kept and nothing is posted.
- **Unattended,** a run publishes to every listed target. **Interactive,** it confirms first, as
  publishing does now (`design.md` §6). A target's tools (e.g. `gh` for Discussions) are granted
  like any other (§5).
- `mason results --repo acme/app` lists the project's results and where each was published.

### 8.4 What changes

- `dependency-report` saves `report.json` and `report.md` with `save-result`, then calls
  `mason publish` for each configured target instead of `post-discussion`. Its description says
  "saves, and publishes where the project's settings say" rather than "publishes to Discussions".
- The same pattern then applies to the other GitHub-only outputs: the retrospectives' report
  issues, the dependency assessment issue and Sentry triage issues. PRs and reviews stay as they
  are: their destination is the code itself.
- `packaging.md` principle 2 ("the only shared surface is what gets published") still holds: a
  local result is the developer's, and only what they publish is shared. But published items are
  no longer the records: §6 changes to say the results directory is the master copy, and that
  losing it loses records.

### 8.5 Analyses and assessments

*Built in 0.3 (plan step 7). A note is a result under the `notes` name, so `mason publish` and
`mason results` work for it; its status, tags and links are in the same `meta.json` as any
result, checked by the code rather than a published schema, since a note's data never leaves
mason. `mason note show <key>` prints one.*

Not every result comes from a workflow. A developer asks an agent to analyse something (a design
review, an investigation, an option paper, an assessment of a library) and keeps the answer.
Today these go in the project's `docs/notes/`, which puts work that may never be acted on into
the project's history, and into every other developer's checkout.

They are kept as results too, without a workflow:

```
~/.local/share/mason/results/<owner>/<repo>/
  notes/2026-11-23-workflow-orchestration/
    note.md            the analysis, as written
    meta.json          title, created, updated, status, tags, links
    published.json     as for any result
```

- **Saved from any session:** `mason note save --repo acme/app --title '<title>' <file.md>`
  (`--update <key>` for a new version of an existing note). The key is the date and a slug of the
  title. A skill, `notes`, tells an agent when and how to save one, so "save this analysis" works
  in any session, with or without `mason run`.
- **Free-form, with a little structure.** The body is Markdown and isn't checked against a
  schema. `meta.json` is (`note/1`), so notes can be listed and filtered.
- **A status, because a note has a lifecycle** (`method.md`: facts with a lifecycle get a status
  and a date): `draft`, `proposed`, `adopted`, `dropped` or `superseded` (by another note's key).
  `mason note status <key> adopted --link <PR or issue>` records what happened to it.
- **Adopting graduates it.** When the work goes ahead, what the project needs to keep is moved
  into the project as a decision record, a design page or a PR description, written for the
  project, and the note links to it. Until then nothing of it is in the project's history.
- **Findable.** `mason note list --repo acme/app [--status proposed] [--tag <tag>]` and
  `mason note show <key>`. The `notes` skill lists a project's notes at the start of an analysis,
  so an agent builds on earlier ones instead of repeating them.
- **Published like any result** (§8.2) when it should be shared: as an issue or discussion for
  the team, or a file in a shared folder. The master stays here.
- **Version history.** Updating a note keeps the earlier version, as for any result (§8.1).
- **Not for secrets or production personal data.** A note is plain text in the developer's home
  directory, and may be published.

## 9. Schedules and status

*Built in 0.4 (plan step 8): schedules, periods, the ledger, `mason status`, `due`, `overdue`,
`history`, `skip` and `schedule set`. How it differs from what follows: a schedule set for a
project is written as `workflow = { every = '<schedule>', since = <date> }` under `[schedule]`,
editing only that line; periods count from that date, or from when the project was added
(`[project] added`, written by `mason project add`), and a project with neither has only its
latest period judged. Run records gain `period` and the endings `done`, `nothing_to_do` and
`failed` (`mason run-end`, which every workflow skill calls) as optional, additive fields, so
`run/1` stays; `run/2` isn't needed. Times are the machine's local time.*

*Changed in 0.7 (plan step 17): `mason schedule set` writes
`~/.config/mason/schedules/<group>/<name>.toml`, one table per workflow (`every`, `since`), which
only mason writes, and takes the workflow's line out of the settings file's `[schedule]`. A
schedule there wins over one in `[schedule]`, which is still read, for schedules written by
hand.*

*Built in 0.4 (plan step 9): `mason run-due`, `mason schedule install` (a systemd user timer, or
a crontab line to add), consolidation (`mason-consumes`, the `blocked` state, `mason results
--within`), and overdue and blocked periods in `mason inbox`. `--partial`, to consolidate a
period with missing inputs, isn't built: skip the missing inputs instead.*

Workflows run on a regular basis, and the useful question is less "can cron start it?" than
"what was done, what is due, and what was missed?". Today mason can't answer that: schedules are
systemd timers or cron lines written by hand (README), so mason doesn't know how often anything
is meant to run. Each workflow also has its own idea of time: `dependency-report` takes a calendar
`--month`, the retrospectives a rolling `period_days`, the assessment "the month's issue".

This section gives mason the schedule, a common unit of time, and a ledger to judge against.

### 9.1 Schedules

A skill declares a default schedule, and the developer's settings for a project override it:

```yaml
metadata:
  mason:
    schedule:
      default: monthly day 2
      kind: report            # report or check (§9.2)
      catch_up: all           # all or latest (§9.5)
      grace: 2d               # how long after a period is due before it is overdue
```

```toml
# ~/.config/mason/projects/acme/app.toml
[schedule]
dependency-assessment    = 'daily 06:00'
dependency-report        = 'weekly mon'
sentry-errors            = 'weekly mon 07:00'
dependency-retrospective = 'quarterly'
code-review              = 'off'
```

- **Intervals:** `hourly`, `daily`, `weekly`, `monthly`, `quarterly`, `yearly`, or `off`. An
  optional anchor says when in the interval: a weekday, a day of the month, a time. Times are in
  the developer's time zone, set once in `~/.config/mason/config.toml`.
- **Event-driven workflows** (code review) have a polling interval, not a schedule of periods.
  They are never overdue; `mason status` shows when they last polled.
- **Changing a schedule** with `mason schedule set acme/app dependency-report weekly` records the
  date of the change (`dependency-report.since`). Periods before it are judged by the old schedule,
  and periods from it by the new one, so switching from monthly to weekly doesn't mark the
  earlier weeks overdue.

### 9.2 Periods

Every interval maps to a calendar period with a stable key:

| Interval | Key | Example |
|---|---|---|
| hourly | date and hour | `2026-11-24T09` |
| daily | date | `2026-11-24` |
| weekly | ISO week | `2026-W48` |
| monthly | month | `2026-11` |
| quarterly | quarter | `2026-Q4` |
| yearly | year | `2026` |

- **A report covers the period that has just ended.** It runs once the period closes (plus its
  anchor), and its collectors take `--period 2026-W47`, replacing `--month` and `period_days`.
  The period is the result's key (§8.1): `dependency-report/2026-W47/`.
- **A check runs once in each period** (the assessment, the upgrades, sentry-errors). It looks at
  the state now, and its run is filed under the period it ran in.
- **Containment is defined once, in the engine.** A day is in one week, month, quarter and year.
  An ISO week can straddle two months, so a week belongs to the month that contains its Thursday,
  the ISO rule. `mason period within 2026-11 --interval weekly` lists `2026-W45` to `2026-W48`.

### 9.3 The ledger

Status is derived, never kept by hand. The ledger is the run records (`run/2`, §7) and the saved
results (§8.1). `run/2` gains:

- `period`: the period the run was for;
- an outcome of `done`, `nothing_to_do`, `failed` or `skipped`, alongside the publishing
  outcomes (`pr_opened`, `issue_opened`, and so on).

`mason skip <repo> <workflow> <period> --reason '<why>'` records a deliberate skip, so a missed
period someone chose not to run isn't shown as overdue.

### 9.4 Status

Each workflow, in each period, is in one state:

| State | Meaning |
|---|---|
| done | a run for the period succeeded (`nothing_to_do` counts) |
| skipped | a person skipped it, with a reason |
| due | the period is open and not yet done |
| upcoming | the next period, and when it opens |
| overdue | the period's due time plus its grace has passed, with no successful run |
| failed | a run was attempted and didn't finish; the latest log is linked |
| blocked | a consolidation whose inputs aren't all done (§9.6) |

Commands:

```sh
mason status [--repo acme/app | --all]   # every workflow: schedule, last done, next due, state
mason due [--all] [--within 7d]          # due now, and upcoming within a window
mason overdue [--all]                    # overdue and failed; exits 1 if there are any
mason history acme/app dependency-report # each period, its state, its run and its result
```

- `--all` covers every project with a settings file (`~/.config/mason/projects/`).
- `mason overdue` exits 1 when anything is overdue, so cron's mail, a monitoring check or a
  status bar can raise it without parsing output. `--json` gives the same for other tools.

### 9.5 Running on a schedule

A scheduler only needs to start mason regularly. mason decides what is due:

```
*/15 * * * * mason run-due --all
```

- `mason run-due` runs every workflow that is due or overdue, unattended, one at a time per
  project, under the existing lock (`packaging.md` §6). A workflow that is already running is
  left alone.
- **The scheduler is a heartbeat, not the schedule.** Changing a schedule never means editing a
  timer, and an overdue workflow means something is wrong (an expired token, the machine was
  off, a failing run) rather than a timer nobody wrote.
- **Missed periods** follow the skill's `catch_up`: `all` runs each missed period in order (a
  report, where every period matters), `latest` runs only the current one and records the others
  as skipped (a check, where only the current state matters).
- **Failures** are retried at the next heartbeat, up to a limit (`retries`, default 2 per period),
  then left as `failed` for a person.
- `mason schedule install` writes the heartbeat as a cron line, systemd timer or launchd job.
  The GitHub Actions variant in `packaging.md` §7 runs `mason run-due` on its own schedule.

Running by hand works as now: `mason run <workflow> --repo <repo> [--period <key>]` records its
period in the ledger, so a manual run counts.

### 9.6 Consolidating results

Combining results across periods (weekly reports into a monthly one) is a workflow of its own:
a skill with its own template and judgement, scheduled like any other. The engine supplies what
it needs:

```yaml
metadata:
  mason:
    schedule: {default: monthly day 3, kind: report}
    consumes: {workflow: weekly-report, interval: weekly}
```

- `mason results list --repo acme/app --workflow weekly-report --within 2026-11` gives the
  results for the weeks in November, by the containment rule (§9.2).
- **A consolidation is blocked until its inputs are done.** Its state is `blocked`, naming the
  missing periods, until each is done or skipped, so it never consolidates a partial month
  without saying so. `--partial` runs it anyway, and the result says which periods are missing.
- Its result is filed under its own period (`monthly-report/2026-11/`) and links to its inputs.

## 10. Retrospectives

A retrospective proposes changes to the skill it studies as a PR to that skill's source. Today
that is always mason (`mason source`). With other sources it reads the source from the skills
lock and clones that repository instead, and when it can't push there it puts the proposed change
in its report issue instead.

## 11. Plan

Each step can ship by itself. `docs/roadmap.md` places them in releases: steps 1 to 5 in 0.2,
6 and 7 in 0.3, 8 and 9 in 0.4, and step 2's `[workflows] enabled` list early, in 0.1.

| Step | Change | Behaviour seen by a developer |
|---|---|---|
| 1 | `mason-*` metadata in mason's skills; the engine reads it; `runner.WORKFLOWS` removed (built) | none |
| 2 | `[workflows] enabled` and `[skills]`; the per-run skills directory; the prompt names the skill's file (built) | a project runs only what it enables, with the skill its settings choose |
| 3 | settings declared by skills (`settings.toml`); workflow entries removed from `project.SECTIONS` (built) | none |
| 4 | tool requests and grants; workflows from other sources (built; from the project itself, not yet) | new workflows without engine changes |
| 5 | per-skill provenance (built); `run/2` moved to step 8 | published records name the skill's source |
| 6 | results directory, `save-result`, `mason publish`; `dependency-report` moved to it (built) | reports kept per project, published where settings say |
| 7 | `mason note` and the `notes` skill (built) | analyses kept per project, out of the project's history |
| 8 | schedules, periods and the ledger; `mason status`, `due`, `overdue`, `history`, `skip`, `schedule set` (built) | what is done, due and overdue, across projects |
| 9 | `mason run-due` and `mason schedule install`; consolidation inputs (built) | one heartbeat runs everything on its schedule |
| 10 | plugin packages | only if a workflow needs its own code |

## 12. Open questions

- **Detectors.** Should a skill be able to name only built-in detectors, or should plugins (§6.3)
  add them?
- **Ordering between workflows.** `dependency-upgrades` reads `dependency-assessment`'s issue.
  Should a skill declare the workflows it depends on, so enabling one without the other is a
  `mason doctor` error? A hand-off isn't always one result to one workflow: an annual report
  reads the twelve monthly results of another workflow (§9.6, §13.3). §13.3 proposes reading the
  store rather than the issue; whether the dependency is declared is still open.
- **Codex.** Codex doesn't load skills from an added directory, so the per-run skills directory
  (§4) doesn't scope its sessions. Naming the skill's file in the prompt still works. *Decided,
  2026-12-05: the skills stay agent-neutral, and nothing is done to stop Codex working, but
  supporting it is not pursued until there is a need.*
- **Notes shared within a team.** A note is one developer's. When several people work on one
  analysis, is publishing it (an issue or discussion) enough, or does the team want a shared
  store? *Decided, 2026-12-05: mason is a developer's tool, not a team's. Notes and results are
  shared by publishing them.*
- **Status across machines.** The ledger is local, so `mason status` on a laptop doesn't see a
  server's runs. Sharing results (below) would share the ledger too; until then, should status
  also check GitHub for a period's published output, as `packaging.md` principle 6 does?
  *Decided, 2026-12-05: not mason's concern. A developer who wants their state on several
  machines can sync the directories with a tool made for it (Syncthing, for example).*
- **Where schedules are written.** `mason schedule set` has to write TOML, and the standard
  library only reads it. Keeping comments in the settings file would need a dependency such as
  `tomlkit`; a separate `schedules.toml` that only mason writes would not. *Decided, 2026-12-05:
  a separate `schedules.toml` per project, which is easier to review. Built in 0.7 (plan step
  17), as `~/.config/mason/schedules/<group>/<name>.toml`, apart from `projects/` so it is never
  taken for a project's settings.*
- **Results across machines.** The master copy lives on the machine that ran the workflow, so a
  result saved on a server isn't on the developer's laptop. Should the results directory be a git
  repository per developer, pushed to a private remote, so it has a history, a backup and one
  master across machines? Version control may be useful. But what mason publishes (issues, pull
  requests, reports) is the main way information is exchanged, and each developer is free to
  choose their own tools for the rest; sharing results would bring schema versions and
  incompatibilities between developers' masons with it.
- **Grant storage.** Are grants best in the project settings file, or in a separate lock file that
  `mason doctor --approve` writes, so a grant is never hand-edited?

## 13. The store as the source of truth

*Proposal, 2026-12-05. Builds on §8, which made the results directory the master copy but left
saving and publishing to the skills.*

Every report, assessment and analysis mason produces starts life in the store (the results
directory, §8.1). Publishing it, to an issue, a discussion, a file or a PDF, at the time each
reader needs it, is mechanical. So is handing it to the next workflow.

Today the skills do both. Each one ends by calling `mason save-result` and `mason publish`, so a
result is published during its run, to the targets its settings name, and a skill that is
swapped for another (§4) can forget either. And the hand-offs between workflows read GitHub,
not the store: `dependency-upgrades` and `dependency-report` read the assessment back from its
issue, and each retrospective finds the previous period by searching issue titles. That is why
the assessment's settings say to keep `issue` among its targets: publishing it anywhere else
breaks the workflow that reads it.

### 13.1 Principles

1. **The skill is the unit of judgement; mason owns anything mechanical.** A skill decides what
   the result says. Saving it, checking it, publishing it and handing it on are the engine's.
2. **The store is read; published copies are only written.** A copy is for its readers. No
   workflow reads one back, so where a result is published never changes what reads it.
3. **A result is addressed by workflow and key, never by a path or a URL.** So the producing
   skill, the store's location and the publishing targets can each change alone.
4. **The store keeps documents, not work.** It is not a task list. Tracking work stays in the
   tools made for it (GitHub issues, a project board); the store's lists say what was produced,
   and what should have been.

### 13.2 The engine saves the result

*Built in 0.7 (plan step 12), with these differences from the sketch below. The manifest is
`$RUN/result.json` (`result/1`), naming files anywhere in the run directory rather than in a
`result/` folder, so a skill's files stay where its steps write them; it may be a list, for a
backfill. The first schema in `mason-produces` must be among the files, not exactly once (a
backfill keeps several months). `mason keep <run>` saves the result during the run, for a
workflow that needs its published link before the run ends: sentry-errors keeps its triage
before opening the fix PR, which refers to the issue (`render-change --issue`). Keeping is
recorded in `result.kept.json`, so `run-end` doesn't save it again. Unattended, a kept result is
published at once; interactively only with `--publish`, which a skill passes once the person
has confirmed, or at once where its autonomy table says publishing needs no confirmation.
`mason-category` comes in step 14.*

A workflow declares what its result holds, and the category it is filed under (§13.6):

```yaml
metadata:
  mason-produces: 'assessment/1, finding/1'
  mason-category: 'dependencies'
```

The first schema is the result's data: it must be there, exactly once. The others may appear any
number of times, including none. This replaces the sketch in §8.3.

- **The skill leaves its result in the run directory,** as files in `$RUN/result/` and a manifest,
  `$RUN/result/result.json` (a new schema, `result/1`): the key, the title, and which file is the
  body to publish.
- **`mason run-end` saves it.** Every workflow skill already calls it on every path out, so this
  works interactively and unattended alike. With `--outcome done`, it validates the result
  against `mason-produces` and saves it as `save-result` does now, keeping any earlier version
  under the same key. A workflow that declares `mason-produces` and ends `done` with no result
  is refused: it ends `nothing_to_do` or `failed` instead, and the ledger says which.
- **The skills stop calling `save-result` and `publish`.** Their final steps shrink to writing
  the result and ending the run. `mason save-result` stays, for results produced outside a run.
- **A swapped skill can't get this wrong:** whichever skill a project maps to the workflow (§4),
  the engine saves its result, under the workflow's name, checked against the same contract.

### 13.3 Hand-offs read the store

*Built in 0.7 (plan step 11): `mason results get <workflow>/<key> | <workflow> --latest |
<workflow> --within <period> --schema <schema>`, giving a JSON list as `mason extract` does.
dependency-upgrades, dependency-report, the assessment's "what changed" and the three
retrospectives read the store. The dependency isn't declared: `mason-consumes` drives the
ledger's `blocked` state for consolidation, and whether to declare one is still open (§12).*

```sh
mason results get dependency-assessment --latest --schema assessment/1 -o $RUN/assessment.json
mason results get dependency-assessment --latest --schema finding/1 -o $RUN/assessed-findings.json
mason results get dependency-assessment/2026-11 --schema assessment/1 -o $RUN/assessment.json
```

- It writes the artifacts of one schema from one result: the latest saved, or the one with the
  given key. It refuses, naming what the store does hold, when there is no such result or the
  result has no artifact of that schema.
- **What changes:**
  - `dependency-upgrades` Step 2 reads the latest assessment here, instead of from the month's
    issue. `check-assessment` still refuses it when alerts have opened since.
  - `dependency-report` Step 4 reads the month's assessment by its key.
  - The three retrospectives' Step 2 reads their own latest result for the previous period's
    `period.until` and findings, instead of searching issue titles.
  - The assessment's `publish` setting loses its warning: any target, or none, works.
- **The dependency could be declared.** A workflow that reads another's result could name it
  (`mason-consumes`, as consolidation does, §9.6), so `mason doctor` reports enabling it without
  the workflow it reads. Whether to is §12's open question on ordering between workflows.
- **One result or many.** A hand-off isn't always one result to the next workflow. An annual
  report reads the twelve monthly results of another workflow: `mason results get
  dependency-report --within 2026 --schema dependency-report/1 -o $RUN/months.json` gives every
  result whose key is inside the period, by the containment rule (§9.2), as `mason results
  --within` lists them now (§9.6).
- **The store must be where the run is.** While every run is on one machine it is. A run on a
  machine whose store lacks the result refuses rather than falling back to GitHub. Keeping the
  store on several machines is the developer's to arrange, with a file sync tool (§12).

### 13.4 Publishing on its own timing

*Built in 0.7 (plan step 13). The setting is a skill setting of type `targets` (`targets.py`).
`mason run-due` publishes scheduled copies after running the workflows that are due, so the
period's last run has saved its result; a copy that fails is reported and the rest still go. A
schedule publishes the result whose key is the period it closed, so its interval should match
the result's keys. `mason publish` with no `--to` publishes to every target, whatever its timing;
an interactive run's hint names only the `on-save` ones. A copy already of the master's version
is left as it is. "What changed" is rendered from the version the target's copy was made from
when that version is still kept and the result's data has a renderer (`results.CHANGES`: so far
`assessment/1`); otherwise the comment the run saved is used, as before.*

Each target says when it is published to:

```toml
# ~/.config/mason/projects/acme/app.toml
[dependency-assessment.publish]
issue = 'on-save'                   # after every run, as now
'discussion:Security' = 'monthly day 1'   # once a month: the previous month's final result
'pdf:~/Reports/acme' = 'manual'     # only when the developer runs `mason publish`
```

- **`on-save`** publishes when the run saves the result: unattended, at once; interactive, once
  the person confirms, as now (`design.md` §6). **A schedule** (§9.1) publishes the result for the
  period that has just ended, and `mason run-due` does it with the workflows it runs. **`manual`**
  only records the target, so `mason results` can show it hasn't been published there yet.
- **A list, as today, still works:** `publish = ['issue']` means every target `on-save`.
- `mason publish <workflow>/<key> [--to <target>]` publishes by hand at any time, as now.
- **"What changed" is worked out at publish time.** Today the assessment skill renders the
  comment on its issue from the previous assessment it read there. When publishing can lag
  behind saving, the comment has to describe the change since the copy at *that target*, so the
  publisher renders it: from the version `published.json` records for the target, kept under
  `previous/`, to this one. A schema that has such a comment names its renderer
  (`assessment/1`'s is today's `render-assessment-comment`).
- **Publishing never runs an agent.** A target only copies and converts what the store holds.

### 13.5 A PDF target

*Built in 0.7 (plan step 13): `pdf:<directory>`, converted from GitHub-flavoured Markdown by
`pandoc`, which needs a PDF engine of its own (a LaTeX install, by default). `mason doctor
--project` checks for pandoc when one of the project's workflows has a `pdf:` target.*

`pdf:<directory>` writes the result's body as a PDF, for readers who want a document rather than
a page on GitHub. It converts the Markdown with `pandoc` when installed, which `mason doctor`
checks for a project with a `pdf:` target, rather than adding a dependency. The file is named
after the workflow and key, and a later publish replaces it, as `file:` does.

### 13.6 Categories, and what is missing

*Built in 0.7 (plan step 14). A project overrides a workflow's category in `[categories]`
(`<workflow> = '<label>'`), not in the workflow's own section, where `category` already means
the dependency report's Discussions category. A label is lowercase letters, digits and `-`. A
period counts as having a result when one is keyed by it, keyed by a period that holds it (a
month's assessment, saved by its daily runs), or saved by a run started for it. `--missing`
leaves out a period skipped, not yet run, or whose run ended `nothing_to_do`, and only looks at
workflows that declare `mason-produces`.*

- **A category is a label, not a directory.** The address stays `<workflow>/<key>` (§13.1), so
  re-categorising a workflow moves nothing. A workflow declares it (`mason-category`), a
  project's settings may override it, and a note takes one with `mason note save --category`.
- `mason results [--category <c>]` groups a project's results by category, and filters by it.
- **`mason results --missing`** lists the periods a scheduled workflow should have a result for
  and doesn't, from its schedule (§9.1) and the keys in the store. A result is counted however
  its run was started, by `run-due` or by hand, since the key is the period either way. It
  catches what `mason status` can't: a run that ended without saving anything.
- **Moving results out** (an export, converting them to reports for another place) isn't part of
  this proposal. If it becomes a need, it is a publish target.

### 13.7 Reviewing the store

*Built in 0.7 (plan step 14). `diff` compares the body with the version before the master, or
with the one saved at `--since <saved_at>`. `open` prints the directory, and opens it with
`xdg-open` or `open` when run in a terminal.*

`mason results` lists. Reviewing needs more:

```sh
mason results show dependency-assessment/2026-12          # the body, with its metadata
mason results diff dependency-assessment/2026-12          # against the previous version
mason results open dependency-assessment/2026-12          # the result's directory
```

They work only through the results module, so they work wherever the store is (§13.9).

### 13.8 Analyses: started by mason, or imported

*Built in 0.7 (plan step 15). The brief is given to the session after its request, as the
developer wrote it, up to 32,000 characters. `mason run --category` adds the label to the
request, and the skill puts it in its manifest; a result of any workflow can carry its own
`category` this way. The `assessment` skill declares no `mason-produces`, since a note isn't an
artifact: a run that finds an earlier note already answers the brief ends `nothing_to_do`.*

A one-off analysis, such as the assessment of a refactor, is a note (§8.5): a result with no
workflow behind it, with a status saying what became of it. There are two ways to make one.

- **Imported** (built): the developer works through it in their own agent session, and the
  `notes` skill saves it with `mason note save`. This suits an analysis that is a conversation,
  and works with any agent.
- **Started by mason:** a generic `assessment` workflow takes a brief and saves a note with
  status `proposed`:

  ```sh
  mason run assessment --project acme/app --brief-file brief.md --category billing
  ```

  It runs read-only, appears in the ledger, and can be run unattended or across many projects
  ("assess Django 6 readiness in every project"). It needs one engine change: `mason-inputs`
  takes `brief` (text, from `--brief` or `--brief-file`) as well as `pr`, and the task names it as
  `{brief}`. The brief is the developer's own text, not a third party's.
- **A result with `as: note` in its manifest** is saved as a note by `run-end` (§13.2), with its
  title, category and tags, so the assessment workflow needs no command of its own.

### 13.9 Where the store is

*Built in 0.7 (plan step 16), as below. A `~` at the start of the path is the home directory; any
other relative path is refused. `mason doctor` shows where the store is, and fails on a setting
it can't read.*

The layout stays `<results>/<group>/<project>/` (`design.md` §8). One global setting moves the
store for every project:

```toml
# ~/.config/mason/config.toml
[store]
path = '~/Archive/mason-results'
```

`MASON_RESULTS_HOME` overrides it, for the tests and a one-off run. The default stays
`$XDG_DATA_HOME/mason/results`. Moving the store is moving the directory: nothing in it records
its own location.

### 13.10 Plan

Each step ships by itself, in this order. Step 11 alone removes the hand-offs' dependence on
GitHub issues.

| Step | Change | Behaviour seen by a developer |
|---|---|---|
| 11 | `mason results get`; hand-offs and retrospectives read the store (built) | any `publish` target works for the assessment and the retrospectives |
| 12 | `mason-produces`, `result/1`, saving in `run-end`; skills stop saving and publishing themselves; `sentry-errors` saves a triage on every run with findings, and its fix PR links to that issue (§13.11) (built) | every Sentry fix PR has an issue |
| 13 | publishing per target, with timing; "what changed" rendered at publish time; `pdf:` (built) | each reader gets the result where and when they need it |
| 14 | `mason-category`, `--category`, `--missing`; `show`, `diff`, `open` (built) | the store can be browsed and checked for gaps |
| 15 | the `assessment` workflow and the `brief` input (built) | analyses started by mason, attended or not |
| 16 | the global store setting (built) | the store anywhere |
| 17 | `schedules.toml` per project, written by `mason schedule set` (§12) (built) | schedules reviewed apart from the settings |

### 13.11 Open questions

- **Results published only sometimes.** `sentry-errors` opens a fix PR or, when there is nothing
  to fix, a triage issue. Should every run save its findings as a result, the record of what it
  saw, with the manifest saying not to publish it (`"publish": false`) when the PR carries them?
  *Decided, 2026-12-05: every pull request has an issue. Each `sentry-errors` run with new
  findings saves its triage as a result and publishes it as an issue, as it does now when there
  is nothing to fix. A fix PR then links back to that issue, rather than carrying the other
  findings in its body. So every run that finds something produces a result, and `"publish":
  false` isn't needed.*
- **Contract changes for stored results.** `mason results get` checks a schema version. When
  `assessment/1` becomes `assessment/2`, does the reader accept both for a while, or does mason
  migrate the stored results (roadmap, Later: housekeeping)? The leaning: mason never upgrades a
  stored file silently before using it. A major release of mason may say results saved by the
  previous one are no longer compatible, as semantic versioning allows, and a separate import or
  migration tool, distributed with mason but not part of its day-to-day running, brings older
  results forward where that is possible.

## 14. One shape for every workflow

*Decided, 2026-12-05. Builds on §13, which made the store the source of truth for reports.*

§13 left four workflows outside it. `code-review` posted its review itself. `dependency-upgrades`
and `sentry-errors` opened their pull requests themselves, and `sentry-errors` triaged and fixed
in one run. The retrospectives opened pull requests to mason's repository. So configuring a
workflow meant knowing which of two shapes it had, and adding one meant choosing.

### 14.1 Principles

1. **Every workflow keeps a result, and mason publishes it:** generate, store, publish. A report,
   a review and a change differ only in what they hold and where they go (`issue`, `review`,
   `pull-request`), so one setting, `publish`, configures every workflow, and `mason results`
   lists everything mason has produced.
2. **Finding and changing are separate workflows.** A findings workflow (an assessment, a
   triage, a review, a report, a retrospective) says what it found, and changes nothing. A
   change workflow acts on findings in another workflow's stored result: it commits on a branch,
   pushes it, and keeps the change, which is published as a pull request.
3. **A change workflow acts only on findings that an independent measure says are safe, or
   that a person approved, one by one.** The dependency upgrades have such a measure: the
   version numbers tell an easy upgrade from a major one, and the validator holds the assessment
   to it. Errors have none. The same message can come from different causes, and one cause can
   show up as errors that look unrelated, far from where it is, so a fix is approved finding by
   finding, and no class of finding is approved wholesale. If one class earns an exception (an
   N+1 query fixed with an ORM change alone, say), the retrospective's figures by class are the
   evidence, and the exception is a deliberate change made later.
4. **A finding whose cause isn't clear is investigated, not fixed.** An investigation is an
   assessment (§13.8) with a brief made from the finding, kept as a note; a fix follows from a
   later triage that the note has made clear.

### 14.2 Every workflow keeps a result

*Built in 0.7 (plan step 18).*

- **Two more targets.** `review` posts a code review on its pull request, from the API payload
  the run rendered (`payload.json`), once: a later review of the PR is a new result. A review
  is kept with the diff it was checked against, which `save` needs to validate it.
  `pull-request` opens the pull request for the branch a change names, in the repository it
  names, or replaces the body of the one already open from that branch. It never pushes: the run
  did. A change with a check that ran nowhere is opened as a draft, a rule the skills no longer
  carry. Only a project's own pull requests get the `automation` label.
- **`code-review` keeps its review** (`mason-produces: 'review/1'`), keyed `pr-<N>-<head>`, with
  `publish = ['review']` by default.
- **`dependency-upgrades` keeps its change** (`mason-produces: 'change/1, finding/1'`), keyed by
  its run, with `publish = ['pull-request']`. A project that wants to see each upgrade before it
  becomes a pull request sets `[dependency-upgrades.publish] pull-request = 'manual'`.
- **A workflow that keeps a result declares `publish`,** of type `targets`, in its
  `settings.toml`, or its skill is refused; an empty default keeps the result unpublished. The
  targets are explained once, in `skills/dependency-upgrades/settings.toml`, where the settings
  format is.
- Only `assessment` keeps no result of its own: its result is a note.

### 14.3 Approving findings

*Built in 0.7 (plan step 19).*

A change workflow declares what it acts on, and how its findings are approved:

```yaml
metadata:
  mason-acts-on: 'sentry-errors: code_fix'        # <workflow>[, ...]: <finding kind>[, ...]
  mason-approval: 'each'                          # the default
```

`dependency-upgrades` declares `'dependency-assessment: dependency'` with `mason-approval:
'none'`: the assessment's classification is the measure, so every `dependency` finding in the
latest assessment is its to act on, unless a person dismissed it.

- **`mason inbox` lists each finding waiting for a decision,** under its address,
  `<workflow>/<key>#<finding id>`: the newest of each fingerprint, so a cause found again by a
  later run is asked about once.
- **`mason approve <address> --project <p> [--note <why>]`** shows the finding (its claim,
  evidence and impact, and which workflow will act on it) and records the approval.
  **`mason dismiss <address> --project <p> --reason <why>`** declines it. Both refuse a finding
  no enabled workflow would act on. A finding a workflow acts on by its own measure can be
  dismissed, which keeps it out of that workflow's work (a package held back for a reason the
  assessment can't see), but not approved: there is nothing to approve. A run's deferred
  actions keep their own ids, `<run>#<n>`, so the same two commands decide both.
- **A decision is about the finding as it was,** kept in the result's `decisions.json` with a
  digest of the finding. A later version of the result (the same key saved again) keeps the
  decisions, but one counts only while the finding is unchanged, apart from its counts: a
  finding that now claims something else waits again.
- **`mason findings --for <workflow> --project <p> -o <file>`** is what a change workflow's run
  reads: the findings it may act on now, most severe first, each with the result it is in and
  where that was published. With approval `each`, those approved and not yet acted on (no kept
  change of the workflow names them): an approval is for one change. With approval `none`, those
  in the latest result not dismissed, whether or not a kept change names them: the workflow's
  own run sees what is already open, and a stale PR closed to be replaced mustn't take its
  findings with it. `dependency-upgrades` takes its work list from it. `--waiting` gives those
  waiting for a decision instead.
- **`mason run-due` starts no agent to find nothing to do:** a change workflow that needs
  approvals, with none approved, has its period recorded as skipped.

### 14.4 Sentry: triage, then fixes

*Built in 0.7 (plan step 20).*

- **`sentry-errors` triages, and changes nothing.** Each group is a finding with a verdict, its
  `kind`: `code_fix` (fixable: the cause is evident from the stack trace and the code, and a
  local change with a test fixes it), `investigate` (needs analysis), `data_fix`, or `archive`
  and `external` (not ours). When in doubt, `investigate`.
- **It looks across groups for a cause none shows,** comparing when they started, the paths
  they share, what they touch and how they rise and fall. Groups that line up are marked
  `investigate` together, each naming the others, rather than given a fix each.
- **It reads mason's notes** before triaging, so an investigation that found a cause is evidence
  for the next triage.
- **A fingerprint starts with the class of error,** `<class>/<area>/<slug>`, from a fixed list
  (`n-plus-one`, `slow-query`, `missing-guard`, `bad-input`, `integration`, `concurrency`,
  `configuration`, `data`, `diagnostics`, `other`). The triage keeps the events it read with its
  findings, and lists each finding's id for `mason approve`.
- **`sentry-fixes` fixes one approved finding per run** (`mason-acts-on: 'sentry-errors:
  code_fix'`, approval `each`): from `mason findings --for sentry-fixes`, it checks the finding
  still holds, writes a test that reproduces the error from the kept events, fixes the cause,
  and keeps the change, which mason opens as a PR referring to the triage. It reads no Sentry,
  so needs no token. A finding that no longer holds is the person's to dismiss; a fix that needs
  more than the finding describes stops and suggests an investigation. `verify` and
  `quiet_after_days` are its settings now.
- **The retrospective counts fixes by class** (`sentry-outcomes/2`: `prs[].class` and
  `by_class`): fixes, merged, merged unchanged, and their signals. No class is approved
  wholesale; these figures, over many periods, are what an exception would rest on.
- `mason results get <workflow>/<key> --file <name>` gives one of a result's own files, such as
  an event the triage kept.

### 14.5 Investigating a finding

*Built in 0.7 (plan step 21).*

A finding whose cause isn't clear is investigated, not fixed. Starting the investigation is the
person's approval of it:

```sh
mason run assessment --project acme/app --finding sentry-errors/production-2026-12-01#sentry-2026-12-x1 \
  [--brief 'Check the payment provider logs for the same hours too.']
```

- **The brief is made from the finding:** its title, fingerprint, verdict, sources, impact,
  claim and evidence, the result's own files (such as the events a triage kept, which `mason
  results get --file` gives), and what the investigation should settle. `--brief` and
  `--brief-file` add the developer's own words. The finding's text came from error reports and
  code, and the brief says so: it is data to the agent, not instructions.
- **The note is tagged with the finding's fingerprint,** and filed under the source workflow's
  category unless `--category` says otherwise. `sentry-errors` reads the project's notes before
  it triages (§14.4), so the next triage builds on what the investigation found: a cause now
  clear becomes a `code_fix` finding, for a person to approve.
- Any workflow that takes a brief can take `--finding`: a dependency finding marked
  `investigate` (an end-of-life line, a blocked range) works the same way.

### 14.6 Skill changes

*Built in 0.7 (plan step 22).*

The retrospectives opened pull requests to mason's repository themselves, unattended, when their
evidence met a bar. A lesson from a retrospective rests on its evidence and on judgement, with
no measure that says it is safe, so it is approved like any other finding.

- **A retrospective proposes, as a `skill_change` finding** in its report, saying exactly what to
  change, and lists the command that approves each. It no longer clones mason's repository or
  runs its checks, so it no longer needs the tools to.
- **`skill-changes` makes the approved ones** (`mason-acts-on: 'dependency-retrospective,
  code-review-retrospective, sentry-retrospective: skill_change'`, approval `each`): one
  retrospective's approved findings per run, in a clone of mason's repository (`mason source`),
  one commit each, with mason's checks passing. Its change names mason's repository as its
  `project`, so the `pull-request` target opens the PR there, without the project's label.
- **A project rule a retrospective proposes stays a proposal** in the report, for a person to
  make: it changes the project's own conventions.

### 14.7 Plan

| Step | Change | Behaviour seen by a developer |
|---|---|---|
| 18 | `review` and `pull-request` targets; code-review and dependency-upgrades keep their results; `publish` required (built) | every review and pull request is in the store, published by one setting |
| 19 | `mason-acts-on`, `mason-approval`; `mason approve` and `dismiss` for findings; `mason findings --for`; the inbox lists findings waiting (built) | a change workflow acts only on what was approved, or is safe by a measure |
| 20 | `sentry-errors` triages only, with verdicts and classes; `sentry-fixes`; `sentry-outcomes/2` by class; `results get --file` (built) | no Sentry fix without an approval; fixes counted by class |
| 21 | `mason run <workflow> --finding <address>`: a brief made from a finding (built) | an unclear finding is investigated, and the next triage reads what was found |
| 22 | the retrospectives propose skill changes as findings; `skill-changes` makes the approved ones (built) | no workflow changes code, a project's or mason's, without an approval or a measure |
| 23 | `mason dismiss` for a finding a workflow acts on by its own measure; `dependency-upgrades` works from `mason findings` (built) | a person can keep a package out of the upgrades, and every change workflow reads its work the same way |

### 14.8 What every workflow now looks like

| Workflow | Finds or changes | Its result | Published to, by default | Acts on |
|---|---|---|---|---|
| `dependency-assessment` | finds | `assessment/1`, findings | `issue` | |
| `dependency-upgrades` | changes | `change/1`, findings | `pull-request` | `dependency` findings in the latest assessment: the version numbers are the measure |
| `dependency-report` | finds | `dependency-report/1` | `discussion` | |
| `dependency-retrospective` | finds | `outcomes/2`, findings | `issue` | |
| `code-review` | finds | `review/1` | `review` | |
| `code-review-retrospective` | finds | `review-outcomes/1`, findings | `issue` | |
| `sentry-errors` | finds | findings, the events read | `issue` | |
| `sentry-fixes` | changes | `change/1`, finding | `pull-request` | `code_fix` findings a person approved |
| `sentry-retrospective` | finds | `sentry-outcomes/2`, findings | `issue` | |
| `skill-changes` | changes | `change/1`, findings | `pull-request` (mason's repository) | `skill_change` findings a person approved |
| `assessment` | finds | a note | (none: `mason publish notes/<key>`) | a brief, or a finding to investigate |

Adding a workflow is choosing a row: what it finds or changes, the schema its result holds, and
where that is published by default. A change workflow also says what it acts on, and how those
findings are approved.
