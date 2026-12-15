"""What every command shares, mason's own and a pack's: the errors a command reports, reading
and validating artifact files, the project a command is for, and a retrospective's period.

A pack's commands use these (packs.py), so they are mason's public API: change them as a schema
is changed, keeping what a pack relies on.
"""

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import paths, project, schedules
from . import validate as validate_artifact

REPO_NAME = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')


PROJECT_HELP = "the project's root directory, or group/name for mason's clone of it"


def project_dir(value: str) -> Path:
    """A project named by its directory, or by its GitHub repository: mason's clone of it
    (`mason project add` makes it)."""
    path = Path(value)
    if path.exists() or not REPO_NAME.fullmatch(value):
        return path
    try:
        clone = paths.clone(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    if not (clone / '.git').exists():
        raise argparse.ArgumentTypeError(
            f'{value} has no clone in {clone}: `mason project add {value}` makes one'
        )
    return clone


class Refused(Exception):
    """An input problem to report on stderr, exit status 1."""


class ProjectName(argparse.Action):
    """`--project <group>/<name>`; `--repo` is its old name, kept for a release (design.md §8)."""

    def __call__(self, parser, namespace, values, option_string=None):  # type: ignore[no-untyped-def]
        if option_string == '--repo':
            print('mason: --repo is now --project; --repo goes in a later release', file=sys.stderr)
        current = getattr(namespace, self.dest, None)
        if isinstance(current, list):
            setattr(namespace, self.dest, [*current, values])
        else:
            setattr(namespace, self.dest, values)


def project_option(cmd: argparse.ArgumentParser, help_text: str, **kwargs: Any) -> None:
    """The project a command is for, by name: `--project`, with `--repo` as its old name."""
    cmd.add_argument(
        '--project',
        '--repo',
        dest='repo',
        metavar='GROUP/NAME',
        action=ProjectName,
        help=help_text,
        **kwargs,
    )


class Answer(Refused):
    """An answer on stdout with exit status 1, for a script to act on: `inbox --count`."""


class Unknown(Refused):
    """No answer to give, with exit status 2, so a script can tell it from an Answer."""

    status = 2


def period(args: argparse.Namespace, period_days: int) -> tuple[datetime, datetime]:
    """What a retrospective covers: from `--since` to now; or the calendar period, from
    `--period` or the run's own record (`mason run` and `run-due` set it), so October's
    retrospective covers exactly October; or else the last `period_days`."""
    now = datetime.now(UTC)
    key = getattr(args, 'period', None)
    if key is None and not args.since:
        try:
            key = json.loads(args.run.read_text(encoding='utf-8')).get('period')
        except (OSError, json.JSONDecodeError, AttributeError):
            key = None
    if key and not args.since:
        try:
            period = schedules.from_key(key)
        except schedules.ScheduleError as exc:
            raise Refused(f'--period: {exc}') from exc
        # Periods are in the machine's local time; the records compared with them are UTC.
        since = period.start.astimezone().astimezone(UTC)
        until = min(period.end.astimezone().astimezone(UTC), now)
        if since >= now:
            raise Refused(f'--period: {key} has not started yet')
        return since, until
    until = now
    since = until - timedelta(days=period_days)
    since_arg = args.since
    if since_arg:
        try:
            since = datetime.fromisoformat(since_arg.replace('Z', '+00:00'))
        except ValueError as exc:
            raise Refused(f'--since: {exc}') from exc
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
    return since, until


def store_name(directory: Path, repo: str) -> str:
    """The project's name in mason's store, for a checkout: its repository's unless the
    project is named otherwise (`project.named`)."""
    try:
        return project.named(directory) or repo
    except project.ConfigError:
        return repo


def read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8')
    except FileNotFoundError as exc:
        raise Refused(f'{path}: does not exist') from exc


def load(
    path: Path, diff_file: Path | None = None, schema: str | None = None
) -> list[dict[str, Any]]:
    """Read a file holding one artifact or an array of them, and validate each."""
    try:
        data = json.loads(read(path))
    except json.JSONDecodeError as exc:
        raise Refused(f'{path}: is not valid JSON: {exc}') from exc
    artifacts = data if isinstance(data, list) else [data]
    diff_text = read(diff_file) if diff_file else None
    if not artifacts:
        raise Refused(f'{path}: holds no artifacts')
    problems = []
    for index, artifact in enumerate(artifacts):
        where = f'{path}[{index}]' if isinstance(data, list) else str(path)
        if schema and isinstance(artifact, dict) and artifact.get('schema') != schema:
            problems.append(f'{where}: expected a {schema}, got {artifact.get("schema")!r}')
            continue
        errors = validate_artifact(artifact, diff_text)
        if errors:
            problems.append(f'{where}: {len(errors)} error(s)')
            problems += [f'- {error}' for error in errors]
    if problems:
        raise Refused('\n'.join(problems))
    return artifacts
