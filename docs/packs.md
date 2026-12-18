# Writing a pack

A pack adds workflows to mason: their skills, and the code only they need. This guide walks
through one, `todos`, which reports the TODO comments in a project. mason's own packs, in
[mason-packs](https://github.com/lincolnloop/mason-packs), are worked examples of everything
here. How mason finds and loads
packs, and why, is in `packaging.md` §4.5. How a workflow declares itself is in `workflows.md`
§2.

## 1. Do you need one?

Most workflows don't. A skill that needs only mason's generic commands (`config`, `gh`,
`lock`, the run record, `validate`, `keep`, `render-change`, `results get`, `findings`)
is a SKILL.md with `mason-task` in its metadata, installed from any repository with `mason
skills install` (`workflows.md` §5). mason's `skill-changes` is like that.

You need a pack when the workflow needs code of its own:

- **a command**, such as a collector that reads another service's API, or a renderer that turns
  a result into the issue a person reads;
- **a schema** for its result, so `mason validate` and `mason keep` check what the skill
  writes, and `mason schema` explains it to the agent.

## 2. Layout

A pack is a Python package in a repository of its own, with its skills beside it:

```
mason-todos/
  pyproject.toml
  src/mason_todos/
    __init__.py          # the Pack
    cli.py               # its commands
    todos.py             # its schema, and the code behind the command
    schemas/todos.md     # the schema's page, for `mason schema todos`
  skills/todo-report/
    SKILL.md
    settings.toml        # if the workflow keeps a result
  tests/
```

Name the package `mason_<pack>`, so it's clear in mason's environment what it is.

A repository can hold several packs, one directory each, as mason-packs does, as long as each is
installable alone: no pack imports another, and a skill refers only to its own pack's skills and
mason's (`skill-changes`), since those are the ones installed beside it.
Add a `method.md` with the reasons for its workflows' checks, and a `settings.example.toml` with
every setting its workflows take: a retrospective's lessons are changes to those files.

## 3. pyproject.toml

The pack declares itself in the `mason.packs` entry point group, naming its `Pack`:

```toml
[project]
name = 'mason-todos'
version = '0.1.0'
requires-python = '>=3.12'
dependencies = []

[project.entry-points.'mason.packs']
todos = 'mason_todos:PACK'

[build-system]
requires = ['uv_build>=0.9.18,<0.12']
build-backend = 'uv_build'
```

Don't list mason in `dependencies`: the pack is installed into mason's own environment (§8),
and the versions it works with are the `Pack`'s `requires`. List only what the pack's own code
imports beyond the standard library.

## 4. The Pack

```python
from pathlib import Path

from artifacts.api import Pack

from . import cli, todos

PACK = Pack(
    name='todos',
    requires='>=0.11,<2',
    skills=('todo-report',),
    schemas={todos.SCHEMA: todos.validate},
    schema_pages=Path(__file__).resolve().parent / 'schemas',
    commands=cli.register,
)
```

| Field | What it is |
|---|---|
| `name` | the pack's name, as `mason doctor` shows it |
| `requires` | the mason versions it works with, as a skill's `mason-requires`; `mason doctor` checks it. Keep it the same as its skills', from the release that added the newest thing it uses to the next major (§9.2) |
| `skills` | the workflow skills it ships, by name |
| `schemas` | each schema's name and version (`todos/1`) and its validator |
| `schema_pages` | the directory of the schemas' pages, `<name>.md` each |
| `commands` | a function that adds its commands to mason's (§5) |
| `changes` | optional: for a schema whose result is published again to the same issue, a function of the previous artifact, the current one and the run, returning what changed for the comment mason adds, or `''` when nothing did |
| `finding_terms`, `change_terms` | optional: what the pack adds to mason's findings and changes (§6.1) |
| `detect_terms` | optional: what the pack can find in a project's repository, for its workflows' settings (§7.2) |
| `checks` | optional: a function of the project's checkout and its name, returning `(status, detail)` for each thing the pack needs, such as a login to its service: `mason doctor` shows them, and a run of its workflows doesn't start while one fails (§9.3) |

## 5. Commands

`register` adds each command with argparse and returns its handler by name:

```python
import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from artifacts.api import (
    PROJECT_HELP,
    ConfigError,
    Refused,
    project_dir,
    project_settings,
    validate,
)

from . import todos


def register(commands: Any) -> dict[str, Callable[[argparse.Namespace], str | None]]:
    cmd = commands.add_parser('collect-todos', help="a project's TODO comments, as todos/1")
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--sha', required=True, help='the commit of the skill that ran it')
    cmd.add_argument('-o', '--output', type=Path)
    return {'collect-todos': _collect_todos}


def _collect_todos(args: argparse.Namespace) -> str:
    try:
        repo = project_settings(args.project)['repo']['name']
    except ConfigError as exc:
        raise Refused(str(exc)) from exc
    artifact = {
        'schema': todos.SCHEMA,
        'project': repo,
        'produced_by': {'skill': 'todo-report', 'automation_sha': args.sha},
        'todos': todos.collect(args.project),
    }
    if errors := validate(artifact):
        raise Refused('\n'.join(errors))
    return json.dumps(artifact, indent=2) + '\n'
```

- **What a handler returns is the output:** mason writes it to `-o`/`--output` when the command
  has one, and to standard output otherwise.
- **An input problem raises `Refused`:** mason prints it on standard error and exits 1, without
  a traceback. Say what was wrong and what to do about it: the agent reading it has to act on it.
- **A project argument takes `project_dir`,** so the command works on a project's directory or
  on mason's clone of it by name (`acme/app`), and reads the project's settings with
  `project_settings`.
- **Name commands for what they do in your domain** (`collect-todos`, not `collect`). A pack
  whose command has the name of one of mason's, or another pack's, isn't added, and `mason
  doctor` says why.

## 6. Schemas

A schema is a module with `SCHEMA` and `validate`, and a page. mason's `checker` collects every
error, each naming its field, so an agent can fix them all at once:

```python
from typing import Any

from artifacts.api import ENVELOPE_FIELDS, Checker, check_envelope

SCHEMA = 'todos/1'


def validate(artifact: Any) -> list[str]:
    """Every error in the artifact, each naming its field; empty when it is valid."""
    checker = Checker()
    if checker.object(artifact, '$', (*ENVELOPE_FIELDS, 'todos')):
        check_envelope(checker, artifact, SCHEMA)
        checker.array(artifact.get('todos'), '$.todos', lambda todo, path: _todo(checker, todo, path))
    return checker.errors


def _todo(checker: Checker, todo: Any, path: str) -> None:
    if checker.object(todo, path, ('path', 'line', 'text')):
        checker.string(todo.get('path'), f'{path}.path')
        checker.integer(todo.get('line'), f'{path}.line', minimum=1)
        checker.string(todo.get('text'), f'{path}.text', max_length=200)
```

- **Read fields with `.get()`.** `checker.object` reports a missing field and still returns
  true, so the checks after it see `None` and skip it, rather than raising. A validator that
  raises is reported as a fault in its pack, not an error in the artifact.
- **Every artifact carries the envelope:** `schema`, `project` and `produced_by`
  (`check_envelope`).
- **Unknown fields are errors,** so a misspelt key isn't silently ignored.
- **A schema's version is a contract.** Adding an optional field, or a value that leaves
  earlier artifacts valid, keeps the version. Anything else is a new version (`todos/2`), with
  every skill that reads or writes it updated in the same release.
- **The page** (`schemas/todos.md`) says what each field means, with a JSON example. Test that
  the example validates, so the page can't drift from the code.

A workflow that keeps a result names its schemas in the skill's `mason-produces`
(`'todos/1'`): `mason keep` refuses a result that doesn't hold the first, and validates every
artifact in it.

### 6.1 Findings and changes

A workflow that finds things for a person to decide on writes mason's `finding/2`, and one that
opens a pull request writes `change/2` (`mason schema finding`, `mason schema change`): the
inbox, approvals, `mason findings` and the pull request's body already know them. A pack that
needs more than they hold doesn't define its own: it adds to them, under its name.

- **What a finding is about** goes under a key named after the pack: the dependabot pack's
  findings carry the package as `"dependabot": {...}`. mason refuses a key no installed pack
  claims.
- **A kind a workflow of the pack acts on** is written `<pack>.<kind>`, as
  `dependabot.upgrade`. Use mason's kinds for everything they already say (`investigate`,
  `external`, `code_fix`, ...): a pack's finding that only needs a person is `investigate`,
  with its subject under the pack's key, and mason treats it as it treats any other.
- **A change's own tables** go under the pack's key, and its success signal is `manual` or
  `<pack>.<signal>`, which the pack's retrospective checks.

```python
from artifacts.api import ChangeTerms, Checker, FindingTerms


def check(checker: Checker, finding: dict, path: str) -> None:
    """The pack's rules: its key, and what its kinds need."""
    todo = finding.get('todos')
    if finding.get('kind') == 'todos.remove' and not isinstance(todo, dict):
        checker.error(f'{path}.todos', 'is required when kind is todos.remove')
    elif todo is not None and checker.object(todo, f'{path}.todos', ('path', 'line')):
        checker.string(todo.get('path'), f'{path}.todos.path')


FINDINGS = FindingTerms(kinds=('remove',), check=check)
CHANGES = ChangeTerms(
    signals=('gone',),
    signal=lambda project, signal, when: [f'The TODOs are gone {when}: `mason collect-todos`.'],
)
```

| `FindingTerms` | What it is |
|---|---|
| `kinds` | its kinds, without the prefix |
| `check` | `(checker, finding, path)`: called for a finding that has the pack's key or one of its kinds, after mason's own checks |
| `summary` | optional: `(finding) -> (what, count, noun)`, such as `('eol', 3, 'alert')`, for where a PR body lists a finding it leaves out; `None` for mason's default |

| `ChangeTerms` | What it is |
|---|---|
| `signals` | its signals, without the prefix |
| `check` | `(checker, change, path)`: called for a change that has the pack's key or one of its signals |
| `sections` | optional: `(change) -> lines`, its sections of the PR body, after the findings |
| `signal` | optional: `(project, signal, when) -> lines`, how a reviewer checks one of its signals, under "How we will know it worked" |

Describe them on a page of the pack's (`schemas/<pack>-terms.md`), with examples, as
`dependabot-terms.md` does. A skill names a pack's kind in `mason-acts-on` as it is written:
`'todo-report: todos.remove'`.

A pack's output will change as it is used, and that is expected: what its key holds, and its
own schemas, are the pack's to change, with a new version for anything beyond an optional
field. **A pack's results are never migrated.** A result records what a run found in its
period; to change its format or content, run the workflow again and keep the new result, and
only when that is needed. A pack's command that reads an earlier result in a version it no
longer reads says so, and says to run the workflow again. Keep the key to what the pack's own
commands and rendering need.

## 7. Skills

A pack's skills are workflow skills like any other (`workflows.md` §2):

- `metadata.mason-requires` is the pack's `requires`;
- `mason-produces` names the pack's schemas the result holds;
- they call `mason` on the PATH, never a path into the pack, and read a schema with `mason
  schema <name>`;
- nothing project-specific: what differs between projects is a setting in the skill's
  `settings.toml`, with a default where one is safe;
- a skill that changes bumps its `version`: a retrospective's lesson is made as a pull request
  to the pack's repository (`skill-changes`), and the version says which lessons a run had.

### 7.1 Settings

A workflow's settings are its section of a project's settings file (`[todo-report]`), declared
in `settings.toml` beside its SKILL.md. Each table is a key:

```toml
# One of these must be found or set.
one_of = ['paths', 'globs']
one_of_hint = 'found nothing to search'

[paths]
type = 'list'          # 'str', 'bool', 'int' (at least 1), 'list' of strings, 'targets',
                       # or 'secret': where a secret is kept, never the secret (§9.3)
required = true        # a run needs a value: from the file, detection or the default
default = []
detect = 'todos.source_dirs'  # a detector, when the repository can tell (§7.2)

[globs]
type = 'list'
default = []

[style]
type = 'str'
default = 'short'
choices = ['short', 'long']
required_with = 'paths'  # needed only when that key has a value

[publish]
type = 'targets'
required = true
default = ['issue']
```

**A workflow that keeps a result declares `publish`,** where mason publishes it from its copy,
and when (`workflows.md` §8). A target is `issue` (in the project, with the `automation`
label), `discussion[:<category>]`, `file:<directory>` or `pdf:<directory>` (with pandoc), for
any result; `review` (posted on its pull request) for a code review; or `pull-request` (opened
from the branch the run pushed) for a change. A list publishes each target when the run saves
the result; a table says when, per target: `on-save`, `manual` (only by `mason publish`), or a
schedule, which publishes the result for the period just ended, as in
`[todo-report.publish] 'discussion:Reports' = 'monthly day 1'`. Empty: kept, not published.

### 7.2 Detectors

A setting the repository can tell, such as where the source is or which lockfiles there are,
names a detector, so a project's settings file can leave it out. mason has one of its own,
`conventions` (a tracked conventions document). A pack declares the rest, named
`<pack>.<name>` in its settings:

```python
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from artifacts.api import DetectTerms


def detect(project: Path, files: Sequence[str]) -> dict[str, Any]:
    dirs = sorted({str(PurePosixPath(f).parent) for f in files if f.endswith('.py')})
    return {'source_dirs': dirs} if dirs else {}


DETECT = DetectTerms(
    detectors={'source_dirs': 'directories with tracked Python files'},
    detect=detect,
)
```

| `DetectTerms` | What it is |
|---|---|
| `detectors` | each detector, without the prefix, and how it finds its value: `mason config` shows it as where the value came from |
| `detect` | the project's checkout and the files git tracks there, to what it found, by detector. Leave out what it doesn't find, so the setting's default applies |
| `notes` | optional: the same arguments, to what `mason config` should say it found and can't read, such as a lockfile of a kind the pack doesn't support |

A value in the project's settings file always wins, and an empty list turns detection off.
Detection reads only the repository, without running anything in it. A detector that fails is
noted by `mason config`, not fatal, and the setting falls back to its default; a skill whose
settings name a detector no installed pack provides is a warning in `mason doctor`.

## 8. Developing, testing and installing

While developing, run mason from its checkout with the pack added, editable, so each change is
picked up without reinstalling (mason-packs does the same as a uv workspace, with mason as a
development dependency):

```sh
cd mason
uv run --with-editable ../mason-todos mason doctor          # 'ok  pack todos  for mason >=0.11,<2'
uv run --with-editable ../mason-todos mason schema todos
uv run --with-editable ../mason-todos mason collect-todos acme/app --sha "$(git rev-parse HEAD)"
```

Test the pack's code as any other, the malformed input as well as the happy path: a validator
given a missing field, a wrong type and an unknown key; a command given a project it can't
read. A pack's tests hold to what its code does:

- **They import only `artifacts.api` from mason,** as the pack does. Nothing else in mason is
  promised, so a test that reaches past it breaks when mason changes nothing a pack can see.
- **What mason hands a pack is data in a documented format:** a run record (`run/1`), a
  result manifest (`result/1`), findings and changes (`finding/2`, `change/2`), each with its
  page (`mason schema <name>`). Write those as fixtures, rather than making them with mason's
  code.
- **Anything more goes through the `mason` command,** as the skills use it: `mason validate`,
  `mason config`, `mason doctor`, `mason run-start` and `mason keep`, with mason as a development
  dependency and its directories pointed at a temporary one (`XDG_CONFIG_HOME`,
  `XDG_STATE_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME`).
- **mason doctor --json** gives its checks on stdout, `{"ok": …, "checks": [{"name", "status",
  "detail"}]}`, exiting 1 if any failed: what a pack's `checks` found is under `pack <name>`
  (with `--project`).
- **To test against mason's main branch,** depend on it from git: main carries the next release
  as a development version (`0.11.0.dev0`), which meets a range such as `'>=0.11,<2'`, so a
  pack can move to what is coming before it is released.
- **How mason puts a pack's parts together** (its sections in a pull request's body, its kinds
  in a finding) is mason's to test, with its own test pack: a pack tests the functions it
  gives mason.

A developer installs the pack with `mason pack`, from a release tag, and its skills as any
others; for one of several in a repository, from its directory:

```sh
mason pack install git+https://github.com/acme/mason-todos@v0.1.0
mason skills install acme/mason-todos@v0.1.0 --skill todo-report
mason doctor

mason pack install 'git+https://github.com/acme/packs@v0.1.0#subdirectory=todos'
mason skills install https://github.com/acme/packs/tree/v0.1.0/todos
```

- **The source is anything uv installs:** a git repository at a tag, a directory, or a package
  index. A repository holding several packs names one with `#subdirectory=<dir>`. Packs can come
  from as many repositories as the developer likes.
- **Each pack is kept in a directory of its own,** outside mason's environment
  (`~/.local/share/mason/packs/`), so upgrading or reinstalling mason leaves it in place.
  `mason pack install` again replaces it; `mason pack list` shows every pack and where it came
  from; `mason pack remove <name>` removes it; `mason pack sync` reinstalls them all, as after
  mason's Python changes.
- **A pack that can't be loaded, whose commands can't be added, or that is for another mason
  doesn't stop mason:** it isn't loaded, and `mason doctor` and `mason pack list` say why.
- **A pack that depends on mason is refused,** since it would install a second mason
  (§3).
- **Packs share one Python process,** so two that need different versions of the same library
  can't both load. Keep a pack's dependencies few, and prefer the standard library.

## 9. What a pack may use

A pack imports from mason only `artifacts.api`, and mason-packs' tests keep its packs to it.
Everything else in mason may change in any release; what is in `api` changes only in a release
whose changelog says so. `help(artifacts.api)` lists it:

| For | Names |
|---|---|
| Declaring a pack | `Pack`; `FindingTerms` and `ChangeTerms` for what it adds to findings and changes; `DetectTerms` for what it detects |
| Commands | `Refused`, `project_dir` and `PROJECT_HELP`, `load_artifacts` and `read_input` for the files a command reads, `period` for a retrospective's period, `store_name` |
| Schemas | `Checker`, `check_envelope`, `ENVELOPE_FIELDS`, `SHA_PATTERN`, `RUN_ID_PATTERN`, and `validate`, for an artifact of any schema, the pack's own included |
| A project's settings | `project_settings`, `resolve_project`, `require_settings`, `ConfigError` |
| GitHub, and what mason published there | `gh`, `CollectError`, `workflow_prs` (the pull requests a workflow opened), `pr_record`, `PR_FIELDS`, `PR_STATES`, `in_period`, `attach_posts`, `artifacts_in`, `posted_artifacts`, `is_masons_post`, `run_record_line` |
| Runs and times | `published`, `parse_time`, `time_stamp` |
| Sessions | `SESSION_COMMANDS`: mason's commands an unattended session may run besides its own pack's |
| Credentials (§9.3) | `secret` and `SecretError`, to fetch a secret where the developer keeps it |
| The store (§9.1) | `stored_results`, `latest_result`, `stored_result`, `StoredResult` and `ResultError` to read what runs kept; `RESULT_MANIFEST`, the file a run names its result in; `key_value_store`, `KeyValueStore`, `KVError`, `KV_MAX_VALUE` and `KV_MAX_KEYS` for what the pack keeps for itself |
| The `review` target | `annotate_diff`, `scan_diff`, `HUNK_HEADER`, `REVIEW_SEVERITIES`, `review_is_inline` |
| mason's look | `run_line`, `findings_section`, `period_name`, `pr_outcome`: what everything mason writes for people shares |

Small helpers, such as a table cell or a pluralised count, are better copied into the pack than
asked for: each is a promise mason would have to keep.

**A pack provides everything its workflows read; mason provides the access.** A session has no
GitHub token and mason has no general command for reading GitHub (`docs/security.md`), so what a
workflow needs from GitHub is a command of its pack's, calling `api.gh` as the project's
identity, taking only what it needs (a package's name, a pull request's number) and returning
only what the skill uses. An unattended session runs only its pack's commands and
`SESSION_COMMANDS`, so a pack's skill can use no other pack's commands either. Work out in the
command what code can decide, such as whether a release line was ever patched, rather than
leaving it to the agent.

### 9.1 The store

A pack reaches mason's store only through these, never through its directories:

- **Keeping a result:** the run writes a manifest, `<run>/result.json` (`RESULT_MANIFEST`, the
  `result/1` page), and the skill runs `mason keep`. Results are for people: listed by `mason
  results`, published, decided on in `mason inbox`.
- **Reading results:** `stored_results(store, workflow)` lists a workflow's results for a
  project, oldest saved first (with `within`, those for periods inside one);
  `latest_result(store, workflow)` and `stored_result(store, workflow, key)` give one, or
  `None`. A `StoredResult` has its `workflow`, `key`, `title`, `saved_at` and `run`, its
  `artifacts(schema)`, a kept `file(name)`, and `published_to(target)`, where mason published it
  (an issue's URL, a file's path), so a workflow finds its earlier results' copies without
  searching GitHub; it is read-only. `store_name` names a project's
  store. Read the results of the pack's own workflows: packs are independent.
- **What the pack keeps for itself:** `key_value_store(store, pack)` gives a pack its own
  values in a project, kept beside the results and never published: `get(key, default)`,
  `set(key, value, expires=None)`, `delete(key)` and `keys(prefix)`. A skill reaches the
  same values with `mason kv get|set|delete|list <key> --run $RUN/run.json`, where mason works
  out the pack from the run's workflow, so a skill can only reach its own pack's; the developer
  looks at them with `mason kv list --project <project> --pack <pack>`.

The key/value store is for records the pack's code reads later, such as the runs that stopped
for an open pull request, which a retrospective counts. It is not for documents, and has limits
to keep it so:

- a value is JSON, at most `KV_MAX_VALUE` bytes (8 KiB) encoded: anything larger, or anything a
  person should read, is a result;
- a key is segments of letters, digits, `.`, `_` and `-`, joined by `/`, as `stopped/<run>`,
  up to 200 characters, so a prefix lists a group;
- a pack keeps at most `KV_MAX_KEYS` (1,000) values in a project; `expires` (or `--expires 30d`)
  lets one lapse on its own;
- no secrets: anything a skill can read, the agent can, so a pack fetches its secrets in its own
  code (§9.3);
- mason never reads or migrates the values: their format over time is the pack's, as its
  results' is.

### 9.2 Compatibility

From 0.11, mason changes what a pack depends on only by adding to it, until the next major
release. (0.11 replaced 0.10's contract, when sessions stopped reaching GitHub themselves:
`design.md` decision 11.) What a pack depends on is:

- `artifacts.api`: its names, its functions' parameters, the fields of what they return
  (`Resolved`, with the `Settings` and `Setting` in its `schema`, `StoredResult`, a diff's
  `Line`), and the `Pack`, `FindingTerms`, `ChangeTerms` and `DetectTerms` it declares itself
  with, including the arguments mason calls its functions with;
- the commands its skills run, their options and their JSON output;
- the skill metadata (`mason-*`), a skill's `settings.toml` and its types, and the `{brief}` and
  `{pr}` of a task;
- mason's schemas (`run/1`, `result/1`, `finding/2`, `change/2`, `review/1`) and the store's
  limits (§9.1).

Within a major release, mason adds names, optional fields, commands, options and output fields,
and widens limits; it doesn't remove, rename, change what a function is called with, or tighten
a limit. Something that has to go is first deprecated: it keeps working for at least one
release, `mason doctor` warns where it is used, and the changelog says what replaces it. A
schema that changes gets a new version and a migration: `mason migrate` rewrites what is kept,
and what a skill writes in the old version is upgraded as mason reads it, until the next major
release (`workflows.md` §7.6).

mason's tests hold it to this: `tests/contract-0.11.json` records the names, parameters,
fields, setting types, commands, options and limits 0.11 shipped, and a release that takes one
away, renames a parameter or makes a new one required fails them.

So a pack's `requires`, and its skills' `mason-requires`, run from the release that added the
newest thing it uses to the next major release: `'>=0.11,<2'`. 1.0 keeps 0.11's contract, so a
pack written for 0.11 needs no release for it. Raise the lower bound when the pack starts using
something new.

### 9.3 Credentials

There are as many ways to reach a service as there are services: a `gh` login, an AWS SSO
session, an OAuth2 token another tool refreshes, a token in the keyring. So each pack handles
its own, and mason holds none but GitHub's, which it uses itself (`README`, "Credentials";
`security.md`):

- **Log in with the service's own tool,** before the pack is used: `aws sso login`, the
  service's CLI, a token kept in the keyring. The pack's README says how.
- **Settings say where a secret is, never what it is.** Declare the setting with `type =
  'secret'`, and a project names it, such as `sentry_token = 'cmd:secret-tool lookup service
  sentry'`; `secret(reference)` fetches it. A reference is `cmd:<command that prints it>`, run
  without a shell and with a timeout. mason checks the reference when the
  settings are read, so a token pasted in its place is refused there, and no error repeats what
  was written; a `SecretError` says which command failed and how, never what it printed.
- **Never from a variable.** `env:` is refused: a variable in mason's environment would be in
  every session's. A `cmd:` secret is fetched only when the pack's code needs it.
- **Fetch it in the pack's code, when it is needed.** A pack's command that calls the service
  fetches the secret itself, so it is never in the session's environment: whatever a session
  can read, the agent can, and the text it reads was written by others. Whether the agent could
  run the same `cmd:` itself is the environment's to decide (`security.md`), not the pack's. Don't put one in the
  key/value store, a result, or a file the run keeps.
- **Check before a run** (`checks`): that the login is there and current, that the secret can be
  fetched, that the service answers. Each check is `('ok' | 'warn' | 'fail', detail)`, with a
  detail that says what to do: `no login to AppPack for acme/app: run apppack login`. `mason
  doctor --project` shows them, `mason project add` lists what isn't ready, and a run of one of
  the pack's workflows doesn't start while one fails, so an unattended run whose login has lapsed
  stops before a session starts rather than partway through. A check that raises is reported as
  a failure.

```python
from pathlib import Path

from artifacts.api import SecretError, project_settings, secret


# settings.toml: [token]
#                type = 'secret'
def checks(project: Path, name: str) -> list[tuple[str, str]]:
    reference = project_settings(project).get('todo-report', {}).get('token')
    if not reference:
        return [('fail', f'[todo-report] token is not set for {name}: name where it is kept')]
    try:
        secret(reference)
    except SecretError as exc:
        return [('fail', f'the todos token for {name}: {exc}')]
    return [('ok', f'the todos token for {name} can be fetched')]
```

A skill's `mason-env` is no longer acted on: mason puts no service's token in a session, and
`mason doctor` warns of a skill that declares one.
