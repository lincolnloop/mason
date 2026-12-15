"""How the code review retrospective reads."""

from collections import Counter
from typing import Any

from artifacts.api import (
    REVIEW_SEVERITIES as SEVERITY_ORDER,
)
from artifacts.api import (
    findings_section,
    period_name,
    run_line,
)

from .markdown import cell, quantity


def review_retrospective_title(outcomes: dict[str, Any]) -> str:
    period = outcomes['period']
    return f'Code review retrospective: {period_name(period)}'


def review_retrospective_body(
    outcomes: dict[str, Any], findings: list[dict[str, Any]], run: dict[str, Any]
) -> str:
    """The report issue for a code-review retrospective: what happened to the findings it
    posted, by category and severity, then the retrospective's own findings."""
    reviews = outcomes['reviews']
    posted = [f for r in reviews for f in r['findings']]
    lines = [
        f'**{review_retrospective_title(outcomes)}.**',
        '',
        f'{quantity(len(reviews), "review")} on {quantity(len({r["pr"] for r in reviews}), "PR")}, '
        f'with {quantity(len(posted), "finding")}. A finding counts as acted on when its lines '
        'changed in a later commit, or a follow-up review found it addressed.',
    ]
    if posted:
        # The inline setting each finding's review was posted with, for comparing settings.
        settings = {id(f): r['inline'] or 'unrecorded' for r in reviews for f in r['findings']}
        tables = (
            ('By category', 'Category', lambda f: f['category']),
            ('By severity', 'Severity', lambda f: f['severity']),
            ('By inline setting', 'Setting', lambda f: settings[id(f)]),
        )
        for heading, label, key in tables:
            lines += [
                '',
                f'## {heading}',
                '',
                f'| {label} | Findings | Acted on | Declined | Withdrawn | No sign | Thread resolved |',
                '|---|---:|---:|---:|---:|---:|---:|',
            ]
            values = sorted(
                {key(f) for f in posted},
                key=lambda v: SEVERITY_ORDER.index(v) if label == 'Severity' else v,
            )
            for value in values:
                group = [f for f in posted if key(f) == value]
                tally = Counter(_reaction(f) for f in group)
                resolved = sum(1 for f in group if (f.get('thread') or {}).get('resolved'))
                lines.append(
                    f'| {cell(value)} | {len(group)} | {tally["acted on"]} | {tally["declined"]} '
                    f'| {tally["withdrawn"]} | {tally["no sign"]} | {resolved} |'
                )
    lines += findings_section(findings)
    lines += ['', f'<sub>Reported by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)


def _reaction(finding: dict[str, Any]) -> str:
    if finding['later_status'] == 'addressed' or finding['lines_changed']:
        return 'acted on'
    if finding['later_status'] in ('declined', 'withdrawn'):
        return finding['later_status']
    return 'no sign'
