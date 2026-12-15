"""How the dependency workflows' results read: the assessment issue, the report, the
retrospective, and the comment a run leaves on the upgrade PR it stopped for."""

from collections import Counter
from typing import Any

from artifacts import posts
from artifacts.render import (
    cell,
    day_name,
    findings_section,
    link,
    month_name,
    period_name,
    pr_outcome,
    quantity,
    run_details,
    run_line,
)
from artifacts.run import published

from . import assessment, deps

MAJOR_UPGRADES = 'dependency-major-upgrades'


def retrospective_title(outcomes: dict[str, Any]) -> str:
    period = outcomes['period']
    return f'Dependency retrospective: {period_name(period)}'


def retrospective_body(
    outcomes: dict[str, Any], findings: list[dict[str, Any]], run: dict[str, Any]
) -> str:
    """The report issue: derived tables from the outcomes, then the retrospective's findings."""
    prs, alerts, policy = outcomes['prs'], outcomes['alerts'], outcomes['policy']
    states = Counter(pr['state'] for pr in prs)
    edited = sum(1 for pr in prs if pr['state'] == 'merged' and pr['edited'])
    stale = sum(1 for pr in prs if pr['stale'])
    fixed_total = sum(alerts['fixed'].values())
    fixed_advisories = sum(alerts['advisories']['fixed'].values())
    moved_total = sum(alerts['moved'].values())
    open_total = sum(alerts['open_at_end'].values())
    overdue = alerts['open_past_target']
    majors = [pr for pr in prs if pr.get('workflow') == MAJOR_UPGRADES]
    of_them = f' ({len(majors)} of them major upgrades)' if majors else ''
    pr_summary = (
        f'{quantity(len(prs), "upgrade PR")}{of_them}: {states["merged"]} merged '
        f'({edited} after edits), '
        f'{states["closed"]} closed without merging, {states["open"]} open ({stale} stale).'
        if prs
        else 'No upgrade PRs in this period.'
    )
    lines = [
        f'**{retrospective_title(outcomes)}.**',
        '',
        f'{pr_summary} {quantity(fixed_total, "alert")} fixed '
        f'({fixed_advisories} {"advisory" if fixed_advisories == 1 else "advisories"}; '
        f'{len(alerts["fixed_by_upgrade_prs"])} by upgrade PRs), '
        f'{sum(alerts["opened"].values())} opened, {sum(alerts["dismissed"].values())} dismissed'
        + (
            f', {moved_total} closed on one manifest but still open on another'
            if moved_total
            else ''
        )
        + f'. {open_total} open at the end of the period, {len(overdue)} of them past their '
        'target.',
        '',
        '## Time to fix',
        '',
        '| Severity | Target | Fixed | Median days | Slowest | Open at end | Past target |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    late = Counter(a['severity'] for a in overdue)
    for severity in deps.SEVERITIES:
        timing = alerts['days_to_fix'][severity]
        lines.append(
            f'| {severity.capitalize()} | {policy["fix_within_days"][severity]} days '
            f'| {alerts["fixed"][severity]} | {_number(timing["median"])} '
            f'| {_number(timing["max"])} | {alerts["open_at_end"][severity]} | {late[severity]} |'
        )
    if overdue:
        lines += [
            '',
            '<details>',
            f'<summary>The {quantity(len(overdue), "alert")} past target</summary>',
            '',
            '| Severity | Alert | Package | Open for |',
            '|---|---:|---|---:|',
        ]
        lines += [
            f'| {a["severity"].capitalize()} | #{a["number"]} | `{a["package"]}` '
            f'| {_number(a["age_days"])} days |'
            for a in overdue
        ]
        lines += ['', '</details>']

    lines += ['', '## Upgrade PRs', '']
    if prs:
        # A major upgrade's review is expected to take longer: say which PRs were one.
        kind = (
            (lambda pr: f' {"Major" if pr in majors else "Easy"} |') if majors else (lambda pr: '')
        )
        lines += [
            '| PR |'
            + (' Upgrade |' if majors else '')
            + ' Started by | Outcome | Days open | CI | Alerts closed |',
            '|---|' + ('---|' if majors else '') + '---|---|---:|---|---:|',
        ]
        for pr in prs:
            started = f'{pr["run"]["started_by"]} ({pr["run"]["trigger"]})' if pr['run'] else '–'
            lines.append(
                f'| #{pr["number"]} |{kind(pr)} {cell(started)} | {pr_outcome(pr)} '
                f'| {_number(pr["days_open"])} | {cell(_ci_text(pr["ci"]))} '
                f'| {len(pr["alerts_closed"])} |'
            )
    else:
        lines.append('No upgrade PRs were open in this period.')

    if outcomes['stopped_runs']:
        lines += ['', '## Runs that stopped for an open PR', '']
        for stopped in outcomes['stopped_runs']:
            lines.append(
                f'- `{stopped["id"]}`, started by {stopped["started_by"]} ({stopped["trigger"]}), '
                f'stopped for #{stopped["pr"]} with '
                f"{quantity(stopped['alerts_not_covered'], 'alert')} it didn't cover."
            )
    if outcomes['reverts']:
        lines += ['', '## Reverted upgrades', '']
        for revert in outcomes['reverts']:
            lines.append(
                f'- {revert["sha"][:10]} {cell(revert["subject"])} ({revert["date"][:10]})'
            )

    flagged = [p for p in outcomes['packages'] if p['flags']]
    unchecked = [p for p in outcomes['packages'] if p['error']]
    lines += ['', '## Package health', '']
    if flagged:
        lines += [
            f'Stale means no release for {policy["stale_after_months"]} months.',
            '',
            '| Package | Flags | Latest release | Open alerts | Note |',
            '|---|---|---|---:|---|',
        ]
        for package in flagged:
            released = (package['latest_released_at'] or '')[:10] or '–'
            lines.append(
                f'| `{package["package"]}` ({package["ecosystem"]}) | {", ".join(package["flags"])} '
                f'| {package["latest"] or "–"}, {released} | {package["open_alerts"]} '
                f'| {cell(package["deprecated"] or "")} |'
            )
    else:
        lines.append(
            f'None of the {quantity(len(outcomes["packages"]), "package")} checked is stale, deprecated or archived.'
        )
    if unchecked:
        names = ', '.join(f'`{p["package"]}`' for p in unchecked)
        lines += ['', f'Could not check: {names}.']

    lines += findings_section(findings)
    lines += ['', f'<sub>Reported by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)


# The order an assessment lists its findings in: what needs a decision first, what will be done
# next, then what is waiting on someone else.
ASSESSMENT_SECTIONS = (
    (
        'eol',
        'End-of-life lines',
        'No fix will come for the installed line: the dependency has to move to a supported one.',
    ),
    (
        'major',
        'Major upgrades',
        'Fixed only in a new major version: each needs its own PR and test pass.',
    ),
    (
        'blocked',
        "Blocked by a parent's range",
        'A fix exists, but another package holds this one back.',
    ),
    ('easy', 'Easy upgrades', 'The next dependency-upgrades run applies these.'),
    ('no_fix', 'No upstream fix', 'Nothing to install yet.'),
)


def assessment_title(assessment: dict[str, Any]) -> str:
    return f'Dependency assessment: {month_name(assessment["assessed_at"][:7])}'


def assessment_body(
    assessment: dict[str, Any],
    findings: list[dict[str, Any]],
    run: dict[str, Any],
    previous: str | None = None,
) -> str:
    """The month's assessment issue: the current state of every open alert, replaced on each run.

    `previous` is the link to the previous month's issue, when this one starts a month."""
    alerts = assessment['alerts']
    by_finding: dict[str, list[dict[str, Any]]] = {}
    for row in alerts:
        if row['finding']:
            by_finding.setdefault(row['finding'], []).append(row)
    severities = Counter(row['severity'] for row in alerts)
    counts = ', '.join(f'{severities[s]} {s}' for s in deps.SEVERITIES if severities[s])
    lines = [
        f'**{quantity(len(alerts), "open alert")}** ({counts or "none"}), assessed '
        f'{day_name(assessment["assessed_at"])} against `{assessment["commit"][:10]}`. This issue '
        'always shows the latest assessment; each run adds a comment saying what changed.',
        '',
    ]
    if previous:
        lines += [f'Continues {previous}.', '']
    by_id = {f['id']: f for f in findings}
    for key, heading, explanation in ASSESSMENT_SECTIONS:
        group = [
            by_id[i]
            for i in assessment['findings']
            if i in by_id and by_id[i].get('dependency', {}).get('classification') == key
        ]
        if not group:
            continue
        lines += [f'## {heading}', '', explanation, '']
        lines += [
            '| Package | Installed | Fixed in | Alerts | Most severe | Tracked in |',
            '|---|---|---|---:|---|---|',
        ]
        for item in sorted(
            group, key=lambda f: (_worst(by_finding.get(f['id'], [])), f['dependency']['package'])
        ):
            dependency = item['dependency']
            rows = by_finding.get(item['id'], [])
            tracked = dependency.get('tracked_by', ...)
            where = '–' if tracked is ... else 'not tracked' if tracked is None else link(tracked)
            lines.append(
                f'| `{dependency["package"]}` ({dependency["ecosystem"]}) | {dependency["installed"]} '
                f'| {dependency["fixed"] or "–"} | {len(rows)} '
                f'| {deps.SEVERITIES[_worst(rows)].capitalize() if rows else "–"} | {where} |'
            )
        lines.append('')
    fixed = [row for row in alerts if row['classification'] == 'already_fixed']
    if fixed:
        numbers = ', '.join(f'#{row["number"]}' for row in fixed)
        lines += [
            '## Already fixed',
            '',
            f'Installed versions already fix {numbers}; Dependabot closes them on its next scan.',
            '',
        ]
    lines += [f'<sub>Assessed by {run_line(run)}.</sub>', '']
    return '\n'.join(lines)


def assessment_comment(
    changes: dict[str, list[Any]], assessment: dict[str, Any], run: dict[str, Any]
) -> str:
    """What changed since the previous assessment, as a comment on the issue."""
    new, closed, moved = changes['new'], changes['closed'], changes['reclassified']
    if not (new or closed or moved):
        summary = 'No change since the previous assessment.'
    else:
        summary = (
            '; '.join(
                part
                for part in (
                    f'{quantity(len(new), "new alert")}' if new else '',
                    f'{len(closed)} closed' if closed else '',
                    f'{len(moved)} reclassified' if moved else '',
                )
                if part
            )
            + '.'
        )
    lines = [f'**Reassessed {day_name(assessment["assessed_at"])}:** {summary}', '']

    def row(item: dict[str, Any], extra: str = '') -> str:
        return f'- #{item["number"]} `{item["package"]}` ({item["severity"]}): {item["classification"].replace("_", " ")}{extra}'

    if new:
        lines += ['New:', *(row(i) for i in new), '']
    if closed:
        lines += [
            'Closed:',
            *(f'- #{i["number"]} `{i["package"]}` ({i["severity"]})' for i in closed),
            '',
        ]
    if moved:
        lines += [
            'Reclassified:',
            *(row(i, f', was {i["was"].replace("_", " ")}') for i in moved),
            '',
        ]
    lines += [f'<sub>{run_line(run)}.</sub>', '']
    return '\n'.join(lines)


def _worst(rows: list[dict[str, Any]]) -> int:
    """The index in deps.SEVERITIES of the most severe of `rows` (len(SEVERITIES) if empty)."""
    return min((deps.SEVERITIES.index(r['severity']) for r in rows), default=len(deps.SEVERITIES))


GROUP_LABELS = {
    'production': "Production: the site's own code",
    'production_build': 'Production: build tools run on the servers',
    'development': 'Development tools only',
    'not_deployed': 'Not deployed',
    'unclassified': 'Not classified',
}


# Notes the skill writes go into a published page; they must not carry an embedded artifact.
NOTES_LIMIT = 8_000


def dependency_report_title(report: dict[str, Any]) -> str:
    return f'Dependency report: {month_name(report["period"]["month"])}'


def dependency_report_body(report: dict[str, Any], run: dict[str, Any], notes: str = '') -> str:
    """The published report: a headline any reader can stop after, then the detail and data.

    Every figure is from the data. `notes` is the skill's commentary on what is still open and
    the plan for it, placed under its own heading.
    """
    if '<!-- automation:artifact' in notes:
        raise ValueError('the notes must not contain an embedded artifact')
    if len(notes) > NOTES_LIMIT:
        raise ValueError(f'the notes are {len(notes)} characters; keep them under {NOTES_LIMIT}')
    period, month, ytd = report['period'], report['month'], report['year_to_date']
    policy = report['policy']['fix_within_days']
    name = month_name(period['month'])
    to_date = '' if period['complete'] else f' (to {day_name(period["until"])})'
    fixed_vulns = sum(month['advisories']['fixed'].values())
    fixed_alerts = sum(month['fixed'].values())
    critical_fixed = month['advisories']['fixed']['critical']
    open_vulns = sum(month['advisories']['open_at_end'].values())
    open_alerts = sum(month['open_at_end'].values())
    open_start = sum(month['open_at_start'].values())
    critical_open = month['advisories']['open_at_end']['critical']
    within = sum(month['fixed_within_target'].values())
    headline = (
        f'**{name}{to_date}: {quantity(fixed_vulns, "vulnerability fixed", "vulnerabilities fixed")} '
        f'({quantity(fixed_alerts, "alert")})'
        + (f', {critical_fixed} of them critical' if critical_fixed else '')
        + f'. {critical_open} critical {"vulnerability" if critical_open == 1 else "vulnerabilities"} '
        f'open at the end of the month, and {open_vulns} in all ({quantity(open_alerts, "alert")}, '
        f'against {open_start} at the start of the month).'
        + _production_sentence(report['groups'], open_vulns)
        + (f' {within} of {fixed_alerts} fixes met their target time.' if fixed_alerts else '')
        + '**'
    )
    ytd_vulns = sum(ytd['advisories']['fixed'].values())
    lines = [
        headline,
        '',
        f'Year to date: {quantity(ytd_vulns, "vulnerability", "vulnerabilities")} fixed '
        f'({quantity(sum(ytd["fixed"].values()), "alert")}) since {day_name(ytd["since"])}.',
        '',
    ]
    lines += ['## This month', '']
    lines += _severity_table(month, policy)
    not_fixes = []
    if sum(month['moved'].values()):
        not_fixes.append(
            f'{quantity(sum(month["moved"].values()), "alert")} closed on one file while still open '
            'on another'
        )
    if sum(month['dismissed'].values()):
        not_fixes.append(f'{sum(month["dismissed"].values())} dismissed')
    if not_fixes:
        lines += ['', f'Not counted as fixes: {"; ".join(not_fixes)}.']
    lines += ['', '## Where they are', '']
    lines += _group_table(report['groups'])
    lines += [
        '',
        f'## Year to date, since {day_name(ytd["since"])}',
        '',
        '| Month | Vulnerabilities fixed | Alerts fixed | Alerts open at end | Critical open at end |',
        '|---|---:|---:|---:|---:|',
    ]
    for row in report['months']:
        lines.append(
            f'| {month_name(row["month"])} | {row["advisories_fixed"]} | {row["fixed"]} '
            f'| {row["open_at_end"]} | {row["critical_open_at_end"]} |'
        )
    lines.append(
        f'| **Year to date** | **{sum(ytd["advisories"]["fixed"].values())}** '
        f'| **{sum(ytd["fixed"].values())}** | | |'
    )
    lines += [
        '',
        'A vulnerability fixed in two months is counted in each month but once in the year to '
        'date, so the months can add up to more than the total.',
        '',
        "## What's still open",
        '',
    ]
    if notes.strip():
        lines += [notes.strip(), '']
    rows = report['open']
    if rows:
        lines += [
            '<details>',
            f'<summary>Open at the end of the month, by package ({quantity(len(rows), "package")})</summary>',
            '',
            '| Package | Most severe | Vulnerabilities | Alerts | Oldest | Group | Files |',
            '|---|---|---:|---:|---:|---|---|',
        ]
        lines += [
            f'| `{r["package"]}` ({r["ecosystem"]}) | {r["severity"].capitalize()} '
            f'| {r["advisories"]} | {r["alerts"]} | {_days(r["oldest_days"])} '
            f'| {cell("; ".join(GROUP_LABELS[g] for g in r["groups"]))} '
            f'| {cell(", ".join(f"`{m}`" for m in r["manifests"]))} |'
            for r in rows
        ]
        lines += ['', '</details>']
    else:
        lines.append('Nothing was open at the end of the month.')
    lines += [
        '',
        '<details>',
        '<summary>How these figures are counted</summary>',
        '',
        "- The source is the repository's Dependabot alert history. Periods are calendar months "
        'in UTC, by the date an alert was closed.',
        '- A **vulnerability** is one published advisory (a GHSA id). Dependabot raises an '
        '**alert** for each file the vulnerable package appears in, so one vulnerability can '
        'be several alerts. Both are given.',
        '- An alert counts as **fixed** only if Dependabot closed it as fixed and the same '
        "vulnerability isn't still open on another file of the same project. Dismissed alerts "
        'are never counted as fixes.',
        '- **Where they are** comes from the file each alert is on. '
        + (
            'The project lists which of its files are deployed, and how.'
            if report['groups']['source'] == 'configured'
            else "The project hasn't listed which of its files are deployed, so Dependabot's own "
            'runtime/development label is used, which can be wrong.'
        ),
        '- **Time to fix** runs from when Dependabot raised the alert to when it closed. The '
        'targets are ' + ', '.join(f'{s} {policy[s]} days' for s in deps.SEVERITIES) + '.',
        '- The figures are as they stood at the end of the month, whenever the report is produced.',
        '',
        '</details>',
        '',
        f'<sub>Reported by {run_line(run)}.</sub>',
        '',
    ]
    return '\n'.join(lines)


def _production_sentence(groups: dict[str, Any], open_vulns: int) -> str:
    """How many of the open vulnerabilities are on production machines, if anything is open."""
    if not open_vulns:
        return ''
    counts = groups['month']
    code = counts['production']['advisories_open_at_end']
    build = counts['production_build']['advisories_open_at_end']
    if groups['source'] != 'configured':
        return f' Dependabot marks {code} of them as in code that runs in production.'
    return (
        f" Of those, {code} {'is' if code == 1 else 'are'} in the site's own code and {build} in "
        'build tools run on the production servers; the rest are in tools that are not deployed.'
    )


def _group_table(groups: dict[str, Any]) -> list[str]:
    month, ytd = groups['month'], groups['year_to_date']
    shown = [g for g in GROUP_LABELS if any(month[g].values()) or ytd[g]['fixed']]
    if not shown:
        return ['Nothing was fixed or open this month.']
    lines = [
        '| | Vulnerabilities fixed this month | Vulnerabilities open at end | Alerts open at end '
        '| Critical alerts open | Vulnerabilities fixed this year |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    lines += [
        f'| {GROUP_LABELS[g]} | {month[g]["advisories_fixed"]} '
        f'| {month[g]["advisories_open_at_end"]} | {month[g]["open_at_end"]} '
        f'| {month[g]["critical_open_at_end"]} | {ytd[g]["advisories_fixed"]} |'
        for g in shown
    ]
    lines += [
        '',
        'A vulnerability found in files of two groups is counted in each.',
    ]
    return lines


def _severity_table(summary: dict[str, Any], policy: dict[str, int]) -> list[str]:
    severities = deps.SEVERITIES

    def row(label: str, values: dict[str, Any], total: Any = None) -> str:
        cells = ' | '.join(str(values[s]) for s in severities)
        total = sum(values.values()) if total is None else total
        return f'| {label} | {cells} | {total} |'

    medians = {s: _days(summary['days_to_fix'][s]['median'], unit=False) for s in severities}
    targets = {s: f'{policy[s]} days' for s in severities}
    met = {
        s: f'{summary["fixed_within_target"][s]} of {summary["fixed"][s]}'
        if summary['fixed'][s]
        else '–'
        for s in severities
    }
    return [
        '| | ' + ' | '.join(s.capitalize() for s in severities) + ' | Total |',
        '|---|' + '---:|' * (len(severities) + 1),
        row('Vulnerabilities fixed', summary['advisories']['fixed']),
        row('Alerts fixed', summary['fixed']),
        row('Target time to fix', targets, ''),
        row('Median days to fix', medians, ''),
        row(
            'Fixes within target',
            met,
            f'{sum(summary["fixed_within_target"].values())} of {sum(summary["fixed"].values())}',
        ),
        row('Vulnerabilities open at end', summary['advisories']['open_at_end']),
        row('Alerts open at end', summary['open_at_end']),
        row('Alerts open at start', summary['open_at_start']),
    ]


def _days(value: float | None, unit: bool = True) -> str:
    """Whole days for a reader: fractions of a day say nothing about how fast a fix came."""
    if value is None:
        return '–'
    days = round(value)
    return f'{days} {"day" if days == 1 else "days"}' if unit else str(days)


def _ci_text(ci: dict[str, list[str]]) -> str:
    if ci['failed']:
        return 'failed: ' + ', '.join(ci['failed'])
    if ci['pending']:
        return 'pending'
    return 'passed' if ci['passed'] else 'none'


def _number(value: float | None) -> str:
    if value is None:
        return '–'
    return f'{value:g}'


def stopped_record(run: dict[str, Any], pr: int, missing: list[dict[str, Any]]) -> dict[str, Any]:
    """The record of a run that stopped for an open upgrade PR, which the run keeps beside its
    run.json for the retrospective (`collect.stopped_runs`)."""
    return {
        **published(run, 'stopped_pr_open'),
        'pr': pr,
        'alerts_not_covered': [a['number'] for a in missing],
    }


def stopped_comment(run: dict[str, Any], pr: int, missing: list[dict[str, Any]]) -> str:
    """The comment a run leaves on the open upgrade PR it stopped for.

    The PR itself is not changed: a reviewer part-way through it would not notice a new
    commit, so the run says what it saw instead, where the reviewer will see it. A hidden line
    marks it as the run's record, not something a person said.
    """
    lines = [
        f'**Run `{run["id"]}` stopped without changing this PR.**',
        '',
        f'Started by {run_details(run)}. One upgrade PR is open at a time, so it opened no new '
        'PR and left this one as it is.',
        '',
    ]
    if missing:
        noun = 'alert is' if len(missing) == 1 else 'alerts are'
        tally = Counter(a['severity'] for a in missing)
        counts = ', '.join(f'{tally[s]} {s}' for s in deps.SEVERITIES if tally[s])
        lines += [
            f'{len(missing)} open {noun} not covered by this PR ({counts}). The first run after '
            'this PR is merged or closed picks them up.',
            '',
            '<details>',
            f'<summary>The {len(missing)} {"alert" if len(missing) == 1 else "alerts"}</summary>',
            '',
            '| Severity | Alert | Package |',
            '|---|---:|---|',
        ]
        lines += [
            f'| {a["severity"].capitalize()} | #{a["number"]} | `{a["package"]}` |' for a in missing
        ]
        lines += ['', '</details>']
    else:
        lines.append('Every open alert is covered by this PR, or listed in it as left out.')
    lines += ['', posts.record(run['id'], 'stopped_pr_open'), '']
    return '\n'.join(lines)


def not_covered(
    alerts: list[dict[str, Any]], pr_artifacts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Open alerts that the artifacts embedded in an open PR don't account for.

    An alert is accounted for if the PR's change lists it (closed, already fixed or undecided)
    or one of its findings, in the PR or left out of it, cites it.
    """
    known: set[int] = set()
    for artifact in pr_artifacts:
        if artifact.get('schema') == 'change/1':
            for key in ('closed', 'already_fixed', 'undecided'):
                known.update(a['number'] for a in (artifact.get('alerts') or {}).get(key, []))
        elif artifact.get('schema') == 'finding/1':
            for ref in artifact['source']['refs']:
                number = ref.removeprefix('dependabot#')
                if number.isdigit():
                    known.add(int(number))
    missing = [deps.alert_summary(a) for a in alerts if a['number'] not in known]
    order = {severity: index for index, severity in enumerate(deps.SEVERITIES)}
    return sorted(missing, key=lambda a: (order.get(a['severity'], 9), a['number']))


def assessment_changes(
    previous: dict[str, Any], current: dict[str, Any], run: dict[str, Any]
) -> str:
    changes = assessment.changes(previous, current)
    if not any(changes.values()):
        return ''  # a daily assessment that found nothing new adds no comment
    return assessment_comment(changes, current, run)
