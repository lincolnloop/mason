# AGENTS.md

Guidance for coding agents working **on** this repository. `CLAUDE.md` and `GEMINI.md` are
symlinks to this file.

Skills here run against other repositories. A developer installs mason as a tool (`uv tool
install`) and the skills with `npx skills add -g` (`docs/packaging.md`), so:

- **Each document has its own job:**
  - **`docs/design.md`, `docs/workflows.md` and `docs/packaging.md` are mason as built,** by
    topic, each with the decisions behind it. A change to how mason works updates them in the
    same commit.
  - **`docs/packs.md` is how to write a pack,** for anyone adding workflows. A change to what
    a pack declares, or to the engine modules a pack may use, updates it in the same commit.
  - **`docs/roadmap.md` is the release plan.** mason is complete: until 1.0 it takes bug fixes
    and real gaps (something it says it does and doesn't, or a pack needs and can't do), not
    new features. After 1.0, a feature comes from experience in use, and its design is written
    in the roadmap until it is built; then it moves into the design documents and leaves the
    roadmap.
  - **mason's `paper` journal is the work in progress:** what was done and decided, and what is
    open. Record in it as the paper skill says. Don't edit the roadmap from the journal unless
    asked: the developer decides what goes into a release.
  - **`CHANGELOG.md` is what changed in each release,** for the developers who install it.
- **Nothing project-specific in a skill.** Repository names, paths, commands and labels come
  from `mason config`: the developer's optional settings file for the project, over
  values detected from the repository and defaults (`docs/design.md` §5). If a skill needs a
  value that isn't in the configuration, declare it in the skill's own `settings.toml`, with a
  default where one is safe, rather than hard-coding it. A value the repository can tell needs
  a detector, which the setting names: a pack's (`DetectTerms`, `docs/packs.md` §7.2), or, for
  what every pack shares, the engine's (`lib/artifacts/project.py`, `DETECTORS`).
- **The code is Python 3.12, run as the `mason` command:** the engine, `artifacts`, installed as
  a uv tool, or `uv run mason` from a checkout (`pyproject.toml`, `uv.lock`). It must not import
  from a consuming repo. mason's packs (`dependabot`, `sentry`, `code-review`) and their skills
  are in their own repository, mason-packs; here is only mason's own skill, `skill-changes`.
- **The engine never imports a pack** (`tests/test_packs.py`), and is tested against its own:
  `tests/pack`, a development dependency, and stand-ins for the packs' skills in `tests/skills`.
  A change to what a pack can do is tested there, and in mason-packs against the real ones. A pack adds its commands, schemas
  and publish hooks through `lib/artifacts/packs.py`, and imports only `artifacts.api`
  (`lib/artifacts/api.py`): a change to what is in it is said in the changelog, and updates
  `docs/packs.md` §9. Dependencies are declared and locked; ask before adding one, and prefer
  the standard library where it does the job.
- **What packs depend on only grows, from 0.10 to the next major release** (`docs/packs.md`
  §9.2): `artifacts.api`, the declarations, the commands and their options, the skill metadata,
  the schemas and the store's limits. Add; don't remove, rename or tighten. Something that has
  to go is deprecated first. `tests/test_contract.py` checks against `tests/contract-0.10.json`,
  which is never edited to make a removal pass.
- **Contracts are stable.** Changing a schema in `schemas/`, or in a pack's `schemas/`, means
  bumping its version and updating every skill that reads or writes it in the same change.
- **Skills are agent-neutral.** They use no tool or feature only one agent has. They call `mason`
  on the PATH, never a path into this repository, since they are installed on their own
  (`npx skills add`): read a schema with `mason schema <name>`, and another skill as
  `../<name>/SKILL.md`, which is installed beside it.
- **Nothing a developer keeps goes in a repository:** settings and run state live in their home
  directory (`lib/artifacts/paths.py`), never in a project or this checkout.
- **A workflow is a skill that declares itself** with `mason-task` and the other `mason-*`
  metadata (`lib/artifacts/skills.py`). mason keeps no list of workflows: adding one is adding
  its skill.
- **Skills state the mason versions they work with** (`metadata.mason-requires`). A skill that
  starts using a new command or field raises its lower bound in the same change.
- **Every script has tests** beside it, covering malformed input as well as the happy path.

Style: single quotes, 100-character lines, explicit type hints, ruff for lint and format
(configured in `pyproject.toml`).

## Commands

- Tests (stdlib `unittest`): `uv run --locked python -m unittest discover -s tests -t .`
- Lint and format: `ruff check . && ruff format --check .`
- Validate an artifact: `uv run mason validate <file.json>` (a review also takes
  `--diff <pr.diff>`)
- Add a project (clone, workflows, GitHub access, label, settings):
  `uv run mason project add <owner>/<repo> [--workflow <name>] [--yes] [--dry-run]`, then
  `mason project list`, `archive [--undo]` and `remove`
- A project's resolved configuration:
  `uv run mason config <project> [--toml]`
- Check the prerequisites (tools, `gh` login, a project's credentials and what its packs check):
  `uv run mason doctor [--workflow <name>] [--unattended] [--project <group>/<name>]`
- Run a workflow unattended:
  `uv run mason run <workflow> --project <group>/<name> --unattended [--pr N] [--dry-run]`
- A workflow's result, kept as mason's master copy, then published:
  `uv run mason save-result <files> --run <run.json> --key <key> --title <t> --body <file.md>`,
  `uv run mason publish <workflow>/<key> --project <group>/<name> [--to <target>]`, `mason results`
- Schedules: `uv run mason status|due|overdue [--project <group>/<name>]`, `mason history
  <group>/<name> <workflow>`, `mason skip <group>/<name> <workflow> <period> --reason <why>`,
  `mason schedule set <group>/<name> <workflow> '<schedule>'`, `mason run-due [--dry-run]`,
  `mason schedule install [--systemd|--cron]`
- Packs: `uv run mason pack install <source>|list|remove <name>|sync` (`docs/packs.md`)
- What a pack keeps for itself: `uv run mason kv get|set|delete|list <key> --run <run.json>`, or
  `mason kv list --project <group>/<name> --pack <pack>` to look
- What needs the developer: `uv run mason inbox [--project <group>/<name>] [--count] [--json]`;
  `mason approve|dismiss <run>#<n> --project <group>/<name>` for a deferred action
- Everything else: `uv run mason --help`
- After changing dependencies in `pyproject.toml`: `uv lock`, and commit `uv.lock` with it.

The JSON examples in `schemas/*.md` are run as tests (`tests/test_schema_docs.py`), review
examples against the page's `diff` block. When a schema changes, update its page in the same
commit.

Commit messages explain why. The diff shows what.
