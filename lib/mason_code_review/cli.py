"""The code review workflows' commands, which mason adds to its own (packs.py)."""

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from artifacts import collect, command, project, validate
from artifacts.command import PROJECT_HELP, Refused, project_dir

from . import render, review_context, review_outcomes


def register(commands: Any) -> dict[str, Callable[[argparse.Namespace], str | None]]:
    """Add the commands to mason's, and return their handlers."""
    cmd = commands.add_parser(
        'review-context', help='gather what code-review needs about a PR into a directory'
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('--pr', type=int, required=True)
    cmd.add_argument('--dir', type=Path, required=True, help='the run directory to write into')

    cmd = commands.add_parser(
        'collect-review-outcomes',
        help="what happened to code-review's findings over a period, as review-outcomes/1",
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
        'render-review-retrospective', help='render review outcomes and findings as a report'
    )
    cmd.add_argument('outcomes', type=Path, help='collect-review-outcomes output')
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--findings', type=Path, nargs='*', default=[], help='the findings files')
    cmd.add_argument('--title', action='store_true', help='print only the title')
    cmd.add_argument('-o', '--output', type=Path)
    return {
        'review-context': _review_context,
        'collect-review-outcomes': _collect_review_outcomes,
        'render-review-retrospective': _render_review_retrospective,
    }


def _review_context(args: argparse.Namespace) -> str:
    try:
        repo = project.load(args.project)['repo']['name']
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    args.dir.mkdir(parents=True, exist_ok=True)
    try:
        context = review_context.fetch(
            repo, args.pr, args.dir, command.store_name(args.project, repo)
        )
    except (collect.CollectError, ValueError, KeyError) as exc:
        raise Refused(str(exc)) from exc
    summary = {
        key: context[key]
        for key in ('pr', 'state', 'draft', 'head_sha', 'already_reviewed', 'delta')
    }
    summary['previous_review'] = bool(context['previous_review'])
    summary['files'] = [str(args.dir / name) for name in sorted(p.name for p in args.dir.iterdir())]
    return json.dumps(summary, indent=2) + '\n'


def _collect_review_outcomes(args: argparse.Namespace) -> str:
    (record,) = command.load(args.run, schema='run/1')
    try:
        config = project.load(args.project, 'code-review-retrospective')
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    since, until = command.period(args, config['code-review-retrospective']['period_days'])
    try:
        repo = config['repo']['name']
        result = review_outcomes.collect(
            repo, record, since, until, store=command.store_name(args.project, repo)
        )
    except (collect.CollectError, ValueError, KeyError) as exc:
        raise Refused(str(exc)) from exc
    errors = validate(result)
    if errors:
        raise Refused('\n'.join(['the collected outcomes are invalid:', *errors]))
    return json.dumps(result, indent=2, ensure_ascii=False) + '\n'


def _render_review_retrospective(args: argparse.Namespace) -> str:
    (collected,) = command.load(args.outcomes, schema=review_outcomes.SCHEMA)
    if args.title:
        return render.review_retrospective_title(collected) + '\n'
    (record,) = command.load(args.run, schema='run/1')
    if collected['run'] != record['id']:
        raise Refused(f'the outcomes are from run {collected["run"]!r}, not {record["id"]!r}')
    findings = [f for path in args.findings for f in command.load(path, schema='finding/1')]
    try:
        return render.review_retrospective_body(collected, findings, record)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
