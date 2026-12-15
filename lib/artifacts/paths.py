"""Where mason keeps a developer's settings and run state: in their home directory, never in a
project or in mason's own checkout (docs/packaging.md §5, §6).

The XDG base directories, with their usual defaults:

    $XDG_CONFIG_HOME/mason/projects/<group>/<name>.toml   settings for one project
    $XDG_CONFIG_HOME/mason/groups/<group>.toml            settings for every project in a group
    $XDG_CONFIG_HOME/mason/schedules/<group>/<name>.toml  its schedules: `mason schedule set`
    $XDG_STATE_HOME/mason/<group>/<name>/                 runs, locks and logs for one project
    $XDG_CACHE_HOME/mason/repos/<group>/<name>/           mason's own clone of a project
    $XDG_DATA_HOME/mason/results/<group>/<name>/          what workflows produced: the master copy
                                                          (moved by `[store] path`, below)
    $XDG_DATA_HOME/mason/.claude/skills/                  mason's skills, when they are installed
                                                          for mason's sessions only

A project is named `<group>/<name>` in the developer's own terms (docs/design.md §8), not by its
path or its repository: its GitHub repository is a setting of the project (`[repo] name`), and
by default the project is named after it. So the same settings and state apply whichever
checkout, machine or runner a workflow runs from, and survive the repository moving.

The results, the store, can be kept elsewhere for every project, such as a folder that is
backed up or synced (docs/workflows.md §7.2):

    # $XDG_CONFIG_HOME/mason/config.toml
    [store]
    path = '~/Archive/mason-results'

`MASON_RESULTS_HOME` overrides it, for one run. Nothing in the store records where it is, so
moving it is moving the directory.
"""

import os
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path

REPO_PATTERN = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def _base(env: Mapping[str, str] | None, variable: str, default: str) -> Path:
    env = os.environ if env is None else env
    value = env.get(variable, '')
    # The XDG spec: a relative path is invalid and must be ignored.
    if value and Path(value).is_absolute():
        return Path(value) / 'mason'
    return Path(env.get('HOME') or Path.home()) / default / 'mason'


def config_home(env: Mapping[str, str] | None = None) -> Path:
    return _base(env, 'XDG_CONFIG_HOME', '.config')


def state_home(env: Mapping[str, str] | None = None) -> Path:
    return _base(env, 'XDG_STATE_HOME', '.local/state')


def cache_home(env: Mapping[str, str] | None = None) -> Path:
    return _base(env, 'XDG_CACHE_HOME', '.cache')


def data_home(env: Mapping[str, str] | None = None) -> Path:
    """Where mason's skills are installed when they are for mason's sessions only: `mason run`
    adds it to the session, and no other agent session sees them."""
    return _base(env, 'XDG_DATA_HOME', '.local/share')


def packs_home(env: Mapping[str, str] | None = None) -> Path:
    """The packs installed with `mason pack install`, one directory each, outside mason's own
    environment, so reinstalling or upgrading mason leaves them in place."""
    return data_home(env) / 'packs'


def skills_home(env: Mapping[str, str] | None = None) -> Path | None:
    """`data_home` if skills are installed there, else None (they are installed globally, or not
    at all)."""
    home = data_home(env)
    return (
        home
        if (home / '.claude' / 'skills').is_dir() or (home / '.agents' / 'skills').is_dir()
        else None
    )


def _parts(project: str) -> tuple[str, str]:
    if not REPO_PATTERN.fullmatch(project) or '..' in project.split('/'):
        raise ValueError(f'a project is group/name, got {project!r}')
    group, name = project.split('/')
    return group, name


def group_settings(group: str, env: Mapping[str, str] | None = None) -> Path:
    """The developer's settings for every project in a group."""
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', group) or group in ('.', '..'):
        raise ValueError(f'a group is letters, digits, . _ and -, got {group!r}')
    return config_home(env) / 'groups' / f'{group}.toml'


def settings(repo: str, env: Mapping[str, str] | None = None) -> Path:
    """The developer's settings file for one project."""
    group, name = _parts(repo)
    return config_home(env) / 'projects' / group / f'{name}.toml'


def schedules(repo: str, env: Mapping[str, str] | None = None) -> Path:
    """A project's schedules, as `mason schedule set` writes them: apart from its settings, so
    they are reviewed on their own, and the settings file is never rewritten."""
    group, name = _parts(repo)
    return config_home(env) / 'schedules' / group / f'{name}.toml'


def project_state(repo: str, env: Mapping[str, str] | None = None) -> Path:
    """Runs, locks and logs for one project."""
    group, name = _parts(repo)
    return state_home(env) / group / name


def clone(repo: str, env: Mapping[str, str] | None = None) -> Path:
    """mason's own clone of a project, for runs named by project rather than a checkout."""
    group, name = _parts(repo)
    return cache_home(env) / 'repos' / group / name


def config_file(env: Mapping[str, str] | None = None) -> Path:
    """The developer's settings for mason itself, rather than for a project."""
    return config_home(env) / 'config.toml'


def _expand(value: str, env: Mapping[str, str]) -> Path:
    """A path with a leading `~` meaning the HOME in `env`."""
    if value == '~' or value.startswith('~/'):
        return Path(env.get('HOME') or Path.home()) / value[2:]
    return Path(value)


def results_home(env: Mapping[str, str] | None = None) -> Path:
    """Where the store is: `MASON_RESULTS_HOME`, else `[store] path` in `config_file`, else the
    data directory: kept, not thrown away, so not the state directory. Refused (ValueError) when
    the setting is unreadable or not an absolute path."""
    source = os.environ if env is None else env
    if value := source.get('MASON_RESULTS_HOME', ''):
        found = _expand(value, source)
        if not found.is_absolute():
            raise ValueError(f'MASON_RESULTS_HOME: must be an absolute path, got {value!r}')
        return found
    path = config_file(env)
    if path.exists():
        try:
            store = tomllib.loads(path.read_text(encoding='utf-8')).get('store', {})
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ValueError(f'{path}: {exc}') from exc
        value = store.get('path') if isinstance(store, dict) else None
        if value is not None:
            found = _expand(value, source) if isinstance(value, str) else None
            if found is None or not found.is_absolute():
                raise ValueError(f'{path}: [store] path must be an absolute path, got {value!r}')
            return found
    return data_home(env) / 'results'


def results(repo: str, env: Mapping[str, str] | None = None) -> Path:
    """What workflows produced for one project, kept as the master copy (results.py)."""
    group, name = _parts(repo)
    return results_home(env) / group / name


def runs(repo: str, env: Mapping[str, str] | None = None) -> Path:
    return project_state(repo, env) / 'runs'


def logs(repo: str, env: Mapping[str, str] | None = None) -> Path:
    return project_state(repo, env) / 'logs'
