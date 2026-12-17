"""The installed workflow skills, and whether each works with this mason (docs/packaging.md §4.2).

A workflow skill and the commands it calls change together, so each skill states the mason
versions it works with in its frontmatter:

    metadata:
      mason-requires: '>=0.2,<0.3'

(`metadata` is the open SKILL.md format's map of strings, so other agents ignore it.) mason
refuses to start a run whose skill states a range this mason is outside, with the command that
fixes it, rather than failing partway through the run.

A skill is a workflow mason can run when it also declares the request that starts it, and what
an unattended run needs (lists are comma-separated, since metadata values are strings):

    metadata:
      mason-task: 'Run the code review for pull request #{pr} in this project'
      mason-inputs: 'pr'                      # what `mason run` must be given: pr, brief
      mason-tools: 'Bash(make *), Bash(npm *)'  # beyond the base tools, for unattended runs
      mason-env: 'SENTRY_AUTH_TOKEN'          # before 0.10: read, but no longer acted on
      mason-github: 'alerts, discussions'     # what the GitHub login must reach beyond pushing
      mason-produces: 'assessment/1, finding/2'  # what its result holds: the first schema must be
                                              # there (keep.py); its settings.toml then declares
                                              # `publish`, where the result goes
      mason-category: 'dependencies'          # the label its results are listed under
      mason-acts-on: 'sentry-errors: code_fix'  # a change workflow: the results, and the kinds of
                                              # finding in them, it acts on (approvals.py)
      mason-approval: 'each'                  # each finding approved by a person (the default),
                                              # or 'none': the result's classification decides

So the workflows are whatever workflow skills are installed: mason keeps no list of its own.
`MASON_SKILLS_PATH` adds directories searched after the installed ones, such as a checkout's
`skills/`.
"""

import os
import re
import subprocess
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from . import finding, paths, schedules, secrets, targets, version

INPUTS = ('pr', 'brief')
GITHUB = ('alerts', 'discussions')
# `mason-acts-on: '*: skill_change'`: findings of that kind from any workflow.
ANY = '*'
PACK_KIND = re.compile(r'^[a-z0-9][a-z0-9-]*\.[a-z0-9_]+$')
# A label results are listed under: never part of where they are kept (docs/workflows.md §7.4).
CATEGORY = re.compile(r'^[a-z][a-z0-9-]*$')
SCHEMA_NAME = re.compile(r'^[a-z][a-z0-9-]*/\d+$')
WORKFLOW_NAME = re.compile(r'^[a-z0-9][a-z0-9-]*$')
APPROVALS = ('each', 'none')
REQUIREMENT = re.compile(r'^(>=|<=|==|>|<)\s*(\d+(?:\.\d+)*)$')


class SkillError(Exception):
    pass


KINDS = {
    'str': str,
    'bool': bool,
    'int': int,
    'list': list,
    'date': date,
    'targets': (list, dict),
    'secret': str,
}
SETTINGS_FILE = 'settings.toml'


# A detector's name: the engine's (`conventions`), or a pack's (`dependabot.pip_requirements`).
DETECTOR = re.compile(r'^(?:[a-z][a-z0-9-]*\.)?[a-z][a-z0-9_]*$')


@dataclass(frozen=True)
class Setting:
    """One key of a workflow's settings, as its skill's `settings.toml` declares it."""

    # 'str', 'bool', 'int' (at least 1), 'list' of strings, 'targets': where a result is
    # published, and when (`targets.py`), or 'secret': where a secret is kept, `cmd:` or `env:`
    # (`secrets.py`), never the secret.
    kind: str
    # Whether a run needs a value: from the settings file, detection or the default.
    required: bool = False
    default: Any = None
    # The detector that finds it in the repository: the engine's (`project.DETECTORS`), or a
    # pack's, `<pack>.<name>` (`packs.DetectTerms`).
    detect: str | None = None
    choices: tuple[str, ...] = ()
    # Required when this other key has a value.
    required_with: str | None = None


@dataclass(frozen=True)
class Settings:
    keys: dict[str, Setting] = field(default_factory=dict)
    # At least one of these keys must have a value, and the hint says what that means.
    one_of: tuple[str, ...] = ()
    one_of_hint: str = ''


def parse_settings(text: str) -> Settings:
    """A skill's `settings.toml`, checked."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SkillError(f'is not valid TOML: {exc}') from exc
    one_of = data.pop('one_of', [])
    hint = data.pop('one_of_hint', '')
    if not isinstance(one_of, list) or not all(isinstance(k, str) for k in one_of):
        raise SkillError('one_of: must be a list of keys')
    keys = {}
    for name, spec in data.items():
        if not isinstance(spec, dict):
            raise SkillError(f'{name}: must be a table, with at least `type`')
        unknown = set(spec) - {'type', 'required', 'default', 'detect', 'choices', 'required_with'}
        if unknown:
            raise SkillError(f'{name}: unknown {", ".join(sorted(unknown))}')
        kind = spec.get('type')
        if kind not in KINDS:
            raise SkillError(f'{name}: type must be one of {", ".join(KINDS)}, got {kind!r}')
        default = spec.get('default')
        if default is not None and not _is(kind, default):
            shown = 'its default' if kind == 'secret' else f'default {default!r}'  # never repeated
            raise SkillError(f'{name}: {shown} is not a {kind}')
        detect = spec.get('detect')
        if detect is not None and (not isinstance(detect, str) or not DETECTOR.fullmatch(detect)):
            raise SkillError(
                f"{name}: detect names a detector, the engine's or '<pack>.<name>', got {detect!r}"
            )
        choices = spec.get('choices', [])
        if choices and (kind != 'str' or not all(isinstance(c, str) for c in choices)):
            raise SkillError(f'{name}: choices are for a str key, as a list of strings')
        keys[name] = Setting(
            kind=kind,
            required=bool(spec.get('required', False)),
            default=default,
            detect=detect,
            choices=tuple(choices),
            required_with=spec.get('required_with'),
        )
    for name, setting in keys.items():
        if setting.required_with is not None and setting.required_with not in keys:
            raise SkillError(f'{name}: required_with names no key {setting.required_with!r}')
    if missing := [k for k in one_of if k not in keys]:
        raise SkillError(f'one_of names no key {", ".join(missing)}')
    return Settings(keys, tuple(one_of), hint)


def _is(kind: str, value: Any) -> bool:
    if kind == 'secret':
        return secrets.check(value) is None
    if kind == 'targets':
        return not targets.check(value)
    if kind == 'list':
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if kind == 'int':
        return isinstance(value, int) and not isinstance(value, bool) and value >= 1
    return isinstance(value, KINDS[kind])


@dataclass(frozen=True)
class Workflow:
    """A workflow, as its skill declares it."""

    # What to ask for, in the words the skill's description listens for. `{pr}` is the pull
    # request.
    task: str
    # Tools an unattended run may use beyond the base set (`runner.BASE_TOOLS`).
    tools: tuple[str, ...] = ()
    # Whether the workflow acts on one pull request, given with --pr.
    needs_pr: bool = False
    # Environment variables it can't run without. `mason doctor` checks they are set, never
    # what they hold.
    env: tuple[str, ...] = ()
    # What the GitHub login must reach besides pushing branches and opening issues and PRs,
    # which every workflow that publishes does: 'alerts' (Dependabot alerts), 'discussions'.
    github: tuple[str, ...] = ()
    # How often it runs unless a project's settings say otherwise (schedules.py), whether a
    # run covers a period that has ended ('report') or runs once in each ('check'), which
    # missed periods to run ('all' or 'latest'), and how long after it is due a period's run
    # counts as overdue.
    schedule: str = 'off'
    kind: str = 'check'
    catch_up: str = 'latest'
    grace: str = '1d'
    # The workflow whose results it consolidates (weekly reports into a monthly one): each of
    # its periods is blocked until that workflow's periods inside it are done or skipped.
    consumes: str | None = None
    # The schemas its result holds, the first required (keep.py); empty when it keeps none.
    produces: tuple[str, ...] = ()
    # The label its results are listed under (`mason results --category`); a project may
    # override it (`[categories]`).
    category: str | None = None
    # Whether it works from the developer's brief, given with --brief or --brief-file.
    needs_brief: bool = False
    # A change workflow: the workflows whose results it acts on (ANY for every workflow), the
    # kinds of finding in them, and whether a person approves each finding ('each') or the
    # result's own classification is the measure ('none'). See approvals.py.
    acts_on: tuple[str, ...] = ()
    acts_on_kinds: tuple[str, ...] = ()
    approval: str = 'each'
    # Other workflows whose results it reads from the store without acting on them
    # (`mason-reads`), such as a report reading the month's assessment.
    reads_also: tuple[str, ...] = ()

    @property
    def publishes(self) -> bool:
        """Whether it keeps a result for mason to publish, or makes a change: either needs a
        login that can write to the project. One that does neither only reads."""
        return bool(self.produces or self.acts_on)

    @property
    def reads(self) -> tuple[str, ...]:
        """Every workflow whose results it reads: what it acts on, consumes, or declares it
        reads. `mason run-due` runs it after them when they are due together. How many results
        it reads (the latest, a period's) is the skill's `mason results get`."""
        found = [*self.acts_on, *((self.consumes,) if self.consumes else ()), *self.reads_also]
        return tuple(n for n in dict.fromkeys(found) if n != ANY)

    def acts_on_workflow(self, workflow: str) -> bool:
        """Whether it acts on findings from this workflow's results."""
        return ANY in self.acts_on or workflow in self.acts_on


def directories(env: Mapping[str, str] | None = None) -> list[Path]:
    """Where skills are found: mason's own place first (`mason skills install`), then the global
    places (`--global`), then any in `MASON_SKILLS_PATH`."""
    source = os.environ if env is None else env
    home = Path(source.get('HOME') or Path.home())
    data = paths.data_home(env)
    extra = [Path(p) for p in source.get('MASON_SKILLS_PATH', '').split(os.pathsep) if p]
    return [
        data / '.claude' / 'skills',
        data / '.agents' / 'skills',
        home / '.claude' / 'skills',
        home / '.agents' / 'skills',
        *extra,
    ]


def frontmatter(text: str) -> dict[str, object]:
    """The YAML frontmatter's top-level keys, and the `metadata` map: enough for `name`,
    `version` and `metadata.mason-requires`. Values are plain or quoted scalars."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise SkillError('has no frontmatter')
    try:
        end = lines.index('---', 1)
    except ValueError as exc:
        raise SkillError('frontmatter is not closed with ---') from exc
    data: dict[str, object] = {}
    section: dict[str, str] | None = None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.strip().partition(':')
        if not sep:
            raise SkillError(f'cannot read frontmatter line {line!r}')
        if line.startswith((' ', '\t')):
            if section is None:
                raise SkillError(f'indented line outside a map: {line!r}')
            section[key] = _scalar(value)
        elif value.strip():
            data[key] = _scalar(value)
            section = None
        else:
            section = {}
            data[key] = section
    return data


def _scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _version_tuple(text: str) -> tuple[int, ...]:
    numbers = re.match(r'^\d+(?:\.\d+)*', text.strip())
    if not numbers:
        raise SkillError(f'{text!r} is not a version')
    return tuple(int(part) for part in numbers.group().split('.'))


def satisfies(engine: str, requirement: str) -> bool:
    """Whether a version meets a range such as '>=0.2,<0.3'."""
    have = _version_tuple(engine)
    for clause in requirement.split(','):
        match = REQUIREMENT.match(clause.strip())
        if not match:
            raise SkillError(f'{clause.strip()!r} is not a version requirement (e.g. >=0.2,<0.3)')
        operator, wanted = match.groups()
        want = _version_tuple(wanted)
        width = max(len(have), len(want))
        a, b = have + (0,) * (width - len(have)), want + (0,) * (width - len(want))
        ok = {
            '>=': a >= b,
            '<=': a <= b,
            '==': a == b,
            '>': a > b,
            '<': a < b,
        }[operator]
        if not ok:
            return False
    return True


@dataclass
class Skill:
    name: str
    path: Path
    version: str | None
    requires: str | None
    # Set when the skill declares itself a workflow (`mason-task`).
    workflow: Workflow | None = None
    # Its settings, from `settings.toml` beside it; None when it has none.
    settings: Settings | None = None

    def problem(self, engine: str) -> str | None:
        """Why this skill can't run with this mason, or None."""
        if self.requires is None:
            return 'states no mason-requires in its frontmatter'
        if engine == 'unknown':
            return None
        try:
            if satisfies(engine, self.requires):
                return None
        except SkillError as exc:
            return str(exc)
        return (
            f'needs mason {self.requires}, and this is mason {engine}: install the skill again '
            'from the release of mason or of its pack that works with this one (`mason skills '
            'install <source>@<tag>`)'
        )


def read(path: Path) -> Skill:
    try:
        data = frontmatter(path.read_text(encoding='utf-8'))
    except (OSError, SkillError) as exc:
        raise SkillError(f'{path}: {exc}') from exc
    metadata = data.get('metadata')
    metadata = metadata if isinstance(metadata, dict) else {}
    skill_version = data.get('version')
    try:
        workflow = _workflow(metadata)
    except SkillError as exc:
        raise SkillError(f'{path}: {exc}') from exc
    settings_path = path.parent / SETTINGS_FILE
    settings = None
    if settings_path.is_file():
        try:
            settings = parse_settings(settings_path.read_text(encoding='utf-8'))
        except SkillError as exc:
            raise SkillError(f'{settings_path}: {exc}') from exc
    if workflow is not None and workflow.produces:
        publish = settings.keys.get('publish') if settings is not None else None
        if publish is None or publish.kind != 'targets':
            raise SkillError(
                f'{path}: it keeps a result (mason-produces), so its {SETTINGS_FILE} declares where '
                "the result is published: a `publish` setting of type 'targets' (an empty "
                'default keeps it unpublished)'
            )
    return Skill(
        name=str(data.get('name') or path.parent.name),
        path=path,
        version=skill_version if isinstance(skill_version, str) else None,
        requires=metadata.get('mason-requires'),
        workflow=workflow,
        settings=settings,
    )


def _list(text: str | None) -> tuple[str, ...]:
    return tuple(item.strip() for item in (text or '').split(',') if item.strip())


def _workflow(metadata: Mapping[str, str]) -> Workflow | None:
    task = metadata.get('mason-task', '').strip()
    if not task:
        return None
    inputs = _list(metadata.get('mason-inputs'))
    github = _list(metadata.get('mason-github'))
    for name, values, known in (('mason-inputs', inputs, INPUTS), ('mason-github', github, GITHUB)):
        unknown = [v for v in values if v not in known]
        if unknown:
            raise SkillError(f'{name}: unknown {", ".join(unknown)} (known: {", ".join(known)})')
    for name in INPUTS:
        if ('{' + name + '}' in task) != (name in inputs):
            raise SkillError(f"mason-task names {{{name}}} exactly when mason-inputs has '{name}'")
    schedule = metadata.get('mason-schedule', 'off')
    kind = metadata.get('mason-kind', 'check')
    catch_up = metadata.get('mason-catch-up', 'all' if kind == 'report' else 'latest')
    grace = metadata.get('mason-grace', '1d')
    try:
        schedules.parse(schedule)
        schedules.duration(grace)
    except schedules.ScheduleError as exc:
        raise SkillError(str(exc)) from exc
    if kind not in schedules.KINDS:
        raise SkillError(f'mason-kind: report or check, got {kind!r}')
    if catch_up not in ('all', 'latest'):
        raise SkillError(f'mason-catch-up: all or latest, got {catch_up!r}')
    produces = _list(metadata.get('mason-produces'))
    if bad := [s for s in produces if not SCHEMA_NAME.fullmatch(s)]:
        raise SkillError(f'mason-produces: {", ".join(bad)} is not a schema such as finding/2')
    category = metadata.get('mason-category') or None
    if category is not None and not CATEGORY.fullmatch(category):
        raise SkillError(f'mason-category: lowercase letters, digits and -, got {category!r}')
    acts_on, kinds = _acts_on(metadata.get('mason-acts-on', ''))
    reads = _list(metadata.get('mason-reads'))
    if bad := [n for n in reads if not WORKFLOW_NAME.fullmatch(n)]:
        raise SkillError(f'mason-reads: {", ".join(bad)} is not a workflow name')
    approval = metadata.get('mason-approval', 'each')
    if approval not in APPROVALS:
        raise SkillError(f'mason-approval: each or none, got {approval!r}')
    if 'mason-approval' in metadata and not acts_on:
        raise SkillError('mason-approval: only for a workflow that declares mason-acts-on')
    return Workflow(
        task=task,
        tools=_list(metadata.get('mason-tools')),
        needs_pr='pr' in inputs,
        needs_brief='brief' in inputs,
        env=_list(metadata.get('mason-env')),
        github=github,
        schedule=schedule,
        kind=kind,
        catch_up=catch_up,
        grace=grace,
        consumes=metadata.get('mason-consumes') or None,
        produces=produces,
        category=category,
        acts_on=acts_on,
        acts_on_kinds=kinds,
        approval=approval,
        reads_also=reads,
    )


def _acts_on(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """`mason-acts-on: '<workflow>[, ...]: <finding kind>[, ...]'`."""
    if not text.strip():
        return (), ()
    workflows, colon, kinds = text.partition(':')
    names, wanted = _list(workflows), _list(kinds)
    hint = "e.g. 'triage: code_fix'"
    if not colon or not names or not wanted:
        raise SkillError(f'mason-acts-on: <workflow>[, ...]: <finding kind>[, ...] ({hint})')
    if ANY in names and len(names) > 1:
        raise SkillError(f'mason-acts-on: {ANY} is every workflow, so it stands alone')
    if bad := [n for n in names if n != ANY and not WORKFLOW_NAME.fullmatch(n)]:
        raise SkillError(f'mason-acts-on: {", ".join(bad)} is not a workflow name')
    # mason's kinds, or a pack's, `<pack>.<kind>`: whether the pack is installed is for doctor.
    if bad := [k for k in wanted if k not in finding.KINDS and not PACK_KIND.fullmatch(k)]:
        raise SkillError(
            f'mason-acts-on: {", ".join(bad)} is not a finding kind ({", ".join(finding.KINDS)}, '
            "or a pack's, such as dependabot.upgrade)"
        )
    return names, wanted


def installed(env: Mapping[str, str] | None = None) -> list[Skill]:
    """Every installed copy of a workflow skill, in the order `directories` searches: those
    that can be read (`unreadable` lists the others)."""
    return _scan(env)[0]


def unreadable(env: Mapping[str, str] | None = None) -> list[tuple[Path, str]]:
    """Each installed workflow skill that can't be read, and why: one for another mason, say,
    left installed beside this one. It is skipped, not fatal: `mason doctor` reports it, and a
    run of that workflow is refused, naming it."""
    return _scan(env)[1]


def _scan(env: Mapping[str, str] | None) -> tuple[list[Skill], list[tuple[Path, str]]]:
    found, problems = [], []
    for directory in directories(env):
        for path in sorted(directory.glob('*/SKILL.md')):
            try:
                skill = read(path)
            except SkillError as exc:
                # Other skills live beside mason's, in YAML this reader doesn't need to follow.
                # Only a skill that declares itself a workflow must be readable.
                if 'mason-task' in path.read_text(encoding='utf-8', errors='replace'):
                    problems.append((path, str(exc).removeprefix(f'{path}: ')))
                continue
            if skill.workflow is not None:
                found.append(skill)
    return found, problems


def workflows(env: Mapping[str, str] | None = None) -> dict[str, Workflow]:
    """name -> workflow, from the copy of each workflow skill a session loads first."""
    found: dict[str, Workflow] = {}
    for skill in installed(env):
        if skill.workflow is not None:
            found.setdefault(skill.name, skill.workflow)
    return dict(sorted(found.items()))


def find(workflow: str, env: Mapping[str, str] | None = None) -> Skill | None:
    """The copy of a workflow's skill a session loads first, or None if none is installed."""
    return next((s for s in installed(env) if s.name == workflow), None)


def check(workflow: str, env: Mapping[str, str] | None = None) -> Skill | None:
    """The workflow's installed skill, refusing one that doesn't work with this mason."""
    skill = find(workflow, env)
    if skill is not None and (problem := skill.problem(version.package_version())):
        raise SkillError(f'{skill.path}: {problem}')
    return skill


# --- A project's skills, and a run's ------------------------------------------------------------

# How one skill names another, installed beside it (AGENTS.md: "another skill as
# ../<name>/SKILL.md").
SIBLING = re.compile(r'\.\./([a-z0-9][a-z0-9-]*)/SKILL\.md')


def resolve(
    name: str, mapping: Mapping[str, str] | None = None, env: Mapping[str, str] | None = None
) -> Skill | None:
    """The skill a project runs for `name`: the one its settings map it to (`[skills]`), or else
    the installed one. None if there is neither."""
    if mapping and name in mapping:
        path = Path(mapping[name]).expanduser()
        path = path if path.name == 'SKILL.md' else path / 'SKILL.md'
        if not path.is_file():
            raise SkillError(f'[skills] {name}: no SKILL.md at {path}')
        skill = read(path)
        if skill.name != name:
            raise SkillError(f'[skills] {name}: {path} is the {skill.name} skill')
        if skill.workflow is None and name in workflows(env):
            raise SkillError(f'[skills] {name}: {path} declares no mason-task, so is no workflow')
        return skill
    found = find(name, env) or _any(name, env)
    if found is None:
        for path, problem in unreadable(env):
            if path.parent.name == name:
                raise SkillError(f'{path}: {problem}')
    return found


def _any(name: str, env: Mapping[str, str] | None) -> Skill | None:
    """A skill that isn't a workflow (one a workflow names), from the same directories."""
    for directory in directories(env):
        path = directory / name / 'SKILL.md'
        if path.is_file():
            return read(path)
    return None


def check_resolved(
    name: str, mapping: Mapping[str, str] | None = None, env: Mapping[str, str] | None = None
) -> Skill | None:
    """As `check`, for the skill the project runs."""
    skill = resolve(name, mapping, env)
    if skill is not None and (problem := skill.problem(version.package_version())):
        raise SkillError(f'{skill.path}: {problem}')
    return skill


def stage(
    name: str,
    directory: Path,
    mapping: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """A skills directory for one run, holding the workflow's skill and every skill it names
    (`../<name>/SKILL.md`), each linked from where the project's settings or the install put it.
    So a session sees the skills this run uses, and no others of mason's. Returns the workflow's
    SKILL.md inside it."""
    skills_dir = directory / '.claude' / 'skills'
    skills_dir.mkdir(parents=True, exist_ok=True)
    pending, seen = [name], set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        skill = resolve(current, mapping, env)
        if skill is None:
            raise SkillError(f'{current} is not installed, and {name} needs it')
        link = skills_dir / current
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(skill.path.parent.resolve(), target_is_directory=True)
        pending += SIBLING.findall(skill.path.read_text(encoding='utf-8'))
    return skills_dir / name / 'SKILL.md'


def settings_of(
    mapping: Mapping[str, str] | None = None, env: Mapping[str, str] | None = None
) -> dict[str, Settings]:
    """workflow -> the settings its skill declares, for the skills a project runs (installed,
    or mapped by its settings). A skill whose mapping is broken is left out: `mason run` and
    `mason inbox` report it."""
    found = {}
    # A mapping that isn't a path is the settings checker's to report, not this one's.
    mapping = {k: v for k, v in (mapping or {}).items() if isinstance(v, str)}
    for name in sorted({*workflows(env), *mapping}):
        try:
            skill = resolve(name, mapping, env)
        except SkillError:
            continue
        if skill is not None and skill.settings is not None:
            found[name] = skill.settings
    return found


def provenance(
    name: str,
    skill: Skill,
    mapping: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Where a run's skill came from, to publish with the run: `installed` (mason's own skills
    directory), `global`, `path` (MASON_SKILLS_PATH), or `mapped` by the project's settings,
    with the repository and commit of the mapped directory when it is in one. Never a local path:
    what is published names the tool, not the machine."""
    if mapping and name in mapping:
        return 'mapped' + _git_source(skill.path.parent)
    dirs = directories(env)
    parent = skill.path.parent.parent
    if parent in dirs[:2]:
        return 'installed'
    if parent in dirs[2:4]:
        return 'global'
    return 'path'


def _git_source(directory: Path) -> str:
    def git(*args: str) -> str | None:
        try:
            result = subprocess.run(
                ['git', '-C', str(directory), *args], capture_output=True, text=True, timeout=10
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    commit = git('rev-parse', '--short=12', 'HEAD')
    if not commit:
        return ''
    url = git('remote', 'get-url', 'origin') or ''
    # Credentials in a remote URL (https://token@host/...) never leave the machine.
    url = re.sub(r'^(\w+://)[^@/]+@', r'\1', url)
    dirty = '-dirty' if git('status', '--porcelain', '--', '.') else ''
    return f': {url or "a local repository"}@{commit}{dirty}'
