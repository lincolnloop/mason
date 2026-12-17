"""A pack for mason's tests: kinds, a signal and its part of a finding and a change, as a real
pack adds them (docs/packs.md §6.1), with nothing behind them.

A finding about a package carries it under `example`; `example.upgrade` and
`example.major_upgrade` need it. A change's `example` lists rows, rendered as a table, and its
signal `example.closed` names what closes. It detects a project's READMEs (`example.readmes`),
and notes the ones it can't read. It checks it can reach its service, as a pack with its own
credentials would: a marker file in the project stands in for a login that has lapsed
(`EXAMPLE_LOCKED`), one that is about to (`EXAMPLE_EXPIRING`), or a check that breaks
(`EXAMPLE_BROKEN`).
"""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from artifacts.api import (
    ENVELOPE_FIELDS,
    ChangeTerms,
    Checker,
    DetectTerms,
    FindingTerms,
    Pack,
    Refused,
    check_envelope,
)

PACKAGE_FIELDS = ('ecosystem', 'package', 'installed', 'fixed', 'manifests', 'classification')


def check_finding(checker: Checker, finding: dict[str, Any], path: str) -> None:
    value = finding.get('example')
    if finding.get('kind', '').startswith('example.') and not isinstance(value, dict):
        checker.error(f'{path}.example', f'is required when kind is {finding.get("kind")}')
    elif value is not None and checker.object(value, f'{path}.example', (), PACKAGE_FIELDS):
        checker.string(value.get('package'), f'{path}.example.package')


def summary(finding: dict[str, Any]) -> tuple[str, int, str] | None:
    alerts = sum(1 for ref in finding['source']['refs'] if ref.startswith('example#'))
    if not alerts:
        return None
    return (finding.get('example') or {}).get('classification', finding['kind']), alerts, 'alert'


def check_change(checker: Checker, change: dict[str, Any], path: str) -> None:
    value = change.get('example')
    if value is not None and checker.object(value, f'{path}.example', ('rows',)):
        checker.string_array(value.get('rows'), f'{path}.example.rows', min_items=1)


def sections(change: dict[str, Any]) -> list[str]:
    return ['## Example rows', '', *(f'- {row}' for row in change['example']['rows'])]


def signal(project: str, value: dict[str, Any], when: str) -> list[str]:
    return [f'The example pack checks {", ".join(value["refs"])} {when}, in {project}.']


TALLY = 'tally/1'


def validate_tally(artifact: Any) -> list[str]:
    """`tally/1`: how many of each thing a run counted, by name."""
    checker = Checker()
    if checker.object(artifact, '$', (*ENVELOPE_FIELDS, 'counts')):
        check_envelope(checker, artifact, TALLY)
        counts = artifact.get('counts')
        if checker.object(
            counts, '$.counts', (), tuple(counts or ()) if isinstance(counts, dict) else ()
        ):
            for name, count in counts.items():
                checker.integer(count, f'$.counts.{name}', minimum=0)
    return checker.errors


def tally_changes(previous: dict[str, Any], current: dict[str, Any], run: dict[str, Any]) -> str:
    """What a republished tally's comment says: each count that moved, or '' when none did."""
    before, after = previous['counts'], current['counts']
    moved = [
        f'- {name}: {before.get(name, 0)} → {after.get(name, 0)}'
        for name in sorted({*before, *after})
        if before.get(name, 0) != after.get(name, 0)
    ]
    return '\n'.join(['Changed since this was last published:', '', *moved]) + '\n' if moved else ''


def register(commands: Any) -> dict[str, Any]:
    """`mason example-tally <name>...`: count each name given, as a tally."""
    command = commands.add_parser('example-tally', help='count names (the test pack)')
    command.add_argument('names', nargs='*')
    return {'example-tally': _tally}


def _tally(args: argparse.Namespace) -> str:
    if not args.names:
        raise Refused('give at least one name to count')
    counts: dict[str, int] = {}
    for name in args.names:
        counts[name] = counts.get(name, 0) + 1
    return json.dumps({'counts': counts}) + '\n'


def detect(project: Path, files: Sequence[str]) -> dict[str, Any]:
    found = [path for path in files if PurePosixPath(path).name == 'README.md']
    if any(PurePosixPath(path).name == 'BROKEN' for path in files):
        raise OSError('a detector that fails')
    return {'readmes': found} if found else {}


def notes(project: Path, files: Sequence[str]) -> list[str]:
    return [f'{path}: not read; only README.md is' for path in files if path.endswith('.rst')]


def checks(project: Path, name: str) -> list[tuple[str, str]]:
    if (project / 'EXAMPLE_BROKEN').exists():
        raise RuntimeError('a check that breaks')
    if (project / 'EXAMPLE_LOCKED').exists():
        return [('fail', f'no login to the example service for {name}: `example login` first')]
    found = [('ok', f'reaches the example service for {name}')]
    if (project / 'EXAMPLE_EXPIRING').exists():
        found.append(('warn', 'the example login expires in 2 days'))
    return found


PACK = Pack(
    name='example',
    requires='>=0.10,<2',
    skills=('example-report', 'example-investigation'),
    schemas={TALLY: validate_tally},
    schema_pages=Path(__file__).resolve().parent / 'schemas',
    changes={TALLY: tally_changes},
    commands=register,
    finding_terms=FindingTerms(
        kinds=('upgrade', 'major_upgrade'), check=check_finding, summary=summary
    ),
    change_terms=ChangeTerms(
        signals=('closed',), check=check_change, sections=sections, signal=signal
    ),
    detect_terms=DetectTerms(
        detectors={'readmes': 'tracked README.md files'}, detect=detect, notes=notes
    ),
    checks=checks,
)
