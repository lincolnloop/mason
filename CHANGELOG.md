# Changelog

What changed in each release of mason, for the developers who install it. Install the engine and
its skills from the same tag: each skill states the mason versions it works with.

## Unreleased (0.11.0)

mason has a security model now, set out in `docs/security.md`: what mason guarantees, and what
the environment it runs in must provide. A session no longer reaches GitHub itself: mason fetches
before a run, pushes and publishes after it, and acts only as the identity of the project's
group. This replaces 0.10's contract, which nobody depends on yet: install the packs and their
skills from mason-packs' v0.11.0, which need `>=0.11,<2`.

To upgrade, for each group of projects, write `~/.config/mason/groups/<group>.toml`
(`group.toml.example`) naming its GitHub identity, and its folder if it publishes `file:` or
`pdf:`; remove `[credentials]` from every project's settings and set `version = 2`; change every
`env:` secret to `cmd:`; then run `mason doctor --project <group>/<name>` for each project.

- **Changed:** a project acts on GitHub as its group's identity, named once in the group's
  settings (`[credentials] github`, `gh:<account>` or `cmd:<command>`), never as whichever `gh`
  account is active. A project whose group names none doesn't run, and a project's own settings
  can't name one (settings `version = 2`). `mason project add --identity` names it for a new
  group.
- **Changed:** a session gets an allowed list of environment variables, the commit identity, and
  no GitHub token or SSH agent. `[session] variables` in `config.toml` adds variables; a GitHub
  token or `SSH_AUTH_SOCK` is refused there.
- **Changed:** `gh` and git's network commands are refused in every session, interactive too.
  mason fetches the project (mason's clone, or a checkout's `origin/*` refs) and a pull request's
  head (`refs/mason/pr/<N>`) before a run, and pushes a change's branch when it publishes the
  pull request, over HTTPS as the project's identity, never forced. It opens pull requests only
  in the project's repository or one that mason's or a pack's skills come from.
- **Added:** `mason pr comment|close`, for pull requests mason opened. A session reads GitHub
  only through its pack's commands: mason has no general command for it.
- **Changed:** an unattended session may run only its own pack's commands and mason's commands
  for a run (`api.SESSION_COMMANDS`), not `mason *`: no other pack's, and none of the person's,
  such as `approve` or `publish`.
- **Changed:** mason checks the `automation` label before a run of a workflow that publishes an
  issue or a pull request, so a skill needn't.
- **Added:** `StoredResult.published_to(target)`: where mason published a result, so a pack reads
  where its earlier results went from the store rather than by searching GitHub.
- **Added:** a result's `continues` names the earlier result it carries on from; mason closes
  that result's issue when it opens the new one.
- **Changed:** `file:` and `pdf:` targets publish under the group's `[publish] folder`, and are
  refused anywhere else.
- **Changed:** before a run, and in `mason doctor --project`, mason says who the project acts as
  and where each workflow publishes; a run is refused when two projects name one repository, or
  a checkout's origin is another repository.
- **Changed:** `mason approve` runs only mason commands for the item's own project; anything
  else, `gh` included, is shown for the developer to run.
- **Removed:** `env:` secrets, for packs and for the agent's token: a variable in mason's
  environment is in every session's.
- **Fixed:** a checkout's repository is read from its configured origin, not as an `insteadOf`
  rule rewrites it.

## 0.10.0

The release candidate for 1.0. mason is complete, and what packs depend on is fixed: from 0.10
to the next major release it only grows (`docs/packs.md` §9.2), so a pack declares `>=0.10,<2`.
mason keeps no secrets: each pack reaches its own service. After installing, install each pack
and its skills from mason-packs' v0.10.0. Then remove `~/.config/mason/env` and any
`[credentials] env_file`, name the agent's token in `~/.config/mason/config.toml` (`[agent]
token`) if you schedule runs, run `mason schedule install --systemd` again, and follow `mason
doctor`.

mason runs workflows from packs and keeps their results, and nothing else: notes and the
`assessment` workflow are removed. An analysis that a developer works through and refactors over
weeks needs a tool of its own, and an analysis a workflow makes belongs to its pack.

0.10 is the release candidate for 1.0, and mason is complete: from here to 1.0 it takes bug
fixes and real gaps only, and new features wait for experience in use (`docs/roadmap.md`).

- **Removed:** `mason note` and the `notes` skill. Notes already kept stay in the store as
  results under `notes/`: `mason results list`, `mason results show notes/<key>`, and `mason
  results --remove notes/<key>` to delete one.
- **Removed:** the `assessment` workflow. `mason run <workflow> --finding <ref>` still makes a
  brief from a finding for any workflow that takes one (`mason-inputs: 'brief'`), such as a
  pack's investigation; the brief now asks it to say the finding's fingerprint in what it keeps,
  rather than to tag a note. `skill-changes` is now mason's only skill.
- **Changed:** a result manifest (`result/1`) no longer takes `as` or `tags`, which only notes
  used, and a manifest with either is refused. No pack writes them, so `result/1` keeps its
  version.
- **Packs detect their own settings:** a pack declares `DetectTerms` (`docs/packs.md` §7.2),
  and its workflows' settings name its detectors `<pack>.<name>`. The pip and npm detectors move
  to the dependabot pack, as `dependabot.pip_requirements` and the rest, with its note on
  lockfiles it doesn't read; the engine keeps only `conventions`. `artifacts.api` adds
  `DetectTerms`. A detector name in a skill's settings is now checked, and `mason doctor` warns of
  a skill whose settings name a detector no installed pack provides.
- **Removed:** `mason sandbox` and the `[sandbox]` setting. No workflow ran a project's code
  through it, and a container for a project's builds and tests belongs to the project or the pack
  that runs them. A `[sandbox]` table left in a project's settings is noted and not read.
- **Removed:** the `post-discussion` and `annotate-diff` commands, which no skill called.
  Publishing to Discussions is the `discussion` target's, and a pack annotates a diff with
  `artifacts.api.annotate_diff`.
- **0.10 is the contract 1.0 keeps.** From this release, what a pack depends on (`artifacts.api`,
  the commands its skills run, the skill metadata and settings, mason's schemas and the store's
  limits) changes only by addition until the next major release; anything removed is deprecated
  for a release first (`docs/packs.md` §9.2). Packs and skills can declare `'>=0.10,<2'`.
- **Added: the store for packs.** `artifacts.api` reads stored results (`stored_results`,
  `latest_result`, `stored_result`, `StoredResult`, `ResultError`) and names a run's manifest
  (`RESULT_MANIFEST`). Each pack has a small key/value store per project for records its own
  code reads later (`key_value_store`, `KeyValueStore`, `KVError`), and its skills reach it with
  `mason kv get|set|delete|list --run <run.json>`; values are JSON of at most 8 KiB, a pack keeps
  at most 1,000 in a project, and one may expire (`docs/packs.md` §9.1).
- **Removed:** `artifacts.api.runs_directory`. A pack kept records in its run directories with
  it, outside the store; keep them in the pack's key/value store instead.
- **Changed:** a pack's tests import only `artifacts.api`, as its code does, and use the `mason`
  command for anything more (`docs/packs.md` §8). mason now tests `workflow_prs` and what open
  pull requests address itself.
- **Credentials are each pack's.** mason no longer reads `~/.config/mason/env` or a project's
  `[credentials] env_file`, and no longer puts a skill's `mason-env` tokens in its session:
  there are as many ways to reach a service as there are packs, and a token in a session is one
  the agent can read. A pack fetches its own secrets with `artifacts.api.secret`, from where its
  settings say (`cmd:<command that prints it>` or `env:<VARIABLE>`), and checks it can reach its
  service with `Pack.checks`: `mason doctor --project` shows the checks, `mason project add`
  lists what isn't ready, and a run of the pack's workflows doesn't start while one fails
  (`docs/packs.md` §9.3). GitHub stays mason's: `[credentials] github` also takes `cmd:`.
  `mason doctor` warns of the old file, an `env_file` key and a skill's `mason-env`.
- **The agent's token for scheduled runs** is named in `~/.config/mason/config.toml`: `[agent]
  token = 'cmd:secret-tool lookup service claude'`, kept in the keyring rather than a file. One
  already in the environment is used as it is. `mason schedule install --systemd` no longer
  loads a token file: run it again to rewrite the unit.
- **Sessions can't handle credentials:** `gh auth`, `gh secret`, `gh variable`, `gh gist`, `gh
  repo delete`, `gh ssh-key` and `gh gpg-key` are refused in unattended runs. `mason doctor`
  warns of a classic GitHub token with scopes mason never needs, such as `delete_repo`.
- **`mason pack install` asks first,** showing the pack, its version and source, and what it
  installs with it, read from its metadata without running its code (`--yes` for a script).
- **A `secret` setting type** for a pack's `settings.toml`: the value must be a `cmd:` or `env:`
  reference, checked when the settings are read, so a token pasted in its place is refused
  there rather than by the pack. No error about a secret reference repeats what was written.
- **`mason doctor --project` warns of a secret setting that uses `env:`:** every session mason
  starts inherits the environment, so the agent can read the variable. Prefer `cmd:`.
- **`mason doctor --json`** prints the checks on stdout, for a script or a pack's tests, and still
  exits 1 if any failed.
- **main carries the next version** as a development version (`0.10.0.dev0`), which meets a
  range such as `>=0.10,<2`, so packs can be tested against main before a release.
  mason's `skill-changes` skill (1.1.1) now states `>=0.10,<2`.
- **The contract records more:** the API functions' parameters, the fields of what they return
  (`Resolved`, `Settings`, `Setting`, a diff's `Line`) and the setting types, so a release that
  renames a parameter or drops a field fails mason's tests.
- **Removed:** the leftover `[sandbox]` section in `mason.toml.example`.
- **Removed:** `--repo`, the old name for `--project` since 0.7: use `--project <group>/<name>`
  in scripts and schedulers. And `~/.config/mason/owners/<group>.toml` is no longer read: rename
  it to `groups/<group>.toml`. Both were kept for one release and stayed three; 0.10 drops them
  so the contract it fixes doesn't carry them to 2.0.
- After upgrading, delete the old `assessment` and `notes` skills from where `mason skills
  install` put them: `~/.local/share/mason/.claude/skills/` and `.agents/skills/` beside it, or
  your home directory's with `--global`. `mason doctor` reports them until then.

## 0.9.0

mason is the tool manager, and the workflows are packs. The dependency, Sentry and code review
workflows are installed separately, from mason-packs, and anyone can write a pack
(`docs/packs.md`). Findings and changes have new formats a pack can extend. After installing,
install each pack you use and its skills from mason-packs' v0.9.0, then run `mason migrate`.
This release is feature complete for 1.0, which follows after a few weeks of use.

- Packs: a pack is workflows' skills with the commands, schemas and code only they use, a Python
  package that mason finds by entry point (`mason.packs`) and adds to itself. `mason doctor`
  checks each one. The dependency workflows are the first: their commands, schemas and code
  move out of the engine into `mason_dependabot`, installed with mason as before, so nothing
  changes for a developer. Every skill now runs under 0.9.
- The Sentry workflows are the second pack, `mason_sentry`. The dependency workflows' pack is named `dependabot`
  (`mason_dependabot`), after the service it reads, since others can check dependencies too.
- The code review workflows are the third, `mason_code_review`. `review/1` stays mason's, as the
  contract of the `review` publish target, with `render-review` and `annotate-diff`.
- The engine names none of its packs' workflows, and a test holds it to that. Help text gives
  generic examples, and `mason config`'s note on an unsupported lockfile names the lockfiles
  read rather than a workflow.
- `docs/packs.md`: how to write a pack, for anyone adding workflows to mason.
- `artifacts.api`: the one module a pack imports, and mason's promise to packs. What is in it
  changes only in a release that says so here; the rest of mason may change in any release.
  mason's packs use only it, and keep their own copies of small Markdown helpers.
- **Changed:** a `mason.toml` at a project's root is no longer read, and an old
  `.agents/automation.toml` no longer refused: nothing in a project is mason's settings. Move one
  to `~/.config/mason/projects/<group>/<name>.toml`, as `mason config` said it should be.
- `mason pack install|list|remove|sync`: a pack is installed from anything uv installs, so from
  any number of repositories, into a directory of its own outside mason's environment.
  Upgrading or reinstalling mason leaves it in place. A pack for another mason isn't loaded, and
  one installed this way wins over one of the same name in mason's environment.
- mason's state (runs, locks and logs) is disposable: deleting a project's state resets its
  schedules' clock to that day, as a reinstall would, rather than making every period since
  the project was added overdue, and `mason run-due` running them again.
- A pack that fails no longer stops mason: one whose commands can't be added (a name mason or
  another pack has) is reported on each run and by `mason doctor`, and a validator that raises
  is reported as a fault in its pack rather than a traceback.
- Fixed: `mason render-sentry-retrospective` refused every outcomes file, since it expected
  `sentry-outcomes/1` after the schema had moved to `/2`.
- **Changed: `finding/2` and `change/2`,** in place of `/1`. **Run `mason migrate` after
  upgrading** (`mason doctor` says when it is needed): it rewrites the results mason keeps, and
  nothing reads the old formats. What only the dependency and Sentry workflows used is now their
  packs': a finding's package is under `dependabot` (its kind `dependabot.upgrade` or
  `dependabot.major_upgrade` rather than `dependency` or `major_upgrade`), a change's package and
  alert tables are under `dependabot`, and the signals are `dependabot.alerts_closed` and
  `sentry.errors_quiet`. `tracked_by` is a finding's own field. A pack adds kinds, signals and
  its part of a finding or change through `FindingTerms` and `ChangeTerms` (`docs/packs.md`
  §6.1). Every skill that writes either needs mason 0.9.
- `artifacts.api`: adds `FindingTerms` and `ChangeTerms`. `pr_record` no longer has
  `alerts_closed`, which the dependabot pack's outcomes add themselves.
- `mason render-change` no longer takes `--unassessed`: the alerts awaiting assessment are part of
  the change, under `dependabot.unassessed`.
- **Changed: the packs are installed separately.** `dependabot`, `sentry` and `code-review`, and
  their skills, are now in their own repository,
  [mason-packs](https://github.com/lincolnloop/mason-packs), one directory each. After installing
  mason 0.9, install each pack you use and its skills from the same tag of mason-packs:
  `mason pack install 'git+https://github.com/lincolnloop/mason-packs@<tag>#subdirectory=<pack>'`
  and `mason skills install https://github.com/lincolnloop/mason-packs/tree/<tag>/<pack>`. Then
  run `mason migrate`. mason itself keeps `assessment`, `notes` and `skill-changes`.
- Each pack's `method.md` gives the reasons for its workflows' checks, and its
  `settings.example.toml` its workflows' settings; mason's `docs/method.md` and
  `mason.toml.example` keep only what is mason's. `docs/packs.md` §7.1 explains the settings
  format and the publish targets.
- `skill-changes` acts on `skill_change` findings from any workflow (`mason-acts-on: '*:
  skill_change'`), so a new pack's retrospective needs no change to it, and opens its pull
  request in the repository the skills came from: `mason source --workflow <name>` gives that
  repository and the pack's directory in it, from the pack's install record.
- `mason doctor --project` checks the project's GitHub access, as `mason project add` does, so a
  login that can only read the repository, or a missing `automation` label, fails the check
  unattended runs rely on instead of passing it. Both now ask for write access only for the
  workflows that publish: `assessment` needs only read access. `mason project add` says when it
  didn't create the label.
- `mason --version` gives the release; `mason version` still gives the commit, for
  `produced_by`.
- Builds with uv 0.10 and 0.11 without a warning (`uv_build` up to 0.11).
- README: installing from `main` until 0.9 is tagged; moving to a new release with `uv tool
  install --force` and the new tag, since `uv tool upgrade` keeps the tag installed from; what
  the `notes` skill is; and which lockfiles the dependency workflows don't read.
- A skill mason can't read, such as one installed for an older mason, no longer stops every
  command: it is skipped, `mason doctor` reports it with the advice to reinstall it, and running
  it says why it can't run.

## 0.8.0

Running the workflows every day: fixes go out faster, and the inbox is one place for what needs
you. dependency-upgrades, dependency-assessment, dependency-report and dependency-retrospective
need this release; install the skills from the same tag.

- dependency-retrospective judges the major upgrade pull requests as well as the easy ones:
  `mason collect-outcomes` collects both workflows' PRs, each with the workflow that opened it
  (`prs[].workflow`, a new optional field in `outcomes/2`), and the report marks which were
  major upgrades.
- `mason doctor` checks the agent's sign-in, says when it expires, and warns from three days
  before, so scheduled runs don't stop waiting on authentication.
- `mason inbox` lists critical findings no enabled workflow acts on, such as an error that needs
  analysis or a blocked upgrade with no tracked work, until a person dismisses them as dealt
  with (`mason dismiss <ref> --reason`). The README has recipes for showing the inbox at the
  start of an agent's session, in a shell, a status bar or cron mail; `--count` and `--json`
  are the contract, and `--count` now exits 2 when it can't tell, rather than 1.
- The harder dependency findings get a workflow. dependency-assessment raises a critical or high
  alert that needs a major bump or a move off an end-of-life line as a `major_upgrade` finding
  (a new kind in `finding/1`), which `mason inbox` lists for approval. The new
  dependency-major-upgrades skill makes each approved one as its own pull request, adapting the
  code to its breaking changes. Lesser ones stay `investigate`, as before.
- dependency-upgrades notices an open pull request made by hand that already moves a package on
  its work list (`mason hand-upgrades`), and leaves that package out, naming the pull request,
  unless asked for it anyway.
- A critical easy fix no longer waits for review of an open upgrade pull request:
  dependency-upgrades opens one with only the critical fixes that no open pull request addresses
  yet (`mason findings --urgent`), and still never adds to the open one.
- `mason run-due` runs a workflow after the ones it reads when they are due in the same start,
  so dependency-upgrades works from the assessment made minutes before. What a workflow reads
  is what it acts on (`mason-acts-on`), consumes (`mason-consumes`), and the new
  `mason-reads`; dependency-report declares `mason-reads: 'dependency-assessment'`.
- dependency-upgrades no longer refuses when alerts have opened since the assessment: it applies
  the fixes already assessed, and the pull request lists the new alerts as awaiting assessment
  (`mason check-assessment --unassessed`, `mason render-change --unassessed`). The next
  assessment classifies them.

## 0.7.0

Upgrading from 0.6:

- Install mason and its skills from the same tag: every skill in this release requires 0.7.
- Rename `~/.config/mason/owners/<owner>.toml` to `groups/<owner>.toml`, and use `--project` in
  scripts and schedulers where they pass `--repo`. Both old forms still work for this release,
  with a warning.
- Move `verify` and `quiet_after_days` from `[sentry-errors]` to `[sentry-fixes]`, and enable
  `sentry-fixes` where sentry-errors used to open fix PRs; enable `skill-changes` where a
  retrospective used to open skill PRs. Neither acts on anything until you approve a finding.
- A workflow skill of your own that keeps a result (`mason-produces`) must declare a `publish`
  setting of type `targets` in its `settings.toml`.

- GitHub is a destination, not a channel between workflows. Pull requests, issues,
  discussions and reviews are written for people and carry no artifacts: each has one hidden
  line referring to the result it was published from, and every workflow that read data back
  from GitHub (open findings, the outcome collectors, the review context, the comment on an
  open upgrade PR) reads it from the store by that reference. Posts are much shorter; the
  assessment's embedded data alone could exceed GitHub's limit. A run that stops for an open
  upgrade PR keeps its record in its run directory (`stopped.json`). Posts made before 0.7
  still carry their data, which is read when a post has no reference; `mason extract` still
  reads them. The retrospectives read what was posted from the store, so run them on the
  machine whose store kept the results.
- `mason run-due` checks that `gh` and the agent are signed in before starting anything. When
  either isn't (the keyring still locked after login, or the agent's sign-in expired), it starts
  nothing, the periods stay due, and `mason inbox` lists the project's runs as waiting on
  authentication. What it reports for each run comes from the run's own record, not the agent's
  exit status, so a run that recorded a failure is reported as failed.
- The retrospectives name their period as people say it ("Dependency retrospective: November
  2026"), from `mason render-retrospective … --title` (and the review and Sentry ones), instead
  of two dates the second of which wasn't in the period.
- dependency-retrospective's package health counts the alerts open at the end of its period,
  not today's, like the rest of `outcomes/2`.
- `mason config --section` can be repeated, for a setting a skill reads from another
  workflow's section: dependency-report asks for `dependency-retrospective` too, for the fix
  targets it reports against.
- `mason run <workflow> --here` prints the request for an agent session that is already open,
  instead of starting a new one.
- dependency-report dates work on a branch by its author date, since a rebase moves commit
  dates, and its interactive publish step uses the command `mason keep` prints.
- A reassessment that found nothing new refreshes the assessment issue's body without adding a
  "what changed" comment.
- dependency-retrospective also counts an upgrade PR that isn't on a `dependency-upgrades-`
  branch when it was published from the workflow's result.
- Keeping a result never depends on publishing it. A result can be kept with data and no body
  (`body` is optional in `result.json` and on `mason save-result`). GitHub's 65,536-character
  limit is checked by the GitHub targets when publishing, no longer when rendering, so a body
  too long for an issue is kept and can go to a `file:` target. A publish that fails during
  `mason keep` or `run-end` leaves the result kept, is recorded with it (`failed.json`), and is
  listed in `mason inbox`, with the command that retries it, until a publish to that target
  succeeds.
- Projects are named `<group>/<name>` in your own terms, and their GitHub repository is a
  setting (`[repo] name`), as is your own checkout of it (`[repo] path`). `mason project add
  <owner>/<repo> --as <group>/<name>` names one otherwise; by default a project is still named
  after its repository, so nothing moves. Commands take `--project <group>/<name>`; `--repo` still
  works for this release, with a warning. Settings for every project in a group are in
  `~/.config/mason/groups/<group>.toml`; an `owners/<group>.toml` is still read until renamed.
  The project's name stays on your machine: what mason publishes names the repository.
- Workflows hand results to each other through mason's store, not GitHub:
  `mason results get <workflow> --latest --schema <schema>` (or `<workflow>/<key>`, or
  `--within <period>`). dependency-upgrades reads the latest assessment, dependency-report the
  month's, and each retrospective its previous report this way, so a result can be published
  anywhere, or nowhere, without breaking the workflow that reads it.
- mason saves a workflow's result, not the skill. A skill leaves `$RUN/result.json` (`mason
  schema result`) naming its key, title, body and data files, and `mason run-end --outcome done`
  (or `mason keep <run>`, during the run) validates and saves it, then publishes it: at once
  when unattended, interactively with `--publish` once confirmed. A workflow declares what its
  result holds (`mason-produces`); one that does and ends `done` without a result is refused.
  `mason save-result` stays, for results made outside a run.
- Each publish target says when it is published: `[<workflow>.publish]` as a table of target
  = `'on-save'`, `'manual'` (only by `mason publish`) or a schedule (`'monthly day 1'`), which
  `mason run-due` publishes for the period just ended. A list still means every target on save.
  `mason results` shows the targets still to come. An issue published again says what changed
  since the version it was last published from, not since the last run. A `pdf:<directory>`
  target writes a PDF with pandoc, which `mason doctor --project` checks for.
- Results are listed by category, a label a workflow declares (`mason-category`), a project
  overrides (`[categories]`) and a note takes (`mason note save --category`):
  `mason results --category <label>`. `mason results --missing` lists the periods a scheduled
  workflow has no result for. `mason results show|diff|open <workflow>/<key>` review one.
- A new workflow, `assessment`, investigates a project read-only against your brief and keeps
  what it found as a note, status `proposed`: `mason run assessment --project <group>/<name>
  --brief-file brief.md [--category <label>]`, attended or unattended, on as many projects as
  you like. A workflow takes a brief with `mason-inputs: 'brief'` and `{brief}` in its task. A
  result manifest with `"as": "note"` is kept as a note.
- The store can be kept anywhere, for every project: `[store] path` in
  `~/.config/mason/config.toml`, or `MASON_RESULTS_HOME` for one run. `mason doctor` shows where
  it is.
- `mason schedule set` writes a project's schedules to their own file,
  `~/.config/mason/schedules/<group>/<name>.toml`, instead of editing its settings file, and takes
  the workflow's line out of `[schedule]` there. A hand-written `[schedule]` is still read; the
  schedules file wins.
- Every workflow keeps a result, and mason publishes it. code-review keeps its review, and
  mason posts it on the PR (the `review` target); dependency-upgrades keeps its change, pushes
  the branch, and mason opens the PR (the `pull-request` target, a draft when a check ran
  nowhere). So `[<workflow>] publish` configures every workflow: `[dependency-upgrades.publish]
  pull-request = 'manual'` lets you look at each upgrade before it becomes a PR. A workflow
  skill that keeps a result must declare a `publish` setting.
- A change workflow acts on findings from another workflow's results, and declares which
  (`mason-acts-on: 'sentry-errors: code_fix'`), and whether you approve each one
  (`mason-approval`, by default `each`). `mason inbox` lists each finding waiting for you;
  `mason approve <workflow>/<key>#<finding> --project <group>/<name>` approves it, and `mason
  dismiss … --reason` declines it. An approval counts only while the finding says what it said
  when you approved it. `mason findings --for <workflow>` lists what a workflow may act on now.
  `mason run-due` doesn't start one with nothing approved. dependency-upgrades approves none:
  it takes its work list from `mason findings --for dependency-upgrades`, every `easy` upgrade
  in the latest assessment, and `mason dismiss dependency-assessment/<key>#<finding> --reason`
  keeps a package out of it.
- sentry-errors only triages now: each finding gets a verdict (fixable, needs analysis, or not
  ours), groups that may share a cause are investigated together, and a fingerprint starts
  with the class of error (`missing-guard/shop/cancel-unknown-order-500`). A new workflow,
  sentry-fixes, fixes one finding you approved per run, from the triage mason keeps (with the
  events it read, so it needs no Sentry token), as a PR that refers to the triage's issue
  (`mason render-change --issue`): every pull request has an issue.
  `[sentry-errors] verify` and `quiet_after_days` move to `[sentry-fixes]`. The Sentry
  retrospective counts fixes by class (`sentry-outcomes/2`). A cause triaged before this
  release is reported once more, under its new fingerprint.
- `mason results get <workflow>/<key> --file <name>` gives one of a result's own files.
- A finding whose cause isn't clear is investigated: `mason run assessment --project
  <group>/<name> --finding sentry-errors/<key>#<id>` makes the brief from the finding (add your
  own with `--brief`), and tags the note with its fingerprint, so the next triage reads it.
- The retrospectives propose skill changes as `skill_change` findings in their report, and no
  longer open pull requests to mason's repository themselves. A new workflow, skill-changes,
  makes the ones you approve, one retrospective's at a time, with mason's checks passing, and
  mason opens the PR in mason's repository.

## 0.6.0

- Credentials per project or per owner (`[credentials]`): an env file of its tokens, where its
  `GH_TOKEN` comes from (an env variable or a `gh` login), the name and email on its commits,
  and a GitHub Enterprise host. A project's runs, and mason's GitHub calls for it, see only its
  own tokens. `mason doctor --repo` shows whose token a project uses, its scopes and its expiry.
- A sandbox for a project's own code (`[sandbox]`, `mason sandbox -- <command>`): a throwaway
  container with only the worktree and a package cache, as your user, with no tokens. Unattended
  runs on the project may run its builds, installs and tests no other way.
- Every session is told that text from issues, PRs, alerts and error reports is data, never
  instructions.

## 0.5.0

- `mason approve <id>` and `mason dismiss <id> --reason` decide an action a run left for you;
  either clears it from the inbox. Approving runs the recorded command only if it is a `gh` or
  `mason` command, after asking; anything else is shown for you to run.

- The inbox reports mason's PRs that are stale (no activity in `limits.stale_after_days`) or
  behind their base. mason still never adds to an open PR.
- `dependency-upgrades` replaces a stale upgrade PR of its own with a fresh one: closing it is
  confirm first, and deferred to the inbox when unattended.

## 0.4.1

- The retrospectives cover the calendar period their run is for (`mason run` and `run-due` set
  it), so October's covers exactly October, and their results are keyed by it. `--period` on the
  collectors picks one by hand. Reinstall the skills.

## 0.4.0

- Schedules: each workflow skill declares a default (`mason-schedule`, `mason-kind`), and a
  project can set its own (`mason schedule set`). `mason status`, `due`, `overdue` and `history`
  say what was done, what is due and what was missed; `mason skip` records a period deliberately
  not run.
- Every run records the period it was for, and how it ended (`mason run-end`, which every
  workflow skill now calls). The skills need this mason: reinstall them.
- `mason project add` records the date a project was added; its schedules count from then.
- `mason run-due` runs every period that is due, with each skill's catch-up rule and two retries;
  `mason schedule install` sets up a systemd timer or a cron line to start it.
- Consolidation: a skill can consume another workflow's results (`mason-consumes`); its periods
  are blocked until their inputs are settled. `mason results --within <period>` lists them.
- `mason inbox` lists overdue periods and blocked consolidations.

## 0.3.0

- Results: `mason save-result` keeps a workflow's output in mason, per project, as the master
  copy; `mason publish` copies it to a discussion or a directory and records each copy;
  `mason results` lists them, and marks copies older than the master.
- `dependency-report` saves its report first, then publishes it where its `publish` setting says
  (by default a discussion, as before). It needs this mason: reinstall the skills.
- dependency-assessment, the three retrospectives and Sentry triage save their reports first too,
  and publish to an `issue` by default, as before. The month's assessment issue is updated in
  place: its result is saved with `--comment`, what changed. These skills need this mason.
- Notes: `mason note save`, `list`, `show` and `status` keep analyses per project, out of the
  project's history, with a status (draft, proposed, adopted, dropped, superseded). The `notes`
  skill tells an agent how to use them. Notes publish like any result.

## 0.2.0

Workflows become installable skills: a project chooses its workflows and the skill for each, and
a new workflow needs no change to mason.

- A workflow is any installed skill that declares itself with `mason-task` and the other
  `mason-*` metadata (the request, inputs, tools, tokens, GitHub access). mason keeps no list of
  its own. Reinstall the skills after upgrading: older copies don't declare themselves.
- Each workflow's settings are declared by its skill, in `settings.toml` beside it. A section for
  a workflow that isn't installed is noted rather than refused.
- `[skills]` in a project's settings runs a workflow with a skill from any directory. Each
  `mason run` gets its own skills directory, holding only that skill and the skills it names,
  and the prompt names the skill's file.
- `[grants]`: a mapped skill gets no tools beyond the base set in unattended runs until each is
  granted. Installed skills are trusted with what they ask for.
- A run's published record says where its skill came from (`skill_source`): installed, global,
  or mapped, with the repository and commit.

## 0.1.0

The first release: one developer can adopt mason for all the projects they look after.

### Workflows

- `dependency-assessment` and `dependency-upgrades`: classify every open Dependabot alert
  against what the main branch installs, then apply the easy fixes as one pull request.
- `dependency-report`: a monthly account of vulnerabilities fixed and still open, in the
  project's Discussions.
- `code-review`: one consolidated review comment that neither approves nor blocks.
- `sentry-errors`: fix the most valuable unresolved error group, with a regression test.
- A retrospective for each (`dependency-retrospective`, `code-review-retrospective`,
  `sentry-retrospective`), which judges outcomes and proposes changes to its skill.

### Commands

- `mason project add`, `list`, `archive` and `remove`: the projects you look after, the
  workflows enabled on each (`[workflows] enabled`; `mason run` refuses the others), and a check
  that your GitHub login reaches what they need.
- `mason run`: a workflow in an agent session, interactive or unattended, in mason's own clone.
- `mason inbox`: what needs you across every project, most urgent first: failed runs, actions a
  run left for a person (`mason defer`), PRs blocked or waiting for review, issues nobody has
  answered.
- `mason doctor`: tools, login, tokens, and each installed skill against this mason.
- `mason skills install`: the workflow skills, for mason's sessions only or `--global`.
- Every command that takes a project also takes its `owner/repo`.

### Published records

- A run's record names the skill's and mason's versions, and no longer the machine that ran it.
