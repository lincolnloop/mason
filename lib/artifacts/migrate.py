"""`mason migrate`: rewrite the store in the current formats, so everything that reads it knows
only those (docs/workflows.md §7.6).

A migration is written when a schema mason keeps changes in a way earlier results can't be read
as: it says how each old artifact becomes a new one. Readers refuse an artifact in a format a
migration replaced, saying to run `mason migrate`, rather than guessing at it. Running it again
changes nothing.

0.9: `finding/1` and `change/1` became `finding/2` and `change/2`. What only the dependabot
and sentry packs' workflows used moved under a key named after the pack, and their kinds and
signals took the pack's name: `dependency` became `dependabot.upgrade`, `major_upgrade`
`dependabot.major_upgrade`, `alerts_closed` `dependabot.alerts_closed` and `sentry_quiet`
`sentry.errors_quiet`. A finding's `tracked_by` became one of its own fields.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths

FINDING_KINDS = {'dependency': 'dependabot.upgrade', 'major_upgrade': 'dependabot.major_upgrade'}
SIGNAL_KINDS = {'alerts_closed': 'dependabot.alerts_closed', 'sentry_quiet': 'sentry.errors_quiet'}


def _finding(old: dict[str, Any]) -> dict[str, Any]:
    new = {key: value for key, value in old.items() if key != 'dependency'}
    new['schema'] = 'finding/2'
    new['kind'] = FINDING_KINDS.get(old['kind'], old['kind'])
    dependency = old.get('dependency')
    if isinstance(dependency, dict):
        dependency = dict(dependency)
        if 'tracked_by' in dependency:
            new['tracked_by'] = dependency.pop('tracked_by')
        new['dependabot'] = dependency
    return new


def _change(old: dict[str, Any]) -> dict[str, Any]:
    new = {key: value for key, value in old.items() if key not in ('dependencies', 'alerts')}
    new['schema'] = 'change/2'
    own = {key: old[key] for key in ('dependencies', 'alerts') if key in old}
    if own:
        new['dependabot'] = own
    signal = old.get('success_signal')
    if isinstance(signal, dict):
        new['success_signal'] = {
            **signal,
            'kind': SIGNAL_KINDS.get(signal.get('kind'), signal.get('kind')),
        }
    return new


# Old schema -> how an artifact of it becomes the current one.
UPGRADES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    'finding/1': _finding,
    'change/1': _change,
}


class MigrateError(Exception):
    pass


def upgrade(artifact: Any) -> Any:
    """An artifact in the current format: itself, or what a migration makes of it."""
    if isinstance(artifact, dict) and artifact.get('schema') in UPGRADES:
        return UPGRADES[artifact['schema']](artifact)
    return artifact


def replaced(schema: Any) -> bool:
    """Whether a schema is one a migration replaced, so no reader takes it."""
    return schema in UPGRADES


@dataclass
class Report:
    files: list[Path] = field(default_factory=list)
    artifacts: int = 0
    problems: list[str] = field(default_factory=list)

    def render(self, dry_run: bool) -> str:
        if not self.files and not self.problems:
            return 'the store is in the current formats: nothing to migrate\n'
        verb = 'would rewrite' if dry_run else 'rewrote'
        lines = [f'{verb} {self.artifacts} artifacts in {len(self.files)} files']
        lines += [f'  {path}' for path in self.files]
        lines += [f'not migrated: {problem}' for problem in self.problems]
        return '\n'.join(lines) + '\n'


def run(env: Mapping[str, str] | None = None, dry_run: bool = False) -> Report:
    """Rewrite every artifact in the store that a migration replaced, in every version of every
    result of every project."""
    report = Report()
    try:
        root = paths.results_home(env)
    except ValueError as exc:
        raise MigrateError(str(exc)) from exc
    for path in sorted(root.rglob('*.json')) if root.is_dir() else ():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            report.problems.append(f'{path}: is not valid JSON: {exc}')
            continue
        items = data if isinstance(data, list) else [data]
        count = sum(1 for item in items if isinstance(item, dict) and replaced(item.get('schema')))
        if not count:
            continue
        report.files.append(path)
        report.artifacts += count
        if dry_run:
            continue
        new = [upgrade(item) for item in items] if isinstance(data, list) else upgrade(data)
        temporary = path.with_name(f'.{path.name}.migrating')
        temporary.write_text(json.dumps(new, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)
    return report


def pending(env: Mapping[str, str] | None = None) -> int:
    """How many artifacts in the store still need `mason migrate`."""
    try:
        return run(env, dry_run=True).artifacts
    except MigrateError:
        return 0
