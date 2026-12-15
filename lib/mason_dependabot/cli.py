"""The dependency workflows' commands, which mason adds to its own (packs.py)."""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from artifacts import api
from artifacts.api import PROJECT_HELP, Refused, project_dir, validate

from . import assessment, deps, github, outcomes, render, report


def register(commands: Any) -> dict[str, Callable[[argparse.Namespace], str | None]]:
    """Add the commands to mason's, and return their handlers."""
    cmd = commands.add_parser(
        'alerts', help="save a project's open Dependabot alerts, exactly as GitHub returns them"
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('-o', '--output', type=Path, required=True)

    cmd = commands.add_parser(
        'render-stopped', help='the comment a run leaves on the open PR it stopped for'
    )
    cmd.add_argument('run', type=Path, help="the run's run.json")
    cmd.add_argument('--pr', type=int, required=True, help='the open PR')
    cmd.add_argument('--pr-body', type=Path, help="the open PR's body (default: fetched with gh)")
    cmd.add_argument(
        '--alerts', type=Path, required=True, help='gh api …/dependabot/alerts --paginate output'
    )
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'collect-outcomes', help="what happened to a workflow's PRs and the alerts, as outcomes/2"
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--run', type=Path, required=True, help="the collecting run's run.json")
    cmd.add_argument(
        '--since', help='start of the period (ISO date or time); default period_days ago'
    )
    cmd.add_argument(
        '--period', help="a calendar period to cover, e.g. 2026-10 (default: the run's own)"
    )
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'render-retrospective', help='render outcomes and findings as a report issue body'
    )
    cmd.add_argument('outcomes', type=Path, help='collect-outcomes output')
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--findings', type=Path, nargs='*', default=[], help='the findings files')
    cmd.add_argument('--title', action='store_true', help='print only the title')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'collect-report', help="a month's vulnerability figures, as dependency-report/1"
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--run', type=Path, required=True, help="the reporting run's run.json")
    cmd.add_argument(
        '--month', help='YYYY-MM; default the last complete month. The current month runs to now'
    )
    cmd.add_argument(
        '--alerts', type=Path, help='saved alerts (gh api …/dependabot/alerts); default fetched'
    )
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser('render-report', help='render a dependency report as markdown')
    cmd.add_argument('report', type=Path, help='collect-report output')
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--notes', type=Path, help="markdown on what's still open and the plan")
    cmd.add_argument('--title', action='store_true', help='print only the title')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'build-assessment', help='every open alert and its finding, as assessment/1'
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--alerts', type=Path, required=True, help='mason alerts output')
    cmd.add_argument('--findings', type=Path, nargs='*', default=[], help='the findings files')
    cmd.add_argument(
        '--already-fixed', type=int, nargs='*', default=[], help='alerts installed versions fix'
    )
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'render-assessment', help="render an assessment as the month's assessment issue body"
    )
    cmd.add_argument('assessment', type=Path)
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--findings', type=Path, nargs='*', default=[], help='the findings files')
    cmd.add_argument('--previous-issue', help="the previous month's issue URL, for a new month")
    cmd.add_argument('--title', action='store_true', help='print only the title')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'render-assessment-comment', help='what changed since the previous assessment'
    )
    cmd.add_argument('assessment', type=Path)
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--previous', type=Path, help='the previous assessment.json, if there is one')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'hand-upgrades',
        help='open pull requests made by hand that already move a finding of the work list',
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--findings', type=Path, required=True, help='mason findings output')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'check-assessment',
        help='refuse, listing them, if alerts open now are missing from an assessment',
    )
    cmd.add_argument('assessment', type=Path)
    cmd.add_argument('--alerts', type=Path, required=True, help='mason alerts output, made now')
    cmd.add_argument(
        '--unassessed',
        type=Path,
        help='write the alerts opened since to this file, rather than refusing',
    )

    for name, help_text in (
        ('deps-diff', 'the packages that changed between two revisions, for change.dependencies'),
        ('alerts-closed', 'which open Dependabot alerts a revision closes, for change.alerts'),
    ):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument('--repo', type=Path, default=Path('.'))
        cmd.add_argument('--base', required=True, help='the revision before the change')
        if name == 'alerts-closed':
            cmd.add_argument(
                '--alerts',
                type=Path,
                required=True,
                help='gh api …/dependabot/alerts --paginate output',
            )
        cmd.add_argument('--head', default=deps.WORKTREE, help=f'a ref, or {deps.WORKTREE}')
        cmd.add_argument('--pip', action='append', default=[], help='glob of compiled requirements')
        cmd.add_argument('--npm', action='append', default=[], help='glob of npm lockfiles')
        cmd.add_argument('-o', '--output', type=Path)

    return {
        'render-stopped': _render_stopped,
        'alerts': _alerts,
        'collect-outcomes': _collect_outcomes,
        'render-retrospective': _render_retrospective,
        'collect-report': _collect_report,
        'render-report': _render_report,
        'build-assessment': _build_assessment,
        'render-assessment': _render_assessment,
        'render-assessment-comment': _render_assessment_comment,
        'check-assessment': _check_assessment,
        'hand-upgrades': _hand_upgrades,
        'deps-diff': _deps_diff,
        'alerts-closed': _alerts_closed,
    }


def _render_stopped(args: argparse.Namespace) -> str:
    (record,) = api.load_artifacts(args.run, schema='run/1')
    try:
        alerts = deps.load_alerts(api.read_input(args.alerts))
        if args.pr_body:
            body = api.read_input(args.pr_body)
        else:
            body = api.gh(
                'pr',
                'view',
                str(args.pr),
                '--repo',
                record['project'],
                '--json',
                'body',
                '--jq',
                '.body',
            )
        store = record.get('mason_project') or record['project']
        missing = render.not_covered(alerts, api.posted_artifacts(store, body))
        stopped = render.stopped_record(record, args.pr, missing)
        if errors := validate(stopped):
            raise Refused(f'the stopped run record is invalid: {errors[0]}')
        # Kept with the run, where the retrospective reads it (`github.stopped_runs`).
        (args.run.parent / github.STOPPED).write_text(
            json.dumps(stopped, indent=2) + '\n', encoding='utf-8'
        )
        return render.stopped_comment(record, args.pr, missing)
    except (ValueError, KeyError, api.CollectError) as exc:
        raise Refused(str(exc)) from exc


def _alerts(args: argparse.Namespace) -> None:
    try:
        repo = api.project_settings(args.project)['repo']['name']
    except api.ConfigError as exc:
        raise Refused(str(exc)) from exc
    try:
        text = api.gh(
            'api', f'repos/{repo}/dependabot/alerts?state=open&per_page=100', '--paginate'
        )
        count = len(deps.load_alerts(text))
    except (api.CollectError, ValueError) as exc:
        raise Refused(str(exc)) from exc
    # Saved as GitHub returned it: every later step reads this file, so nothing is dropped.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding='utf-8')
    print(f'{count} open alerts saved to {args.output}', file=sys.stderr)


def _collect_outcomes(args: argparse.Namespace) -> str:
    (record,) = api.load_artifacts(args.run, schema='run/1')
    try:
        config = api.project_settings(args.project, 'dependency-retrospective')
    except api.ConfigError as exc:
        raise Refused(str(exc)) from exc
    settings = config['dependency-retrospective']
    policy = {
        'fix_within_days': {
            s: settings[f'fix_within_days_{s}'] for s in ('critical', 'high', 'medium', 'low')
        },
        'stale_after_months': settings['stale_after_months'],
        'stale_pr_after_days': config['limits']['stale_after_days'],
    }
    since, until = api.period(args, settings['period_days'])
    repo = config['repo']['name']
    try:
        store = api.store_name(args.project, repo)
        raw_prs = api.workflow_prs(repo, github.UPGRADE_WORKFLOWS, store=store)
        stopped = github.stopped_runs(store)
        alerts = github.all_alerts(repo)
        reverted = github.reverts(args.project, config['repo']['main_branch'], since.isoformat())
    except (api.CollectError, ValueError) as exc:
        raise Refused(str(exc)) from exc
    packages = [
        github.package_health(ecosystem, name, count, github.fetch_json)
        for ecosystem, name, count in github.packages_to_check(alerts, raw_prs, until)
    ]
    result = outcomes.build(
        repo=repo,
        run=record,
        since=since,
        until=until,
        policy=policy,
        raw_prs=raw_prs,
        alerts=alerts,
        reverts=reverted,
        packages=packages,
        stopped=stopped,
    )
    errors = validate(result)
    if errors:  # a bug here, not bad input: say so rather than write a broken artifact
        raise Refused('\n'.join(['the collected outcomes are invalid:', *errors]))
    return json.dumps(result, indent=2, ensure_ascii=False) + '\n'


def _render_retrospective(args: argparse.Namespace) -> str:
    (collected,) = api.load_artifacts(args.outcomes, schema='outcomes/2')
    if args.title:
        return render.retrospective_title(collected) + '\n'
    (record,) = api.load_artifacts(args.run, schema='run/1')
    if collected['run'] != record['id']:
        raise Refused(f'the outcomes are from run {collected["run"]!r}, not {record["id"]!r}')
    findings = [f for path in args.findings for f in api.load_artifacts(path, schema='finding/2')]
    try:
        return render.retrospective_body(collected, findings, record)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def _collect_report(args: argparse.Namespace) -> str:
    (record,) = api.load_artifacts(args.run, schema='run/1')
    try:
        config = api.project_settings(args.project, 'dependency-report')
    except api.ConfigError as exc:
        raise Refused(str(exc)) from exc
    targets = config['dependency-retrospective']
    now = datetime.now(UTC)
    try:
        year, month = report.parse_month(args.month) if args.month else report.previous_month(now)
        report.month_bounds(year, month, now)
    except ValueError as exc:
        raise Refused(f'--month: {exc}') from exc
    repo = config['repo']['name']
    if args.alerts:
        alerts: list[dict[str, Any]] = []
        for page in deps.json_stream(api.read_input(args.alerts)):
            alerts.extend(page if isinstance(page, list) else [page])
    else:
        try:
            alerts = github.all_alerts(repo)
        except api.CollectError as exc:
            raise Refused(str(exc)) from exc
    try:
        result = report.build(
            repo=repo,
            run=record,
            year=year,
            month=month,
            now=now,
            fix_within_days={s: targets[f'fix_within_days_{s}'] for s in deps.SEVERITIES},
            alerts=alerts,
            manifests={g: config['dependency-report'][g] for g in report.CONFIGURED_GROUPS},
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise Refused(f'the alerts are not in the shape Dependabot returns: {exc!r}') from exc
    errors = validate(result)
    if errors:  # a bug here, not bad input: say so rather than write a broken artifact
        raise Refused('\n'.join(['the report data is invalid:', *errors]))
    return json.dumps(result, indent=2, ensure_ascii=False) + '\n'


def _render_report(args: argparse.Namespace) -> str:
    (data,) = api.load_artifacts(args.report, schema=report.SCHEMA)
    if args.title:
        return render.dependency_report_title(data) + '\n'
    (record,) = api.load_artifacts(args.run, schema='run/1')
    if data['run'] != record['id']:
        raise Refused(f'the report is from run {data["run"]!r}, not {record["id"]!r}')
    notes = api.read_input(args.notes) if args.notes else ''
    try:
        return render.dependency_report_body(data, record, notes)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def _open_alerts(path: Path) -> list[dict[str, Any]]:
    try:
        return deps.load_alerts(api.read_input(path))
    except ValueError as exc:
        raise Refused(f'{path}: {exc}') from exc


def _build_assessment(args: argparse.Namespace) -> str:
    (record,) = api.load_artifacts(args.run, schema='run/1')
    try:
        config = api.project_settings(args.project)
    except api.ConfigError as exc:
        raise Refused(str(exc)) from exc
    main = config['repo']['main_branch']
    try:
        commit = subprocess.run(
            ['git', '-C', str(args.project), 'rev-parse', f'origin/{main}'],
            capture_output=True, text=True, check=True,
        ).stdout.strip()  # fmt: skip
    except subprocess.CalledProcessError as exc:
        raise Refused(f'cannot read origin/{main}: {exc.stderr.strip()}') from exc
    findings = [f for path in args.findings for f in api.load_artifacts(path, schema='finding/2')]
    try:
        result = assessment.build(
            repo=config['repo']['name'],
            run=record,
            assessed_at=datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ'),
            commit=commit,
            alerts=_open_alerts(args.alerts),
            findings=findings,
            already_fixed=args.already_fixed,
        )
    except assessment.AssessmentError as exc:
        raise Refused(f"the findings don't account for every open alert:\n{exc}") from exc
    errors = validate(result)
    if errors:
        raise Refused('\n'.join(['the assessment is invalid:', *errors]))
    return json.dumps(result, indent=2, ensure_ascii=False) + '\n'


def _render_assessment(args: argparse.Namespace) -> str:
    (data,) = api.load_artifacts(args.assessment, schema=assessment.SCHEMA)
    if args.title:
        return render.assessment_title(data) + '\n'
    (record,) = api.load_artifacts(args.run, schema='run/1')
    findings = [f for path in args.findings for f in api.load_artifacts(path, schema='finding/2')]
    missing = set(data['findings']) - {f['id'] for f in findings}
    if missing:
        raise Refused(f'the assessment names findings not given: {", ".join(sorted(missing))}')
    try:
        return render.assessment_body(data, findings, record, args.previous_issue)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def _render_assessment_comment(args: argparse.Namespace) -> str:
    (data,) = api.load_artifacts(args.assessment, schema=assessment.SCHEMA)
    (record,) = api.load_artifacts(args.run, schema='run/1')
    previous = (
        api.load_artifacts(args.previous, schema=assessment.SCHEMA)[0] if args.previous else None
    )
    return render.assessment_comment(assessment.changes(previous, data), data, record)


def _check_assessment(args: argparse.Namespace) -> str:
    (data,) = api.load_artifacts(args.assessment, schema=assessment.SCHEMA)
    alerts = _open_alerts(args.alerts)
    missing = assessment.uncovered(data, alerts)
    if args.unassessed is not None:
        # The assessed fixes go ahead; the new alerts wait for the next assessment.
        rows = [deps.alert_summary(a) for a in alerts if a['number'] in set(missing)]
        args.unassessed.parent.mkdir(parents=True, exist_ok=True)
        args.unassessed.write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')
        if not missing:
            return f'the assessment of {data["assessed_at"]} covers every open alert\n'
        return (
            f'{_count_alerts(len(missing))} opened after the assessment of '
            f'{data["assessed_at"]}, listed in {args.unassessed}: the PR lists them as awaiting '
            'assessment\n'
        )
    if missing:
        numbers = ', '.join(f'#{n}' for n in missing)
        raise Refused(
            f'{_count_alerts(len(missing))} opened after the assessment of {data["assessed_at"]}: '
            f'{numbers}. Run the dependency assessment first.'
        )
    return f'the assessment of {data["assessed_at"]} covers every open alert\n'


def _hand_upgrades(args: argparse.Namespace) -> str:
    try:
        repo = api.project_settings(args.project)['repo']['name']
        listed = json.loads(api.read_input(args.findings))
        findings = [entry['finding'] for entry in listed]
        found = github.hand_upgrades(repo, findings)
    except (api.ConfigError, api.CollectError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f'hand-upgrades: {exc}') from exc
    return json.dumps(found, indent=2) + '\n'


def _count_alerts(number: int) -> str:
    return f'{number} alert' + ('' if number == 1 else 's')


def _deps_diff(args: argparse.Namespace) -> str:
    _need_globs(args)
    before = _state(args, args.base)
    after = _state(args, args.head)
    return json.dumps(deps.diff(before, after), indent=2) + '\n'


def _alerts_closed(args: argparse.Namespace) -> str:
    _need_globs(args)
    try:
        alerts = deps.load_alerts(api.read_input(args.alerts))
    except (ValueError, KeyError) as exc:
        raise Refused(f'{args.alerts}: {exc}') from exc
    try:
        result = deps.closed_alerts(alerts, _state(args, args.base), _state(args, args.head))
    except KeyError as exc:
        raise Refused(f'{args.alerts}: an alert is missing {exc}') from exc
    return json.dumps(result, indent=2) + '\n'


def _need_globs(args: argparse.Namespace) -> None:
    if not args.pip and not args.npm:
        raise Refused('give at least one --pip or --npm glob, e.g. --pip "requirements/*.txt"')


def _state(args: argparse.Namespace, ref: str) -> list[deps.Installed]:
    try:
        return deps.read_state(args.repo, ref, args.pip, args.npm)
    except subprocess.CalledProcessError as exc:
        raise Refused(f'git failed at {ref}: {exc.stderr.strip()}') from exc
    except (ValueError, json.JSONDecodeError) as exc:
        raise Refused(str(exc)) from exc
