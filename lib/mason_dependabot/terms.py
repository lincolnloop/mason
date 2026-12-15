"""What the dependabot pack adds to mason's `finding/2` and `change/2` (packs.FindingTerms,
packs.ChangeTerms): see schemas/dependabot-terms.md.

A finding about a package says so under `dependabot`: what is installed, what fixes it, and how
it was classified. Its kind says what happens to it: `dependabot.upgrade` for an easy upgrade,
which the next upgrade run applies; `dependabot.major_upgrade` for a major bump or a move off an
end-of-life line, once a person approves it; or one of mason's own, such as `investigate` for a
blocked range or `external` for an alert with no fix yet.

A change that upgrades packages says so under `dependabot`: the packages it moves (`mason
deps-diff`), the alerts it closes (`mason alerts-closed`), and those that opened after the
assessment it was made from (`mason check-assessment --unassessed`). Its signal is
`dependabot.alerts_closed`: the alerts it names close.
"""

from collections import Counter
from typing import Any

from artifacts.api import ChangeTerms, Checker, FindingTerms

from . import deps
from .markdown import quantity

ECOSYSTEMS = ('pip', 'npm')
# Ordered as the dependency-assessment skill classifies: the first that applies wins.
CLASSIFICATIONS = ('already_fixed', 'no_fix', 'eol', 'blocked', 'major', 'easy')
PACKAGE_FIELDS = ('ecosystem', 'package', 'installed', 'fixed', 'manifests', 'classification')
CHANGE_FIELDS = ('dependencies', 'alerts', 'unassessed')


def check_finding(checker: Checker, finding: dict[str, Any], path: str) -> None:
    kind = finding.get('kind')
    value = finding.get('dependabot')
    where = f'{path}.dependabot'
    if value is not None:
        _package(checker, finding, value, where, path)
    if kind in ('dependabot.upgrade', 'dependabot.major_upgrade') and not isinstance(value, dict):
        checker.error(where, f'is required when kind is {kind}')
        return
    classification = value.get('classification') if isinstance(value, dict) else None
    if kind == 'dependabot.upgrade' and classification != 'easy':
        checker.error(
            f'{path}.kind',
            f'is dependabot.upgrade, but the classification is {classification!r}: only an easy '
            'upgrade goes into the upgrade PR; use dependabot.major_upgrade (eol, major), '
            'investigate (blocked) or drop the finding',
        )
    if kind == 'dependabot.major_upgrade':
        if classification not in ('eol', 'major'):
            checker.error(
                f'{path}.kind',
                f'is dependabot.major_upgrade, but the classification is {classification!r}: '
                'only a major bump or an end-of-life line',
            )
        elif value.get('fixed') is None:
            checker.error(
                f'{where}.fixed',
                'must name the version to move to when kind is dependabot.major_upgrade',
            )


def _package(
    checker: Checker, finding: dict[str, Any], value: Any, path: str, finding_path: str
) -> None:
    if not checker.object(value, path, PACKAGE_FIELDS):
        return
    checker.choice(value.get('ecosystem'), f'{path}.ecosystem', ECOSYSTEMS)
    checker.string(value.get('package'), f'{path}.package')
    checker.string(value.get('installed'), f'{path}.installed')
    checker.string(value.get('fixed'), f'{path}.fixed', nullable=True)
    checker.string_array(value.get('manifests'), f'{path}.manifests', min_items=1)
    classification = value.get('classification')
    checker.choice(classification, f'{path}.classification', CLASSIFICATIONS)
    if classification == 'no_fix' and value.get('fixed') is not None:
        checker.error(f'{path}.fixed', 'must be null when classification is no_fix')
    if classification in ('easy', 'major', 'blocked') and value.get('fixed') is None:
        checker.error(
            f'{path}.fixed', f'must name the fixed version when classification is {classification}'
        )
    if classification in ('eol', 'major') and 'tracked_by' not in finding:
        checker.error(
            f'{finding_path}.tracked_by',
            f'is required when classification is {classification}: search for existing tracked work '
            'and give its URL, or null if there is none',
        )


def summary(finding: dict[str, Any]) -> tuple[str, int, str] | None:
    """A finding about a package: its classification, and the alerts it covers."""
    alerts = sum(1 for ref in finding['source']['refs'] if ref.startswith('dependabot#'))
    if not alerts:
        return None
    what = (finding.get('dependabot') or {}).get('classification') or finding['kind']
    return what, alerts, 'alert'


def check_change(checker: Checker, change: dict[str, Any], path: str) -> None:
    value = change.get('dependabot')
    if value is None:
        return
    where = f'{path}.dependabot'
    if not checker.object(value, where, (), CHANGE_FIELDS):
        return
    if not value:
        checker.error(where, f'is empty: give at least one of {", ".join(CHANGE_FIELDS)}')
    if 'dependencies' in value:
        checker.array(
            value['dependencies'],
            f'{where}.dependencies',
            lambda v, p: _dependency(checker, v, p),
            min_items=1,
        )
    if 'alerts' in value:
        _alerts(checker, value['alerts'], f'{where}.alerts')
    if 'unassessed' in value:
        checker.array(
            value['unassessed'], f'{where}.unassessed', lambda v, p: _alert(checker, v, p)
        )


def _dependency(checker: Checker, value: Any, path: str) -> None:
    fields = ('ecosystem', 'package', 'before', 'after', 'manifests', 'direct', 'via', 'copy')
    if not checker.object(value, path, fields):
        return
    checker.choice(value.get('ecosystem'), f'{path}.ecosystem', ECOSYSTEMS)
    checker.string(value.get('package'), f'{path}.package')
    checker.string(value.get('before'), f'{path}.before', nullable=True)
    checker.string(value.get('after'), f'{path}.after', nullable=True)
    if value.get('before') is None and value.get('after') is None:
        checker.error(path, 'has neither before nor after')
    elif value.get('before') == value.get('after'):
        checker.error(f'{path}.after', 'equals before; an unchanged package is not a change')
    checker.string_array(value.get('manifests'), f'{path}.manifests', min_items=1)
    checker.boolean(value.get('direct'), f'{path}.direct')
    checker.string_array(value.get('via'), f'{path}.via')
    checker.string(value.get('copy'), f'{path}.copy', nullable=True)


def _alerts(checker: Checker, value: Any, path: str) -> None:
    if not checker.object(value, path, ('open_before', 'closed', 'already_fixed', 'undecided')):
        return
    counts = value.get('open_before')
    if checker.object(counts, f'{path}.open_before', deps.SEVERITIES):
        for severity in deps.SEVERITIES:
            checker.integer(counts.get(severity), f'{path}.open_before.{severity}', minimum=0)
    for key in ('closed', 'already_fixed', 'undecided'):
        checker.array(value.get(key), f'{path}.{key}', lambda v, p: _alert(checker, v, p))
    if isinstance(counts, dict) and isinstance(value.get('closed'), list):
        closed: dict[str, int] = {}
        for alert in value['closed']:
            if isinstance(alert, dict) and alert.get('severity') in deps.SEVERITIES:
                closed[alert['severity']] = closed.get(alert['severity'], 0) + 1
        for severity, number in closed.items():
            if isinstance(counts.get(severity), int) and number > counts[severity]:
                checker.error(
                    f'{path}.closed',
                    f'closes {number} {severity} alerts, but only {counts[severity]} were open',
                )


def _alert(checker: Checker, value: Any, path: str) -> None:
    if checker.object(value, path, ('number', 'package', 'severity')):
        checker.integer(value.get('number'), f'{path}.number', minimum=1)
        checker.string(value.get('package'), f'{path}.package')
        checker.choice(value.get('severity'), f'{path}.severity', deps.SEVERITIES)


def sections(change: dict[str, Any]) -> list[str]:
    """The pull request's tables: the packages it moves, the alerts it closes, and the alerts
    that opened after the assessment it was made from, which a later run picks up."""
    value = change['dependabot']
    lines: list[str] = []
    if value.get('dependencies'):
        lines += [*_dependency_table(value['dependencies']), '']
    if value.get('alerts'):
        lines += [*_alert_table(value['alerts']), '']
    if value.get('unassessed'):
        lines += [*_unassessed(value['unassessed']), '']
    return lines[:-1] if lines else lines


def signal(project: str, value: dict[str, Any], when: str) -> list[str]:
    """`dependabot.alerts_closed`: nothing checks it automatically yet, so the body says so, and
    gives the command."""
    lines = [
        f'{value["description"].strip().rstrip(".")}. Check by hand {when}; nothing checks '
        'this automatically yet.',
    ]
    numbers = [ref.removeprefix('dependabot#') for ref in value['refs']]
    if numbers and all(n.isdigit() for n in numbers):
        lines += [
            '',
            '```sh',
            f'for n in {" ".join(numbers)}; do',
            f'  gh api repos/{project}/dependabot/alerts/$n --jq \'"\\(.number) \\(.state)"\'',
            'done',
            '```',
        ]
    return lines


FINDINGS = FindingTerms(kinds=('upgrade', 'major_upgrade'), check=check_finding, summary=summary)
CHANGES = ChangeTerms(
    signals=('alerts_closed',), check=check_change, sections=sections, signal=signal
)


def _dependency_table(dependencies: list[dict[str, Any]]) -> list[str]:
    lines = [
        '## Package upgrades',
        '',
        '| Package | Before | After | Manifests |',
        '|---|---|---|---|',
    ]
    for dep in dependencies:
        name = f'`{dep["package"]}`'
        notes = []
        if dep['copy']:
            notes.append(f'nested copy: {dep["copy"]}')
        elif not dep['direct']:
            notes.append(f'transitive, via {", ".join(dep["via"])}' if dep['via'] else 'transitive')
        if dep['before'] is None:
            notes.append('new')
        if dep['after'] is None:
            notes.append('removed')
        if notes:
            name += f' *({"; ".join(notes)})*'
        after = dep['after'] or '–'
        if deps.is_major(dep['before'], dep['after']):
            after += ' **(major)**'
        manifests = ', '.join(f'`{m}`' for m in dep['manifests'])
        lines.append(f'| {name} | {dep["before"] or "–"} | {after} | {manifests} |')
    return lines


def _alert_table(alerts: dict[str, Any]) -> list[str]:
    open_before = alerts['open_before']
    closed = Counter(a['severity'] for a in alerts['closed'])
    total_open = sum(open_before.values())
    lines = [
        '## Dependabot alerts addressed',
        '',
        f'{len(alerts["closed"])} of the {total_open} open alerts close when this merges.',
        '',
        '| Severity | Open now | Closed by this PR | Still open |',
        '|---|---:|---:|---:|',
    ]
    for severity in deps.SEVERITIES:
        before = open_before[severity]
        lines.append(
            f'| {severity.capitalize()} | {before} | {closed[severity]} | {before - closed[severity]} |'
        )
    lines.append(
        f'| **Total** | **{total_open}** | **{len(alerts["closed"])}** '
        f'| **{total_open - len(alerts["closed"])}** |'
    )
    if alerts['already_fixed']:
        numbers = ', '.join(f'#{a["number"]} ({a["package"]})' for a in alerts['already_fixed'])
        lines += ['', f'Already fixed before this change, so they should close anyway: {numbers}.']
    if alerts['undecided']:
        numbers = ', '.join(f'#{a["number"]} ({a["package"]})' for a in alerts['undecided'])
        lines += ['', f'Could not decide from version ranges, so check by hand: {numbers}.']
    return lines


def _unassessed(alerts: list[dict[str, Any]]) -> list[str]:
    order = {severity: index for index, severity in enumerate(deps.SEVERITIES)}
    rows = sorted(alerts, key=lambda a: (order.get(a['severity'], 9), a['number']))
    return [
        '## Awaiting assessment',
        '',
        f'{quantity(len(rows), "alert")} opened after the assessment this PR was made from. The '
        'next assessment classifies them, and a later upgrade PR picks up the easy ones.',
        '',
        '| Severity | Alert | Package |',
        '|---|---:|---|',
        *(f'| {a["severity"].capitalize()} | #{a["number"]} | `{a["package"]}` |' for a in rows),
    ]
