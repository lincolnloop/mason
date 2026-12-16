---
status: as built
updated: 2026-12-14
---

# Workflows

How mason's workflows work, as built: what a workflow is, how it declares itself, how a project
chooses and runs it, where its result is kept and published, how a change workflow knows what it
may act on, and how schedules say what is due. `design.md` describes mason as a whole and
`packaging.md` how it is installed. What is planned is in `roadmap.md`; the work in progress is
recorded in mason's journal. A change to how workflows work updates this document in the same
commit.

## 1. What a workflow is

A workflow is a skill that declares itself to mason (§2). Every workflow has the same shape:

1. **It generates a result, mason keeps it, and mason publishes it.** A report, a review and a
   change differ only in what they hold and where they go (`issue`, `review`, `pull-request`),
   so one setting, `publish`, configures every workflow, and `mason results` lists everything
   mason has produced.
2. **Finding and changing are separate workflows.** A findings workflow (an assessment, a
   triage, a review, a report, a retrospective) says what it found and changes nothing. A change
   workflow acts on findings in another workflow's stored result: it commits on a branch, pushes
   it, and keeps the change, which mason publishes as a pull request.
3. **A change workflow acts only on findings that an independent measure says are safe, or that
   a person approved, one by one** (§10). The dependency upgrades have such a measure: the
   version numbers tell an easy upgrade from a major one, and the validator holds the assessment
   to it. Errors have none: the same message can come from different causes, and one cause can
   show up as errors that look unrelated, far from where it is. So a fix is approved finding by
   finding, and no class of finding is approved wholesale.
4. **A finding whose cause isn't clear is investigated, not fixed** (§9.3). An investigation is
   an assessment with a brief made from the finding, kept as a note; a fix follows from a later
   triage that the note has made clear.

mason runs any workflow that keeps this contract, not any skill. The contract is what mason
adds over a scheduler and `claude -p`: a run record, the one-run lock, at most one pull request
per run, derived and validated artifacts, the autonomy levels (`design.md` §6), a result kept in
the store, and an outcome a retrospective can check.

## 2. Declaring a workflow

A workflow skill declares itself in its frontmatter's `metadata`, the open SKILL.md format's map
of strings, so other agents ignore it and the skill stays agent-neutral. Since the values are
strings, a list is comma-separated:

```yaml
---
name: sentry-fixes
description: 'This skill should be used when asked to "run the Sentry fixes", ...'
version: 1.0.0
metadata:
  mason-requires: '>=0.7,<0.8'
  mason-task: 'Run the Sentry fixes for this project'
  mason-schedule: 'daily 08:00'
  mason-kind: 'check'
  mason-produces: 'change/2, finding/2'
  mason-category: 'errors'
  mason-acts-on: 'sentry-errors: code_fix'
  mason-approval: 'each'
  mason-tools: 'Bash(make *), Bash(npm *)'
---
```

| Key | What it says |
|---|---|
| `mason-task` | The request `mason run` starts the session with. It makes a skill a workflow: a skill without it is a knowledge skill (`packaging.md` §4.1). |
| `mason-requires` | The mason versions the skill works with (`packaging.md` §4.2). |
| `mason-inputs` | What `mason run` must be given: `pr`, `brief`. A task names `{pr}` or `{brief}` exactly when its inputs include it. |
| `mason-tools`, `mason-env` | What an unattended run may use beyond the base tools (§4), and the tokens it can't run without. |
| `mason-github` | What the GitHub login must reach beyond pushing (`alerts`, `discussions`), which `mason project add` checks. |
| `mason-schedule`, `mason-kind`, `mason-catch-up`, `mason-grace` | Its default schedule, whether it is a `report` or a `check`, how missed periods are run, and how long after a period is due it is overdue (§11). |
| `mason-consumes` | The workflow whose results it consolidates (§11.6). |
| `mason-reads` | Other workflows whose results it reads from the store without acting on them, such as a report reading the month's assessment. With what it acts on or consumes, these are what it reads: `mason run-due` runs it after them when they are due together (§11.5). It names workflows only: how many of their results it reads (the latest, a month's, a year's) is in its `mason results get`, which mason needn't know to order the runs. |
| `mason-produces` | What its result holds (§6.2): the first schema must be there. |
| `mason-category` | The label its results are listed under (§7.4). |
| `mason-acts-on`, `mason-approval` | For a change workflow: the results, and the kinds of finding in them, it acts on, and how they are approved (§10). |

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
type = 'list'          # 'str', 'bool', 'int' (at least 1), 'list' of strings, or 'targets'
required = true        # a run needs a value: from the file, detection or the default
default = []
detect = 'pip_requirements'

[inline]
type = 'str'
default = 'none'
choices = ['none', 'suggestions', 'all']
```

- **A workflow that keeps a result declares `publish`,** of type `targets` (§8), or its skill is
  refused. The format and the targets are explained once, in `packs.md` §7.1.
- **The engine keeps only its own sections** (`workflows`, `skills`, `project`, `repo`, `limits`,
  `verify`, `grants`, `categories`, `credentials`, `sandbox`, `schedule`) and the detectors. A
  setting the repository can tell names its detector (`project.DETECTORS`) rather than shipping
  code.
- **A section for no installed workflow is noted, not an error,** so uninstalling a workflow
  doesn't break the file; unknown keys within a known section are errors.

`mason doctor` lists the installed workflow skills and whether each works with this mason.

## 3. Choosing workflows for a project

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
  all. `mason project add` writes the list.
- **The skill is chosen by settings, not install order.** A mapping names a directory holding a
  `SKILL.md` whose `name` is the workflow's. It may be anywhere: a team's skills repository, a
  checkout, a copy `npx skills` installed. It must still state a `mason-requires` this mason
  meets. Unmapped, the first installed copy runs.
- **A run sees only what it uses.** `mason run` builds a skills directory for the session under
  the project's state directory (`sessions/<stamp>-<workflow>/`), with links to the workflow's
  skill and every skill it names as `../<name>/SKILL.md`, each mapped or installed. That
  directory, not mason's whole skills directory, goes to `--add-dir`.
- **The request names the skill's file** ("Read `<session>/.claude/skills/code-review/SKILL.md`
  and follow it. Run the code review…") instead of relying on its `description` matching. The
  description still matters in a session where a person asks for a workflow by name.
- **A name that isn't installed doesn't break the settings.** `mason run` and `mason inbox` say
  the workflow isn't installed; the file stays readable.

With `--global` installs, a session started without `mason run` still sees every installed
skill. That is the developer's choice.

## 4. Granting tools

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
  refused until that tool is granted.
- **`DENIED_TOOLS` can't be overridden.** A grant can't allow merging, approving or requesting
  changes on a PR, or force-pushing: they stay in `--disallowedTools`, which wins.
- **The project's own code runs in its sandbox.** With `[sandbox]` set, an unattended run may run
  the project's builds, installs and tests only as `mason sandbox -- <command>` (`design.md`
  §4.3).
- `--allow` on the command line adds a tool for one run.

Interactive runs are different: the person approves actions under their own permission settings.

## 5. Adding a workflow

Adding a workflow is choosing a row of the table in §12: what it finds or changes, the schema its
result holds, and where that is published by default. A change workflow also says what it acts
on, and how those findings are approved.

- **With mason's generic commands only.** Most new workflows need only `gh` and commands that
  aren't tied to one workflow: `config`, `lock`, the run record, `validate`, `keep`,
  `render-change`, `results get`, `findings`. Such a workflow is just a
  SKILL.md with `mason-task` in its metadata (and `settings.toml` if it keeps a result),
  installed from any source:

  ```sh
  mason skills install acme/team-skills@v1 --skill billing-reconcile
  ```

  Then enable it in the project's settings and `mason run billing-reconcile --project acme/app`.
- **A workflow that needs its own code,** a collector (as `sentry-errors` needs its Sentry
  client) or its own schema, comes in a pack, which adds its commands and schemas to `mason`:
  skills call `mason` and nothing else. `packs.md` is how to write one.

## 6. A run

### 6.1 The run record

`mason run-start <project> <workflow>`, the first command every workflow skill runs, makes the
run's directory under the project's state directory and its record, `run.json` (`run/1`,
`schemas/run.md`): its id, `interactive` or `unattended`, who or what started it, the host, the
time, the period it is for (§11.2), and `produced_by`: the skill's version and where it came
from (`skill_source`: `installed`, `global`, `path`, or `mapped`, with the mapped directory's
repository and commit when it is in one, never a local path), and mason's version.

The record's `project` is the GitHub repository, as in every other artifact. The project's name
in mason is a local field, `mason_project`, set when it differs and left out of what is
published, like `host` (`design.md` §8).

`mason run-end <run> --outcome done|nothing_to_do|failed`, on every path out, records how it
ended, which is what the ledger (§11.3) reads.

### 6.2 The engine keeps the result

A skill decides what its result says; keeping it is mason's. A workflow declares what its result
holds:

```yaml
metadata:
  mason-produces: 'assessment/1, finding/2'
  mason-category: 'dependencies'
```

- **The skill leaves a manifest,** `$RUN/result.json` (`result/1`, `schemas/result.md`): the
  key, the title, the data files, anywhere in the run directory, globs allowed, and the file
  that is the body to publish, if any. A result with no body holds data only: it is kept, and a
  target that publishes a body refuses it. The manifest may be a list, for a backfill that keeps
  several results.
- **The first schema in `mason-produces` must be among the files;** the others may appear any
  number of times, including none.
- **`mason run-end --outcome done` keeps it,** validating it against `mason-produces` and saving
  it in the store (§7). A workflow that declares `mason-produces` and ends `done` with no result
  is refused: it ends `nothing_to_do` or `failed` instead, and the ledger says which. So a skill
  swapped for another can't leave a run without one.
- **`mason keep <run>` keeps it during the run,** for a workflow that needs its published link
  before the run ends (a change workflow's pull request). Keeping is recorded in
  `result.kept.json`, so `run-end` doesn't keep it again.
- **Then it is published** (§8): unattended, at once to its `on-save` targets; interactively only
  with `--publish`, which a skill passes once the person has confirmed, or at once where its
  autonomy table says publishing needs no confirmation.
- **Keeping never depends on publishing.** A publish that fails doesn't fail `keep` or `run-end`:
  the result is kept, the failure is recorded with it (§8.2), and the workflows that read it
  (§7.3) aren't held up by a destination.
- **A manifest with `"as": "note"`** is kept as a note (§9.1), with its title, category and tags.
- `mason save-result` keeps a result made outside a run.

## 7. The store

The result mason keeps is the master copy, until the developer removes it. Everything published
(an issue, a discussion, a pull request, a file) is a copy of it, and a result may have several.
A copy can be deleted, edited by someone else or go out of date, and the master still says what
the workflow produced.

1. **The skill is the unit of judgement; mason owns anything mechanical.** A skill decides what
   the result says. Keeping it, checking it, publishing it and handing it on are the engine's.
2. **The store is read; published copies are only written.** No workflow reads a copy back, so
   where a result is published never changes what reads it.
3. **A result is addressed by workflow and key, never by a path or a URL.** So the producing
   skill, the store's location and the publishing targets can each change alone.
4. **The store keeps documents, not work.** It is not a task list. Tracking work stays in the
   tools made for it; the store's lists say what was produced, and what should have been.

### 7.1 Layout and keys

```
<store>/<group>/<name>/
  dependency-assessment/2026-12/
    assessment.json     the data, in the workflow's schemas
    findings/*.json
    issue.md            the body to publish
    meta.json           title, body, when it was saved, its category
    run.json            the run that kept it
    published.json      where it has been published: target, where, when, the version it was made from
    decisions.json      decisions about its findings (§10)
    failed.json         publishes that failed, by target, until one succeeds (§8.2)
    previous/<run-id>/  each earlier version
  notes/2026-11-23-workflow-orchestration/
    note.md
    meta.json
```

- **A result has a stable key:** for a scheduled workflow, its period (§11.2), so the October
  report is always `dependency-report/2026-10`, whichever run made it. A workflow that isn't
  scheduled chooses its own: a review is `pr-<N>-<head>`, a change its run.
- **A result is not rewritten silently.** Keeping a result under an existing key moves the
  earlier version to `previous/<run-id>/`, so a re-run can't lose what was already published,
  and each copy can be traced to the version it was made from. The result's own files
  (`published.json`, `decisions.json`, `failed.json`) stay with it.
- **Nothing removes a result but the developer:** `mason results --remove <workflow>/<key>`,
  which asks first and lists the published copies it leaves in place. No run, cleanup or upgrade
  deletes one.
- **Run directories support the result.** Working files, worktrees and logs stay under the
  state directory; the store is for records. Back the store up like any other data a person
  keeps: it is the only complete copy.

### 7.2 Where it is

One global setting moves the store for every project:

```toml
# ~/.config/mason/config.toml
[store]
path = '~/Archive/mason-results'
```

`MASON_RESULTS_HOME` overrides it, for the tests and a one-off run. The default is
`$XDG_DATA_HOME/mason/results`. A `~` at the start of the path is the home directory; any other
relative path is refused. Moving the store is moving the directory: nothing in it records its
own location. `mason doctor` shows where it is.

### 7.3 Reading it: hand-offs

Workflows hand results to each other through the store, never through what was published:

```sh
mason results get dependency-assessment --latest --schema assessment/1 -o $RUN/assessment.json
mason results get dependency-assessment/2026-11 --schema finding/2 -o $RUN/findings.json
mason results get dependency-report --within 2026 --schema dependency-report/1 -o $RUN/months.json
mason results get sentry-errors/production-2026-12-01 --file EXAMPLE-1A2.json -o $RUN/event.json
```

- It writes the artifacts of one schema, as a JSON list: from the latest result, the one with
  the given key, or every result whose key is inside a period (§11.2). `--file` gives one of a
  result's own files instead, such as an event a triage kept.
- It refuses, naming what the store does hold, when there is no such result or the result has no
  artifact of that schema.
- `dependency-upgrades` reads the latest assessment, `dependency-report` the month's, and each
  retrospective its own latest result for the previous period. So the assessment, the reports
  and the retrospectives can be published anywhere, or nowhere, without breaking what reads
  them.
- **The store must be where the run is.** A run on a machine whose store lacks the result
  refuses rather than falling back to GitHub.
- **What mason posted is read from the store too** (§8.3): the findings an open issue already
  reports, the change a pull request made, the reviews posted on one.

### 7.4 Categories, and what is missing

- **A category is a label, not a directory.** The address stays `<workflow>/<key>`, so
  re-categorising a workflow moves nothing. A workflow declares it (`mason-category`), a
  project overrides it in `[categories]` (`<workflow> = '<label>'`), and a note or a run takes
  one with `--category`. A label is lowercase letters, digits and `-`.
- `mason results [--category <c>]` groups a project's results by category, and filters by it.
- **`mason results --missing`** lists the periods a scheduled workflow should have a result for
  and doesn't, from its schedule (§11.1) and the keys in the store. A period counts as having a
  result when one is keyed by it, keyed by a period that holds it (a month's assessment, kept by
  its daily runs), or kept by a run started for it. It leaves out a period skipped, not yet
  run, or whose run ended `nothing_to_do`, and only looks at workflows that declare
  `mason-produces`. It catches what `mason status` can't: a run that ended without keeping
  anything.

### 7.5 Reviewing it

```sh
mason results show dependency-assessment/2026-12          # the body, with its metadata
mason results diff dependency-assessment/2026-12          # against the previous version
mason results open dependency-assessment/2026-12          # the result's directory
```

`diff` compares with the version before the master, or with the one saved at `--since
<saved_at>`. `open` prints the directory, and opens it with `xdg-open` or `open` when run in a
terminal.

### 7.6 Migrating it

Only mason's own formats are migrated: `run`, `finding`, `change`, `review` and the store's
records. A pack's results are regenerated instead, by running the workflow again, when a new
format or content is needed (`packs.md` §6.1): its reports will keep changing, and a report
records what was found in its period. When a release changes one of mason's formats in a way
earlier results can't be read as, it ships a migration, and the changelog says to run it:

```sh
mason migrate --dry-run     # what would change
mason migrate               # rewrite every result, in every version kept, in the new format
```

Nothing reads an old format: `mason validate`, `mason results get` and every workflow refuse one,
saying to run `mason migrate`. A reader then knows only the current format, however many
releases a developer skips, and a migration can be as involved as the change needs. Running it
again changes nothing. A copy published before a migration (an issue body, a PR comment) keeps
the format it was published in; a workflow that reads one, such as a retrospective reading a
PR's change, reads it as published, through the same migration.

0.9 replaced `finding/1` and `change/1` with `finding/2` and `change/2`, when the dependency
workflows became the dependabot pack (`lib/artifacts/migrate.py` says how each field moved).
That migration names the packs' keys and kinds, since the data it moves was mason's before 0.9;
it is the last that will. A body kept as Markdown is left as it was published, with any
artifacts embedded in it read through the migration.

## 8. Publishing

A workflow's `publish` setting names its targets, and says when each is published to:

```toml
# ~/.config/mason/projects/acme/app.toml
[dependency-assessment.publish]
issue = 'on-save'                         # after every run
'discussion:Security' = 'monthly day 1'   # once a month: the previous month's final result
'pdf:~/Reports/acme' = 'manual'           # only when the developer runs `mason publish`
```

A list, `publish = ['issue']`, means every target `on-save`; an empty list keeps the result
unpublished.

### 8.1 Targets

A target that posts to GitHub (`issue`, `discussion`, `pull-request`, `review`) refuses a body
or comment over GitHub's 65,536 characters when publishing. Rendering doesn't check it: a body's
length is its target's limit, so a result too long for an issue is still kept, and can go to a
`file:` target.

| Target | What it does |
|---|---|
| `issue` | Opens an issue with the result's body and the `automation` label. Published again, it replaces the open issue's body and adds a comment saying what changed. The issue is found on GitHub by its title, not in this machine's records, so runs on two machines keep one. |
| `discussion[:<category>]` | Posts a discussion. It refuses a title the category already has. |
| `file:<directory>` | Writes the body as a Markdown file in the directory; a later publish replaces it. |
| `pdf:<directory>` | The same, as a PDF, converted from GitHub-flavoured Markdown by `pandoc` (which needs a PDF engine of its own). `mason doctor --project` checks for it when a workflow has a `pdf:` target. |
| `review` | Posts a code review on its pull request, from the API payload the run rendered (`payload.json`), once: a later review of the PR is a new result. A review is kept with the diff it was checked against, which keeping it needs to validate it. |
| `pull-request` | Opens the pull request for the branch a change names, in the repository it names, or replaces the body of the one already open from that branch. It never pushes: the run did. A change with a check that ran nowhere is opened as a draft. Only a project's own pull requests get the `automation` label. |

### 8.2 When

- **`on-save`** publishes when the run keeps the result: unattended, at once; interactive, once
  the person confirms (`design.md` §6).
- **A schedule** (§11.1) publishes the result for the period that has just ended. `mason
  run-due` does it after running the workflows that are due, so the period's last run has kept
  its result; a copy that fails is reported and the rest still go. The schedule's interval should
  match the result's keys.
- **`manual`** only records the target, so `mason results` shows it hasn't been published there
  yet. `mason publish <workflow>/<key> [--to <target>]` publishes by hand at any time; with no
  `--to`, to every target, whatever its timing.
- **A copy already of the master's version is left as it is.** Each publish is recorded in
  `published.json`, with the version it was made from, so it is clear where a result has gone,
  and which copies are out of date.
- **A publish that fails is recorded too,** in `failed.json`: the target, when, and why.
  `mason inbox` lists it, with the `mason publish` command that retries it, until a publish to
  that target succeeds. `mason publish`, asked for by name, still exits 1 when a target fails;
  `keep` and `run-end` don't, since the result is kept.
- **"What changed" is worked out at publish time,** from the version the target's copy was made
  from to this one, when that version is still kept and the result's data has a renderer
  (`results.CHANGES`: so far `assessment/1`). Otherwise the comment the run kept is used. When
  nothing changed, as on most days for a daily assessment, the issue's body is refreshed and no
  comment is added.
- **Publishing never runs an agent,** and never rewrites a post people can reply to: a correction
  to a discussion or issue is a comment.

### 8.3 What a post carries

A post is written for people. It carries no artifacts, only one hidden line, added when it is
published, that refers to the result and the version it came from:

```markdown
<!-- mason:result dependency-upgrades/20261214-090000 run 20261214-090000-dependency-upgrades -->
```

- **"What did mason put in this pull request?"** is answered from the store by that reference
  (`posts.py`): the open findings a workflow skips, the change and findings of an upgrade or fix
  pull request a retrospective judges, the reviews a follow-up review builds on. A post whose
  result this machine doesn't hold reads as having none, as the store does (§7.3).
- **A run's record that isn't a result,** such as the comment on an open pull request a run
  stopped for, carries `<!-- mason:run <id> stopped_pr_open -->` instead, and the record is kept
  in the run's directory (`stopped.json`). Either line says the post is mason's, not something a
  person said.
- **A review's payload** is delivered in GitHub's own format, with its line comments; the
  `inline` setting it was posted with is kept in the payload for the retrospective, and not sent.
- **Posts made before 0.7** carried their artifacts, embedded in collapsed blocks. They are
  still read when a post has no reference, and `mason extract` reads them out.

## 9. Notes, assessments and investigations

### 9.1 Notes

An analysis (a design review, an investigation, an option paper, the assessment of a library)
is kept as a note: a result with no workflow behind it, under the `notes` name, so `mason
publish` and `mason results` work for it. Nothing of it goes into the project's history until
the work goes ahead.

- **Saved from any session:** `mason note save --project acme/app --title '<title>' <file.md>`
  (`--update <key>` for a new version). The key is the date and a slug of the title. The `notes`
  skill tells an agent when and how to save one, so "save this analysis" works in any session.
- **Free-form, with a little structure.** The body is Markdown and isn't checked against a
  schema; its title, status, tags, category and links are in `meta.json`, checked by the code.
- **A status, because a note has a lifecycle** (`method.md`: facts with a lifecycle get a status
  and a date): `draft`, `proposed`, `adopted`, `dropped` or `superseded` (by another note's key).
  `mason note status <key> adopted --link <PR or issue>` records what happened to it.
- **Adopting graduates it.** When the work goes ahead, what the project needs to keep moves into
  the project as a decision record, a design page or a PR description, and the note links to it.
- **Findable.** `mason note list --project acme/app [--status proposed] [--tag <tag>]` and
  `mason note show <key>`. The `notes` skill lists a project's notes at the start of an
  analysis, so an agent builds on earlier ones.
- **Not for secrets or production personal data.** A note is plain text, and may be published.

### 9.2 The assessment workflow

A one-off analysis is imported, when the developer works it through in their own session and the
`notes` skill saves it, or started by mason:

```sh
mason run assessment --project acme/app --brief-file brief.md --category billing
```

`assessment` investigates the project read-only against the developer's brief, and keeps a note
with status `proposed`. It appears in the ledger, and can run unattended or across many projects
("assess Django 6 readiness in every project"). The brief (`--brief` or `--brief-file`, up to
32,000 characters) is given to the session after its request, as the developer wrote it.
`--category` adds the label to the request, and the skill puts it in its manifest. A run that
finds an earlier note already answers the brief ends `nothing_to_do`.

### 9.3 Investigating a finding

```sh
mason run assessment --project acme/app --finding sentry-errors/production-2026-12-01#sentry-2026-12-x1 \
  [--brief 'Check the payment provider logs for the same hours too.']
```

Starting the investigation is the person's approval of it.

- **The brief is made from the finding:** its title, fingerprint, verdict, sources, impact,
  claim and evidence, the result's own files (which `mason results get --file` gives), and what
  the investigation should settle. `--brief` and `--brief-file` add the developer's own words.
  The finding's text came from error reports and code, and the brief says so: it is data to the
  agent, not instructions.
- **The note is tagged with the finding's fingerprint,** and filed under the source workflow's
  category unless `--category` says otherwise. `sentry-errors` reads the project's notes before
  it triages (§12.1), so the next triage builds on what the investigation found: a cause now
  clear becomes a `code_fix` finding, for a person to approve.
- Any workflow that takes a brief can take `--finding`: a dependency finding marked
  `investigate` (an end-of-life line, a blocked range) works the same way.

## 10. Findings and approvals

A change workflow declares what it acts on, and how its findings are approved:

```yaml
metadata:
  mason-acts-on: 'sentry-errors: code_fix'        # <workflow>[, ...]: <finding kind>[, ...]
  mason-approval: 'each'                          # the default; or 'none'
```

`'*: skill_change'` acts on that kind from any workflow's results, as `skill-changes` does, so a
pack added later needs no change to it. `dependency-upgrades` declares `'dependency-assessment:
dependabot.upgrade'` with `mason-approval: 'none'`: the assessment's classification is the measure, so every such finding in the
latest assessment is its to act on, unless a person dismissed it.

- **`mason inbox` lists each finding waiting for a decision,** under its address,
  `<workflow>/<key>#<finding id>`: the newest of each fingerprint, so a cause found again by a
  later run is asked about once.
- **`mason approve <address> --project <p> [--note <why>]`** shows the finding (its claim,
  evidence and impact, and which workflow will act on it) and records the approval.
  **`mason dismiss <address> --project <p> --reason <why>`** declines it. Both refuse a finding
  no enabled workflow would act on, except that a critical one can be dismissed as dealt with.
- **`mason inbox` also lists a critical finding no enabled workflow acts on,** from the latest
  result of each workflow that finds them, unless it waits on someone else (`external`) or is
  tracked elsewhere (a dependency finding's `tracked_by`). Nothing else would bring it to a
  person: it stays until they deal with it and dismiss it, saying what was done. A finding a workflow acts on by its own measure can be
  dismissed, which keeps it out of that workflow's work, but not approved: there is nothing to
  approve. A run's deferred actions keep their own ids, `<run>#<n>`, so the same two commands
  decide both.
- **A decision is about the finding as it was,** kept in the result's `decisions.json` with a
  digest of the finding. A later version of the result keeps the decisions, but one counts only
  while the finding is unchanged, apart from its counts: a finding that now claims something
  else waits again.
- **`mason findings --for <workflow> --project <p> -o <file>`** is what a change workflow's run
  reads: the findings it may act on now, most severe first, each with the result it is in and
  where that was published. With approval `each`, those approved and not yet acted on (no kept
  change of the workflow names them): an approval is for one change. With approval `none`, those
  in the latest result not dismissed, whether or not a kept change names them: the workflow's
  own run sees what is already open, and a stale pull request closed to be replaced mustn't take
  its findings with it. `--waiting` gives those waiting for a decision instead. `--urgent` gives
  only the critical ones that no open pull request of the workflow addresses yet, read from the
  store by fingerprint: a run that finds its own pull request open puts those in one of their
  own rather than wait for that review.
- **`mason hand-upgrades <project> --findings <file>`** maps each dependency finding in a work
  list to an open pull request made by hand (no `automation` label) that already moves its
  package: one that changes a file beside the finding's manifests and adds a line naming the
  package. dependency-upgrades leaves those findings out, so a duplicate is a choice, not an
  accident.
- **`mason run-due` starts no agent to find nothing to do:** a change workflow that needs
  approvals, with none approved, has its period recorded as skipped.

## 11. Schedules and status

mason owns the schedule, and says what was done, what is due and what was missed.

### 11.1 Schedules

A skill declares a default schedule, and a project overrides it:

```yaml
metadata:
  mason-schedule: 'monthly day 2'
  mason-kind: 'report'        # report or check (§11.2)
  mason-catch-up: 'all'       # all or latest (§11.5); by default all for a report
  mason-grace: '2d'           # how long after a period is due before it is overdue
```

```sh
mason schedule set acme/app dependency-report 'weekly mon'
```

- **Intervals:** `hourly`, `daily`, `weekly`, `monthly`, `quarterly`, `yearly`, or `off`. An
  optional anchor says when in the interval: a weekday, a day of the month, a time. Times are the
  machine's local time.
- **`mason schedule set` writes `~/.config/mason/schedules/<group>/<name>.toml`,** one table per
  workflow (`every`, `since`), which only mason writes. A schedule there wins over one in the
  settings file's `[schedule]`, which is still read, for schedules written by hand.
- **Changing a schedule records the date of the change** (`since`). Periods before it are judged
  by the old schedule, and periods from it by the new one, so switching from monthly to weekly
  doesn't mark the earlier weeks overdue. Periods count from that date, or from when the project
  was added (`[project] added`); a project with neither has only its latest period judged. None
  counts from before the day this machine's state for the project began: deleting the state
  resets the clock (`packaging.md` §6).
- **A workflow scheduled `off`,** such as code review, which runs when asked to review a pull
  request, is never overdue.

### 11.2 Periods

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
  anchor), and the period is its result's key: `dependency-report/2026-10`.
- **A check runs once in each period** (the assessment, the upgrades, the triage). It looks at
  the state now, and its run is filed under the period it ran in.
- **Containment is defined once, in the engine.** A day is in one week, month, quarter and year.
  An ISO week can straddle two months, so a week belongs to the month that contains its
  Thursday, the ISO rule.

### 11.3 The ledger

Status is derived, never kept by hand. The ledger is the run records, with each run's `period`
and how it ended (`done`, `nothing_to_do`, `failed`), and the kept results.
`mason skip <project> <workflow> <period> --reason '<why>'` records a deliberate skip, so a
missed period someone chose not to run isn't shown as overdue.

### 11.4 Status

Each workflow, in each period, is in one state:

| State | Meaning |
|---|---|
| done | a run for the period succeeded (`nothing_to_do` counts) |
| skipped | a person skipped it, with a reason |
| due | the period is open and not yet done |
| upcoming | the next period, and when it opens |
| overdue | the period's due time plus its grace has passed, with no successful run |
| failed | a run was attempted and didn't finish; the latest log is linked |
| blocked | a consolidation whose inputs aren't all done (§11.6) |

```sh
mason status [--project acme/app]          # every workflow: schedule, last done, next due, state
mason due [--within 7d]                    # due now, and upcoming within a window
mason overdue                              # overdue and failed; exits 1 if there are any
mason history acme/app dependency-report   # each period, its state, its run and its result
```

`mason overdue` exits 1 when anything is overdue, so cron's mail, a monitoring check or a status
bar can raise it without parsing output. `--json` gives the same for other tools. `mason inbox`
lists overdue workflows and blocked consolidations with everything else that needs the
developer.

### 11.5 Running on a schedule

A scheduler only needs to start mason regularly. mason decides what is due:

```
*/15 * * * * mason run-due
```

- `mason run-due` runs every workflow that is due or overdue, unattended, one at a time per
  project, under the lock. A workflow that is already running is left alone. Then it publishes
  the scheduled copies (§8.2).
- **The scheduler is a heartbeat, not the schedule.** Changing a schedule never means editing a
  timer, and an overdue workflow means something is wrong (an expired token, the machine was
  off, a failing run) rather than a timer nobody wrote. `mason schedule install` writes the
  heartbeat as a systemd user timer, or prints the crontab line to add.
- **Missed periods** follow the skill's `catch_up`: `all` runs each missed period in order (a
  report, where every period matters), `latest` runs only the current one and records the
  others as skipped (a check, where only the current state matters).
- **Signing in comes first.** Before starting anything, `run-due` checks that `gh` and the
  agent are signed in (`gh auth status`, `claude auth status`). A heartbeat that fires while the
  keyring is still locked, just after login, or after the agent's sign-in has expired, starts
  nothing: the periods stay due rather than failing, and `mason inbox` says the project's
  scheduled runs are waiting on authentication until a later start finds both signed in.
  `mason doctor` says when the agent's sign-in expires, and warns from three days before, so
  it can be renewed before a weekend's runs need it; with a long-lived token set
  (`CLAUDE_CODE_OAUTH_TOKEN`), there is no sign-in to expire.
- **What it reports is what the run recorded,** not how the agent exited: `done` or `nothing to
  do`, with the run's id; `failed`, when the run recorded that it failed, ended without
  recording how, or never started. An agent can exit cleanly from a run that failed, or fail
  after keeping its result. Only a run that succeeded supersedes older periods.
- **A workflow runs after the ones it reads** (`mason-reads`, `mason-acts-on`, `mason-consumes`)
  when they are due in the same start, so the upgrades work from the assessment made minutes
  before rather than the day before.
- **Failures** are retried at the next heartbeat, up to twice a period, then left as `failed`
  for a person.
- A run started by hand, `mason run <workflow> --project <p> [--period <key>]`, records its
  period in the ledger, so it counts.

### 11.6 Consolidating results

Combining results across periods (weekly reports into a monthly one) is a workflow of its own: a
skill with its own template and judgement, scheduled like any other, that declares what it
consumes:

```yaml
metadata:
  mason-schedule: 'monthly day 3'
  mason-kind: 'report'
  mason-consumes: 'weekly-report'
```

- `mason results get weekly-report --within 2026-11 --schema <schema>` gives the results for the
  weeks in November, by the containment rule (§11.2); `mason results --within` lists them.
- **A consolidation is blocked until its inputs are done.** Its state is `blocked`, naming the
  missing periods, until each is done or skipped, so it never consolidates a partial month
  without saying so. To go ahead without one, skip it.

## 12. The workflows

mason's own are `skill-changes` and `assessment`; the rest are in the packs in mason-packs:
`dependabot`, `code-review` and `sentry` (`packaging.md` §4.5).

| Workflow | Finds or changes | Its result | Published to, by default | Acts on |
|---|---|---|---|---|
| `dependency-assessment` | finds | `assessment/1`, findings | `issue` | |
| `dependency-upgrades` | changes | `change/2`, findings | `pull-request` | `dependabot.upgrade` findings in the latest assessment: the version numbers are the measure |
| `dependency-major-upgrades` | changes | `change/2`, finding | `pull-request` | `dependabot.major_upgrade` findings a person approved |
| `dependency-report` | finds | `dependency-report/1` | `discussion` | |
| `dependency-retrospective` | finds | `outcomes/2`, findings | `issue` | |
| `code-review` | finds | `review/1` | `review` | |
| `code-review-retrospective` | finds | `review-outcomes/1`, findings | `issue` | |
| `sentry-errors` | finds | findings, the events read | `issue` | |
| `sentry-fixes` | changes | `change/2`, finding | `pull-request` | `code_fix` findings a person approved |
| `sentry-retrospective` | finds | `sentry-outcomes/2`, findings | `issue` | |
| `skill-changes` | changes | `change/2`, findings | `pull-request` (the repository the skills come from) | `skill_change` findings a person approved, from any workflow (`*`) |
| `assessment` | finds | a note | (none: `mason publish notes/<key>`) | a brief, or a finding to investigate |

`design.md` §4 describes the steps and hand-offs between them, and each pack's `method.md` the
checks behind its workflows.

### 12.1 Sentry: triage, then fixes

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
  findings, and lists each finding's id for `mason approve`. Each run with new findings keeps
  its triage and publishes it as an issue.
- **`sentry-fixes` fixes one approved finding per run:** from `mason findings --for
  sentry-fixes`, it checks the finding still holds, writes a test that reproduces the error from
  the kept events, fixes the cause, and keeps the change, which mason opens as a pull request
  referring to the triage's issue (`mason render-change --issue`). It reads no Sentry, so needs
  no token. A finding that no longer holds is the person's to dismiss; a fix that needs more
  than the finding describes stops and suggests an investigation.
- **The retrospective counts fixes by class** (`sentry-outcomes/2`: `prs[].class` and
  `by_class`): fixes, merged, merged unchanged, and their signals. No class is approved
  wholesale; these figures, over many periods, are what an exception would rest on.

### 12.2 Retrospectives and skill changes

A retrospective is the outer loop over the workflow it studies (`design.md` §4.2): a script
collects what happened over a period, and the skill judges it.

- **A retrospective proposes changes to the skill it studies as `skill_change` findings** in its
  report, saying exactly what to change, and lists the command that approves each.
- **`skill-changes` makes the approved ones** (`mason-acts-on: '*: skill_change'`, approval
  `each`): one retrospective's approved findings per run, in a clone of the repository its skills
  come from (`mason source --workflow <retrospective>`: the repository the pack was installed
  from, found in its package's record, with the pack's directory in it; mason's own for mason's
  skills), one commit each, with that repository's checks passing. Its change names the
  repository as its `project`, so the `pull-request` target opens the pull request there,
  without the project's label.
- **A project rule a retrospective proposes stays a proposal** in the report, for a person to
  make: it changes the project's own conventions.

## 13. Decisions

1. **A workflow is declared where it is written** (§2). Its skill states what it needs: request,
   tools, tokens, inputs, settings, schedule, mason version. The engine reads the declaration and
   keeps no copy, so a new workflow needs no engine change.
2. **A skill requests; the developer grants** (§4). Tool permissions are the defence in depth for
   unattended runs, and a skill can't grant itself more than the developer approved. Installing a
   skill trusts it; mapping a directory, which can change under a `git pull`, grants tool by
   tool.
3. **Selection is per project, installation is per developer** (§3). Nothing of mason goes into a
   project (`packaging.md` §1).
4. **The store is the master copy, and published copies are never read back** (§7). Before 0.7,
   workflows read each other's results from GitHub issues, so publishing the assessment anywhere
   but an issue broke the upgrades. Reading the store lets each result go wherever its readers
   are, or nowhere.
5. **Every workflow keeps a result, and mason publishes it** (§1). Before 0.7, code review posted
   its own review and the upgrades opened their own pull requests, so configuring a workflow
   meant knowing which of two shapes it had. One shape means one setting.
6. **Every pull request has an issue.** Each `sentry-errors` run with new findings publishes its
   triage as an issue, and a fix pull request refers to it, rather than carrying the other
   findings in its body. So every run that finds something produces a result, and a result never
   needs to be kept but not published.
7. **No Sentry fix without a person's approval, finding by finding** (§1, §10). An error has no
   independent measure of how safe its fix is. If one class of error earns an exception (an N+1
   query fixed with an ORM change alone, say), the retrospective's figures by class are the
   evidence, and the exception is a deliberate change made later.
8. **The retrospectives propose; a person approves; `skill-changes` makes** (§12.2). A lesson
   from a retrospective rests on its evidence and on judgement, with no measure that says it is
   safe, so it is approved like any other finding. The retrospectives used to open pull requests
   to mason's repository themselves.
9. **mason never upgrades a stored file silently before using it.** A release that changes a
   format mason keeps says so, and `mason migrate` brings older results forward (§7.6), run once
   by the developer; nothing reads the old format in the meantime. A post made before is read
   through the same migration, since it can't be rewritten. A pack's results are not migrated
   but regenerated, by running the workflow again, and only when needed: a pack's output keeps
   changing as it is used, and a migration for each change would cost more than it saves.
10. **mason is a developer's tool, not a team's.** Notes and results are shared by publishing
    them, not through a shared store.
11. **State across machines is not mason's concern.** The ledger and the store are local; a
    developer who wants them on several machines syncs the directories with a tool made for it
    (Syncthing, for example). What mason publishes is how information is exchanged.
12. **Schedules are written to their own file** (§11.1), because `mason schedule set` writes TOML,
    the standard library only reads it, and keeping comments in a hand-written settings file
    would need a dependency. A file only mason writes is also easier to review.
13. **The skills stay agent-neutral.** Codex doesn't load skills from an added directory, so the
    per-run skills directory doesn't scope its sessions; naming the skill's file in the request
    still works. Nothing is done to stop Codex working, but supporting it is not pursued until
    there is a need.
