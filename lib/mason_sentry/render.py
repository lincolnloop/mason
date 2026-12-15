"""How the Sentry workflows' results read: the triage issue and the retrospective."""

from collections import Counter
from typing import Any

from artifacts.render import (
    findings_section,
    measure,
    period_name,
    pr_outcome,
    quantity,
    run_line,
)

TRIAGE_GROUPS = (
    ('code_fix', 'Fixable, once approved'),
    ('investigate', 'Needs analysis'),
    ('data_fix', 'Data to fix'),
    ('archive', 'To archive or resolve in Sentry'),
    ('external', 'Waiting on others'),
)


def triage_title(environment: str, run: dict[str, Any]) -> str:
    return f'Sentry triage ({environment}): {run["started_at"][:10]}'


def triage_body(environment: str, findings: list[dict[str, Any]], run: dict[str, Any]) -> str:
    """A sentry-errors run's triage: every new finding, by verdict, for a person to decide on.
    Each is listed with its id, which `mason approve` and `mason dismiss` take."""
    lines = [
        f'**{triage_title(environment, run)}.**',
        '',
        f'{quantity(len(findings), "finding")} from the unresolved errors in {environment}, each '
        'waiting for a decision. Errors already in an open PR or triage issue are left out. A '
        'fixable finding is fixed only once approved, one by one; a finding that needs analysis '
        'is investigated first.',
    ]
    for kind, heading in TRIAGE_GROUPS:
        group = sorted((f for f in findings if f['kind'] == kind), key=lambda f: -measure(f)[0])
        if not group:
            continue
        lines += ['', f'## {heading}', '']
        for finding in group:
            refs = ', '.join(finding['source']['refs'])
            impact = finding.get('impact') or {}
            weight = (
                f'{impact.get("events", 0)} events, {impact.get("users", 0)} users'
                if impact
                else finding['severity']
            )
            lines.append(
                f'- **{finding["title"]}** ({refs}; {weight}; `{finding["id"]}`). '
                f'{finding["claim"].strip()}'
            )
    lines += ['', f'<sub>Opened by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)


def sentry_retrospective_title(outcomes: dict[str, Any]) -> str:
    period = outcomes['period']
    return f'Sentry retrospective: {period_name(period)}'


def sentry_retrospective_body(
    outcomes: dict[str, Any], findings: list[dict[str, Any]], run: dict[str, Any]
) -> str:
    """The report issue for a Sentry retrospective: did the fixes work, what is still open."""
    prs, triage = outcomes['prs'], outcomes['triage_issues']
    signals = Counter(pr['signal']['status'] for pr in prs)
    lines = [
        f'**{sentry_retrospective_title(outcomes)}.**',
        '',
        f'{quantity(len(prs), "fix PR")}: {signals["met"]} working (quiet for '
        f'{outcomes["policy"]["quiet_after_days"]} days after merge), {signals["not_met"]} not '
        f'working (errors after the fix was deployed), {signals["pending"]} still being watched, '
        f'{signals["not_applicable"]} not merged. {quantity(len(triage), "triage issue")}, '
        f'{sum(1 for t in triage if t["state"] == "open")} still open.',
        '',
        '## Fix PRs',
        '',
    ]
    if prs:
        lines += [
            '| PR | Outcome | Issues | Signal | Last event after merge |',
            '|---|---|---|---|---|',
        ]
        for pr in prs:
            issues = pr['signal']['issues']
            late = [i['short_id'] for i in issues if i['after_fix']]
            lines.append(
                f'| #{pr["number"]} | {pr_outcome(pr)} | {", ".join(i["short_id"] for i in issues) or "–"} '
                f'| {pr["signal"]["status"].replace("_", " ")} | {", ".join(late) or "–"} |'
            )
    else:
        lines.append('No fix PRs in this period.')
    if outcomes['by_class']:
        lines += [
            '',
            '## By class',
            '',
            'Whether fixes of one class of error can be trusted more than one approval at a time '
            'is decided from these figures, over many periods, never from one.',
            '',
            '| Class | Fixes | Merged | Merged unchanged | Working | Not working | Watching |',
            '|---|---:|---:|---:|---:|---:|---:|',
        ]
        for name, c in outcomes['by_class'].items():
            lines.append(
                f'| {name} | {c["fixes"]} | {c["merged"]} | {c["merged_unchanged"]} | {c["met"]} '
                f'| {c["not_met"]} | {c["pending"]} |'
            )
    lines += ['', '## Unresolved now', '', '| Environment | Unresolved issues |', '|---|---:|']
    lines += [f'| {env} | {count} |' for env, count in outcomes['unresolved_now'].items()]
    if triage:
        lines += ['', '## Triage issues', '']
        for issue in triage:
            lines.append(
                f'- #{issue["number"]} ({issue["state"]}, {quantity(len(issue["findings"]), "finding")}, '
                f'opened {issue["created_at"][:10]})'
            )
    lines += findings_section(findings)
    lines += ['', f'<sub>Reported by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)
