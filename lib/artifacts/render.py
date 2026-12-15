"""Render artifacts as the markdown people read.

Everything a reader sees is derived from the artifacts: tables, counts and figures are computed
here, so they can't disagree with the data. Inputs are assumed valid; the command line validates
before it renders.
"""

import re
from collections import Counter
from datetime import datetime, time, timedelta
from typing import Any, Literal

from .change import ALERT_SEVERITIES, is_major

ISSUE_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/issues/\d+')


SEVERITY_ORDER = ('critical', 'important', 'suggestion', 'nit')
SEVERITY_HEADINGS = {
    'critical': 'Critical',
    'important': 'Important',
    'suggestion': 'Suggestions',
    'nit': 'Nits',
}
OPEN = ('new', 'still_open')
BLOCKING = ('critical', 'important')

Inline = Literal['none', 'suggestions', 'all']


# --- Reviews -----------------------------------------------------------------------------------


def disposition(review: dict[str, Any]) -> str:
    open_findings = [f for f in review['findings'] if f['status'] in OPEN]
    if any(f['severity'] in BLOCKING for f in open_findings):
        return 'Changes requested'
    if open_findings:
        return 'No blocking findings'
    return 'No findings'


def counts(review: dict[str, Any]) -> str:
    tally = Counter(f['severity'] for f in review['findings'] if f['status'] in OPEN)
    parts = [f'{tally[s]} {_plural(s, tally[s])}' for s in SEVERITY_ORDER if tally[s]]
    return ', '.join(parts) if parts else 'none open'


def review_comment(review: dict[str, Any], run: dict[str, Any], inline: Inline = 'none') -> str:
    """The single consolidated comment: every finding."""
    findings = review['findings']
    open_findings = [f for f in findings if f['status'] in OPEN]
    lines = [
        '## Code review',
        '',
        f'**{disposition(review)}** ({counts(review)})',
        '',
        review['summary'].strip(),
    ]
    for severity in SEVERITY_ORDER:
        group = [f for f in open_findings if f['severity'] == severity]
        if not group:
            continue
        lines += ['', f'### {SEVERITY_HEADINGS[severity]}']
        for finding in group:
            lines += ['', *_finding_lines(finding, posted_inline=is_inline(finding, inline))]

    earlier = [f for f in findings if f['status'] not in OPEN]
    if earlier:
        lines += ['', '### Since the last review', '']
        for finding in earlier:
            lines.append(
                f'- **{finding["id"]}. {finding["title"]}**: {finding["status"].replace("_", " ")}'
            )

    lines += [
        '',
        f'<sub>Reviewed {review["head_sha"][:10]} by {run_line(run)}.</sub>',
    ]
    return '\n'.join(lines) + '\n'


def review_payload(
    review: dict[str, Any], run: dict[str, Any], inline: Inline = 'none'
) -> dict[str, Any]:
    """The body for POST /repos/{owner}/{repo}/pulls/{number}/reviews.

    Always event COMMENT: an agent's review neither approves nor blocks. Bound to head_sha, so
    GitHub refuses it if the PR has moved on.
    """
    comments = []
    for finding in review['findings']:
        if finding['status'] not in OPEN or not is_inline(finding, inline):
            continue
        location = finding['location']
        comment: dict[str, Any] = {
            'path': location['path'],
            'line': location['line'],
            'side': location['side'],
            'body': _inline_body(finding),
        }
        if 'start_line' in location:
            comment['start_line'] = location['start_line']
            comment['start_side'] = location['start_side']
        comments.append(comment)
    return {
        'commit_id': review['head_sha'],
        'event': 'COMMENT',
        'body': review_comment(review, run, inline),
        'comments': comments,
        # Kept with the result for the retrospective to compare; not sent (results._review).
        'inline': inline,
    }


def is_inline(finding: dict[str, Any], inline: Inline) -> bool:
    """Whether a finding is posted as an inline comment under the `inline` setting.

    Only `new` findings: an earlier finding carried into a follow-up already has its comment,
    which GitHub keeps on the latest diff while its lines are unchanged, and marks outdated once
    they change. Posting it again would put two comments on one line.
    """
    location = finding.get('location')
    if inline == 'none' or finding['status'] != 'new' or not location or not location['in_diff']:
        return False
    return inline == 'all' or finding['suggestion'] is not None


def _finding_lines(finding: dict[str, Any], posted_inline: bool) -> list[str]:
    title = f'**{finding["id"]}. {finding["title"]}**'
    location = finding.get('location')
    if location:
        span = location['line']
        if 'start_line' in location:
            span = f'{location["start_line"]}-{location["line"]}'
        side = ' (removed line)' if location['side'] == 'LEFT' else ''
        title += f' `{location["path"]}:{span}`{side}'
    notes = []
    if finding['status'] == 'still_open':
        notes.append('still open from the last review')
    if finding['evidence'] == 'inferred':
        notes.append('inferred, not verified')
    if finding['rule']:
        notes.append(f'rule `{finding["rule"]}`')
    if posted_inline:
        notes.append('suggestion posted inline')
    lines = [title + (f' ({"; ".join(notes)})' if notes else ''), '', finding['body'].strip()]
    if finding['suggestion'] is not None and not posted_inline:
        lines += ['', 'Suggested replacement:', '', '```', finding['suggestion'], '```']
    return lines


def _inline_body(finding: dict[str, Any]) -> str:
    severity = SEVERITY_HEADINGS[finding['severity']].rstrip('s')
    body = f'**{severity}: {finding["title"]}** ({finding["id"]})\n\n{finding["body"].strip()}'
    if finding['suggestion'] is not None:
        body += f'\n\n```suggestion\n{finding["suggestion"]}\n```'
    return body


# --- Changes -----------------------------------------------------------------------------------


def change_body(
    change: dict[str, Any],
    findings: list[dict[str, Any]],
    run: dict[str, Any],
    not_in_this_pr: list[dict[str, Any]] = (),  # type: ignore[assignment]
    issue: str | None = None,
    unassessed: list[dict[str, Any]] = (),  # type: ignore[assignment]
) -> str:
    """The pull request body for a change.

    `unassessed` are alerts that opened after the assessment the change was made from: listed
    as awaiting assessment, so the fixes already assessed go out without waiting for them.

    `findings` are the ones this change addresses. `not_in_this_pr` are the pass's other
    findings, listed so the PR says what it deliberately leaves out. `run` is the run that
    opened the PR. `issue` is the run's published result (a triage issue), which the PR refers
    to without closing: every pull request has an issue.
    """
    if issue is not None and not ISSUE_URL.fullmatch(issue):
        raise ValueError(f'{issue!r} is not a GitHub issue URL')
    lines = [change['effect'].strip(), '']
    lines += ['## Findings addressed', '']
    for finding in findings:
        refs = ', '.join(finding['source']['refs'])
        lines.append(f'- **{finding["title"]}** ({finding["severity"]}; {refs})')

    errors = [f for f in findings if f.get('impact')]
    if errors:
        lines += ['', *_errors_table(errors)]
    if change.get('dependencies'):
        lines += ['', *_dependency_table(change['dependencies'])]
    if change.get('alerts'):
        lines += ['', *_alert_table(change['alerts'])]

    lines += ['', '## What it touches', '']
    lines += [f'- {item}' for item in change['blast_radius']]

    lines += ['', '## Verification', '']
    if change['verified']:
        lines += ['| Check | Result | Note |', '|---|---|---|']
        for check in change['verified']:
            note = check.get('note', '')
            result = 'runs in CI on this PR' if check['result'] == 'ci' else check['result']
            lines.append(f'| `{cell(check["check"])}` | {result} | {cell(note)} |')
    if change['not_verified']:
        lines += ['', '**Not verified:**', '']
        lines += [f'- {item}' for item in change['not_verified']]

    lines += ['', *_signal(change['project'], change['success_signal'])]

    if not_in_this_pr:
        lines += ['', '## Not in this PR', '', *_left_out(not_in_this_pr)]
    if unassessed:
        order = {severity: index for index, severity in enumerate(ALERT_SEVERITIES)}
        rows = sorted(unassessed, key=lambda a: (order.get(a['severity'], 9), a['number']))
        lines += [
            '',
            '## Awaiting assessment',
            '',
            f'{quantity(len(rows), "alert")} opened after the assessment this PR was made from. The '
            'next assessment classifies them, and a later upgrade PR picks up the easy ones.',
            '',
            '| Severity | Alert | Package |',
            '|---|---:|---|',
            *(
                f'| {a["severity"].capitalize()} | #{a["number"]} | `{a["package"]}` |'
                for a in rows
            ),
        ]
    if issue:
        lines += ['', f'Refs {issue}']

    lines += ['', '## Revert', '', change['revert'].strip(), '']
    lines += [f'<sub>Opened by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)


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
        if is_major(dep['before'], dep['after']):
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
    for severity in ALERT_SEVERITIES:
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


def _errors_table(findings: list[dict[str, Any]]) -> list[str]:
    """How often the errors a change addresses happen, from the findings' impact."""
    lines = [
        '## Errors addressed',
        '',
        '| Error | Issues | Events | Users |',
        '|---|---|---:|---:|',
    ]
    for finding in findings:
        impact = finding['impact']
        lines.append(
            f'| {cell(finding["title"])} | {", ".join(finding["source"]["refs"])} '
            f'| {impact.get("events", "–")} | {impact.get("users", "–")} |'
        )
    days = {f['impact']['period_days'] for f in findings}
    if len(days) == 1:
        lines += ['', f'Events and users over the last {days.pop()} days.']
    return lines


def _signal(project: str, signal: dict[str, Any]) -> list[str]:
    days = signal['check_after_days']
    when = 'at merge' if days == 0 else f'{days} day{"" if days == 1 else "s"} after merge'
    if signal['kind'] == 'sentry_quiet':
        return [
            '## How we will know it worked',
            '',
            f'{signal["description"].strip().rstrip(".")}. The Sentry retrospective checks this '
            f"{when}, from each issue's last event: {', '.join(signal['refs'])}.",
        ]
    # Nothing checks this signal automatically yet, so the body says so, and gives the command
    # where there is one.
    lines = [
        '## How we will know it worked',
        '',
        f'{signal["description"].strip().rstrip(".")}. Check by hand {when}; nothing checks '
        'this automatically yet.',
    ]
    numbers = [ref.removeprefix('dependabot#') for ref in signal['refs']]
    if signal['kind'] == 'alerts_closed' and all(n.isdigit() for n in numbers):
        lines += [
            '',
            '```sh',
            f'for n in {" ".join(numbers)}; do',
            f'  gh api repos/{project}/dependabot/alerts/$n --jq \'"\\(.number) \\(.state)"\'',
            'done',
            '```',
        ]
    return lines


def _left_out(findings: list[dict[str, Any]]) -> list[str]:
    """The findings a PR leaves out, grouped by what happens to them, needing a person first.

    A finding with tracked work is grouped under it, so one plan covering many packages reads
    as one line of work rather than a repeated link. Each line says how many alerts it holds.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for finding in findings:
        dependency = finding.get('dependency') or {}
        tracked = dependency.get('tracked_by', ...)
        key = 'untracked' if tracked is None else 'other' if tracked is ... else tracked
        groups.setdefault(key, []).append(finding)

    def size(group: list[dict[str, Any]]) -> int:
        return sum(_measure(f)[0] for f in group)

    def totals(group: list[dict[str, Any]]) -> str:
        by_noun: dict[str, int] = {}
        for finding in group:
            count, noun = _measure(finding)
            by_noun[noun] = by_noun.get(noun, 0) + count
        return ', '.join(quantity(count, noun) for noun, count in by_noun.items())

    lines: list[str] = []
    order = [k for k in ('untracked', 'other') if k in groups]
    order += sorted(
        (k for k in groups if k not in ('untracked', 'other')), key=lambda k: -size(groups[k])
    )
    for key in order:
        # Most severe first, then the biggest: a small important finding outranks a large nit.
        group = sorted(
            groups[key],
            key=lambda f: (SEVERITY_RANK.get(f['severity'], 3), -_measure(f)[0], f['title']),
        )

        heading = {
            'untracked': 'Not tracked anywhere yet',
            'other': 'Left out for the reason given',
        }.get(key) or f'Tracked in {link(key)}'
        lines += [f'**{heading}** ({totals(group)}):', '']
        for finding in group:
            dependency = finding.get('dependency') or {}
            what = dependency.get('classification', finding['kind']).replace('_', ' ')
            note = f'{quantity(*_measure(finding))}, {what}'
            line = f'- **{finding["title"]}** ({note})'
            if key == 'other':
                line += f'. {finding["claim"].strip()}'
            lines.append(line)
        lines.append('')
    return lines


def _measure(finding: dict[str, Any]) -> tuple[int, str]:
    """How big a finding is: its Dependabot alerts; for an error, its events; otherwise how many
    things it cites."""
    refs = finding['source']['refs']
    alerts = sum(1 for ref in refs if ref.startswith('dependabot#'))
    if alerts:
        return alerts, 'alert'
    if finding.get('impact'):
        return finding['impact'].get('events', 0), 'event'
    return len(refs), 'issue'


SEVERITY_RANK = {'critical': 0, 'important': 1, 'suggestion': 2}


def link(url: str) -> str:
    """A tracking URL as a reader would name it: #N for an issue or PR, the branch for a tree."""
    parts = url.rstrip('/').split('/')
    if len(parts) >= 2 and parts[-2] in ('issues', 'pull') and parts[-1].isdigit():
        return f'#{parts[-1]}'
    if 'tree' in parts:
        branch = '/'.join(parts[parts.index('tree') + 1 :])
        return f'branch [`{branch}`]({url})'
    return f'<{url}>'


# --- Retrospectives ---------------------------------------------------------------------------


# --- Dependency assessments ---------------------------------------------------------------------


# --- Dependency reports ------------------------------------------------------------------------


def period_name(period: dict[str, str]) -> str:
    """A period as people say it: `November 2026` for a calendar month, otherwise its first
    and last days (`until` is the moment after it ends)."""
    since = datetime.fromisoformat(period['since'].replace('Z', '+00:00'))
    until = datetime.fromisoformat(period['until'].replace('Z', '+00:00'))
    midnight = since.time() == until.time() == time(0)
    if midnight and since.day == until.day == 1 and _months(since, until) == 1:
        return month_name(f'{since:%Y-%m}')
    last = until - timedelta(days=1) if until.time() == time(0) else until
    if last.date() <= since.date():
        return day_name(since.isoformat())
    return f'{day_name(since.isoformat())} to {day_name(last.isoformat())}'


def findings_section(findings: list[dict[str, Any]]) -> list[str]:
    lines = ['', '## Findings', '']
    if not findings:
        lines.append('No findings this period.')
    for kind, heading in FINDING_GROUPS:
        group = [f for f in findings if f['kind'] == kind]
        if not group:
            continue
        lines += [f'### {heading}', '']
        for finding in group:
            refs = ', '.join(e['ref'] for e in finding['evidence'])
            lines += [
                f'- **{finding["title"]}** ({finding["severity"]}). {finding["claim"].strip()} '
                f'Evidence: {refs}.'
            ]
        lines.append('')
    return lines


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
        group = sorted((f for f in findings if f['kind'] == kind), key=lambda f: -_measure(f)[0])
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


def _reaction(finding: dict[str, Any]) -> str:
    if finding['later_status'] == 'addressed' or finding['lines_changed']:
        return 'acted on'
    if finding['later_status'] in ('declined', 'withdrawn'):
        return finding['later_status']
    return 'no sign'


def pr_outcome(pr: dict[str, Any]) -> str:
    if pr['state'] == 'merged':
        return 'merged after edits' if pr['edited'] else 'merged'
    if pr['state'] == 'closed':
        return 'closed'
    notes = [n for n, on in (('draft', pr['draft']), ('stale', pr['stale'])) if on]
    return 'open' + (f' ({", ".join(notes)})' if notes else '')


def quantity(number: int, noun: str, plural: str | None = None) -> str:
    return f'{number} {noun if number == 1 else plural or noun + "s"}'


# --- Runs ------------------------------------------------------------------------------------


def run_line(run: dict[str, Any]) -> str:
    return f'run `{run["id"]}`, started by {run_details(run)}'


# --- Helpers -----------------------------------------------------------------------------------


def cell(text: str) -> str:
    return text.replace('|', '\\|').replace('\n', ' ')


FINDING_GROUPS = (
    ('skill_change', 'Proposed changes to the workflow'),
    ('investigate', 'For the project'),
    ('external', 'Waiting on others'),
)


def month_name(month: str) -> str:
    year, number = month.split('-')
    return f'{MONTH_NAMES[int(number) - 1]} {year}'


def _months(since: datetime, until: datetime) -> int:
    return (until.year - since.year) * 12 + until.month - since.month


def day_name(stamp: str) -> str:
    year, month, day = stamp[:10].split('-')
    return f'{int(day)} {MONTH_NAMES[int(month) - 1]} {year}'


def run_details(run: dict[str, Any]) -> str:
    sha = run['produced_by']['automation_sha']
    sha = sha[:10] + (' with uncommitted changes' if sha.endswith('-dirty') else '')
    produced_by = run['produced_by']
    skill = produced_by['skill'] + (
        f' {produced_by["skill_version"]}' if 'skill_version' in produced_by else ''
    )
    if produced_by.get('skill_source', 'installed') != 'installed':
        skill += f' ({produced_by["skill_source"]})'
    if 'mason_version' in produced_by:
        mason = f'mason {produced_by["mason_version"]} ({sha})'
    else:
        mason = f'mason {sha}'
    return f'{run["started_by"]} ({run["trigger"]}) at {run["started_at"]}, {skill}, {mason}'


def _plural(severity: str, number: int) -> str:
    word = {'suggestion': 'suggestion', 'nit': 'nit'}.get(severity, severity)
    return word + ('s' if number != 1 and severity in ('suggestion', 'nit') else '')


MONTH_NAMES = (
    'January',
    'February',
    'March',
    'April',
    'May',
    'June',
    'July',
    'August',
    'September',
    'October',
    'November',
    'December',
)
