---
status: as built
updated: 2026-12-14
---

# Packaging and use

How mason is installed, where it keeps its settings and state, and how it is run against a
project, as built. `design.md` describes mason as a whole, and `workflows.md` how workflows
work. The release plan is in `roadmap.md`.

## 1. Principles

1. **The tool belongs to the developer, not the project.** mason assists one developer. A file in
   the project that only that developer's tool reads is noise to everyone else, and two developers
   using different features would fight over it. So nothing of mason goes into a project
   repository: no config file, no workflow file, no run output.
2. **The only shared surface is what gets published:** pull requests, review comments, issues,
   discussions, and wherever else the developer publishes a result. They are what a team sees,
   and they say what was done and why. They are copies: the master of each result is the one
   mason keeps for the developer, until they remove it (`workflows.md` §7). How the work was
   produced, by which tool on whose machine, stays with whoever produced it.
3. **The store's formats are the contract; what is published is for people.** Every result
   mason keeps holds its data in a versioned schema (`schemas/`), which anything can read with
   `mason results get`, including tools that aren't mason. A published item carries no data,
   only a hidden reference to the result it came from, so no schema is published for posts
   (`design.md` §9).
4. **A workflow skill and the commands it calls are one unit.** They change together (a new
   field, a new command), so they are versioned and released together.
5. **Extend before replacing.** A skill takes settings, reads the project's own documents, and
   offers defined extension points. Replacing a whole skill is for a different procedure, not a
   different preference.
6. **Check GitHub for what is already posted where machines could collide.** Whether an upgrade
   pull request is open, or an issue or discussion already has a result's title, is read from
   GitHub, not this machine's records. So two machines, or two developers, running the same
   workflow on one project don't publish twice. What a workflow reads about a post's content
   comes from the store.

## 2. Three layers

| Layer | What | Where |
|---|---|---|
| Engine | the `mason` command: config, collectors, renderers, validators, publishing, locks, the headless runner | installed per developer as a tool, from a release tag |
| Packs | a set of workflows' skills with the commands, schemas and code only they use (§4.5) | each in its own directory, with `mason pack install`, from mason-packs or any other repository |
| Developer state | settings per project, run records, logs, clones and worktrees, and the store of results | the developer's home directory (§5, §6) |
| Published output | PRs, reviews, issues, discussions, files, written for people, each with a hidden reference to its result | the project's GitHub repository, or wherever the settings send a result |

## 3. Installing

mason, and its own skills, from the same release tag:

```sh
uv tool install git+https://github.com/example-org/mason@v0.11.0
mason skills install example-org/mason@v0.11.0            # for mason's sessions only
mason skills install example-org/mason@v0.11.0 --global   # or: for every agent session
```

then each pack the developer wants, its code and its skills (§4.5).

- **The engine** is a uv tool: `mason` on the PATH, in its own environment. It is not a
  dependency of any project. It is installed from a tag, so a new release is installed again
  with `uv tool install --force` and the new tag (`uv tool upgrade` keeps the tag it was
  installed from), and its skills and packs with it.
- **The skills** are installed with `npx skills` (vercel-labs/skills, §4.3). It is already how
  knowledge-skill repositories are installed, it knows where each agent looks for skills, and it
  keeps a lock of what came from where. `mason skills` only runs it in the right place, at a
  pinned version, with its telemetry off.
- **Where the skills go is the developer's choice.** By default they go into mason's data
  directory (`~/.local/share/mason/.claude/skills`, with its own lock), and only sessions started
  with `mason run` load them, through `--add-dir`. A developer who doesn't want mason in every
  agent session, or every project, gets that by default. With `--global` they go where the agent
  loads them for every session, and a workflow can be asked for anywhere. Codex doesn't load
  skills from an added directory, so for Codex `--global` is the only choice for now.
- **Skills call `mason <command>`,** never a path into a checkout, and read a schema with
  `mason schema <name>`.
- **`mason doctor`** checks the prerequisites: the tools, the `gh` login, a workflow's tokens,
  who a project acts as and where it publishes, and each installed workflow skill against this
  mason (§4.2).

## 4. Skills

### 4.1 Two kinds

| Kind | Examples | Calls the engine | Ships |
|---|---|---|---|
| Workflow | every skill in `workflows.md` §12 | yes: its commands and schemas | with mason, same tag |
| Knowledge | a framework's idioms, a project's conventions, a system map | no | from its own repository, installed on its own |

A knowledge skill needs no engine and works in any agent session. A workflow skill does nothing
useful without the engine at a matching version.

### 4.2 Compatibility

Each workflow skill declares the mason versions it works with in its frontmatter, under
`metadata`, the open SKILL.md format's map of strings, so other agents ignore it:

```yaml
metadata:
  mason-requires: '>=0.11,<2'
```

`mason doctor` checks every installed workflow skill. `mason run`, and `mason run-start` (the
first command every workflow skill runs), refuse a skill whose range this mason is outside, with
the command to fix it, rather than failing partway through a run. The range covers the schemas
too: they ship with the engine. A skill that starts using a new command or field raises its
lower bound in the same change.

From 0.11, what skills and packs depend on changes only by addition until the next major
release, with anything removed deprecated for a release first (`packs.md` §9.2). So a range runs
from the release that added the newest thing the skill uses to the next major, and a mason
release that adds nothing a skill uses needs no release of the skill. Before 0.11 each minor
release could break, and ranges stopped at the next minor: 0.11 replaced 0.10's contract with
the security model (`security.md`).

### 4.3 What `npx skills` does (checked 2026-11-19, version 1.8.1)

- **Sources:** a GitHub repository (pinned to a tag or commit with `@`), a local path, a URL, or
  skills shipped in an npm package. It finds `SKILL.md` at a repository's root or under
  `skills/<name>/`.
- **Scope:** per project (`.agents/skills/`, with `skills-lock.json` in the project, meant to be
  committed) or global (`-g`: `~/.claude/skills/`, `~/.agents/skills/` and so on, with a lock under
  the user's state directory). **Global fits principle 1.** A project-scoped install puts a lock
  file and skill links in the project.
- **Links:** each agent's directory gets a symlink to one canonical copy, so an update reaches
  every agent.
- **Same name from two sources:** `skills add` installs one skill per name per agent directory,
  and the last `add` replaces the earlier one, with an "overwrites" warning. There is no declared
  precedence. The experimental `sync` command, for skills shipped in npm packages, has rules: a
  skill installed with `add` is never shadowed, a direct dependency beats a transitive one, and a
  tie installs neither.
- **Updates and removal:** `skills update` refetches from the recorded source; `remove --all`
  removes only skills the lock tracks, never hand-written ones.
- **Telemetry is on by default.** Repository and skill identifiers are sent for repositories
  GitHub confirms are public. `DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1` turns it off; set it in the
  developer's environment.

### 4.4 Replacing a skill

Because the last `add` wins, replacement is a matter of install order, recorded in the lock:

```sh
npx skills add example-org/mason@v0.11.0 -g --skill '*'                # the defaults
npx skills add example-org/team-skills -g --skill dependency-report # replaces one, with a warning
```

- A replacement keeps the skill's name and declares the same `mason-requires`, so its published
  output reads the same to anything downstream.
- For one project rather than every one, map the workflow to a skill's directory in the
  project's settings instead (`workflows.md` §3).
- Each run records the skill's version and where it came from (`workflows.md` §6.1), so it is
  always clear which skill produced a result.
- Before replacing, try the extension points: settings (§5), and the project's own documents,
  which skills already read.

### 4.5 Packs

A pack is workflows' skills with the code only they need: commands, schemas, collectors and
renderers, versioned together. `packs.md` is how to write one. The engine knows no workflow by name; what one needs beyond the
generic commands (`keep`, `results get`, `findings`, `validate`) is in its pack.

- **A pack is a Python package** that declares itself in the `mason.packs` entry point group,
  naming a `Pack` (`lib/artifacts/packs.py`): its name, the mason versions it works with, its
  skills, its schemas' validators and pages, a function that adds its commands, and the
  renderers that say what changed when one of its results is published again.
- **A developer installs a pack with `mason pack install <source>`,** from anything uv
  installs, so packs come from any number of repositories. Each is kept in its own directory
  under `~/.local/share/mason/packs/`, with where it came from, so upgrading mason leaves it in
  place (decision 8). One installed this way wins over one of the same name in mason's
  environment, and one for another mason isn't loaded. `docs/packs.md` §8 has the commands.
- **mason adds what it brings:** its commands to `mason`, its schemas to `mason validate` and
  `mason schema`. A pack that can't be loaded doesn't break mason: `mason doctor` reports it,
  and checks each pack is for this mason.
- **The engine never imports a pack, nor names a pack's workflow** in what it runs, and tests
  hold it to both. A pack's skill refers only to its own pack's skills and mason's. What every workflow may publish stays the engine's: `change/2` is the
  `pull-request` target's contract and `review/1` the `review` target's, so the commands that
  make them (`render-change`, `render-review`) are generic.
- **A pack whose skills need only mason's generic commands is skills alone,** with no package.
- **What acts on every pack stays in mason:** the store, publishing, the inbox, scheduling, the
  generic commands, and `skill-changes`, which makes the changes every pack's retrospective
  proposes.
- **A pack imports only `artifacts.api`** (`docs/packs.md` §9), and mason-packs' tests keep
  its packs to it. It is mason's promise to a pack: what is in it changes only in a release whose
  changelog says so, and everything else in mason may change in any release. Small helpers are
  copied into a pack rather than added to it.
- **mason's packs are in their own repository,** [mason-packs](https://github.com/lincolnloop/mason-packs):
  one directory per pack, each an installable package with its skills, its schema pages, its
  `method.md` and an example of its settings, so a developer installs only the packs for the
  services their projects use. They are developed together, against the mason they are tested
  with; each is installed on its own, from a subdirectory of the repository:

  ```sh
  mason pack install 'git+https://github.com/lincolnloop/mason-packs@<tag>#subdirectory=sentry'
  mason skills install https://github.com/lincolnloop/mason-packs/tree/<tag>/sentry
  ```

- **mason is tested against a pack of its own,** `tests/pack`, a development dependency that is
  never installed with it, and stand-ins for the packs' skills (`tests/skills`), so the engine's
  tests need no real pack.

| Pack | Skills | Schemas | Commands |
|---|---|---|---|
| `code-review` (`mason_code_review`) | `code-review`, `code-review-retrospective` | `review-outcomes/1` | `review-context`, `collect-review-outcomes`, `render-review-retrospective` |
| `sentry` (`mason_sentry`) | `sentry-errors`, `sentry-fixes`, `sentry-retrospective` | `sentry-outcomes/2` | `sentry-issues`, `sentry-event`, `render-triage`, `collect-sentry-outcomes`, `render-sentry-retrospective` |
| `dependabot` (`mason_dependabot`) | `dependency-assessment`, `dependency-upgrades`, `dependency-major-upgrades`, `dependency-report`, `dependency-retrospective` | `assessment/1`, `dependency-report/1`, `outcomes/2` | `alerts`, `build-assessment`, `check-assessment`, `render-assessment`, `render-assessment-comment`, `hand-upgrades`, `deps-diff`, `alerts-closed`, `render-stopped`, `collect-report`, `render-report`, `collect-outcomes`, `render-retrospective` |

## 5. Settings

Per developer, outside every repository:

```
~/.config/mason/config.toml                       mason's own: where the store is
~/.config/mason/projects/<group>/<name>.toml      one file per project
~/.config/mason/groups/<group>.toml               settings for every project in a group
~/.config/mason/schedules/<group>/<name>.toml     schedules, written by `mason schedule set`
```

- Keyed by the project's name (`design.md` §8), not by path, so the same settings apply on a
  laptop or a server.
- Everything that can be detected from the repository is; the files hold only what differs.
  `mason config <group>/<name>` shows the resolved values and where each came from (`design.md`
  §5).
- Facts the team needs, such as which manifests reach production, belong in the project's own
  documents, written for people (a deployment page, `AGENTS.md`), which skills read anyway. A
  developer can copy them into their settings; the project doesn't depend on a tool's config.
- Settings name where a secret is (`cmd:<command>`, or a `gh` login), never the secret, and
  never a variable, which would be in every session's environment. GitHub's is mason's, named
  once per group in `~/.config/mason/groups/<group>.toml` with the group's publishing folder;
  every other service's is its pack's (`packs.md` §9.3). `~/.config/mason/config.toml` names
  the agent's token (`[agent]`) and any variables a session may have beyond mason's allowed
  list (`[session] variables`). `security.md` sets out the whole model.

## 6. State

```
~/.local/state/mason/<group>/<name>/runs/<run-id>/   working files, logs, the full run record
~/.local/state/mason/<group>/<name>/<workflow>.lock  one run at a time, per machine
~/.cache/mason/repos/<group>/<name>/                 mason's own clone, and its worktrees
```

- mason works in its own clone, never the developer's checkout, so a run can't disturb work in
  progress, and a developer doesn't need the project checked out at all.
- **The state and the cache are disposable:** delete them, leave them out of a backup, or
  ignore them. Nothing in them is needed by anyone else. mason clones a project again when it
  next needs it.
- **Deleting a project's state resets its schedule clock to that day,** as a reinstall would.
  The ledger counts periods from the day the state began (a `started` marker), so the periods
  before it aren't judged missed and `mason run-due` doesn't run them again. The history of
  runs that kept no result, the periods skipped and the logs go with it. Results are kept
  elsewhere, and a period that saved one still counts as done. A state directory from before
  the marker has an empty one, and keeps its history.
- **Results are records, and kept elsewhere:** in the store, by default
  `~/.local/share/mason/results/<group>/<name>/`, the master until the developer removes it;
  anything published is a copy of it (`workflows.md` §7).
- The lock stops overlapping runs on one machine. Across machines and developers, the GitHub
  checks in principle 6 do it.

## 7. Running

```sh
mason run dependency-report --project acme/app              # interactive
mason run dependency-report --project acme/app --unattended # headless
```

- `mason run` prepares the clone, builds the session's skills directory and starts the agent,
  interactively or headless; the skill takes the lock and starts the run record. Inside an agent
  session that is already open, asking for the workflow by name does the same through the
  skill. Headless runs are Claude Code only.
- **mason keeps the schedule** (`workflows.md` §11). The machine only needs a heartbeat that
  starts `mason run-due`, which `mason schedule install` writes as a systemd user timer, or
  prints as a crontab line. Nothing is added to the project's CI.
- **Code review** runs when asked to review a pull request: `mason run code-review --project
  <p> --pr <N>`.

## 8. Published output

- Every published item is written for people, and carries one hidden line referring to the
  result it was published from: `<!-- mason:result <workflow>/<key> run <run-id> -->`.
- **Provenance is the tool, not the operator:** the skill, its source and version, and the
  engine version. The run record keeps who started a run, on which host, and where its files
  are, but only locally. A published `run` gives the run id, whether it was interactive or
  unattended, and when.
- A team reading the project sees the same thing whichever developer, machine or tool produced
  it.

## 9. Decisions

1. **Skills are installed with `npx skills`,** not a mechanism of mason's own. It is already how
   knowledge-skill repositories are installed, it knows where each agent looks for skills, and it
   keeps a lock of what came from where. `mason skills` runs it at a pinned version, with its
   telemetry off.
2. **By default, only the sessions mason starts see its skills.** A developer who doesn't want
   mason in every agent session gets that without doing anything; `--global` is a choice.
3. **mason works in its own clone,** never the developer's checkout (§6).
4. **Published provenance is the tool, not the operator** (§8). The host and the developer's
   project names stay local.
5. **Nothing in a project is read as mason's settings.** A `mason.toml` at a project's root was
   read until 0.9, with a note to move it: the settings were kept in the project before 0.1.
   mason runs analyses on a project; the connection between the two is made by the developer,
   or the agent they drive, not by a file in the project.
6. **A pack is a Python package found by entry point,** not a directory mason scans. Python
   already installs, versions and resolves packages, and a package can be installed from a
   subdirectory of a repository, so one repository holds several packs, each installed alone.
7. **`review/1` and `change/2` are the engine's,** though one workflow each writes them today.
   They are what the `review` and `pull-request` targets post, so any pack can publish a review
   or a change without depending on another pack.
8. **Packs are installed outside mason's environment,** each in a directory of its own that
   mason adds to the import path, rather than into it (`uv tool install mason --with`, which
   still works). Reinstalling mason from a new tag replaces its environment, and with it every
   pack added that way; a pack is the developer's choice, and should stay until they remove it,
   or a new mason is one it isn't for. mason has no dependencies of its own, so a pack's can't
   clash with mason's.
9. **mason's packs have a repository of their own, one for all three** (0.9). Each is installed
   on its own, so a team that uses only Sentry installs only that, and other teams write packs
   for the services they use; mason is the tool manager, the packs the tools. One repository
   rather than one per pack, since they are developed together against the same mason and share
   their checks; a pack someone else writes lives wherever they keep it.
