"""A project's configuration: the developer's settings file for it, over detected values and defaults.

The settings belong to the developer, not the project (docs/packaging.md §5): they live at
`~/.config/mason/projects/<group>/<name>.toml` (`paths.settings`), named in the developer's own
terms (docs/design.md §8), and nothing is kept in the project. A checkout is matched to its
project by `[repo] path`, or else by its GitHub repository (`[repo] name`); a repository no
project names is a project of the same name. The file is optional: a skill runs without it.
Every value a skill reads comes from, in order:

1. the settings file, if it sets the key (an empty list counts: it turns detection off);
2. the repository, where it says: the GitHub remote, origin/HEAD, an ignored `.env`, a
   conventions document (`detect.py`), and what each pack's detectors find (`DetectTerms`);
3. a default, where one is safe (`DEFAULTS`).

So a skill can run in a new repository straight away, and the file is added once a value needs
to differ. Within the file every key is checked and unknown keys are errors, so a typo can't
silently fall back to a detected value. A value that is required but can't be worked out is an
error naming the key to set. The file states the version of its format (`version = 2`), so a
format change can refuse an old file with instructions rather than misread it.
"""

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import detect, packs, paths, schedules, secrets, skills, targets
from .checker import REPO_PATTERN, Checker

# The format this version of mason reads. Bump it, and say how to update in UPGRADE_HINTS, when a
# change would make an existing file mean something different.
CONFIG_VERSION = 2
# The schedules file's own format, which only mason writes: apart, so a change to the settings
# file's leaves every schedule as it was.
SCHEDULES_VERSION = 1
UPGRADE_HINTS: dict[int, str] = {
    1: (
        "Version 2 takes a project's GitHub identity from its group: move [credentials] to "
        "~/.config/mason/groups/<group>.toml, and name every secret 'cmd:<command that prints "
        "it>' (env: is no longer read). docs/security.md says why."
    ),
}
EXAMPLE = 'mason.toml.example in the mason repository'

# The sections the engine itself reads: section -> {key: (kind, required)}; kind is 'str',
# 'bool', 'int', or 'list' (of strings). `required` applies to the resolved value, never to the
# file. Each workflow's own section is declared by its skill (`settings.toml`, skills.py).
SECTIONS: dict[str, dict[str, tuple[str, bool]]] = {
    # The workflows the developer runs on this project. Unset: every workflow.
    'workflows': {'enabled': ('list', False)},
    # Set by `mason project archive`: the date it was archived. An archived project runs nothing.
    # Set by `mason project add`: the date it was added. Its schedules count from then.
    'project': {'archived': ('str', False), 'added': ('date', False)},
    # The project's GitHub repository, and the developer's own checkout of it, if any.
    'repo': {'name': ('str', True), 'main_branch': ('str', True), 'path': ('str', False)},
    'limits': {'open_agent_prs': ('int', True), 'stale_after_days': ('int', True)},
    'verify': {
        'exclusive': ('bool', True),
        'reason': ('str', False),
        'worktree_copy': ('list', True),
        'ci': ('bool', True),
    },
}
SHARED_SECTIONS = ('repo', 'limits', 'verify')

DEFAULTS: dict[str, dict[str, Any]] = {
    'limits': {'open_agent_prs': 3, 'stale_after_days': 14},
    # Nothing says whether two worktrees can run the tests at once, so assume they can't: the
    # cost is one confirmation per run.
    'verify': {
        'exclusive': True,
        'reason': 'not configured, so assumed',
        'worktree_copy': [],
        # Whether CI runs the tests on every pull request, so a run that can't test locally can
        # leave them to CI.
        'ci': False,
    },
}

HINT = (
    'Values the file leaves out are detected from the repository or defaulted. Set the ones '
    "that can't be in the settings file, ~/.config/mason/projects/<group>/<name>.toml (every key "
    f'is in {EXAMPLE}). `mason config <project> --toml` prints a starting file.'
)


class ConfigError(Exception):
    pass


@dataclass
class Resolved:
    config: dict[str, dict[str, Any]]
    # (section, key) -> where the value came from: 'file', 'default', or 'detected: <how>'
    sources: dict[tuple[str, str], str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    file_exists: bool = False
    # The settings file this project's values are read from, or would be: None when the
    # project's repository can't be detected.
    file_path: Path | None = None
    # What each section may hold: the engine's sections and the workflows' (`schema`).
    schema: dict[str, skills.Settings] = field(default_factory=dict)


def settings_path(project: Path, env: Mapping[str, str] | None = None) -> Path | None:
    """The developer's settings file for the project a checkout is of (`named`)."""
    name = named(project, env)
    return paths.settings(name, env) if name else None


def _settings_files(env: Mapping[str, str] | None) -> list[tuple[str, dict[str, Any]]]:
    """(project name, its settings) for every project with a settings file. A file that can't be
    read is left out here: commands on that project report it."""
    found = []
    for path in sorted((paths.config_home(env) / 'projects').glob('*/*.toml')):
        try:
            found.append((f'{path.parent.name}/{path.stem}', _read(path)))
        except ConfigError:
            continue
    return found


def named(directory: Path, env: Mapping[str, str] | None = None) -> str | None:
    """The project a checkout is of: mason's own clone of it; else the project whose
    `[repo] path` is the checkout; else the one whose `[repo] name` is its origin remote; else
    the project named after that remote. None when it has no GitHub remote. Refused when two
    projects claim it."""
    try:
        where = directory.resolve()
    except OSError:
        where = directory
    clones = paths.cache_home(env) / 'repos'
    if clones.exists() and where.parent.parent == clones.resolve():
        return f'{where.parent.name}/{where.name}'
    files = _settings_files(env)
    for name, config in files:
        path = config.get('repo', {}).get('path')
        if isinstance(path, str) and Path(path).expanduser().resolve() == where:
            return name
    origin = detect.repo_name(directory)
    if origin is None:
        return None
    claims = [name for name, config in files if config.get('repo', {}).get('name') == origin]
    if len(claims) > 1:
        raise ConfigError(
            f'{origin} is the repository of {" and ".join(claims)}: set `[repo] path` to this '
            'checkout in the one it belongs to, or name the project with --project'
        )
    return claims[0] if claims else origin


def consistency(
    name: str, checkout: Path | None = None, env: Mapping[str, str] | None = None
) -> list[str]:
    """What would make a project act on the wrong repository, most likely after a settings file
    was copied from another project: another project naming the same repository, or a checkout
    (the one given, its `[repo] path`, or mason's clone) whose origin is another repository.
    Empty when nothing disagrees."""
    repo = repo_of(name, env)
    problems = []
    others = [
        other
        for other, config in _settings_files(env)
        if other != name and str(config.get('repo', {}).get('name', other)).lower() == repo.lower()
    ]
    if others:
        problems.append(
            f'{repo} is also the repository of {", ".join(others)}: a repository belongs to one '
            'project, so one of their settings files was copied and not changed'
        )
    places = [checkout] if checkout is not None else []
    path = settings(name, env).get('repo', {}).get('path')
    if isinstance(path, str):
        places.append(Path(path).expanduser())
    places.append(paths.clone(name, env))
    for place in places:
        if not (place / '.git').exists():
            continue
        origin = detect.repo_name(place)
        if origin is not None and origin.lower() != repo.lower():
            problems.append(
                f'{place} is a checkout of {origin}, but {name} is {repo} ([repo] name in '
                f'{paths.settings(name, env)})'
            )
    return problems


def repo_of(name: str, env: Mapping[str, str] | None = None) -> str:
    """A project's GitHub repository: its `[repo] name`, or else the project's own name."""
    value = settings(name, env).get('repo', {}).get('name')
    return value if isinstance(value, str) else name


def read_file(
    project: Path, env: Mapping[str, str] | None = None
) -> tuple[dict[str, Any], Path | None, list[str]]:
    """The settings for a project, checked for types and unknown keys only.

    Returns (contents, the file they came from or None, notes)."""
    # The developer's, never the project's: nothing in a project is read as mason's settings.
    personal = settings_path(project, env)
    if personal is not None and personal.exists():
        return _read(personal), personal, []
    return {}, None, []


def _read(path: Path) -> dict[str, Any]:
    try:
        with path.open('rb') as handle:
            config = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f'{path}: is not valid TOML: {exc}') from exc
    version = config.pop('version', None)
    if version != CONFIG_VERSION:
        if version is None:
            problem = 'has no `version`'
        elif isinstance(version, int) and version < CONFIG_VERSION:
            problem = f'is version {version}. {UPGRADE_HINTS.get(version, "")}'.rstrip()
        else:
            problem = f'has version {version!r}, which this mason does not read'
        raise ConfigError(
            f'{path}: {problem}; this mason reads version {CONFIG_VERSION}. Set '
            f'`version = {CONFIG_VERSION}` as the first setting (see {EXAMPLE}).'
        )
    mapping = config.get('skills') if isinstance(config.get('skills'), dict) else None
    errors = check(config, (), schema(mapping))
    if errors:
        raise ConfigError(
            '\n'.join([f'{path}: {len(errors)} error(s)', *(f'- {e}' for e in errors)])
        )
    return config


def detected(project: Path) -> dict[str, dict[str, tuple[Any, str]]]:
    """section -> key -> (value, how it was detected)."""
    files = detect.tracked_files(project)
    found: dict[str, dict[str, tuple[Any, str]]] = {'repo': {}, 'verify': {}}
    if (name := detect.repo_name(project)) is not None:
        found['repo']['name'] = (name, 'the origin remote')
    if (branch := detect.main_branch(project)) is not None:
        found['repo']['main_branch'] = (branch, 'origin/HEAD')
    if copy := detect.worktree_copy(project):
        found['verify']['worktree_copy'] = (copy, 'an untracked .env that git ignores')
    if ci := detect.ci_config(files):
        found['verify']['ci'] = (True, f'{ci} runs on pull requests')
    return found


# The engine's own detectors, which a workflow's settings name as `detect`: detector -> how it
# finds its value. A pack's are named `<pack>.<name>` (`detectors`).
DETECTORS = {
    'conventions': 'a tracked conventions document',
}


def detectors() -> dict[str, str]:
    """Every detector a setting can name: the engine's, and each installed pack's, prefixed."""
    found = dict(DETECTORS)
    for pack, terms in packs.detect_terms().items():
        found |= {f'{pack}.{name}': how for name, how in terms.detectors.items()}
    return found


def detected_values(project: Path) -> tuple[dict[str, tuple[Any, str]], list[str]]:
    """detector -> (value, how it was detected), for the values the repository says; and the
    notes the packs' detectors leave. A pack whose detection fails is noted, never fatal."""
    files = detect.tracked_files(project)
    values: dict[str, tuple[Any, str]] = {}
    if conventions := detect.conventions(files):
        values['conventions'] = (conventions, DETECTORS['conventions'])
    notes: list[str] = []
    for pack, terms in packs.detect_terms().items():
        try:
            found = dict(terms.detect(project, files))
            notes += [str(note) for note in (terms.notes(project, files) if terms.notes else ())]
        except Exception as exc:  # a broken pack mustn't break a project's configuration
            notes.append(f"the {pack} pack's detection failed: {type(exc).__name__}: {exc}")
            continue
        for name, value in found.items():
            if name in terms.detectors:
                values[f'{pack}.{name}'] = (value, terms.detectors[name])
            else:
                notes.append(f"the {pack} pack detected {name!r}, which it doesn't declare")
    return values, notes


def schema(
    mapping: Mapping[str, str] | None = None, env: Mapping[str, str] | None = None
) -> dict[str, skills.Settings]:
    """section -> what it may hold: the engine's own sections, then each workflow's, from the
    skills the project runs (installed, or mapped by its `[skills]`)."""
    shared = {
        section: skills.Settings(
            {
                key: skills.Setting(kind, required, DEFAULTS.get(section, {}).get(key))
                for key, (kind, required) in keys.items()
            }
        )
        for section, keys in SECTIONS.items()
    }
    return shared | skills.settings_of(mapping, env)


def resolve(project: Path, env: Mapping[str, str] | None = None) -> Resolved:
    """The configuration a skill uses: file, then detected, then default, key by key.

    Only types and unknown keys are checked here; `require` checks completeness."""
    file_config, source, notes = read_file(project, env)
    found = detected(project)
    by_detector, detection_notes = detected_values(project)
    sections = schema(file_config.get('skills'), env)
    resolved = Resolved(
        config={},
        file_exists=source is not None,
        file_path=source or settings_path(project, env),
        notes=list(notes),
        schema=sections,
    )
    for section, settings in sections.items():
        values: dict[str, Any] = {}
        for key, setting in settings.keys.items():
            if key in file_config.get(section, {}):
                values[key] = file_config[section][key]
                resolved.sources[(section, key)] = 'file'
            elif key in found.get(section, {}):
                values[key], how = found[section][key]
                resolved.sources[(section, key)] = f'detected: {how}'
            elif setting.detect in by_detector:
                values[key], how = by_detector[setting.detect]
                resolved.sources[(section, key)] = f'detected: {how}'
            elif setting.default is not None:
                values[key] = setting.default
                resolved.sources[(section, key)] = 'default'
        if values or section in file_config:
            resolved.config[section] = values
    known = {'skills', 'grants', 'schedule', 'categories'}
    for section in sorted(set(file_config) - set(sections) - known):
        resolved.notes.append(f'[{section}] is for no installed workflow, so it is not read')
    resolved.notes += detection_notes
    return resolved


def require(resolved: Resolved, section: str | None = None) -> None:
    """Raise ConfigError unless the shared sections, and `section` if given, are complete."""
    sections = resolved.schema or schema()
    if section is not None and section not in sections:
        raise ConfigError(f'no such section [{section}] (known: {", ".join(sections)})')
    needed = (*SHARED_SECTIONS, *((section,) if section else ()))
    errors = check(resolved.config, needed, sections)
    if errors:
        notes = [f'Note: {note}' for note in resolved.notes]
        raise ConfigError(
            '\n'.join([f'{len(errors)} error(s)', *(f'- {e}' for e in errors), *notes, HINT])
        )


def load(project: Path, section: str | None = None) -> dict[str, Any]:
    resolved = resolve(project)
    require(resolved, section)
    return resolved.config


def check(
    config: dict[str, Any],
    required_sections: tuple[str, ...] = (),
    sections: Mapping[str, skills.Settings] | None = None,
) -> list[str]:
    """Check types, choices and unknown keys in every known section; completeness only in
    `required_sections`. `sections` defaults to the engine's and the installed workflows'. A
    section for no known workflow isn't checked: `resolve` notes it."""
    sections = (
        schema(config.get('skills') if isinstance(config.get('skills'), dict) else None)
        if sections is None
        else sections
    )
    checker = Checker()
    if not isinstance(config, Mapping):
        checker.error('$', 'must be an object')
        return checker.errors
    for name in required_sections:
        if name not in config:
            checker.error(f'$.{name}', 'is required')
    # workflow name -> the directory of the skill this project runs for it.
    mapped = config.get('skills')
    if 'skills' in config and checker.object(mapped, '$.skills', (), tuple(mapped or ())):
        for name, value in mapped.items():
            checker.string(value, f'$.skills.{name}')
    # workflow name -> how often it runs: a schedule, or {every = <schedule>, since = <date>}.
    planned = config.get('schedule')
    if 'schedule' in config and checker.object(planned, '$.schedule', (), tuple(planned or ())):
        for name, value in planned.items():
            where = f'$.schedule.{name}'
            if isinstance(value, dict):
                if checker.object(value, where, ('every',), ('since',)):
                    _check_schedule(checker, value.get('every'), f'{where}.every')
                    if 'since' in value and not isinstance(value['since'], date):
                        checker.error(f'{where}.since', 'must be a date, e.g. 2026-11-25')
            else:
                _check_schedule(checker, value, where)
    # Who a project acts as is its group's (credentials.py), so a copied file carries none.
    if 'credentials' in config:
        checker.error(
            '$.credentials',
            "is the group's, not the project's: move it to ~/.config/mason/groups/<group>.toml",
        )
    # workflow name -> the tools its mapped skill may use unattended.
    granted = config.get('grants')
    if 'grants' in config and checker.object(granted, '$.grants', (), tuple(granted or ())):
        for name, value in granted.items():
            checker.string_array(value, f'$.grants.{name}')
    # workflow name -> the label its results are listed under, over the skill's own.
    labels = config.get('categories')
    if 'categories' in config and checker.object(labels, '$.categories', (), tuple(labels or ())):
        for name, value in labels.items():
            checker.string(
                value, f'$.categories.{name}', pattern=skills.CATEGORY,
                pattern_hint='lowercase letters, digits and -',
            )  # fmt: skip
    for name, section in config.items():
        settings = sections.get(name)
        if settings is None:
            continue
        keys = settings.keys
        path = f'$.{name}'
        complete = name in required_sections
        required = [k for k, setting in keys.items() if setting.required and complete]
        if not checker.object(section, path, required, [k for k in keys if k not in required]):
            continue
        for key, value in section.items():
            if key not in keys:
                continue
            setting, where = keys[key], f'{path}.{key}'
            if setting.kind == 'str':
                checker.string(value, where)
                if setting.choices and isinstance(value, str) and value not in setting.choices:
                    checker.error(where, f'must be one of {", ".join(setting.choices)}')
            elif setting.kind == 'bool':
                checker.boolean(value, where)
            elif setting.kind == 'date':
                if not isinstance(value, date) or isinstance(value, datetime):
                    checker.error(where, 'must be a date, e.g. 2026-11-25')
            elif setting.kind == 'int':
                checker.integer(value, where, minimum=1)
            elif setting.kind == 'targets':
                for below, problem in targets.check(value):
                    checker.error(f'{where}{below}', problem)
            elif setting.kind == 'secret':
                if problem := secrets.check(value):
                    checker.error(where, problem)
            else:
                checker.string_array(value, where)
        if not complete:
            continue
        if settings.one_of and not any(section.get(k) for k in settings.one_of):
            hint = f'{settings.one_of_hint}; ' if settings.one_of_hint else ''
            checker.error(path, f'{hint}set {" or ".join(settings.one_of)}')
        for key, setting in keys.items():
            other = setting.required_with
            if other and section.get(other) and not section.get(key):
                checker.error(f'{path}.{key}', f'is required with {other}')
    repo = config.get('repo')
    if isinstance(repo, dict) and isinstance(repo.get('name'), str):
        checker.string(repo['name'], '$.repo.name', pattern=REPO_PATTERN, pattern_hint='owner/repo')
    return checker.errors


def to_toml(resolved: Resolved) -> str:
    """The resolved configuration as a starting `mason.toml`.

    Values from the file are written as they are. Detected and default values are commented
    out with where they came from, so uncommenting a line is how a value gets pinned."""
    lines = [
        f'# {resolved.file_path or "Settings"}: values the file sets are live; commented-out values are what was',
        '# detected or defaulted, shown so one can be uncommented and changed.',
        f'version = {CONFIG_VERSION}',
    ]
    for section, values in resolved.config.items():
        lines += ['', f'[{section}]']
        for key, value in values.items():
            source = resolved.sources[(section, key)]
            if source == 'file':
                lines.append(f'{key} = {_toml_value(value)}')
            else:
                lines += [f'# {source}', f'# {key} = {_toml_value(value)}']
    for note in resolved.notes:
        lines += ['', f'# Note: {note}']
    return '\n'.join(lines) + '\n'


def _toml_value(value: Any) -> str:
    # TOML basic strings accept JSON string escapes, and the values are only str, int, bool,
    # lists of str and tables of str (`targets`).
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return '[' + ', '.join(json.dumps(item) for item in value) + ']'
    if isinstance(value, dict):  # a `targets` table
        return (
            '{ ' + ', '.join(f'{json.dumps(k)} = {json.dumps(v)}' for k, v in value.items()) + ' }'
        )
    return json.dumps(value)


def enabled_workflows(repo: str, env: Mapping[str, str] | None = None) -> list[str]:
    """The workflows enabled for a project in the developer's settings: every installed or
    mapped (`[skills]`) workflow when the file doesn't exist or doesn't say. A name that isn't installed is kept: `mason run`
    and `mason inbox` say so, rather than the settings file becoming unreadable."""
    found = settings(repo, env)
    enabled = found.get('workflows', {}).get('enabled')
    if enabled is not None:
        return list(enabled)
    return sorted({*skills.workflows(env), *found.get('skills', {})})


def archived(repo: str, env: Mapping[str, str] | None = None) -> str | None:
    """The date the project was archived, or None."""
    return settings(repo, env).get('project', {}).get('archived')


def settings(repo: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The developer's settings file for a project, checked; empty when there is none."""
    path = paths.settings(repo, env)
    return _read(path) if path.exists() else {}


def skill_paths(repo: str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """workflow -> the skill directory the project's settings map it to (`[skills]`)."""
    return dict(settings(repo, env).get('skills', {}))


def grants(repo: str, env: Mapping[str, str] | None = None) -> dict[str, list[str]]:
    """workflow -> the tools the developer has granted its mapped skill (`[grants]`)."""
    return {name: list(tools) for name, tools in settings(repo, env).get('grants', {}).items()}


def category(repo: str, workflow: str, env: Mapping[str, str] | None = None) -> str | None:
    """The label a workflow's results are listed under for a project: the project's
    `[categories]`, else the skill's `mason-category`. Only a label: results never move."""
    found = settings(repo, env).get('categories', {}).get(workflow)
    if found:
        return found
    try:
        skill = skills.resolve(workflow, skill_paths(repo, env), env)
    except skills.SkillError:
        return None
    return skill.workflow.category if skill is not None and skill.workflow is not None else None


def value(repo: str, section: str, key: str, env: Mapping[str, str] | None = None) -> Any:
    """One setting from the developer's settings file, or its declared default: for commands
    that work from a project's name rather than its checkout, and need no detected value."""
    found = settings(repo, env)
    if key in found.get(section, {}):
        return found[section][key]
    declared = schema(found.get('skills'), env).get(section)
    setting = declared.keys.get(key) if declared else None
    return setting.default if setting else None


def _check_schedule(checker: Checker, value: Any, where: str) -> None:
    if checker.string(value, where):
        try:
            schedules.parse(value)
        except schedules.ScheduleError as exc:
            checker.error(where, str(exc))


@dataclass
class Planned:
    """How often a workflow runs on a project, and since when."""

    schedule: schedules.Schedule
    # 'settings' or 'skill' (its default).
    source: str
    # When the project's settings last changed it: periods before are judged by no schedule.
    since: date | None = None


SCHEDULES_HEADER = (
    "# A project's schedules, written by `mason schedule set <project> <workflow> '<schedule>'`.\n"
    '# Each says how often the workflow runs, and since when its periods count. A schedule here\n'
    "# wins over one in the project's settings file ([schedule]).\n"
)


def schedules_file(repo: str, env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """workflow -> {every, since}, from the project's schedules file; empty when it has none."""
    path = paths.schedules(repo, env)
    if not path.exists():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f'{path}: is not valid TOML: {exc}') from exc
    if data.get('version') != SCHEDULES_VERSION:
        raise ConfigError(
            f'{path}: has version {data.get("version")!r}; this mason reads {SCHEDULES_VERSION}'
        )
    checker = Checker()
    for workflow, value in data.items():
        if workflow == 'version':
            continue
        where = f'$.{workflow}'
        if checker.object(value, where, ('every',), ('since',)):
            _check_schedule(checker, value.get('every'), f'{where}.every')
            if 'since' in value and not isinstance(value['since'], date):
                checker.error(f'{where}.since', 'must be a date, e.g. 2026-11-25')
    if checker.errors:
        raise ConfigError(f'{path}: {checker.errors[0]}')
    return {k: v for k, v in data.items() if k != 'version'}


def planned(
    repo: str, workflow: str, spec: skills.Workflow, env: Mapping[str, str] | None = None
) -> Planned:
    """How often a workflow runs on a project: from its schedules file, else its settings file
    (`[schedule]`, written by hand), else the skill's own schedule."""
    written = schedules_file(repo, env).get(workflow)
    if written is not None:
        return Planned(schedules.parse(written['every']), 'schedules', written.get('since'))
    value = settings(repo, env).get('schedule', {}).get(workflow)
    if value is None:
        return Planned(schedules.parse(spec.schedule), 'skill')
    if isinstance(value, dict):
        return Planned(schedules.parse(value['every']), 'settings', value.get('since'))
    return Planned(schedules.parse(value), 'settings')


def set_line(path: Path, section: str, key: str, value: str | None) -> None:
    """Set one `key = value` line in a section of a settings file, or remove it (`value` None),
    leaving every other line, comments included, as it was. The section is added at the end if
    the file has none. The file is checked before and after."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'version = {CONFIG_VERSION}\n', encoding='utf-8')
    _read(path)  # refuse a file that is already invalid, rather than add to it
    lines = path.read_text(encoding='utf-8').splitlines()
    header = f'[{section}]'
    line = None if value is None else f'{key} = {value}'
    pattern = re.compile(rf'^\s*"?{re.escape(key)}"?\s*=')
    if header not in lines:
        if line is not None:
            lines += ['', header, line]
    else:
        start = lines.index(header)
        end = next(
            (i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('[')),
            len(lines),
        )
        found = next((i for i in range(start + 1, end) if pattern.match(lines[i])), None)
        if found is not None and line is None:
            del lines[found]
            if not any(lines[i].strip() for i in range(start + 1, end - 1)):
                # The section is empty now: remove its header, and the blank line before it.
                del lines[start : end - 1]
                if start and not lines[start - 1].strip():
                    del lines[start - 1]
        elif found is not None:
            lines[found] = line
        elif line is not None:
            lines.insert(start + 1, line)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    _read(path)


def set_schedule(
    repo: str, workflow: str, text: str, today: date, env: Mapping[str, str] | None = None
) -> Path:
    """Write a workflow's schedule into the project's schedules file, with the date it changed,
    and take any line for it out of the settings file, so one place says it. Only mason writes
    the schedules file: it is rewritten whole."""
    schedule = schedules.parse(text)
    found = schedules_file(repo, env)
    found[workflow] = {'every': str(schedule), 'since': today}
    lines = [SCHEDULES_HEADER + f'version = {SCHEDULES_VERSION}']
    for name in sorted(found):
        entry = found[name]
        lines += ['', f'[{json.dumps(name)}]', f'every = {json.dumps(entry["every"])}']
        if isinstance(entry.get('since'), date):
            lines.append(f'since = {entry["since"].isoformat()}')
    path = paths.schedules(repo, env)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    old = paths.settings(repo, env)
    if old.exists() and workflow in settings(repo, env).get('schedule', {}):
        set_line(old, 'schedule', workflow, None)
    return path


def added(repo: str, env: Mapping[str, str] | None = None) -> date | None:
    """When the project was added (`mason project add`): its schedules count from then."""
    value = settings(repo, env).get('project', {}).get('added')
    return value if isinstance(value, date) else None
