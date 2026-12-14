---
status: planned
updated: 2026-12-14
---

# Roadmap

What is planned for mason, release by release. mason as built is described in `design.md`,
`workflows.md` and `packaging.md`; what was released is in `CHANGELOG.md`, and the work in
progress, with the decisions made along the way, is recorded in mason's journal. A milestone's
design is written here until it is built; then it moves into the design documents, and the
milestone leaves this page.

## 0.7.0: the store as the only channel

On the main branch as `0.7.0.dev0`. Running the dependency workflows for real, on a schedule,
showed that the store isn't yet the only channel between workflows: an assessment too long for a
GitHub issue was never kept, so the upgrades had nothing to work from and two critical fixes
waited. Before the tag:

- **GitHub is a destination, not a channel between workflows.** Issues, pull requests,
  discussions and reviews are written for people, as the public record of results and intent.
  Workflows pass data to each other only through the store. Each post keeps one hidden
  reference back to it (the result's address and run), and no schema is published for posts.
  Delivering in a destination's own format is still fine, such as the review API's payload with
  line comments. This reverses `packaging.md` principles 3 and 6 and `design.md` §3, which are
  rewritten when it is built.
- **Keeping doesn't depend on publishing.** A result can be kept with data and no body; a
  body's length is the target's limit, checked when publishing, not when rendering; a publish
  that fails leaves the result kept, and is listed in `mason inbox` until it succeeds.
- **One reference instead of embedded artifacts** in every rendered post, and posts short enough
  to read. A daily assessment adds no "what changed" comment when nothing changed.
- **Every reader of GitHub data reads the store:** the open findings, the packages to check,
  the outcome collectors (which lose a pull request with no embedded change today), the comment
  on an open pull request a run stops for, and the review context. "What did mason put in this
  pull request?" is answered from the store's publish records, by its URL.
- **`mason run-due` reports what happened,** from the run's record rather than the agent's exit
  status, and **checks sign-in before starting a run:** when `gh` or the agent can't
  authenticate, it starts nothing, keeps the period due, and says it is waiting on
  authentication.
- **Smaller fixes from the same use:**
  - a retrospective's package health as of the end of its period, not today;
  - a retrospective's title naming the period plainly ("November 2026");
  - author dates, not commit dates, for work as of a date, since branches get rebased;
  - `mason config --section` including the settings a skill is told to read from another
    workflow's section;
  - the publish command `mason keep` prints matching the skill's;
  - `mason run --here`: the request and paths for an agent session that is already open to
    follow, instead of starting a new one.
- The version set to `0.7.0`, and the changelog's heading.

## 0.8: running for real

What a developer running the workflows every day needs: fixes out faster, and one place that
says what needs them.

- **Faster dependency fixes:**
  - the upgrades apply the assessed easy findings when alerts have opened since the assessment,
    listing the new ones in the pull request as awaiting assessment, rather than refusing;
  - `mason run-due` runs a workflow after the one it reads, when both are due, so the upgrades
    follow the assessment in the same heartbeat; a workflow declares what it reads;
  - a critical easy fix gets its own pull request while another upgrade pull request waits for
    review;
  - the upgrades notice an open upgrade pull request made by hand for the same packages, and
    leave it alone unless asked.
- **The harder dependency findings:** critical and high major bumps and end-of-life lines go to
  `mason inbox` when assessed, and a change workflow makes a major bump once a person approves
  the finding, as `sentry-fixes` does for errors. `mason-acts-on` matches a finding's kind, so a
  major bump needs a kind of its own.
- **One queue of what needs the developer:** `mason inbox` lists critical and high findings
  that need a person, failed and overdue runs, and runs waiting on authentication, the same on
  Linux, macOS and Windows. How an agent or a shell shows it at the start of a session is
  documented as recipes, not installed; the contract is `mason inbox --json` and `--count`.
- **Unattended sign-in that lasts,** with credentials kept in the desktop keyring, never in a
  file; `mason doctor` warns before a sign-in expires. Needs research first: whether the agent
  can renew its sign-in from the keyring without a long-lived token.
- **Escalating what has a deadline,** such as a critical alert heading past its target or a run
  that keeps failing, by a low-noise channel (email, a direct message), with a keyring-held
  credential.

## 0.9: packs, adopted skills and other tools' data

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
- **The pack format:** a Python package adding its commands and schemas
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
  another developer. mason is a developer's tool today (`workflows.md` §13, decision 10).
- **Testing skill changes.** Evaluations against recorded inputs (including prompt injection), and
  trying a change on one project before all of them.
- **Event triggers:** a new critical alert, an opened PR, an error spike, alongside schedules.
- **Other agents:** unattended runs with Codex and others. Codex uses a sandbox rather than a
  list of allowed commands, so its adapter maps the same intent differently.
- **Workflows from the project itself:** a skill committed in the project's `.claude/skills/`,
  with `mason-task`, run as a workflow. It is code more people can change than the developer's
  settings, so it would never be granted tools by default, and `mason doctor` would show its
  commit with the grant.
- **Knowledge skills linked by the mapping:** a project's `[skills]` linking knowledge skills
  into the session, as it does workflow skills; today a review finds them through
  `code-review.knowledge`.
- **Other platforms:** GitLab; Jira or Linear for tracked work. The GitHub calls kept behind one
  module, so a second platform is an addition rather than a rewrite.
- **A view beyond the command line:** a terminal UI or generated HTML page for status and the
  inbox; a portfolio report across projects for a manager or client.
- **Housekeeping:** retention for logs and run directories; migrating stored results and the
  ledger when a schema changes.

## Open questions

- **Backing up the store.** The store is now the only record, in one home directory. The
  leaning: mason commits to a git repository in the store each time it keeps or publishes, and
  a private remote is the developer's choice. That gives a history and a backup without a new
  dependency; syncing between machines stays the developer's tool's job (`workflows.md` §13,
  decision 11).
- **Declaring what a workflow reads** (0.8). A hand-off isn't always one result to one
  workflow: an annual report reads twelve monthly results. The declaration should cover both.
- **Detectors from packs.** A skill's setting can name only a built-in detector. Should a pack add
  its own?
- **Generic findings and changes.** `finding/1`'s kinds and `change/1`'s fields grew with mason's
  own workflows. They should be checked for terms only one workflow uses before other people's
  packs rely on them.
- **Grant storage.** Are grants best in the project's settings, or in a separate file that `mason
  doctor --approve` writes, so a grant is never hand-edited?
- **Credentials by GitHub owner.** A token grants access to a GitHub organisation, not to a
  developer's group. When a group's projects live in several organisations, or one organisation
  serves several groups, should credentials also be looked up by the repository's owner, after
  the project and the group?
- **Hosted runners:** how Claude Code authenticates in GitHub Actions, and whether a
  fine-grained token for a repository in another organisation needs that organisation's approval.
- **`npx skills` is a Node tool.** Node is already a prerequisite for projects with npm lockfiles,
  but not for every project. `mason skills install` hides it, but still calls `npx skills`.
- **Which `npx skills` commands to rely on.** `add`, `update`, `remove` and the global lock are
  stable. `sync` and `install` are experimental, and may change.
- **A project-root `mason.toml`** is still read, with a note to move it. When does mason stop
  reading it?

## Workflow catalogue

Workflows to add as skills, independent of the releases above. Each one becomes worth building
when a project needs it; one that uses only mason's generic commands needs no engine change.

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
| Weekly and monthly consolidation | reports built from other reports (`workflows.md` §11.6) |
