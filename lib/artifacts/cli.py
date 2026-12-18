"""The mason command line: what the workflow skills call. Installed as `mason`; from a checkout,
`uv run mason` (or `bin/artifact`, which runs the same thing).

Every command that reads an artifact validates it first and refuses to go on if it is invalid.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import (
    approvals,
    collect,
    command,
    credentials,
    detect,
    doctor,
    embed,
    github,
    inbox,
    keep,
    kv,
    ledger,
    lock,
    migrate,
    pack_install,
    packs,
    paths,
    project,
    projects,
    render,
    results,
    run,
    rundue,
    runner,
    schedules,
    skills,
    targets,
    version,
    workspace,
)
from .command import PROJECT_HELP, REPO_NAME, Answer, Refused, Unknown, project_dir


def engine_parser() -> tuple[argparse.ArgumentParser, Any]:
    """mason's own commands, before any pack's are added: the parser, and its subcommands."""
    parser = argparse.ArgumentParser(prog='mason', description=__doc__)
    parser.add_argument('--version', action='version', version=f'mason {version.package_version()}')
    commands = parser.add_subparsers(dest='command', required=True)

    cmd = commands.add_parser('validate', help='validate an artifact file; exit 1 if invalid')
    cmd.add_argument('file', type=Path, help='the artifact JSON file')
    cmd.add_argument('--diff', type=Path, help="the PR's unified diff (required for a review)")

    cmd = commands.add_parser('render-review', help='render a review as a comment or API payload')
    cmd.add_argument('file', type=Path)
    cmd.add_argument('--diff', type=Path, required=True)
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--inline', choices=('none', 'suggestions', 'all'), default='none')
    cmd.add_argument(
        '--payload', action='store_true', help='emit the pulls/{n}/reviews API JSON instead'
    )
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser('render-change', help='render a change as a pull request body')
    cmd.add_argument('file', type=Path)
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument(
        '--findings', type=Path, nargs='+', required=True, help='files of the findings it addresses'
    )
    cmd.add_argument(
        '--not-in-this-pr', type=Path, nargs='*', default=[], help="the pass's other findings"
    )
    cmd.add_argument('--issue', help="the run's published issue, which the PR refers to (Refs)")
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'open-findings',
        help='fingerprints of the findings already in open automation PRs and issues',
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'source',
        help="clone mason's repository, or the repository of the pack a workflow comes from, at "
        'its default branch, to propose a change to it',
    )
    cmd.add_argument('directory', type=Path, help='where to clone it; must not exist')
    cmd.add_argument(
        '--workflow',
        help="the repository its skill comes from: its pack's, or mason's for mason's own",
    )
    command.project_option(cmd, 'the project whose identity clones it (a private repository)')

    cmd = commands.add_parser(
        'schema', help="print a schema's page: what each field of an artifact means"
    )
    cmd.add_argument('name', nargs='?', help='e.g. finding or run; omit to list them')

    cmd = commands.add_parser(
        'run-start', help="create a run's directory and record; prints dir, id and branch"
    )
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('workflow', help='the workflow: its skill name')
    cmd.add_argument(
        '--period', help='the period it is for (default: MASON_PERIOD, or from the schedule)'
    )

    cmd = commands.add_parser(
        'run-end', help='record how a run ended (done, nothing_to_do, failed), for mason status'
    )
    cmd.add_argument('run', type=Path, help="the run's directory (run-start's `dir`)")
    cmd.add_argument('--outcome', required=True, choices=run.ENDINGS)
    cmd.add_argument(
        '--publish',
        action='store_true',
        help='interactive: publish the result the run left, once the person has confirmed',
    )

    cmd = commands.add_parser(
        'keep',
        help="save the result a run left (<run>/result.json) as mason's copy, then publish it",
    )
    cmd.add_argument('run', type=Path, help="the run's directory (run-start's `dir`)")
    cmd.add_argument(
        '--publish',
        action='store_true',
        help='interactive: publish it, once the person has confirmed (unattended runs always do)',
    )

    cmd = commands.add_parser('extract', help='print the artifacts embedded in markdown as JSON')
    cmd.add_argument('input', type=Path, nargs='?', help='markdown (default: stdin)')
    cmd.add_argument('--schema', help='only artifacts of this schema, e.g. change/2')
    cmd.add_argument('-o', '--output', type=Path)

    cmd = commands.add_parser(
        'config',
        help="print a project's configuration as JSON: mason.toml, over values "
        'detected from the repository and defaults',
    )
    cmd.add_argument('project', type=project_dir, nargs='?', default=Path('.'), help=PROJECT_HELP)
    cmd.add_argument(
        '--section',
        action='append',
        default=[],
        help='check and print only this section (and the shared ones); repeat it for a setting '
        "a skill reads from another workflow's section",
    )
    cmd.add_argument(
        '--toml',
        action='store_true',
        help='print everything as a starting mason.toml, with where each value came from',
    )

    commands.add_parser(
        'version',
        help='the commit this mason was built from, for produced_by.automation_sha '
        '(`mason --version` gives the release)',
    )

    cmd = commands.add_parser(
        'doctor', help='check the tools, login and tokens a workflow needs; exit 1 if any fail'
    )
    cmd.add_argument(
        '--workflow',
        help='also check the tokens this workflow needs',
    )
    cmd.add_argument(
        '--unattended', action='store_true', help='also check for a long-lived Claude token'
    )
    command.project_option(
        cmd, "group/name: also check this project's credentials and GitHub token"
    )
    cmd.add_argument(
        '--json',
        action='store_true',
        help='print the checks as JSON on stdout, for a script; still exit 1 if any fail',
    )

    cmd = commands.add_parser(
        'run',
        help='start a workflow in an agent session: interactive, or headless with --unattended',
    )
    cmd.add_argument('workflow', help='an installed workflow (`mason doctor` lists them)')
    cmd.add_argument(
        '--project',
        dest='repo',
        action=command.ProjectName,
        help="group/name: run in mason's own clone of the project, made or fetched first; or a "
        'checkout to run in (default: the current directory)',
    )
    cmd.add_argument('--pr', type=int, help='the pull request, for a workflow that acts on one')
    brief = cmd.add_mutually_exclusive_group()
    brief.add_argument('--brief', help='for a workflow that takes one: what to do, in your words')
    brief.add_argument('--brief-file', type=Path, help='the brief, from a file')
    cmd.add_argument(
        '--finding',
        metavar='WORKFLOW/KEY#ID',
        help='for a workflow that takes a brief: investigate this finding, from a stored result; '
        '--brief or --brief-file add to it',
    )
    cmd.add_argument(
        '--category', help='the label its result is listed under (`mason results --category`)'
    )
    cmd.add_argument('--request', default='', help='added to the request, e.g. "for October 2026"')
    cmd.add_argument(
        '--period', help='the period this run is for, e.g. 2026-10 (default: from the schedule)'
    )
    cmd.add_argument('--unattended', action='store_true', help='headless: ask nothing, log it')
    cmd.add_argument(
        '--here',
        action='store_true',
        help='start no session: print the request for an agent session already open to follow',
    )
    cmd.add_argument(
        '--allow',
        action='append',
        default=[],
        help='unattended: another tool the project needs, e.g. "Bash(docker *)"; repeatable',
    )
    cmd.add_argument(
        '--trigger',
        default='mason run',
        help='unattended: what started it, shown on what it publishes, e.g. "systemd timer"',
    )
    cmd.add_argument('--claude', default='claude', help='the claude executable')
    cmd.add_argument('--dry-run', action='store_true', help='print the command; run nothing')

    cmd = commands.add_parser(
        'skills', help="install or list mason's skills, with `npx skills` and telemetry off"
    )
    action = cmd.add_subparsers(dest='action', required=True)
    sub = action.add_parser(
        'install',
        help="install skills for mason's sessions only, or for every session with --global",
    )
    sub.add_argument(
        'source', help="e.g. <org>/mason@<tag>, a pack's directory in a repository, or a path"
    )
    sub.add_argument(
        '--global',
        dest='everywhere',
        action='store_true',
        help='install for every agent session (~/.claude/skills), not only mason run',
    )
    sub.add_argument(
        '--agent', action='append', default=[], help='claude-code (default), codex, …; repeatable'
    )
    sub.add_argument('--skill', action='append', default=[], help='only this skill; repeatable')
    sub = action.add_parser('list', help='list the installed skills')
    sub.add_argument('--global', dest='everywhere', action='store_true')

    cmd = commands.add_parser(
        'project', help='add, list, archive or remove the projects you look after'
    )
    action = cmd.add_subparsers(dest='action', required=True)
    sub = action.add_parser(
        'add',
        help='clone it, choose its workflows, check GitHub access, create the label, and write '
        'your settings for it',
    )
    sub.add_argument('repo', help='owner/name of its GitHub repository')
    sub.add_argument(
        '--as',
        dest='name',
        metavar='GROUP/NAME',
        help="the project's name in mason (default: the repository's)",
    )
    sub.add_argument(
        '--workflow',
        action='append',
        default=[],
        help='a workflow to enable; repeatable (default: ask, or every workflow with --yes)',
    )
    sub.add_argument(
        '--identity',
        metavar='SOURCE',
        help='who every project in the group acts as on GitHub, when the group names nobody yet: '
        "'gh:<account>' (a gh login) or 'cmd:<command that prints a token>'",
    )
    sub.add_argument('--yes', action='store_true', help='ask nothing')
    sub.add_argument('--dry-run', action='store_true', help='say what it would do; write nothing')
    action.add_parser('list', help='each project, its workflows, and when each last ran here')
    sub = action.add_parser(
        'archive', help='stop its runs, keeping its settings, clone, runs and logs'
    )
    sub.add_argument('repo', metavar='project', help='group/name')
    sub.add_argument('--undo', action='store_true', help='run it again')
    sub = action.add_parser(
        'remove', help='delete its settings, clone, runs and logs; nothing on GitHub changes'
    )
    sub.add_argument('repo', metavar='project', help='group/name')
    sub.add_argument('--yes', action='store_true', help='ask nothing')

    cmd = commands.add_parser(
        'pack', help='install, list, remove or reinstall packs: workflows with their own code'
    )
    action = cmd.add_subparsers(dest='action', required=True)
    sub = action.add_parser(
        'install', help="install a pack, or install it again, outside mason's environment"
    )
    sub.add_argument(
        'source',
        help='anything uv installs: git+https://github.com/<owner>/<repo>@<tag>'
        '[#subdirectory=<dir>], a directory, or a package name',
    )
    sub.add_argument('--yes', action='store_true', help='install without asking, as from a script')
    action.add_parser('list', help='every pack: what it is for, and where it came from')
    sub = action.add_parser('remove', help='remove a pack installed with mason pack')
    sub.add_argument('name', help='the pack, or its package')
    action.add_parser('sync', help="reinstall every pack, as after mason's Python changes")

    cmd = commands.add_parser(
        'inbox', help='what needs you, across your projects; exit 1 with --count if anything does'
    )
    command.project_option(cmd, 'only this project; repeatable', default=[])
    cmd.add_argument('--json', action='store_true', help='the items as JSON')
    cmd.add_argument('--count', action='store_true', help='print how many; exit 1 if any')

    cmd = commands.add_parser(
        'approve',
        help="by its inbox id: take an action a run left for you ('<run>#<n>'), or let a change "
        "workflow act on a finding ('<workflow>/<key>#<finding>')",
    )
    cmd.add_argument('id')
    command.project_option(cmd, 'group/name', required=True)
    cmd.add_argument('--yes', action='store_true', help='ask nothing')
    cmd.add_argument('--note', default='', help='a finding: why, for the record')
    cmd = commands.add_parser(
        'dismiss', help='decline an action a run left for you, or a finding, by its inbox id'
    )
    cmd.add_argument('id')
    command.project_option(cmd, 'group/name', required=True)
    cmd.add_argument('--reason', required=True)

    cmd = commands.add_parser(
        'findings',
        help='what a change workflow may act on now: findings approved, or safe by its measure',
    )
    cmd.add_argument('--for', dest='workflow', required=True, help='the change workflow')
    command.project_option(cmd, 'group/name', required=True)
    cmd.add_argument('--waiting', action='store_true', help='those waiting for your decision')
    cmd.add_argument(
        '--urgent',
        action='store_true',
        help='only the critical ones no open pull request of the workflow addresses yet',
    )
    cmd.add_argument('-o', '--output', type=Path, help='write them here, as JSON')

    cmd = commands.add_parser(
        'defer', help='record an action an unattended run left for a person, for `mason inbox`'
    )
    cmd.add_argument('run', type=Path, help="the run's directory (run-start's `dir`)")
    cmd.add_argument('--action', required=True, help='what to do')
    cmd.add_argument('--reason', required=True, help='why it needs a person')
    cmd.add_argument(
        '--command', dest='suggested', help='the command that would do it, if there is one'
    )

    cmd = commands.add_parser(
        'kv',
        help='what a pack keeps for itself between runs: small JSON values, by key, in the '
        "project's store",
    )
    cmd.add_argument('action', choices=('get', 'set', 'delete', 'list'))
    cmd.add_argument('key', nargs='?', help='the key, as stopped/<run>; for list, a prefix')
    cmd.add_argument('value', nargs='?', help="set: the value, as JSON; '-' reads it from stdin")
    cmd.add_argument(
        '--run',
        type=Path,
        help="the run's run.json: the values of the pack that ships its workflow, for its project",
    )
    cmd.add_argument(
        '--pack', help="with --project: a pack's values, to look at (get, list) or delete"
    )
    command.project_option(cmd, 'group/name, with --pack')
    cmd.add_argument('--expires', help='set: keep it only this long, as 30d, 12h or 45m')

    cmd = commands.add_parser(
        'save-result', help="keep a run's output as the result for a key: mason's master copy"
    )
    cmd.add_argument('files', type=Path, nargs='*', help='the files to keep, its data among them')
    cmd.add_argument('--run', type=Path, required=True, help="the run's run.json")
    cmd.add_argument('--key', required=True, help='what names the result, e.g. 2026-10')
    cmd.add_argument('--title', required=True, help='its title wherever it is published')
    cmd.add_argument(
        '--body', type=Path, help='the markdown file to publish; leave out for data only'
    )
    cmd.add_argument(
        '--comment',
        type=Path,
        help='what changed since the last version: an issue already open under the title gets '
        'this body and this comment',
    )

    cmd = commands.add_parser(
        'publish', help='copy a result to where the settings say, or to --to; records each copy'
    )
    cmd.add_argument('result', help='<workflow>/<key>, as `mason results` lists them')
    command.project_option(cmd, 'group/name', required=True)
    cmd.add_argument(
        '--to',
        action='append',
        default=[],
        help='discussion[:<category>], issue, file:<directory>, pdf:<directory>, review or '
        'pull-request; repeatable '
        "(default: every target in the workflow's `publish` setting)",
    )

    cmd = commands.add_parser(
        'migrate',
        help='rewrite the results mason keeps in the current formats, after an upgrade that '
        'changed one',
    )
    cmd.add_argument('--dry-run', action='store_true', help='say what would change, change nothing')

    cmd = commands.add_parser(
        'results',
        help="a project's results, and where each was published; `get` hands one to a workflow; "
        '`show`, `diff` and `open` review one',
    )
    cmd.add_argument(
        'action',
        nargs='?',
        choices=('list', 'get', 'show', 'diff', 'open'),
        default='list',
        help='default: list',
    )
    cmd.add_argument(
        'result',
        nargs='?',
        metavar='WORKFLOW[/KEY]',
        help='get: the result, or the workflow with --latest or --within; show, diff, open: the '
        'result',
    )
    command.project_option(cmd, 'group/name; repeatable (default: every project)', default=[])
    cmd.add_argument('--schema', help='get: the artifacts of this schema, e.g. assessment/1')
    cmd.add_argument(
        '--file',
        help="get: one of the result's own files, by name, as kept (e.g. EXAMPLE-1A2.json)",
    )
    cmd.add_argument('--latest', action='store_true', help="get: the workflow's latest result")
    cmd.add_argument('-o', '--output', type=Path, help='get: write them here')
    cmd.add_argument('--workflow', help='only this workflow')
    cmd.add_argument(
        '--within', metavar='PERIOD', help='only results for periods inside this one, e.g. 2026-11'
    )
    cmd.add_argument('--category', help='list: only results with this label, grouped by label')
    cmd.add_argument(
        '--missing',
        action='store_true',
        help='list: the periods a scheduled workflow should have a result for, and has none',
    )
    cmd.add_argument('--since', metavar='SAVED_AT', help='diff: against this version')
    cmd.add_argument('--remove', metavar='WORKFLOW/KEY', help='delete this result (asks first)')
    cmd.add_argument('--yes', action='store_true', help='with --remove: ask nothing')

    for name, help_text in (
        ('status', 'each scheduled workflow: its schedule, its latest period, the next one due'),
        ('due', 'periods due now, overdue or failed; with --within, those coming up too'),
        ('overdue', 'periods overdue or failed; exits 1 if there are any'),
    ):
        cmd = commands.add_parser(name, help=help_text)
        command.project_option(cmd, 'group/name; repeatable', default=[])
        if name == 'due':
            cmd.add_argument('--within', help='also list what comes due within this, e.g. 7d')

    cmd = commands.add_parser(
        'run-due', help='run every period that is due, unattended: what a scheduler starts'
    )
    command.project_option(cmd, 'group/name; repeatable', default=[])
    cmd.add_argument('--dry-run', action='store_true', help='say what would run; run nothing')
    cmd.add_argument('--trigger', default='mason run-due', help='what started it')
    cmd.add_argument('--claude', default='claude', help='the claude executable')

    cmd = commands.add_parser(
        'history', help="one workflow's periods on a project, and their state"
    )
    cmd.add_argument('repo', metavar='project', help='group/name')
    cmd.add_argument('workflow')
    cmd.add_argument('--count', type=int, default=12)

    cmd = commands.add_parser('skip', help='record that a period is deliberately not run')
    cmd.add_argument('repo', metavar='project', help='group/name')
    cmd.add_argument('workflow')
    cmd.add_argument('period', help='e.g. 2026-10 or 2026-W47')
    cmd.add_argument('--reason', required=True)

    cmd = commands.add_parser('schedule', help="show the projects' schedules, or set one")
    action = cmd.add_subparsers(dest='action')
    sub = action.add_parser('set', help='set how often a workflow runs on a project')
    sub.add_argument('repo', metavar='project', help='group/name')
    sub.add_argument('workflow')
    sub.add_argument('schedule', help="e.g. 'weekly mon 07:00', 'monthly day 2', 'off'")
    sub = action.add_parser(
        'install',
        help='set up the heartbeat that starts `mason run-due`: a systemd timer, or a cron line',
    )
    how = sub.add_mutually_exclusive_group()
    how.add_argument('--systemd', action='store_true', help='write a user timer and service')
    how.add_argument('--cron', action='store_true', help='print the crontab line to add')
    sub.add_argument('--every', type=int, default=15, help='minutes between starts (default 15)')
    command.project_option(cmd, 'group/name; repeatable', default=[])

    cmd = commands.add_parser('lock', help='take or release the one-run-at-a-time lock')
    cmd.add_argument('action', choices=('acquire', 'release'))
    cmd.add_argument('project', type=project_dir, help=PROJECT_HELP)
    cmd.add_argument('workflow', help='the workflow: its skill name')

    cmd = commands.add_parser(
        'pr', help='comment on or close a pull request mason opened in the project'
    )
    action = cmd.add_subparsers(dest='action', required=True)
    sub = action.add_parser('comment', help='comment on it, from a file')
    sub.add_argument('number', type=int, help='the pull request')
    command.project_option(sub, 'group/name', required=True)
    sub.add_argument('--body-file', type=Path, required=True, help='the comment, in markdown')
    sub = action.add_parser('close', help='close it, with a comment saying why')
    sub.add_argument('number', type=int, help='the pull request')
    command.project_option(sub, 'group/name', required=True)
    sub.add_argument('--comment', required=True, help='why it is closed')
    return parser, commands


def main(argv: list[str] | None = None) -> int:
    parser, commands = engine_parser()
    added, failed = packs.add_commands(commands)
    handlers = {**COMMANDS, **added}
    args = parser.parse_args(argv)
    credentials.use(_acting_for(args))
    if args.command == 'doctor':
        args.pack_problems = failed
    else:
        for name, why in failed:
            print(f'mason: pack {name}: {why} (mason doctor)', file=sys.stderr)
    if args.command not in handlers:
        print(f'mason {args.command}: its pack failed to load (mason doctor)', file=sys.stderr)
        return 1
    try:
        output = handlers[args.command](args)
    except Refused as exc:
        print(exc, file=sys.stdout if isinstance(exc, Answer) else sys.stderr)
        return getattr(exc, 'status', 1)
    if output is not None:
        if getattr(args, 'output', None):
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output, encoding='utf-8')
        else:
            sys.stdout.write(output)
    return 0


def _acting_for(args: argparse.Namespace) -> str | None:
    """The project a command acts for on GitHub, when it names one: `--project <group/name>`, or a
    pack command's project directory. Nothing is fetched until a GitHub call needs it."""
    name = getattr(args, 'repo', None)
    if isinstance(name, str) and REPO_NAME.fullmatch(name) and not Path(name).is_dir():
        return name
    where = getattr(args, 'project', None)
    if isinstance(name, str) and Path(name).is_dir():
        where = Path(name)
    if isinstance(where, Path):
        try:
            return project.named(where.resolve())
        except project.ConfigError:
            return None
    return None


def _validate(args: argparse.Namespace) -> str:
    artifacts = command.load(args.file, diff_file=args.diff)
    return f'{args.file}: valid {artifacts[0]["schema"]}\n'


def _render_review(args: argparse.Namespace) -> str:
    (review,) = command.load(args.file, diff_file=args.diff, schema='review/1')
    (record,) = command.load(args.run, schema='run/1')
    if review['run'] != record['id']:
        raise Refused(f'review.run is {review["run"]!r}, but {args.run} is run {record["id"]!r}')
    try:
        if args.payload:
            payload = render.review_payload(review, record, args.inline)
            return json.dumps(payload, indent=2) + '\n'
        return render.review_comment(review, record, args.inline)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def _open_findings(args: argparse.Namespace) -> str:
    try:
        repo = project.load(args.project)['repo']['name']
        found = collect.open_findings(repo, command.store_name(args.project, repo))
        return json.dumps(found, indent=2) + '\n'
    except (project.ConfigError, collect.CollectError, ValueError) as exc:
        raise Refused(str(exc)) from exc


def _render_change(args: argparse.Namespace) -> str:
    (change,) = command.load(args.file, schema='change/2')
    (record,) = command.load(args.run, schema='run/1')
    if change['run'] != record['id']:
        raise Refused(f'change.run is {change["run"]!r}, but {args.run} is run {record["id"]!r}')
    findings = [f for path in args.findings for f in command.load(path, schema='finding/2')]
    others = [f for path in args.not_in_this_pr for f in command.load(path, schema='finding/2')]
    addressed = {f['id'] for f in findings}
    if set(change['findings']) != addressed:
        missing = sorted(set(change['findings']) - addressed)
        extra = sorted(addressed - set(change['findings']))
        raise Refused(
            'the findings given do not match change.findings'
            + (f'; missing: {", ".join(missing)}' if missing else '')
            + (f'; not listed in the change: {", ".join(extra)}' if extra else '')
        )
    try:
        return render.change_body(change, findings, record, others, args.issue)
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def _migrate(args: argparse.Namespace) -> str:
    try:
        return migrate.run(dry_run=args.dry_run).render(args.dry_run)
    except migrate.MigrateError as exc:
        raise Refused(str(exc)) from exc


def _source(args: argparse.Namespace) -> str:
    pack = packs.shipping(args.workflow) if args.workflow else None
    try:
        if pack is None:
            url, path = version.source_url(), '.'
        else:
            origin = packs.installed().origins.get(pack.name)
            text = origin.read_text('direct_url.json') if origin is not None else None
            url, path = version.pack_source(text)
        # Over HTTPS, as the project's identity when one is named: a session has no SSH agent.
        env = None
        if match := detect.GITHUB_REMOTE.match(url):
            url = credentials.repo_url(match.group(1), None)
            if credentials.current() is not None:
                env = credentials.github_env()
        version.clone(url, args.directory, env=env)
    except (version.VersionError, credentials.CredentialError) as exc:
        raise Refused(str(exc)) from exc
    # `path`: the directory, in the clone, of the pack the workflow comes from.
    return json.dumps({'dir': str(args.directory), 'url': url, 'path': path}, indent=2) + '\n'


SCHEMA_PAGES = Path(__file__).resolve().parent / 'schemas'


def _schema(args: argparse.Namespace) -> str:
    pages = {p.stem: p for p in SCHEMA_PAGES.glob('*.md') if p.stem != 'README'}
    pages.update(packs.schema_pages())
    if not args.name:
        return '\n'.join(sorted(pages)) + '\n'
    name = args.name.split('/')[0]
    if name not in pages:
        raise Refused(f'no schema {args.name!r} (known: {", ".join(sorted(pages))})')
    return pages[name].read_text(encoding='utf-8')


def _project_of(directory: Path) -> str:
    """The project a checkout is of, by name (`project.named`)."""
    try:
        name = project.named(directory)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    if name is None:
        raise Refused(f'{directory} has no GitHub origin remote, so its runs have nowhere to go')
    return name


def _run_start(args: argparse.Namespace) -> str:
    try:
        repo = project.load(args.project)['repo']['name']
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    name = _project_of(args.project)
    try:
        mapping = project.skill_paths(name)
        skill = skills.check_resolved(args.workflow, mapping)
    except (skills.SkillError, project.ConfigError) as exc:
        raise Refused(str(exc)) from exc
    versions = {'mason_version': version.package_version()}
    if skill is not None:
        if skill.version:
            versions['skill_version'] = skill.version
        versions['skill_source'] = skills.provenance(args.workflow, skill, mapping)
    period = args.period or os.environ.get('MASON_PERIOD') or _period_now(skill)
    if period:
        try:
            schedules.from_key(period)
        except schedules.ScheduleError as exc:
            raise Refused(f'--period: {exc}') from exc
    directory, record = run.start(
        paths.runs(name), args.workflow, repo, _version(args).strip(), versions=versions,
        period=period, name=name,
    )  # fmt: skip
    branch = f'{args.workflow}-{record["id"].removesuffix("-" + args.workflow)}'
    return (
        json.dumps({'dir': str(directory), 'id': record['id'], 'branch': branch}, indent=2) + '\n'
    )


def _extract(args: argparse.Namespace) -> str:
    text = command.read(args.input) if args.input else sys.stdin.read()
    try:
        artifacts = embed.extract(text, args.schema)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    return json.dumps(artifacts, indent=2, ensure_ascii=False) + '\n'


def _config(args: argparse.Namespace) -> str:
    try:
        resolved = project.resolve(args.project)
        if args.toml:
            return project.to_toml(resolved)
        for section in args.section or [None]:
            project.require(resolved, section)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    config = resolved.config
    shared = {name: config[name] for name in project.SHARED_SECTIONS}
    output: dict[str, object] = shared | (
        {section: config[section] for section in args.section} if args.section else config
    )
    # Where each value came from, so a skill can tell the person what it assumed.
    output['sources'] = {
        f'{section}.{key}': source
        for (section, key), source in resolved.sources.items()
        if section in output and source != 'file'
    }
    output['notes'] = resolved.notes
    # The project's name in mason (`<group>/<name>`), which mason's commands take as --project;
    # `repo.name` is its GitHub repository, for gh.
    try:
        output['project'] = project.named(args.project)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    # The developer's settings file: where it was read from, or where to create one.
    output['settings'] = {
        'path': str(resolved.file_path) if resolved.file_path else None,
        'exists': resolved.file_exists,
    }
    return json.dumps(output, indent=2) + '\n'


def _doctor(args: argparse.Namespace) -> str:
    try:
        spec = runner.declared(args.workflow) if args.workflow else None
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    environ = dict(os.environ)
    agent: list[doctor.Check] = []
    if args.unattended:
        try:
            environ = credentials.with_agent_token(environ)
        except credentials.CredentialError as exc:
            agent.append(doctor.Check('agent token', doctor.FAIL, str(exc)))
    checks = doctor.run_checks((), environ, args.unattended) + agent
    checks += _token_files()
    if spec is not None and spec.env:
        checks.append(doctor.Check(f'skill {args.workflow}', doctor.WARN, _MASON_ENV))
    checks += doctor.check_skills(
        skills.installed(), version.package_version(), args.workflow, skills.unreadable(),
        project.detectors(),
    )  # fmt: skip
    checks += doctor.check_store(migrate.pending())
    checks += doctor.check_packs(
        packs.installed(), version.package_version(), getattr(args, 'pack_problems', ())
    )
    try:
        checks.append(doctor.Check('store', doctor.OK, str(paths.results_home())))
    except ValueError as exc:
        checks.append(doctor.Check('store', doctor.FAIL, str(exc)))
    if args.repo:
        if not args.json:
            print(_acting_as(args.repo), file=sys.stderr)
        try:
            identity = credentials.load(args.repo)
            environ = credentials.github_env(args.repo)
        except (credentials.CredentialError, ValueError) as exc:
            checks.append(doctor.Check('identity', doctor.FAIL, str(exc)))
        else:
            checks.append(doctor.Check('identity', doctor.OK, identity.describe()))
            checks += [
                doctor.Check('github token', status, detail)
                for status, detail in credentials.token_checks(environ)
            ]
            checks += _github_access(args.repo)
        try:
            problems = project.consistency(args.repo)
        except (project.ConfigError, ValueError) as exc:
            problems = [str(exc)]
        checks += [doctor.Check('settings', doctor.FAIL, problem) for problem in problems]
        checks += _pack_access(args.repo, [args.workflow] if args.workflow else None)
        try:
            settings = [
                _publish_setting(args.repo, w) for w in project.enabled_workflows(args.repo)
            ]
        except project.ConfigError as exc:
            checks.append(doctor.Check('publish', doctor.FAIL, str(exc)))
        else:
            if any(t.startswith('pdf:') for setting in settings for t, _ in setting):
                checks.append(doctor.check_tool(doctor.PANDOC))
    if args.json:
        if doctor.failed(checks):
            raise command.Answer(doctor.to_json(checks).rstrip('\n'))
        return doctor.to_json(checks)
    report = doctor.render(checks)
    if doctor.failed(checks):
        raise Refused(report.rstrip('\n'))
    return report


_MASON_ENV = (
    'declares mason-env, which mason no longer acts on (0.10): it puts no tokens in a session. '
    "The skill's pack fetches what it needs itself, and checks it (docs/packs.md §9.3)"
)


def _token_files() -> list[doctor.Check]:
    """The shared token file, which mason read until 0.10, if it is still there."""
    path = paths.config_home() / 'env'
    if not path.exists():
        return []
    return [
        doctor.Check(
            'tokens file',
            doctor.WARN,
            f"{path} is no longer read (0.10). Name the agent's token for unattended runs in "
            f"{paths.config_file()} ([agent] token = 'cmd:<command that prints it>'), and set each "
            "pack's secrets as its settings say; then delete the file, and run `mason schedule "
            'install --systemd` again if its timer loaded it',
        )
    ]


def _pack_access(name: str, workflows: list[str] | None = None) -> list[doctor.Check]:
    """What the packs of the project's workflows (or of `workflows`) check they can reach,
    from the project's checkout."""
    try:
        directory = command.project_dir(name)
        wanted = workflows if workflows is not None else project.enabled_workflows(name)
    except (argparse.ArgumentTypeError, project.ConfigError) as exc:
        return [doctor.Check('packs', doctor.WARN, f'not checked: {exc}')]
    found = {pack.name: pack for w in wanted if (pack := packs.shipping(w))}
    return doctor.check_pack_access(found.values(), directory, name)


def _github_access(name: str) -> list[doctor.Check]:
    """Whether the project's identity reaches what its enabled workflows need: the same check
    `mason project add` makes."""
    try:
        repo = project.repo_of(name)
        enabled = project.enabled_workflows(name)
        access = projects.check_access(repo, lambda args: projects.gh(args, project=name))
    except (project.ConfigError, projects.ProjectError, KeyError, ValueError) as exc:
        return [doctor.Check('github access', doctor.FAIL, str(exc))]
    declared = skills.workflows()
    publishing = any(n not in declared or declared[n].publishes for n in enabled)
    return doctor.check_github(
        repo,
        access.problems(enabled),
        publishing and access.write and not access.label,
        publishing,
    )


def _pr(args: argparse.Namespace) -> str:
    """Comment on, or close, a pull request mason opened in the project (github.py)."""
    _as_project(args.repo)
    try:
        repo = project.repo_of(args.repo)
        pr = github.masons_pr(collect.gh, repo, args.number)
        if args.action == 'comment':
            body = args.body_file.read_text(encoding='utf-8')
            if not body.strip():
                raise Refused(f'{args.body_file}: is empty')
            if len(body) > results.GITHUB_BODY_LIMIT:
                raise Refused(f'{args.body_file}: longer than GitHub allows')
            collect.gh(
                'pr',
                'comment',
                str(args.number),
                '--repo',
                repo,
                '--body-file',
                str(args.body_file),
            )
            return f'commented on {pr["url"]}\n'
        if not args.comment.strip():
            raise Refused('--comment is empty: say why it is closed')
        collect.gh('pr', 'close', str(args.number), '--repo', repo, '--comment', args.comment)
        return f'closed {pr["url"]}\n'
    except (project.ConfigError, github.GitHubError, collect.CollectError, OSError) as exc:
        raise Refused(str(exc)) from exc


def _version(args: argparse.Namespace) -> str:
    try:
        return version.automation_sha() + '\n'
    except version.VersionError as exc:
        raise Refused(str(exc)) from exc


def _run(args: argparse.Namespace) -> str:
    given = args.repo
    by_name = bool(given and not Path(given).is_dir() and REPO_NAME.fullmatch(given))
    if by_name:
        repo = given
        try:
            directory = paths.clone(repo)
        except ValueError as exc:
            raise Refused(f'--project: {exc}') from exc
    else:
        directory = (Path(given) if given else Path.cwd()).resolve()
        if not (directory / '.git').exists():
            raise Refused(
                f'{directory} is not the root of a git repository: give --project with a '
                'checkout, or the project as group/name'
            )
        repo = _project_of(directory)
    credentials.use(repo)
    try:
        remote = project.repo_of(repo)
        identity = credentials.load(repo)
        if problems := project.consistency(repo, None if by_name else directory):
            raise Refused('\n'.join(problems) + f'\n{args.workflow} not started')
    except (project.ConfigError, credentials.CredentialError) as exc:
        raise Refused(f'{exc}\n{args.workflow} not started') from exc
    url = credentials.repo_url(remote, identity.host)
    if not args.dry_run:
        # A session can't reach GitHub: what it needs is fetched first, as the identity.
        try:
            github = credentials.github_env(repo)
            if by_name:
                print(workspace.ensure_clone(remote, directory, url, github), file=sys.stderr)
            else:
                print(workspace.fetch_checkout(directory, url, github), file=sys.stderr)
            if args.pr is not None:
                print(workspace.fetch_pr(directory, url, args.pr, github), file=sys.stderr)
        except (workspace.WorkspaceError, credentials.CredentialError) as exc:
            raise Refused(f'{exc}\n{args.workflow} not started') from exc
    try:
        enabled = project.enabled_workflows(repo)
        archived_on = project.archived(repo)
        mapping = project.skill_paths(repo)
        granted = project.grants(repo)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    if archived_on:
        raise Refused(
            f'{repo} was archived on {archived_on}: `mason project archive {repo} --undo` to run '
            'it again'
        )
    try:
        skill = skills.check_resolved(args.workflow, mapping)
    except skills.SkillError as exc:
        raise Refused(f'{exc}\n{args.workflow} not started') from exc
    if skill is None or skill.workflow is None:
        try:
            runner.declared(args.workflow)  # says what is installed
        except ValueError as exc:
            raise Refused(str(exc)) from exc
    spec = skill.workflow
    brief = args.brief
    if args.brief_file is not None:
        try:
            brief = args.brief_file.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            raise Refused(f'--brief-file: {exc}') from exc
    if brief is not None and not spec.needs_brief:
        raise Refused(f'{args.workflow} takes no brief')
    if args.finding is not None:
        if not spec.needs_brief:
            raise Refused(f'{args.workflow} takes no brief, so it investigates no --finding')
        try:
            source, key, finding_id = approvals.parse_ref(args.finding)
            result = results.load(repo, source, key)
            found = approvals.find(result, finding_id)
        except (approvals.ApprovalError, results.ResultError) as exc:
            raise Refused(f'--finding: {exc}') from exc
        brief = approvals.investigation(result, found, brief)
        if args.category is None:
            args.category = project.category(repo, source)
    if args.category is not None:
        if not skills.CATEGORY.fullmatch(args.category):
            raise Refused(f'--category: lowercase letters, digits and -, got {args.category!r}')
        label = f'listed under the category {args.category}'
        args.request = f'{args.request}; {label}' if args.request else label
    try:
        runner.prompt(args.workflow, args.pr, args.request, spec=spec, brief=brief)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    if args.unattended and (missing := runner.ungranted(args.workflow, spec, mapping, granted)):
        listed = ', '.join(f"'{tool}'" for tool in missing)
        raise Refused(
            f'{args.workflow} runs the skill in {skill.path.parent}, which asks for tools you '
            f"haven't granted for unattended runs: {listed}. If you trust it with them, add to "
            f'{paths.settings(repo)}:\n\n[grants]\n{args.workflow} = [{listed}]\n\n'
            f'{args.workflow} not started'
        )
    if args.workflow not in enabled:
        raise Refused(
            f'{args.workflow} is not enabled for {repo}: add it to `enabled` under [workflows] '
            f'in {paths.settings(repo)}'
        )
    try:
        planned = project.planned(repo, args.workflow, spec)
    except (project.ConfigError, schedules.ScheduleError) as exc:
        raise Refused(str(exc)) from exc
    period = args.period
    if period is None and planned.schedule.interval is not None:
        period = schedules.current_key(planned.schedule.interval, spec.kind, datetime.now())
    if period:
        try:
            schedules.from_key(period)
        except schedules.ScheduleError as exc:
            raise Refused(f'--period: {exc}') from exc
        if not args.request:
            args.request = f'for {period}'
    state = paths.project_state(repo)
    if args.here:
        return _here(args, skill.path, spec, directory, state, period, brief, repo)
    if not args.dry_run and (pack := packs.shipping(args.workflow)):
        reached = doctor.check_pack_access([pack], directory, repo)
        for check in reached:
            if check.status != doctor.OK:
                print(f'{check.name}: {check.status}: {check.detail}', file=sys.stderr)
        if doctor.failed(reached):
            raise Refused(
                f"{args.workflow} not started: the {pack.name} pack can't reach what it needs"
            )
    if not args.dry_run and (problem := _label_missing(repo, remote, args.workflow)):
        raise Refused(f'{problem}\n{args.workflow} not started')
    # The session's own skills directory: this workflow's skill and the skills it names, linked
    # from where the settings or the install put them, so it sees no others of mason's.
    session = state / 'sessions' / runner.log_path(Path(), args.workflow).stem
    skill_file = session / '.claude' / 'skills' / args.workflow / 'SKILL.md'
    if not args.dry_run:
        try:
            skills.stage(args.workflow, session, mapping)
        except skills.SkillError as exc:
            raise Refused(f'{exc}\n{args.workflow} not started') from exc
    if args.unattended:
        command = runner.command(
            directory, state, args.workflow, tuple(args.allow), args.claude, args.pr, session,
            args.request, spec, skill_file, brief,
        )  # fmt: skip
    else:
        command = runner.interactive_command(
            directory, state, args.workflow, session, args.claude, args.pr, args.request, spec,
            skill_file, brief,
        )  # fmt: skip
    # The session's environment: an allowed list, the commit identity, and no GitHub token.
    try:
        env = runner.environment(
            args.trigger if args.unattended else None,
            identity=credentials.commit_identity(identity),
            extra=runner.configured_variables(),
        )
        if args.unattended and not args.dry_run:
            env = credentials.with_agent_token(env)
    except (credentials.CredentialError, runner.SessionError) as exc:
        raise Refused(f'{exc}\n{args.workflow} not started') from exc
    if not args.dry_run:
        print(_acting_as(repo, [args.workflow]), file=sys.stderr)
    if period:
        env['MASON_PERIOD'] = period
    if args.dry_run:
        marks = (
            f'MASON_UNATTENDED=1 MASON_TRIGGER={shlex.quote(args.trigger)} '
            if args.unattended
            else ''
        ) + (f'MASON_PERIOD={period} ' if period else '')
        return f'cd {shlex.quote(str(directory))} && {marks}{shlex.join(command)}\n'
    state.mkdir(parents=True, exist_ok=True)
    if args.unattended:
        check = subprocess.run(
            runner.doctor_command(args.workflow),
            cwd=directory, capture_output=True, text=True, check=False,
        )  # fmt: skip
        if check.returncode != 0:
            raise Refused(
                f'{check.stdout}{check.stderr}{args.workflow} not started: mason doctor failed'
            )
        status, log = runner.run(paths.logs(repo), directory, args.workflow, command, args.trigger)
        if status != 0:
            raise Refused(f'{args.workflow} finished with status {status}; log: {log}')
        return f'{args.workflow} finished; log: {log}\n'
    status = subprocess.run(command, cwd=directory, env=env, check=False).returncode
    if status != 0:
        raise Refused(f'{args.workflow}: the session ended with status {status}')
    return ''


def _here(
    args: argparse.Namespace,
    skill_file: Path,
    spec: skills.Workflow,
    directory: Path,
    state: Path,
    period: str | None,
    brief: str | None,
    repo: str,
) -> str:
    """The request `mason run` would start a session with, for an agent session that is already
    open to follow instead: its skill as installed, the project and the period."""
    if args.unattended:
        raise Refused('--here is for a session someone is in: leave out --unattended')
    try:
        text = runner.prompt(
            args.workflow, args.pr, args.request, spec=spec, skill_file=skill_file, brief=brief
        )
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    lines = [
        text.rstrip(),
        '',
        f'The project ($PROJECT) is {directory}; its run state is in {state}.',
        runner.UNTRUSTED.strip(),
    ]
    if period:
        lines.append(f'The run is for {period}: give `--period {period}` to `mason run-start`.')
    return '\n'.join(lines) + '\n'


# The version of `npx skills` mason drives: pinned, so its behaviour can't change under a run.
SKILLS_CLI = 'skills@1.8.1'


def _skills(args: argparse.Namespace) -> str:
    """`npx skills`, run where mason's skills live: mason's data directory, so only `mason run`
    sessions load them, or the developer's global skills with --global."""
    if args.action == 'install':
        agents = args.agent or ['claude-code']
        command = ['npx', '--yes', SKILLS_CLI, 'add', args.source, '-y', '-a', *agents]
        command += ['--skill', *(args.skill or ['*'])]
    else:
        command = ['npx', '--yes', SKILLS_CLI, 'ls']
    if args.everywhere:
        command.append('-g')
    where = Path.home() if args.everywhere else paths.data_home()
    where.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    try:
        status = subprocess.run(command, cwd=where, env=env, check=False).returncode
    except FileNotFoundError as exc:
        raise Refused('npx is not installed: mason installs skills with `npx skills`') from exc
    if status != 0:
        raise Refused(f'npx skills failed with status {status}')
    if args.action == 'install' and not args.everywhere:
        return f'installed for mason run sessions only, in {where}\n'
    return ''


def _pack(args: argparse.Namespace) -> str:
    try:
        if args.action == 'install':
            return pack_install.install(args.source, confirm=None if args.yes else _trust)
        if args.action == 'remove':
            return pack_install.remove(args.name)
        if args.action == 'sync':
            return pack_install.sync()
        return pack_install.listing()
    except pack_install.PackError as exc:
        raise Refused(str(exc)) from exc


def _project(args: argparse.Namespace) -> str:
    try:
        if args.action == 'list':
            return projects.render_list(projects.entries())
        if args.action == 'archive':
            if args.undo:
                return projects.unarchive(args.repo)
            return projects.archive(args.repo, datetime.now(UTC).strftime('%Y-%m-%d'))
        if args.action == 'remove':
            removal = projects.removal(args.repo)
            print(removal.describe(), file=sys.stderr)
            if not args.yes and _ask('Delete them? [y/N] ').strip().lower() not in ('y', 'yes'):
                return 'Nothing deleted.\n'
            return projects.remove(removal)
    except projects.ProjectError as exc:
        raise Refused(str(exc)) from exc
    return _project_add(args)


def _project_add(args: argparse.Namespace) -> str:
    workflows = list(dict.fromkeys(args.workflow))
    name = args.name or args.repo
    try:
        _group_identity(name, args.identity, args.yes, args.dry_run)
        if not workflows and not args.yes:
            print(f'Workflows for {args.repo}:\n{projects.menu()}', file=sys.stderr)
            workflows = projects.choose(_ask('Enable which (numbers or names; Enter for all)? '))
        _as_project(name)
        plan = projects.plan(args.repo, workflows or sorted(skills.workflows()), name=args.name)
        print(plan.describe(), file=sys.stderr)
        if args.dry_run:
            return 'Dry run: nothing written.\n'
        if not args.yes and _ask('Go ahead? [y/N] ').strip().lower() not in ('y', 'yes'):
            return 'Nothing written.\n'
        return projects.apply(plan)
    except projects.ProjectError as exc:
        raise Refused(str(exc)) from exc


def _group_identity(name: str, given: str | None, yes: bool, dry_run: bool) -> None:
    """Make sure the project's group names who its projects act as: `given` (`--identity`), or,
    asked, the developer's answer. A group that names one already keeps it."""
    group = name.split('/')[0]
    try:
        named = credentials.load(name)
    except credentials.CredentialError:
        named = None
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    if named is not None:
        if given in (None, named.github):
            return
        raise Refused(
            f'group {group} already acts as {named.github} ({named.path}): edit that file to '
            'change it for every project in the group'
        )
    if given is None:
        if yes or dry_run:
            raise Refused(
                f'group {group} names no GitHub identity for its projects to act as: give '
                "--identity 'gh:<account>' (a gh login) or 'cmd:<command that prints a token>'"
            )
        given = _ask(
            f'Group {group} names no GitHub identity. Who do its projects act as? '
            "('gh:<account>' for a gh login, or 'cmd:<command that prints a token>') "
        ).strip()
    if dry_run:
        print(f'Would set group {group} to act as {given}.', file=sys.stderr)
        raise Refused('Dry run: nothing written; the clone needs the identity first.')
    path = projects.set_identity(group, given)
    print(f'Group {group} acts as {given} ({path}).', file=sys.stderr)


def _trust(summary: str) -> bool:
    print(summary, file=sys.stderr)
    return _ask('Install it? [y/N] ').strip().lower() in ('y', 'yes')


def _ask(question: str) -> str:
    print(question, end='', file=sys.stderr, flush=True)
    try:
        return input()
    except EOFError as exc:
        raise Refused(
            '\nno answer: give --yes (and --workflow) to go ahead without asking'
        ) from exc


def _inbox(args: argparse.Namespace) -> str:
    # With --count, 0 is nothing, 1 is something, and 2 is couldn't tell: the contract for a
    # status bar or a session's start (README, "What needs you").
    failed = Unknown if args.count else Refused
    added = projects.added()
    for repo in args.repo:
        if repo not in added:
            raise failed(f'--project: {repo} is not added: `mason project add`')
    try:
        items = inbox.collect(args.repo or None)
    except (inbox.InboxError, projects.ProjectError) as exc:
        raise failed(str(exc)) from exc
    if args.count:
        if items:
            raise Answer(f'{len(items)}')
        return '0\n'
    return inbox.to_json(items) if args.json else inbox.render(items)


def _approve(args: argparse.Namespace) -> str:
    if '/' in args.id:
        return _approve_finding(args)
    _as_project(args.repo)
    try:
        item = inbox.describe(args.repo, args.id)
    except inbox.InboxError as exc:
        raise Refused(str(exc)) from exc
    command = item.get('command', '')
    print(f'{item["action"]}\n  why: {item["reason"]}', file=sys.stderr)
    words = inbox.runnable(command, args.repo) if command else None
    if words is None:
        shown = f'\n  {command}' if command else ''
        print(
            f'mason runs only mason commands for {args.repo}; do this yourself:{shown}',
            file=sys.stderr,
        )
        if not args.yes and _ask('Mark it done? [y/N] ').strip().lower() not in ('y', 'yes'):
            return 'Left in the inbox.\n'
        inbox.decide(args.repo, args.id, 'done by hand')
        return f'{args.id}: marked done\n'
    print(f'  runs: {shlex.join(words)}', file=sys.stderr)
    if not args.yes and _ask('Run it? [y/N] ').strip().lower() not in ('y', 'yes'):
        return 'Left in the inbox.\n'
    clone = paths.clone(args.repo)
    try:
        result = subprocess.run(
            words,
            cwd=clone if clone.is_dir() else None,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise Refused(f'{words[0]} is not installed') from exc
    if result.returncode != 0:
        raise Refused(
            f'{result.stdout}{result.stderr}it failed (status {result.returncode}); left in the inbox'
        )
    inbox.decide(args.repo, args.id, 'approved')
    return f'{result.stdout}{args.id}: approved and done\n'


def _dismiss(args: argparse.Namespace) -> str:
    if not args.reason.strip():
        raise Refused('--reason is empty')
    if '/' in args.id:
        result, found, _ = _decidable(args.repo, args.id, approving=False)
        try:
            approvals.decide(result, found['id'], approvals.DISMISSED, args.reason.strip())
        except approvals.ApprovalError as exc:
            raise Refused(str(exc)) from exc
        return f'{args.id}: dismissed\n'
    try:
        inbox.decide(args.repo, args.id, 'dismissed', args.reason.strip())
    except inbox.InboxError as exc:
        raise Refused(str(exc)) from exc
    return f'{args.id}: dismissed\n'


def _change_workflows(name: str) -> dict[str, skills.Workflow]:
    """The project's enabled change workflows: those that act on other workflows' findings."""
    try:
        enabled = project.enabled_workflows(name)
        mapping = project.skill_paths(name)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    found = {}
    for workflow in enabled:
        try:
            skill = skills.resolve(workflow, mapping)
        except skills.SkillError:
            continue
        if skill is not None and skill.workflow is not None and skill.workflow.acts_on:
            found[workflow] = skill.workflow
    return found


def _decidable(
    name: str, ref: str, approving: bool
) -> tuple[results.Result, dict[str, Any], list[str]]:
    """A finding a person may decide about, and the enabled workflows that would act on it. Any
    such finding can be dismissed; only one a workflow waits on approval for can be approved."""
    try:
        workflow, key, finding_id = approvals.parse_ref(ref)
        result = results.load(name, workflow, key)
        found = approvals.find(result, finding_id)
    except (approvals.ApprovalError, results.ResultError) as exc:
        raise Refused(str(exc)) from exc
    changers = _change_workflows(name)
    acting = approvals.deciders(workflow, found['kind'], list(changers), changers)
    if not acting and not approving and approvals.for_a_person(found):
        return result, found, []  # dealt with by a person: dismissing clears it from the inbox
    if not acting:
        raise Refused(
            f'{ref}: no workflow enabled for {name} acts on {found["kind"]} findings from '
            f'{workflow}, so there is nothing to decide'
        )
    waiting = approvals.deciders(workflow, found['kind'], list(changers), changers, approvals.EACH)
    if approving and not waiting:
        raise Refused(
            f'{ref}: {", ".join(acting)} acts on it without your approval, by its own measure, '
            'so there is nothing to approve; `mason dismiss` tells it not to'
        )
    return result, found, waiting if approving else acting


def _approve_finding(args: argparse.Namespace) -> str:
    result, found, acting = _decidable(args.repo, args.id, approving=True)
    impact = found.get('impact')
    seen = (
        f'\n  seen: {impact.get("events", "?")} events, {impact.get("users", "?")} users in '
        f'{impact["period_days"]} days'
        if impact
        else ''
    )
    evidence = ''.join(f'\n  - {e["ref"]}: {e["note"]} ({e["status"]})' for e in found['evidence'])
    print(
        f'{found["title"]} ({found["kind"]}, {found["severity"]})\n  {found["claim"]}{seen}'
        f'\n  evidence:{evidence}\n  acted on by: {", ".join(acting)}',
        file=sys.stderr,
    )
    if not args.yes and _ask('Approve it? [y/N] ').strip().lower() not in ('y', 'yes'):
        return 'Not approved.\n'
    try:
        approvals.decide(result, found['id'], approvals.APPROVED, args.note.strip())
    except approvals.ApprovalError as exc:
        raise Refused(str(exc)) from exc
    runs = ''.join(f'\n  mason run {w} --project {args.repo}' for w in acting)
    return f'{args.id}: approved. Its next run acts on it, or now:{runs}\n'


def _findings(args: argparse.Namespace) -> str:
    spec = _change_workflows(args.repo).get(args.workflow)
    if spec is None:
        raise Refused(
            f'{args.workflow} is not a change workflow enabled for {args.repo} '
            '(one that declares mason-acts-on)'
        )
    try:
        if args.waiting:
            found = approvals.waiting(args.repo, args.workflow, spec)
        else:
            found = approvals.actionable(args.repo, args.workflow, spec)
        if args.urgent:
            # A critical fix doesn't wait for review of an open pull request: it goes in one
            # of its own, unless an open one already has it.
            waiting = collect.in_open_prs(project.repo_of(args.repo), args.workflow, args.repo)
            found = approvals.urgent(found, waiting)
    except (
        approvals.ApprovalError,
        results.ResultError,
        collect.CollectError,
        project.ConfigError,
    ) as exc:
        raise Refused(str(exc)) from exc
    if args.output is not None:
        print(f'{len(found)} finding(s) saved to {args.output}', file=sys.stderr)
    return approvals.to_json(found)


def _defer(args: argparse.Namespace) -> str:
    try:
        return inbox.defer(args.run, args.action, args.reason, args.suggested)
    except inbox.InboxError as exc:
        raise Refused(str(exc)) from exc


def _kv(args: argparse.Namespace) -> str:
    """A pack's key/value store (`kv.py`). A run's skill reaches its own pack's values through
    `--run`; the developer looks at or deletes any pack's with `--project` and `--pack`."""
    if args.run is not None:
        if args.pack or args.repo:
            raise Refused('--run says whose values they are: give it without --pack or --project')
        (record,) = command.load(args.run, schema='run/1')
        workflow = record['produced_by']['skill']
        pack = packs.shipping(workflow)
        if pack is None:
            raise Refused(f"{workflow} is not a pack's workflow: it has no values to keep")
        store_name = record.get('mason_project') or record['project']
        name = pack.name
    else:
        if not args.pack or not args.repo:
            raise Refused('give the run (--run), or the project and the pack (--project, --pack)')
        if args.action == 'set':
            raise Refused('set: a pack keeps its own values, from a run (--run)')
        store_name, name = args.repo, args.pack
    try:
        values = kv.store(store_name, name)
        if args.action == 'list':
            if args.value is not None:
                raise Refused('list: takes a prefix, not a value')
            lines = [
                f'{key}  set {when}' + (f', expires {until}' if until else '')
                for key, when, until in values.entries(args.key or '')
            ]
            return ''.join(f'{line}\n' for line in lines)
        if not args.key:
            raise Refused(f'{args.action}: give the key')
        if args.action == 'get':
            missing = object()
            value = values.get(args.key, missing)
            if value is missing:
                raise Refused(f'no value for {args.key}')
            return json.dumps(value, indent=2, ensure_ascii=False) + '\n'
        if args.action == 'delete':
            if not values.delete(args.key):
                raise Refused(f'no value for {args.key}')
            return f'Deleted {args.key}.\n'
        if args.value is None:
            raise Refused('set: give the value, as JSON, or - to read it from stdin')
        text = sys.stdin.read() if args.value == '-' else args.value
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise Refused(f'set: the value is not JSON: {exc}') from exc
        expires = kv.duration(args.expires) if args.expires else None
        values.set(args.key, value, expires)
    except kv.KVError as exc:
        raise Refused(str(exc)) from exc
    return f'Kept {args.key} for the {name} pack.\n'


def _save_result(args: argparse.Namespace) -> str:
    try:
        saved = results.save(
            args.run, args.key, args.files, args.body, args.title, comment=args.comment
        )
    except results.ResultError as exc:
        raise Refused(str(exc)) from exc
    return f'{saved}\n'


def _result(value: str, repo: str) -> results.Result:
    workflow, _, key = value.partition('/')
    if not key:
        raise Refused(f'{value}: give <workflow>/<key>, e.g. <workflow>/2026-10')
    try:
        return results.load(repo, workflow, key)
    except results.ResultError as exc:
        raise Refused(str(exc)) from exc


def _as_project(name: str) -> None:
    """Act for the project in the rest of this command: mason's GitHub calls use its group's
    identity, fetched when the first one is made. Refused when the group names none."""
    try:
        credentials.load(name)
    except (credentials.CredentialError, ValueError) as exc:
        raise Refused(str(exc)) from exc
    credentials.use(name)


def _publish(args: argparse.Namespace) -> str:
    _as_project(args.repo)
    result = _result(args.result, args.repo)
    return '\n'.join(_publish_to(args.repo, result, args.to)) + '\n'


# The targets whose copies carry the `automation` label, which counts a project's open pull
# requests against its limit and marks what mason opened.
LABELLED = ('issue', 'pull-request')


def _label_missing(name: str, repo: str, workflow: str) -> str | None:
    """Why a run of `workflow` can't start for want of the `automation` label, or None: only a
    workflow that publishes a labelled copy needs it, and `mason project add` makes it."""
    try:
        wanted = [target for target, _ in _publish_setting(name, workflow)]
    except Refused:
        return None  # said when it publishes
    if not any(target.split(':')[0] in LABELLED for target in wanted):
        return None
    code, out, err = projects.gh(
        ['label', 'list', '--repo', repo, '--search', github.LABEL, '--json', 'name'], project=name
    )
    if code != 0:
        return f"can't read {repo}'s labels: {err.strip()}"
    if github.LABEL not in {label.get('name') for label in json.loads(out or '[]')}:
        return (
            f'{repo} has no `{github.LABEL}` label, which what {workflow} publishes carries: '
            f'`mason doctor --project {name}` says how to make it'
        )
    return None


def _acting_as(name: str, workflows: Sequence[str] | None = None) -> str:
    """Who a project's work acts as, and where its workflows publish: said before every run, and
    by `mason doctor --project`, so a setting copied from another project shows before it acts."""
    try:
        identity = credentials.load(name)
        repo = project.repo_of(name)
        wanted = list(workflows) if workflows is not None else project.enabled_workflows(name)
    except (credentials.CredentialError, project.ConfigError, ValueError) as exc:
        return f'{name}: {exc}'
    lines = [f'{name} acts on {repo} as {identity.describe()}']
    for workflow in wanted:
        try:
            setting = _publish_setting(name, workflow)
        except Refused as exc:
            lines.append(f'  {workflow}: {exc}')
            continue
        places = [_place(name, repo, target) for target, _ in setting]
        lines.append(f'  {workflow} publishes to {", ".join(places) or "nowhere: it is kept only"}')
    return '\n'.join(lines)


def _place(name: str, repo: str, target: str) -> str:
    kind, _, argument = target.partition(':')
    if kind in ('file', 'pdf'):
        try:
            return f'{kind}:{results.folder_of(name, argument)}'
        except results.ResultError as exc:
            return f'{target} (refused: {exc})'
    return f'{target} in {repo}'


def _publish_setting(name: str, workflow: str) -> list[tuple[str, str]]:
    """A workflow's `publish` setting for a project, as (target, when) pairs."""
    try:
        value = project.value(name, workflow, 'publish')
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    if problems := targets.check(value or []):
        below, problem = problems[0]
        raise Refused(f'{paths.settings(name)}: [{workflow}] publish{below}: {problem}')
    return targets.parse(value)


def _publish_to(
    name: str,
    result: results.Result,
    to: Sequence[str] = (),
    when: str | None = None,
    stop: bool = True,
) -> list[str]:
    """Publish a result to `to`, or where the project's settings say: every target, or with
    `when`, those published then (`on-save`). Lines saying where each copy went. With `stop`,
    refused, with those already made, at the first that fails; without, every target is tried
    and a failure is a line: the result is kept either way, and `mason inbox` lists it."""
    _as_project(name)
    setting = _publish_setting(name, result.workflow)
    chosen = list(to) or [t for t, at in setting if when is None or at == when]
    try:
        category = project.value(name, result.workflow, 'category')
        remote = project.repo_of(name)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    if not chosen:
        later = [f'{t} ({at})' for t, at in setting]
        why = f'published later: {", ".join(later)}' if later else 'its `publish` setting is empty'
        return [f'{result.workflow}/{result.key}: kept, not published ({why})']
    lines = []
    for target in chosen:
        try:
            where = results.publish(result, target, collect.gh, category, repo=remote)
            lines.append(f'{target}: {where}')
        except (results.ResultError, collect.CollectError) as exc:
            if stop:
                raise Refused('\n'.join([*lines, f'{target}: {exc}'])) from exc
            lines.append(
                f'{target}: not published: {exc}. The result is kept, and `mason inbox` lists '
                f'it until `mason publish {result.workflow}/{result.key} --project {name} --to '
                f"'{target}'` succeeds"
            )
    return lines


def _results(args: argparse.Namespace) -> str:
    if args.action == 'get':
        return _results_get(args)
    if args.action in ('show', 'diff', 'open'):
        return _results_review(args)
    if args.result:
        raise Refused(f'{args.result}: `mason results` lists; `mason results get` takes a result')
    repos = args.repo or projects.added()
    if args.missing:
        return _missing(repos, args.workflow, args.category, datetime.now())
    if args.remove:
        if len(repos) != 1:
            raise Refused('--remove: give the project with --project')
        result = _result(args.remove, repos[0])
        print(f"Deleting {result.path}, mason's copy of {args.remove}.", file=sys.stderr)
        if not args.yes and _ask('Delete it? [y/N] ').strip().lower() not in ('y', 'yes'):
            return 'Nothing deleted.\n'
        return results.remove(result)
    try:
        return ''.join(
            f'{repo}\n'
            + _listing(
                repo, results.listing(repo, args.workflow, within=args.within), args.category
            )
            for repo in repos
        )
    except (results.ResultError, schedules.ScheduleError) as exc:
        raise Refused(str(exc)) from exc


def _category(name: str, result: results.Result) -> str | None:
    """A result's label: its own (a note's), else its workflow's for the project."""
    return result.meta.get('category') or project.category(name, result.workflow)


def _listing(name: str, found: Sequence[results.Result], category: str | None = None) -> str:
    if category is not None:
        found = [r for r in found if _category(name, r) == category]
        if not found:
            return f'No results in {category}.\n'
    wanted = {w: _publish_setting(name, w) for w in {r.workflow for r in found}}
    return results.render(found, wanted, lambda r: _category(name, r))


def _one_project(args: argparse.Namespace) -> str:
    if len(args.repo) > 1:
        raise Refused(f'{args.action}: give one project')
    repo = args.repo[0] if args.repo else _checkout_repo(None)
    if repo is None:
        raise Refused(f'{args.action}: give --project, or run it in a checkout of the project')
    return repo


def _results_review(args: argparse.Namespace) -> str:
    """One result, to review: its body (`show`), what changed in it (`diff`), or where it is
    kept (`open`), through the results module only, wherever the store is."""
    repo = _one_project(args)
    if not args.result:
        raise Refused(f'{args.action}: give the result, <workflow>/<key>')
    result = _result(args.result, repo)
    try:
        if args.action == 'show':
            return results.show(result, _category(repo, result))
        if args.action == 'diff':
            return results.diff(result, args.since)
    except results.ResultError as exc:
        raise Refused(str(exc)) from exc
    opener = shutil.which('xdg-open') or shutil.which('open')
    if opener and sys.stdout.isatty():
        subprocess.Popen(
            [opener, str(result.path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    return f'{result.path}\n'


def _missing(
    repos: Sequence[str], workflow: str | None, category: str | None, now: datetime
) -> str:
    """The periods each scheduled workflow that keeps a result has none for: a run that never
    happened, failed, or ended without saving anything. A period skipped, not yet run, or whose
    run found nothing to do isn't missing."""
    lines = []
    for name in repos:
        lines.append(name)
        found_any = False
        try:
            enabled = project.enabled_workflows(name)
        except project.ConfigError as exc:
            raise Refused(str(exc)) from exc
        for each in enabled:
            if workflow and each != workflow:
                continue
            try:
                skill = skills.resolve(each, project.skill_paths(name))
                if skill is None or skill.workflow is None or not skill.workflow.produces:
                    continue
                if category is not None and project.category(name, each) != category:
                    continue
                _, slots, _ = ledger.history(name, each, skill.workflow, now)
                kept = results.listing(name, each)
            except (
                project.ConfigError, skills.SkillError, schedules.ScheduleError,
                results.ResultError, ledger.LedgerError,
            ) as exc:  # fmt: skip
                raise Refused(str(exc)) from exc
            for slot in slots:
                if slot.state in (ledger.SKIPPED, ledger.DUE, ledger.BLOCKED):
                    continue
                if results.covered(kept, slot.key) or _found_nothing(name, slot):
                    continue
                found_any = True
                lines.append(f'  {each}/{slot.key}: no result ({slot.state})')
        if not found_any:
            lines.append('  nothing missing')
    return '\n'.join(lines) + '\n'


def _found_nothing(name: str, slot: ledger.Slot) -> bool:
    """Whether the period's run ended `nothing_to_do`: it had no result to keep."""
    if slot.state != ledger.DONE or not slot.detail:
        return False
    try:
        record = json.loads((paths.runs(name) / slot.detail / 'run.json').read_text('utf-8'))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(record, dict) and record.get('outcome') == 'nothing_to_do'


def _results_get(args: argparse.Namespace) -> str:
    """The artifacts of one schema from a result, or from every result of a workflow within a
    period, as a JSON list: what a workflow reads from another (docs/workflows.md §7.3)."""
    repo = _one_project(args)
    if not args.result or bool(args.schema) == bool(args.file):
        raise Refused(
            'get: give the result (<workflow>/<key>, or <workflow> with --latest or '
            '--within) and one of --schema or --file'
        )
    workflow, _, key = args.result.partition('/')
    if args.file:
        if not key:
            raise Refused('get --file: give the result as <workflow>/<key>')
        try:
            return results.file(results.load(repo, workflow, key), args.file)
        except results.ResultError as exc:
            raise Refused(str(exc)) from exc
    chosen = sum(bool(x) for x in (key, args.latest, args.within))
    if chosen != 1:
        raise Refused('get: give exactly one of <workflow>/<key>, --latest or --within')
    try:
        if key:
            found = [results.load(repo, workflow, key)]
        elif args.latest:
            found = [results.latest(repo, workflow)]
        else:
            found = results.listing(repo, workflow, within=args.within)
            if not found:
                raise results.ResultError(f'no {workflow} results within {args.within} for {repo}')
        artifacts = [a for result in found for a in results.artifacts(result, args.schema)]
    except (results.ResultError, schedules.ScheduleError) as exc:
        raise Refused(str(exc)) from exc
    names = ', '.join(f'{r.workflow}/{r.key}' for r in found)
    print(f'{len(artifacts)} {args.schema} from {names}', file=sys.stderr)
    return json.dumps(artifacts, indent=2, ensure_ascii=False) + '\n'


def _checkout_repo(given: str | None) -> str | None:
    """The project named, or else the project of the checkout in the current directory."""
    if given:
        return given
    if not (Path.cwd() / '.git').exists():
        return None
    try:
        return project.named(Path.cwd())
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc


def _period_now(skill: skills.Skill | None) -> str | None:
    """The period a run started now is for, from its skill's default schedule. `mason run`
    passes the project's (MASON_PERIOD); this is for a run started any other way."""
    if skill is None or skill.workflow is None:
        return None
    schedule = schedules.parse(skill.workflow.schedule)
    if schedule.interval is None:
        return None
    return schedules.current_key(schedule.interval, skill.workflow.kind, datetime.now())


def _run_workflow(run_dir: Path) -> tuple[str, tuple[str, ...]]:
    """(the run's project, by name; what its workflow's result holds) from its record."""
    try:
        record = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
        name = record.get('mason_project') or record['project']
        workflow = record['produced_by']['skill']
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise Refused(f'{run_dir}: no readable run record: give the run directory') from exc
    try:
        skill = skills.resolve(workflow, project.skill_paths(name))
    except (skills.SkillError, project.ConfigError):
        skill = None
    produces = skill.workflow.produces if skill and skill.workflow else ()
    return name, produces


def _keep(args: argparse.Namespace) -> str:
    name, produces = _run_workflow(args.run)
    return _kept(args.run, name, produces, args.publish)


def _kept(run_dir: Path, name: str, produces: Sequence[str], publish: bool) -> str:
    """Save what the run left, and publish each result saved now: unattended at once,
    interactive only once confirmed (`--publish`). A publish that fails doesn't fail the keep:
    the result is kept, and the failure is listed in `mason inbox`."""
    try:
        saved = keep.keep(run_dir, produces)
    except keep.KeepError as exc:
        raise Refused(str(exc)) from exc
    unattended = os.environ.get('MASON_UNATTENDED') == '1'
    lines = []
    for result in saved:
        lines.append(f'saved {result.workflow}/{result.key}: {result.path}')
        address = f'{result.workflow}/{result.key}'
        if unattended or publish:
            lines += _publish_to(name, result, when=targets.ON_SAVE, stop=False)
        elif now := targets.on_save(dict(_publish_setting(name, result.workflow))):
            to = ''.join(f" --to '{target}'" for target in now)
            lines.append(
                f'not published: once the person confirms, `mason publish {address} '
                f'--project {name}{to}`'
            )
        else:
            lines += _publish_to(name, result, when=targets.ON_SAVE, stop=False)  # says when
    return '\n'.join(lines) + ('\n' if lines else '')


def _run_end(args: argparse.Namespace) -> str:
    output = ''
    if args.outcome == 'done':
        name, produces = _run_workflow(args.run)
        output = _kept(args.run, name, produces, args.publish)
        try:
            left = keep.kept(args.run)
        except keep.KeepError as exc:
            raise Refused(str(exc)) from exc
        if produces and not left:
            raise Refused(
                f'this workflow keeps a result ({", ".join(produces)}), and the run left none: '
                f'write {args.run / keep.MANIFEST} (`mason schema result`), or end it '
                'nothing_to_do or failed'
            )
    try:
        record = run.end(args.run, args.outcome)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    period = f' for {record["period"]}' if record.get('period') else ''
    return output + f'{record["id"]}{period}: {record["outcome"]}\n'


def _repos(given: Sequence[str]) -> list[str]:
    added = projects.added()
    for repo in given:
        if repo not in added:
            raise Refused(f'--project: {repo} is not added: `mason project add`')
    return list(given) or added


def _rows(args: argparse.Namespace) -> list[ledger.Row]:
    try:
        return ledger.overview(_repos(args.repo))
    except (project.ConfigError, ledger.LedgerError, schedules.ScheduleError) as exc:
        raise Refused(str(exc)) from exc


def _status(args: argparse.Namespace) -> str:
    return ledger.render_status(_rows(args))


def _due(args: argparse.Namespace) -> str:
    rows = _rows(args)
    text = ledger.render_open(rows, (ledger.DUE, ledger.OVERDUE, ledger.FAILED, ledger.BLOCKED))
    if args.within:
        try:
            until = datetime.now() + schedules.duration(args.within)
        except schedules.ScheduleError as exc:
            raise Refused(f'--within: {exc}') from exc
        for row in rows:
            if row.following and row.following.due <= until:
                text += (
                    f'{row.repo}  {row.workflow}  {row.following.key}  upcoming, due '
                    f'{row.following.due:%Y-%m-%d %H:%M}\n'
                )
    return text or 'Nothing is due.\n'


def _overdue(args: argparse.Namespace) -> str:
    text = ledger.render_open(_rows(args), (ledger.OVERDUE, ledger.FAILED))
    if text:
        raise Answer(text.rstrip('\n'))
    return 'Nothing is overdue.\n'


def _run_due(args: argparse.Namespace) -> str:
    try:
        todo, notes = rundue.plan(_repos(args.repo), record=not args.dry_run)
    except (project.ConfigError, ledger.LedgerError, schedules.ScheduleError) as exc:
        raise Refused(str(exc)) from exc
    names = _repos(args.repo)
    if args.dry_run or not todo:
        if not args.dry_run:
            rundue.record_waiting([], [])  # nothing is due, so nothing waits on signing in
        return rundue.describe(todo, notes) + _publish_due(names, datetime.now(), args.dry_run)
    if problems := rundue.sign_in_problems(args.claude):
        # A heartbeat just after login, with the keyring still locked, or after the agent's
        # sign-in expired: start nothing, so the periods stay due rather than failing.
        rundue.record_waiting(problems, [t.repo for t in todo])
        waiting = [f'waiting on authentication: {p}' for p in problems]
        due = [f'not started: {t.repo} {t.workflow} {t.period}' for t in todo]
        return '\n'.join([*waiting, *due, *(f'not run: {n}' for n in notes)]) + '\n'
    rundue.record_waiting([], [])

    def start(item: rundue.Planned) -> int:
        return main(
            ['run', item.workflow, '--project', item.repo, '--unattended', '--period', item.period,
             '--trigger', args.trigger, '--claude', args.claude]
        )  # fmt: skip

    lines = rundue.run_all(todo, start)
    lines = [*lines, *(f'not run: {n}' for n in notes)]
    return '\n'.join(lines) + '\n' + _publish_due(names, datetime.now(), False)


def _publish_due(names: Sequence[str], now: datetime, dry_run: bool) -> str:
    """Publish the copies a target's schedule says are due (docs/workflows.md §8.2), after the
    workflows have run, so a result is published once its period's last run has saved it. A copy
    that fails is reported, and the rest still go."""
    lines = []
    for name in names:
        try:
            workflows = project.enabled_workflows(name)
            due = [
                (result, target)
                for workflow in workflows
                for result, target in results.due(
                    name, workflow, dict(_publish_setting(name, workflow)), now
                )
            ]
        except (project.ConfigError, results.ResultError, Refused) as exc:
            lines.append(f'{name}: not published: {exc}')
            continue
        for result, target in due:
            address = f'{name} {result.workflow}/{result.key} to {target}'
            if dry_run:
                lines.append(f'would publish {address}')
                continue
            try:
                lines += [f'published {address}: {w}' for w in _publish_to(name, result, [target])]
            except Refused as exc:
                lines.append(f'not published {address}: {exc}')
    return ''.join(f'{line}\n' for line in lines)


def _history(args: argparse.Namespace) -> str:
    try:
        skill = skills.resolve(args.workflow, project.skill_paths(args.repo))
        if skill is None or skill.workflow is None:
            raise Refused(f'{args.workflow} is not an installed workflow')
        planned, slots, following = ledger.history(
            args.repo, args.workflow, skill.workflow, datetime.now(), args.count
        )
    except (
        project.ConfigError, skills.SkillError, schedules.ScheduleError, ledger.LedgerError
    ) as exc:  # fmt: skip
        raise Refused(str(exc)) from exc
    header = f'{args.repo}: {planned.schedule} ({planned.source})\n'
    return header + ledger.render_history(args.workflow, slots, following)


def _skip(args: argparse.Namespace) -> str:
    try:
        return ledger.skip(args.repo, args.workflow, args.period, args.reason)
    except ledger.LedgerError as exc:
        raise Refused(str(exc)) from exc


def _schedule(args: argparse.Namespace) -> str:
    if args.action == 'set':
        try:
            path = project.set_schedule(
                args.repo, args.workflow, args.schedule, datetime.now().date()
            )
        except (project.ConfigError, schedules.ScheduleError, ValueError) as exc:
            raise Refused(str(exc)) from exc
        return f'{args.repo} {args.workflow}: {schedules.parse(args.schedule)}, in {path}\n'
    if args.action == 'install':
        return _install_heartbeat(args)
    return _status(args)


def _install_heartbeat(args: argparse.Namespace) -> str:
    if not 1 <= args.every <= 60:
        raise Refused('--every: between 1 and 60 minutes')
    mason = shutil.which('mason') or 'mason'
    log = paths.state_home() / 'run-due.log'
    if args.cron:
        return rundue.cron_line(mason, args.every, str(log)) + '\n'
    units = rundue.systemd_units(mason, args.every)
    if not args.systemd:
        return (
            'Either a systemd user timer (`mason schedule install --systemd` writes it):\n\n'
            + ''.join(f'# {name}\n{text}\n' for name, text in units.items())
            + 'or a crontab line (`crontab -e`):\n\n'
            + rundue.cron_line(mason, args.every, str(log))
            + '\n'
        )
    folder = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'systemd' / 'user'
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in units.items():
        (folder / name).write_text(text, encoding='utf-8')
    return (
        f'Wrote {", ".join(str(folder / n) for n in units)}. Start it with:\n'
        f'  systemctl --user daemon-reload && systemctl --user enable --now {rundue.UNIT}.timer\n'
    )


def _lock(args: argparse.Namespace) -> str:
    try:
        project.load(args.project)
    except project.ConfigError as exc:
        raise Refused(str(exc)) from exc
    where = lock.path(paths.project_state(_project_of(args.project)), args.workflow)
    if args.action == 'release':
        lock.release(where)
        return f'released {where}\n'
    taken, message = lock.acquire(where)
    if not taken:
        raise Refused(message)
    return message + '\n'


COMMANDS = {
    'config': _config,
    'version': _version,
    'doctor': _doctor,
    'lock': _lock,
    'project': _project,
    'pack': _pack,
    'inbox': _inbox,
    'defer': _defer,
    'kv': _kv,
    'approve': _approve,
    'dismiss': _dismiss,
    'findings': _findings,
    'save-result': _save_result,
    'publish': _publish,
    'migrate': _migrate,
    'results': _results,
    'run-end': _run_end,
    'keep': _keep,
    'status': _status,
    'due': _due,
    'overdue': _overdue,
    'history': _history,
    'run-due': _run_due,
    'skip': _skip,
    'schedule': _schedule,
    'run': _run,
    'skills': _skills,
    'validate': _validate,
    'render-change': _render_change,
    'open-findings': _open_findings,
    'render-review': _render_review,
    'run-start': _run_start,
    'schema': _schema,
    'source': _source,
    'extract': _extract,
    'pr': _pr,
}
