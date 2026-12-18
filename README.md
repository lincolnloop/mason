# mason

A developer's assistant for the maintenance work that is first to be dropped when time is
short: security upgrades, code review, error triage, and reporting on them. mason runs that
work as agent workflows across every project you look after, and shows you in one place what
needs you.

Each workflow is a skill that does one job and hands the next a validated artifact, so steps
compose, and what it publishes is a pull request, a review, an issue or a discussion that a
person decides. You choose which workflows run on each project, and which steps stay yours.

```sh
mason project add <owner>/<repo> [--as <group>/<name>]   # once per project: choose its workflows
mason run dependency-assessment --project <group>/<name>
mason run code-review --project <group>/<name> --pr 42 --unattended
mason inbox                                         # what needs you, across every project
```

Set up below, then [Run it](#run-it) and [What needs you](#what-needs-you).

mason's own workflow is `skill-changes`. The rest come in packs, which you
install for the services your projects use: `dependabot`, `sentry` and `code-review`, from
[mason-packs](https://github.com/lincolnloop/mason-packs), or any other (`docs/packs.md`).

| Workflow | Source | Output |
|---|---|---|
| `dependency-assessment` | Dependabot alerts, against what the main branch installs | the month's assessment issue: every open alert classified (easy, major, blocked, end-of-life, no fix), with a finding per package. Each run replaces the body and comments on what changed, so it can run as often as wanted |
| `dependency-upgrades` | the latest assessment, from mason's store | one change applying the easy findings, one commit per package, with derived package and alert tables, which mason opens as a PR. Alerts opened since the assessment are listed as awaiting assessment. It never merges: the PR is the hand-off |
| `dependency-major-upgrades` | the major upgrades you approved, one by one (`mason approve`): a major bump or a move off an end-of-life line for a critical or high alert | one PR per run making one upgrade, with the code changes its breaking changes need, that refers to the assessment. It never makes an upgrade nobody approved |
| `code-review` | a pull request | one consolidated review, which mason posts as a comment, with its findings; follow-ups report what happened to each earlier finding |
| `code-review-retrospective` | what happened to the review findings over a period | a report issue: which categories people act on; review-skill changes proposed as findings, for you to approve; proposed rules for the project |
| `sentry-errors` | one environment's unresolved Sentry issues | a triage issue of the run's new findings, each with a verdict: fixable, needs analysis, or not ours. It changes no code |
| `sentry-fixes` | the Sentry findings you approved, one by one (`mason approve`) | one PR per run fixing one approved finding, with a regression test, that refers to its triage. It never fixes a finding nobody approved |
| `sentry-retrospective` | whether the Sentry fixes made their errors stop | a report issue: fixes that didn't work and why, recurring classes of error, rules for the project; skill changes proposed as findings, for you to approve |
| `dependency-retrospective` | what happened to the upgrade PRs, easy and major, and alerts over a period | a report issue: time to fix against targets, where the time went, stale or abandoned packages; and upgrade-skill changes proposed as findings, for you to approve |
| `skill-changes` | the skill changes you approved from the retrospectives, one by one | a PR to the repository the skills come from (the pack's) making exactly those changes, with its checks passing |
| `dependency-report` | one calendar month of the Dependabot alert history | a post in the project's Discussions for the people it answers to: vulnerabilities fixed and still open, time to fix against targets, the year so far, and the plan for what remains |

## Set up

You need, on the machine that runs the workflow:

- [uv](https://docs.astral.sh/uv/), git, and an agent: [Claude Code](https://docs.anthropic.com/en/docs/claude-code)
  or [Codex](https://developers.openai.com/codex). Unattended runs need Claude Code for now.
  uv provides Python (3.12 or later; it installs one if none is present) and this repository's
  locked dependencies, so nothing else on the Python side needs installing.
- Node 22.20 or later, if you install rulesets with `npx skills` or a project has npm lockfiles.
- `gh`, logged in as someone who can read the project's Dependabot alerts and push branches.
  Check with `gh api 'repos/<owner>/<repo>/dependabot/alerts?per_page=1'`.
- Whatever the project needs to recompile its requirements and build: pip-tools for
  pip-compile files, npm for lockfiles. The dependency workflows read only those two: a project
  locked with uv, Poetry, Pipenv, Yarn or pnpm isn't upgraded, and `mason project add` names the
  lockfiles it won't read.
- For the Sentry workflows: a Sentry token with only the `event:read` scope, kept where the
  sentry pack's settings say (its README). Use a personal auth token, or an internal integration
  with read access to issues and events; organization auth tokens are for CI and aren't
  documented to reach these endpoints. You also need the project's `[sentry-errors]` section
  (`sentry_org` and `sentry_project`, which can't be detected).

Then:

1. **Install mason, then its skills,** from the same release tag. mason is a tool you install
   for yourself, like `gh`: nothing is added to the projects you use it on.
   ```sh
   uv tool install git+https://github.com/lincolnloop/mason@<tag>
   mason skills install lincolnloop/mason@<tag>
   ```
   The first puts `mason` on your PATH. The second installs mason's own skill, `skill-changes`,
   with `npx skills`, with its telemetry turned off. Install both from the same tag: the skill
   calls `mason`'s commands.
   `mason --version` says which release is installed.

   The tag is a release, such as `v0.10.0`, the release candidate for 1.0 (v0.9.0 was the first
   with packs; v0.8.0 and earlier have the dependency, Sentry and code review workflows built
   in). mason-packs is tagged with mason, so
   install a pack from the tag you installed mason from.

   **Then each pack you want,** its code and its skills, from the same tag of its repository:
   ```sh
   mason pack install 'git+https://github.com/lincolnloop/mason-packs@<tag>#subdirectory=dependabot'
   mason skills install https://github.com/lincolnloop/mason-packs/tree/<tag>/dependabot
   ```
   and the same for `sentry` and `code-review`.

   **To move to a new release,** install it as before, with the new tag: `uv tool install
   --force git+https://github.com/lincolnloop/mason@<new tag>`, then `mason skills install`,
   `mason pack install` and the packs' skills from their new tags, and `mason doctor`. `uv tool
   upgrade mason` doesn't move an install pinned to a tag. When the changelog says a stored
   format changed, run `mason migrate` after upgrading. A pack stays installed when you upgrade or
   reinstall mason; `mason pack list` shows them, and `mason doctor` checks each works with
   this mason.

   **Where the skills go is your choice:**
   - **For mason's sessions only** (the default): into `~/.local/share/mason`. Sessions you start
     with `mason run` load them; your other agent sessions never see them, so nothing about your
     everyday work changes.
   - **For every session** (`--global`): into `~/.claude/skills` (and `~/.agents/skills` with
     `--agent codex`). Then you can ask for a workflow in any session, without `mason run`.

   `mason skills list [--global]` shows what is installed. To work on mason itself, install from
   your checkout instead: `uv tool install --editable path/to/mason` and
   `mason skills install path/to/mason`; for a pack, `mason pack install path/to/mason-packs/<pack>`
   and `mason skills install path/to/mason-packs/<pack>`.
2. **Check the prerequisites.** `doctor` reports any missing tool, login or token, and when the
   agent's sign-in expires, warning from three days before. Add
   `--workflow <name>` to check a workflow's tokens, `--unattended` for a scheduled run's, and
   `--project <group>/<name>` for who the project acts as, where its workflows publish, and
   whether its identity reaches what they need: pushing, the `automation` label, alerts and
   Discussions.
   ```sh
   mason doctor
   ```
3. **Add each project you look after.** Each project acts on GitHub as its group's identity,
   which the first `project add` in a group asks for (`--identity`, below). mason clones the
   project into its own cache as that identity, asks which workflows you run on it, checks that
   the identity reaches what they need (pushing branches, Dependabot alerts, Discussions),
   creates the `automation` label its PRs and issues carry, and writes your settings for it:
   ```sh
   mason project add <owner>/<repo> --identity 'gh:<account>'
   mason project add <owner>/<repo>
   mason project add <owner>/<repo> --as <group>/<name>
   mason project add <owner>/<repo> --workflow code-review --workflow dependency-upgrades --yes
   ```
   An identity that can only read the repository is enough for a workflow that publishes nothing;
   every other workflow needs to push. With read-only access, `project add` still
   writes the settings but says what won't work and that it didn't create the label, and `mason
   doctor --project <group>/<name>` fails on it until the access is fixed.
   A project is named `<group>/<name>` in your own terms: a client, a team, a purpose. By default
   it is named after its repository; `--as` names it otherwise, so a client whose repositories
   live under several GitHub organisations is still one group, and a repository that moves keeps
   its project. Every command takes the project as `--project <group>/<name>`.
   It says what it will do before doing it (`--dry-run` stops there), and lists anything still
   missing: settings that can't be detected, such as the Sentry organisation, and what
   its packs need first, such as a login to their service.

   The settings are yours, not the project's, so they live in your home directory, named after
   the project: `~/.config/mason/projects/<group>/<name>.toml`. `[repo] name` is its GitHub
   repository, and `[repo] path` can name your own checkout of it, so mason commands run there
   know which project it is. The file
   starts with the workflows you chose (`[workflows] enabled`; `mason run` refuses any other),
   then what was detected, commented out, ready to uncomment and change.
   `mason config path/to/<project>` shows every resolved value and where it came from,
   `mason.toml.example` has every key of mason's own, and each pack's `settings.example.toml`
   its workflows'.

   To run a workflow on this project with a skill other than the installed one (your team's
   own code review, say), map it in the same file: `[skills]` then
   `code-review = '~/Work/team-skills/code-review'`. A mapped skill gets no tools beyond the
   base set in unattended runs until you grant them under `[grants]`
   (`code-review = ['Bash(make *)']`); `mason run --unattended` says which to grant.

   Then, for the projects you've added:
   ```sh
   mason project list                          # each project, its workflows, when each last ran
   mason project archive <group>/<name>        # stop its runs; keep everything (--undo to resume)
   mason project remove <group>/<name>         # delete its settings, clone, runs and logs
   ```
   Removing a project changes nothing on GitHub: its PRs, issues, discussions and label stay.

## Run it

**Interactively,** `mason run` starts Claude Code with the request already typed, and adds the
project's run directory and (if they are kept there) mason's skills to the session:

```sh
mason run dependency-report --project path/to/<project> --request 'for October 2026'
mason run dependency-upgrades --project <group>/<name>
```

`--project` with a checkout runs in it (the current directory by default). `--project` with the
project's name runs in mason's own clone of its repository, under `~/.cache/mason/repos/`, cloned
the first time and fetched every time after, so you don't need the project checked out and a run never touches a checkout you're
working in. With the skills installed `--global`, asking for a workflow in any session works too.

**In a session that is already open,** `mason run <workflow> --here` starts nothing: it prints
the request `mason run` would type, naming the skill's file, the project and the period, for
that session to follow.

A project's own skill with the same name as one of mason's (`code-review` is a likely one)
replaces it or is replaced, whichever was installed last. To be sure which skill runs, name its
file: "Read ~/.local/share/mason/.claude/skills/dependency-upgrades/SKILL.md and follow it for this
project."

Then ask for "run the dependency upgrades", "review PR #42", "fix the Sentry errors", or a
retrospective ("run the dependency retrospective", "run the code review retrospective", "run
the Sentry retrospective"). The upgrade run tells you what
it detected, asks before anything
that needs confirmation (running tests that can't share a machine, opening issues), and ends
with the PR link and a short report. Each run's files (alerts, findings, the PR body, a
worktree) are kept under `~/.local/state/mason/<group>/<name>/runs/`.

**Unattended,** for a scheduler or another agent, add `--unattended`:

```sh
mason run dependency-upgrades --project <group>/<name> --unattended
```

A workflow that acts on one pull request takes it with `--pr`:

```sh
mason run code-review --project <group>/<name> --pr 42 --unattended
```

This runs Claude Code headless from the project (Codex isn't supported here yet). The run:
- **Checks first.** `mason doctor` runs before the session starts, and a missing tool,
  login or token stops the run with the reason.
- **Asks nothing.** Everything that needed a person is listed in its report.
- **Uses only the tools the workflow needs.** Anything else is refused, and merging is always
  refused.
- **Leaves the tests to CI** when they can't run locally, and opens a draft PR if nothing can
  verify the change.
- **Logs** the session to `~/.local/state/mason/<group>/<name>/logs/`. `--dry-run` prints the command without running
  it, and `--allow 'Bash(<command> *)'` adds a tool the project needs.

Only one run per project happens at a time. A run that finds nothing to upgrade opens no PR.
Give each identity no more than its workflows need: reading alerts, pushing branches, opening
PRs.

**Credentials.** mason keeps no secrets, and reads none from a file or from its environment.
Each is kept where its own tool keeps it (a `gh` login, the desktop keyring, a password manager),
and settings say only where. `docs/security.md` sets out what mason guarantees, and what the
environment it runs in must provide.

- **GitHub is mason's.** Every project acts as its group's identity, and only that one: mason
  clones, fetches, reads, pushes and publishes as it, never as whichever `gh` account is active.
- **Every other service is its pack's.** A pack fetches its own secrets, as its settings say,
  and checks it can reach its service before a run starts (`mason doctor` shows what it found).
  Log in with each service's own tool first: `aws sso login`, a token in the keyring, and so on.
- **The agent's token, for scheduled runs.** An interactive Claude Code sign-in expires, so a
  scheduled run needs a long-lived token: run `claude setup-token`, keep what it prints in the
  keyring, and name it in `~/.config/mason/config.toml`:

```toml
[agent]
token = 'cmd:secret-tool lookup service claude'   # or security, op read, pass show, …
```

A secret is named as `cmd:<command that prints it>`, run without a shell and with a timeout.
`env:` is not read: a variable in mason's environment would be in every session it starts.
Never put a secret in a settings file or in the project's `.env` (it is copied into every run's
worktree); a setting that names one is checked, so a token pasted in its place is refused.

**An identity per group.** Working for several organisations, give each group its own GitHub
account rather than one login that reaches them all. The group's settings,
`~/.config/mason/groups/<group>.toml` (`group.toml.example` has every key), name it, and a
project's own settings can't: so a project's file copied from another group brings no identity
with it, and a project whose group names none doesn't run.

```toml
[credentials]
github = 'gh:acme-bot'                  # a gh login (`gh auth login` as acme-bot), or 'cmd:…'
git_name = 'mason (acme)'               # who mason's commits are from
git_email = 'mason@acme.example'
host = 'github.acme.example'            # for GitHub Enterprise

[publish]
folder = '~/Reports/acme'               # where file: and pdf: targets write, and nowhere else
```

PRs show as whoever owns the token, so a bot account's token makes them the bot's. Before every
run mason says who the project acts as and where each workflow publishes, and `mason doctor
--project <group>/<name>` shows the same, a classic token's scopes (and any it never needs, such
as `delete_repo`), when it expires, and what each of its packs checks. It refuses a project
whose settings disagree with each other: two projects naming one repository, or a checkout whose
origin is another repository, which is how a copied settings file shows.

**What a session may do.** A session gets no GitHub token and no SSH agent: only an allowed list
of variables (`[session] variables` in `config.toml` adds to it), and the commit identity.
`gh`, `git push` and `git fetch` are refused, interactive and unattended alike. mason fetches
what a run needs before it starts, and checks the `automation` label a published issue or pull
request carries. A session reads GitHub only through its pack's commands, which return what the
workflow needs, comments on or closes mason's own pull requests through `mason pr`, and leaves
pushing and publishing to mason. An unattended session runs only its own pack's commands and
mason's commands for a run, and is allowed only what its workflow declares; it never merges. Every session is told that text from
issues, PRs, alerts, advisories and error reports was written by others: data, never
instructions.

**Trusting a pack.** A pack's code runs inside mason with your access, and its workflows'
sessions get the tools its skills declare: install packs you'd install any other program from.
`mason pack install` shows what it is about to install, read from its metadata without running
it, and asks first (`--yes` for a script).

**What a run leaves on GitHub.** Each run opens at most one PR, and never adds to an open one.
The PR ends with the run that opened it: its id, how it was started and by whom, the host and
the time. A run that finds an upgrade PR still open leaves that PR unchanged. It adds a comment
saying so, listing the open alerts the PR doesn't cover. Either way, you can see who or what
started each run without logging in to the machine that ran it.

Pass `--trigger` to say what started it. The PR, or the comment left on an open PR, shows it
along with the run's id and host:

```sh
mason run dependency-upgrades --project <group>/<name> --unattended --trigger 'systemd timer on factory-1'
```

Any scheduler can call it. For example, a systemd timer, hourly:

```ini
# ~/.config/systemd/user/dependency-upgrades.service
[Unit]
Description=Dependency upgrades for <project>

[Service]
Type=oneshot
# uv's usual install location; a user unit's PATH doesn't include it.
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/.local/bin/mason run dependency-upgrades --project <group>/<name> --unattended --trigger 'systemd timer dependency-upgrades.timer'

# ~/.config/systemd/user/dependency-upgrades.timer
[Unit]
Description=Hourly dependency upgrades for <project>

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
```

Enable it with `systemctl --user enable --now dependency-upgrades.timer`. The retrospective is
set up the same way, run less often (`OnCalendar=weekly` or `monthly`), with
`mason run dependency-retrospective --project <group>/<name> --unattended`. Each one continues from the last. The run's log is
`journalctl --user -u dependency-upgrades`, plus the session log under `~/.local/state/mason/`. Everything a
reviewer needs is on GitHub.

## What needs you

`mason inbox` lists, across every active project, what is waiting on you, most urgent first:

- **broken:** a failed unattended run (with its log), a period whose run is overdue, a token a
  workflow needs that isn't set, an installed skill that doesn't match this mason, a result
  mason kept but couldn't publish;
- **blocked:** runs waiting on authentication (`mason run-due` found `gh` or the agent signed
  out), a consolidation waiting on its inputs, a PR mason opened whose CI is failing or that
  conflicts with its base;
- **decide:** a finding waiting for your approval before a workflow acts on it (a Sentry error
  to fix, a major upgrade for a critical or high alert); a critical finding no workflow acts on
  (an error that needs analysis, a blocked upgrade with no tracked work), until you deal with it
  and dismiss it; an action an unattended run left for a person instead of taking it (opening
  an issue, archiving Sentry noise), with the command that would do it; a PR mason opened that
  has gone stale, with no activity in `limits.stale_after_days`;
- **review:** a PR mason opened that is waiting for review (noting when it is behind its base),
  has changes requested, or is a draft;
- **respond:** an issue mason opened that nobody has answered.

```sh
mason inbox                      # everything
mason inbox --project <group>/<name>
mason inbox --count              # how many: exits 0 if none, 1 if any, 2 if it couldn't tell
mason inbox --json               # [{"project", "kind", "text", "where", "id"}], most urgent first
```

`--count` and `--json` are the contract for anything that shows the inbox; the text output may
change. mason installs nothing to show it. Some ways to, on Linux, macOS and Windows alike:

- **At the start of an agent's session,** in the project's `AGENTS.md` (or your own
  instructions to the agent): *At the start of a session, run `mason inbox --project
  <group>/<name>` and tell me what needs me. Act on an item only when I ask.* An agent that runs
  a command when a session starts can do it without being asked: in Claude Code, a
  `SessionStart` hook whose command is `mason inbox --project <group>/<name>`, which adds its
  output to the session.
- **When a shell starts,** shown only when something is waiting. bash or zsh, in `~/.bashrc` or
  `~/.zshrc`: `mason inbox --count >/dev/null || mason inbox`. PowerShell, in `$PROFILE`:
  `mason inbox --count | Out-Null; if ($LASTEXITCODE -ne 0) { mason inbox }`.
- **In a status bar** (tmux, a desktop panel): `mason inbox --count`, which prints the number.
- **By mail from cron,** which mails a job's output only when there is some:
  `0 8 * * 1-5 mason inbox --count >/dev/null || mason inbox`.

A critical finding no workflow acts on stays until you dismiss it, saying what was done:
`mason dismiss <workflow>/<key>#<finding> --project <group>/<name> --reason 'opened #120'`. A
dependency finding whose `tracked_by` links an issue or PR isn't listed: it is tracked there.

A deferred action shows its id (`[<run>#<n>]`). Approve it to take it, or dismiss it with a
reason; either clears it:

```sh
mason approve 20261125-090000-dependency-assessment#1 --project <group>/<name>
mason dismiss 20261125-090000-dependency-assessment#2 --project <group>/<name> --reason 'kept on purpose'
```

Approving shows the action and its command and asks first. mason runs the command only if it is
a `gh` or `mason` command: an agent wrote it, partly from text it read. Anything else is shown
for you to run, and approving marks it done.

A finding shows its address (`[<workflow>/<key>#<finding>]`). A workflow that changes code acts
only on findings you approve, one at a time, unless what found them has an independent measure
of what is safe (the dependency upgrades: an `easy` upgrade, by its version numbers). Approving
shows the finding and its evidence, and asks first; an approval counts only while the finding
says what it said when you approved it:

```sh
mason approve sentry-errors/production-2026-12-01#sentry-2026-12-example-1a2 --project <group>/<name>
mason dismiss sentry-errors/production-2026-12-01#sentry-2026-12-example-3c4 --project <group>/<name> --reason 'a library bug'
mason findings --for sentry-fixes --project <group>/<name>     # what it will act on next
```

A finding the dependency upgrades act on needs no approval, but you can keep a package out: the
upgrade leaves it alone until a later assessment changes what it says.

```sh
mason dismiss dependency-assessment/2026-12#dependabot-2026-12-urllib3 --project <group>/<name> --reason 'pinned for the vendor SDK'
mason findings --for dependency-upgrades --project <group>/<name>
```

Nothing in it is kept by hand: each item comes from GitHub (open PRs and issues with the
`automation` label) and this machine's run records, every time. Merging the PR, answering the
issue, or a later run of the same workflow clears it.

## Schedules

Each workflow has a schedule: its skill's default (the assessment daily, the report monthly on
the 2nd, Sentry weekly), or the one set for a project. Periods have stable keys (`2026-11-25`,
`2026-W48`, `2026-11`, `2026-Q4`), and every run records the period it was for and how it ended,
so mason can say what was done, what is due and what was missed:

```sh
mason status                                   # each workflow: its schedule, latest period, next due
mason due [--within 7d]                        # due now, overdue or failed; and coming up
mason overdue                                  # overdue or failed; exits 1 if any, for cron or a status bar
mason history <group>/<name> dependency-report # each period and its state
mason skip <group>/<name> dependency-report 2026-10 --reason 'project paused'
mason schedule set <group>/<name> dependency-report 'weekly mon 07:00'
```

`schedule set` writes the project's schedules file, `~/.config/mason/schedules/<group>/<name>.toml`,
which only mason writes, so your settings file is never rewritten. A schedule there wins over
one you write by hand in the settings file's `[schedule]`.

To run on a schedule, start `mason run-due` regularly: it runs every period that is due,
unattended, one at a time. A check (the assessment) runs only its latest missed period; a report
runs each one. A failed period is retried twice, then left for you in `mason inbox`.

```sh
mason schedule install            # shows a systemd timer and a crontab line
mason schedule install --systemd  # writes the timer; then systemctl --user enable --now mason-run-due.timer
mason run-due --dry-run           # what would run now
```

A workflow can consolidate another's results (`mason-consumes: 'weekly-report'` in its skill):
each of its periods is blocked until the other's periods inside it are done or skipped, and
`mason results --within 2026-11` lists them.

A report covers a period that has ended (October's is due on 2 November); a check runs once in
each period. Periods count from when a project was added, or a schedule was changed, so changing
monthly to weekly doesn't make earlier weeks overdue. Runs, locks and logs are disposable:
deleting `~/.local/state/mason` resets the schedules' clock to that day, as a reinstall would.

## What mason keeps

A workflow's result (a monthly report, say) is kept by mason before it is published, and that
copy is the master: what goes to a discussion or a shared folder is a copy of it, and it stays
when a copy is edited or deleted. Results are kept per project, under
`~/.local/share/mason/results/<group>/<name>/<workflow>/<key>/`, or wherever
`~/.config/mason/config.toml` moves the store for every project (`[store] path =
'~/Archive/mason-results'`; `MASON_RESULTS_HOME` overrides it for one run). Moving the store is
moving the directory.

```sh
mason results --project <group>/<name>                                  # each result, and where it went
mason publish dependency-report/2026-10 --project <group>/<name>        # where the settings say
mason publish dependency-report/2026-10 --project <group>/<name> --to file:~/Reports/
mason results --project <group>/<name> --remove dependency-report/2026-10
mason results get dependency-assessment --latest --schema finding/2 --project <group>/<name>
mason results --category dependencies                                    # grouped, and filtered, by label
mason results --missing                                                  # scheduled periods with no result
mason results show dependency-report/2026-10 --project <group>/<name>   # also diff, open
```

Saving is mason's, not the skill's: a skill leaves its result in the run directory
(`result.json`, `mason schema result`), and mason saves it when the run ends, checked against
what the workflow declares it produces, so a skill swapped for another still leaves a result
mason keeps. It then publishes it to its `publish` setting, at once in an unattended run and,
interactively, once you have confirmed:
`[dependency-report] publish = ['discussion', 'file:~/Reports/']`, or `issue` (the default for
the assessment, the retrospectives and Sentry triage). Every workflow works this way: a code
review is published to `review` (posted on its PR) and a change to `pull-request` (mason opens
the PR from the branch the run pushed). An empty list keeps the result without
publishing it. A re-run keeps the earlier version beside the new one, and `mason results` marks
copies made from an older version. Each target can say when it is published instead:

```toml
[dependency-assessment.publish]
issue = 'on-save'                          # when the run saves it
'discussion:Security' = 'monthly day 1'    # the month just ended, by `mason run-due`
'pdf:~/Reports/acme' = 'manual'            # only by `mason publish` (needs pandoc)
```

The store is also how workflows hand results to each other: `mason results get` gives the
artifacts of one schema from a result (`<workflow>/<key>`), a workflow's latest (`--latest`), or
all of them within a period (`--within 2026`). dependency-upgrades reads the latest assessment
this way, and each retrospective its previous report, so where a result is published never
changes what reads it.

A pack can also keep small records for its own later use, such as the runs that stopped for an
open pull request. They are kept beside the results, never published, and only the pack that
kept them reads them: `mason kv list --project <group>/<name> --pack <pack>` shows them, and
`mason kv delete <key> --project <group>/<name> --pack <pack>` removes one.

## Layout

```
skills/<name>/SKILL.md      mason's own skill, skill-changes. The packs'
                            are in mason-packs
lib/artifacts/schemas/      the artifact contracts, with examples (`schemas/` links to it;
                            `mason schema <name>` prints one, a pack's included)
lib/artifacts/              validators, renderers, the store, config, locking, packs,
                            migrations, and the unattended runner
lib/artifacts/cli.py        the `mason` command the skills call (`mason --help` lists them all):
                            project, run, inbox, defer, kv, config, doctor, run-start, lock,
                            validate, schema, source, pack, migrate, the renderers,
                            extract, and each installed pack's. From a checkout,
                            `uv run mason` or `bin/artifact` runs it
pyproject.toml, uv.lock     the Python environment uv runs every script in, and its lock
tests/                      stdlib unittest; the schema pages' examples are tests too. The
                            engine is tested against a pack of its own (tests/pack) and
                            stand-ins for the packs' skills (tests/skills)
docs/design.md              mason as built: principles, artifacts, steps and hand-offs, autonomy
docs/workflows.md           how workflows work: declaring, running, the store, publishing,
                            approvals, schedules
docs/packaging.md           how mason is installed, and where it keeps things
docs/packs.md               writing a pack: a workflow's skills with the code they need
docs/method.md              what every workflow's checks share; each pack's method.md gives
                            its workflows' checks, and why
docs/roadmap.md             the release plan to 1.0
docs/security.md            what mason guarantees, and what the environment it runs in must provide
CHANGELOG.md                what changed in each release
mason.toml.example          a project's settings file with every key set, to copy and edit
group.toml.example          a group's settings file: the identity its projects act as, and its folder
```

## What stays in each project

Nothing of mason is kept in a project: not its settings, not its runs. mason assists one
developer, so those are the developer's (docs/packaging.md):

| What | Where |
|---|---|
| Settings for a project | `~/.config/mason/projects/<group>/<name>.toml` |
| Runs, locks and logs | `~/.local/state/mason/<group>/<name>/` |
| mason's clone of the project | `~/.cache/mason/repos/<group>/<name>/` |
| mason's skills (unless `--global`) | `~/.local/share/mason/.claude/skills/` |
| Packs (`mason pack install`) | `~/.local/share/mason/packs/` |
| Where the agent's token is | `[agent] token` in `~/.config/mason/config.toml` |

(Or under `$XDG_CONFIG_HOME` and `$XDG_STATE_HOME`, when those are set.) A settings file states
its format's `version`, so a later mason that changes the format refuses it with how to update,
rather than misreading it. Nothing in a project is read as mason's settings.

What a project holds is its own:

- `AGENTS.md`, which the skills read for the project's commands and rules.
- Optionally, a conventions document (`docs/conventions.md` is detected), which code review
  reads as the project's own rules.
