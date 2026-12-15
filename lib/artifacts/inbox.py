"""What needs the developer, across every project they look after: `mason inbox`.

Nothing in the inbox is kept by hand. Each item is derived, every time, from GitHub (the open
PRs and issues mason's workflows opened, which carry the `automation` label), from this
machine's run records (failed unattended runs, and the actions a run left for a person with
`mason defer`), from the store (results whose publish failed), and from what a run would check
first (tokens, the installed skills). So dealing with an item where it lives clears it from the
inbox.
"""

import json
import os
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import approvals, credentials, paths, project, projects, results, rundue, runner, skills

# Most urgent first: something is broken, a PR can't merge, a person's decision is waiting, a
# PR is waiting for review, an issue has had no response.
BROKEN, BLOCKED, DECIDE, REVIEW, RESPOND = 'broken', 'blocked', 'decide', 'review', 'respond'
ORDER = (BROKEN, BLOCKED, DECIDE, REVIEW, RESPOND)
DEFERRED = 'deferred.json'
FAILING = ('FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'ACTION_REQUIRED', 'STARTUP_FAILURE')


class InboxError(Exception):
    pass


@dataclass
class Item:
    project: str
    kind: str
    text: str
    # Where it is dealt with: a URL, a log, or a command.
    where: str
    # A deferred action's id, for `mason approve` and `mason dismiss`.
    id: str = ''

    def line(self) -> str:
        mark = '!' if self.kind in (BROKEN, BLOCKED) else '-'
        handle = f'  [{self.id}]' if self.id else ''
        return f'  {mark} {self.text}{handle}\n      {self.where}'


# --- Deferred actions --------------------------------------------------------------------------


def defer(run_dir: Path, action: str, reason: str, command: str | None = None) -> str:
    """Record an action a run left for a person, in the run's directory."""
    if not (run_dir / 'run.json').is_file():
        raise InboxError(f'{run_dir} is not a run directory (no run.json): give the printed `dir`')
    for name, value in (('--action', action), ('--reason', reason)):
        if not value.strip():
            raise InboxError(f'{name} is empty')
    path = run_dir / DEFERRED
    items = _deferred(path)
    item = {'action': action.strip(), 'reason': reason.strip()}
    if command and command.strip():
        item['command'] = command.strip()
    items.append(item)
    path.write_text(json.dumps(items, indent=2) + '\n', encoding='utf-8')
    return f'Deferred for a person: {item["action"]}\n'


def _deferred(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise InboxError(f'{path}: is not valid JSON: {exc}') from exc
    if not isinstance(items, list) or not all(
        isinstance(i, dict)
        and isinstance(i.get('action'), str)
        and isinstance(i.get('reason'), str)
        for i in items
    ):
        raise InboxError(f'{path}: must be a list of {{"action", "reason"}} objects')
    return items


# Approving runs the recorded command only when it is one of these: an agent wrote it, partly
# from text it read, so anything else is shown for the developer to run themselves.
RUNNABLE = ('gh', 'mason')


def _find(repo: str, item_id: str, env: Mapping[str, str] | None) -> tuple[Path, list, int]:
    run_id, _, number = item_id.partition('#')
    if not number.isdigit() or not projects.RUN_NAME.match(run_id):
        raise InboxError(f'{item_id}: an id is <run>#<n>, as `mason inbox` shows it')
    path = paths.runs(repo, env) / run_id / DEFERRED
    items = _deferred(path)
    index = int(number) - 1
    if not 0 <= index < len(items):
        raise InboxError(f'{item_id}: no such deferred action for {repo}')
    if items[index].get('decided'):
        raise InboxError(f'{item_id}: already {items[index]["decided"]}')
    return path, items, index


def describe(repo: str, item_id: str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    _, items, index = _find(repo, item_id, env)
    return items[index]


def decide(
    repo: str,
    item_id: str,
    decision: str,
    note: str = '',
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> None:
    """Record what the developer decided about a deferred action, so the inbox clears it."""
    path, items, index = _find(repo, item_id, env)
    items[index] = {
        **items[index],
        'decided': decision,
        'decided_at': (now or datetime.now(UTC)).strftime('%Y-%m-%dT%H:%M:%SZ'),
        **({'note': note} if note else {}),
    }
    path.write_text(json.dumps(items, indent=2) + '\n', encoding='utf-8')


def runnable(command: str) -> list[str] | None:
    """The command as arguments, when approving may run it; None when a person must."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    return words if words and words[0] in RUNNABLE else None


# --- Run records -------------------------------------------------------------------------------


def latest_runs(repo: str, env: Mapping[str, str] | None = None) -> dict[str, Path]:
    """workflow -> its most recent run directory on this machine."""
    latest: dict[str, Path] = {}
    runs = paths.runs(repo, env)
    if runs.is_dir():
        for directory in sorted(runs.iterdir()):
            if match := projects.RUN_NAME.match(directory.name):
                latest[match.group(3)] = directory
    return latest


def latest_statuses(repo: str, env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """workflow -> the status record of its most recent unattended run (`runner.write_status`)."""
    latest: dict[str, dict[str, Any]] = {}
    logs = paths.logs(repo, env)
    if logs.is_dir():
        for path in sorted(logs.glob('*.status.json')):
            if match := projects.RUN_NAME.match(path.name.removesuffix('.status.json')):
                try:
                    latest[match.group(3)] = json.loads(path.read_text(encoding='utf-8'))
                except json.JSONDecodeError:
                    latest[match.group(3)] = {'status': None, 'log': str(path)}
    return latest


# --- GitHub ------------------------------------------------------------------------------------

PR_FIELDS = (
    'number,title,url,isDraft,reviewDecision,mergeable,mergeStateStatus,statusCheckRollup,'
    'createdAt,updatedAt'
)


def _days(stamp: str, now: datetime) -> int:
    return max(0, (now - datetime.fromisoformat(stamp.replace('Z', '+00:00'))).days)


def _ago(days: int) -> str:
    return 'today' if days == 0 else f'{days} day{"" if days == 1 else "s"}'


def pr_items(
    repo: str, prs: Sequence[dict[str, Any]], now: datetime, stale_after_days: int = 14
) -> list[Item]:
    items = []
    for pr in prs:
        label = f'PR #{pr["number"]} {pr["title"]}'
        days = _ago(_days(pr['createdAt'], now))
        checks = pr.get('statusCheckRollup') or []
        failing = sorted(
            {
                c.get('name') or c.get('context') or '?'
                for c in checks
                if (c.get('conclusion') or c.get('state')) in FAILING
            }
        )
        if failing:
            items.append(
                Item(repo, BLOCKED, f'{label}: CI failing ({", ".join(failing)})', pr['url'])
            )
        elif pr.get('mergeable') == 'CONFLICTING':
            items.append(Item(repo, BLOCKED, f'{label}: conflicts with its base', pr['url']))
        elif (idle := _days(pr.get('updatedAt') or pr['createdAt'], now)) > stale_after_days:
            # Nobody has touched it: a decision is due, to review it or replace it with a
            # fresh one. mason never adds to an open PR, so it only says so.
            items.append(
                Item(repo, DECIDE, f'{label}: stale, no activity in {_ago(idle)}', pr['url'])
            )
        elif pr.get('reviewDecision') == 'CHANGES_REQUESTED':
            items.append(Item(repo, REVIEW, f'{label}: changes requested, open {days}', pr['url']))
        elif pr.get('isDraft'):
            items.append(Item(repo, REVIEW, f'{label}: draft, unverified, open {days}', pr['url']))
        else:
            behind = ', behind its base' if pr.get('mergeStateStatus') == 'BEHIND' else ''
            items.append(
                Item(repo, REVIEW, f'{label}: waiting for review, open {days}{behind}', pr['url'])
            )
    return items


def issue_items(repo: str, issues: Sequence[dict[str, Any]], now: datetime) -> list[Item]:
    return [
        Item(
            repo,
            RESPOND,
            f'issue #{i["number"]} {i["title"]}: no response in {_ago(_days(i["createdAt"], now))}',
            i['url'],
        )
        for i in issues
        if not i.get('comments')
    ]


def github_items(
    repo: str, run_gh: projects.Gh, now: datetime, remote: str | None = None
) -> list[Item]:
    """The project's open agent PRs and issues on GitHub, in its repository (`remote`; by
    default the project's own name)."""
    found = []
    for kind, fields in (('pr', PR_FIELDS), ('issue', 'number,title,url,comments,createdAt')):
        status, out, err = run_gh(
            [
                kind,
                'list',
                '--repo',
                remote or repo,
                '--label',
                projects.LABEL,
                '--state',
                'open',
                '--limit',
                '100',
                '--json',
                fields,
            ]
        )
        if status != 0:
            problem = (err or out).strip().splitlines()[0] if (err or out).strip() else status
            return [
                Item(
                    repo, BROKEN, f"couldn't read {kind}s from GitHub: {problem}", 'gh auth status'
                )
            ]
        data = json.loads(out or '[]')
        if kind == 'pr':
            stale = project.value(repo, 'limits', 'stale_after_days') or 14
            found += pr_items(repo, data, now, stale)
        else:
            found += issue_items(repo, data, now)
    return found


# --- Everything for one project ------------------------------------------------------------------


def token_file(env: Mapping[str, str] | None = None) -> set[str]:
    """The names set in ~/.config/mason/env, where a developer keeps the workflows' tokens
    (README, "Tokens"). Values are never read into the inbox."""
    path = paths.config_home(env) / 'env'
    if not path.is_file():
        return set()
    names = set()
    for line in path.read_text(encoding='utf-8').splitlines():
        name, sep, value = line.removeprefix('export ').partition('=')
        if sep and value.strip() and not name.lstrip().startswith('#'):
            names.add(name.strip())
    return names


def local_items(repo: str, workflows: Sequence[str], env: Mapping[str, str]) -> list[Item]:
    found = []
    kept = token_file(env)
    problems: dict[str, list[str]] = {}
    declared = skills.workflows(env)
    enabled: dict[str, skills.Workflow] = {}
    try:
        mapping = project.skill_paths(repo, env)
        granted = project.grants(repo, env)
    except project.ConfigError:
        mapping, granted = {}, {}  # collect() reports an invalid settings file
    for name in workflows:
        if name not in declared and name not in mapping:
            found.append(
                Item(repo, BROKEN, f'{name} is enabled but not installed', 'mason skills list')
            )
            continue
        try:
            skill = skills.check_resolved(name, mapping, env)
        except skills.SkillError as exc:
            problems.setdefault(str(exc).split(': ', 1)[-1], []).append(name)
            continue
        spec = skill.workflow if skill and skill.workflow else declared[name]
        enabled[name] = spec
        if missing_tools := runner.ungranted(name, spec, mapping, granted):
            found.append(
                Item(
                    repo,
                    BROKEN,
                    f'{name}: unattended runs are refused until you grant its mapped skill '
                    f'{", ".join(missing_tools)}',
                    f'[grants] in {paths.settings(repo, env)}',
                )
            )
        missing = [t for t in spec.env if not env.get(t) and t not in kept]
        if missing:
            found.append(
                Item(repo, BROKEN, f'{name} needs {", ".join(missing)}', '~/.config/mason/env')
            )
        found += finding_items(repo, name, spec, env)
    found += person_items(repo, enabled, env)
    for problem, names in problems.items():
        if len(names) == 1:
            text = f'the {names[0]} skill: {problem}'
        else:
            text = f'{len(names)} skills ({", ".join(names)}): {problem}'
        found.append(
            Item(repo, BROKEN, text, 'mason doctor; mason skills install <org>/mason@<tag>')
        )
    for name, record in sorted(latest_statuses(repo, env).items()):
        if name in workflows and record.get('status') != 0:
            found.append(
                Item(
                    repo,
                    BROKEN,
                    f'{name} failed at {record.get("finished_at", "?")} '
                    f'(status {record.get("status")})',
                    str(record.get('log', '')),
                )
            )
    for name, directory in sorted(latest_runs(repo, env).items()):
        if name not in workflows:
            continue
        try:
            deferred = _deferred(directory / DEFERRED)
        except InboxError as exc:
            found.append(Item(repo, BROKEN, f'{name}: unreadable deferred actions', str(exc)))
            continue
        for number, d in enumerate(deferred, start=1):
            if d.get('decided'):
                continue
            found.append(
                Item(
                    repo,
                    DECIDE,
                    f'{d["action"]} ({name}, run {directory.name}): {d["reason"]}',
                    d.get('command') or str(directory),
                    f'{directory.name}#{number}',
                )
            )
    return found


def finding_items(
    repo: str, name: str, spec: skills.Workflow, env: Mapping[str, str]
) -> list[Item]:
    """Findings a change workflow acts on only once you approve each (approvals.py)."""
    if not spec.acts_on:
        return []
    try:
        waiting = approvals.waiting(repo, name, spec, env)
    except (approvals.ApprovalError, results.ResultError) as exc:
        return [Item(repo, BROKEN, f"{name}: can't read the findings it acts on", str(exc))]
    found = []
    for c in waiting:
        f = c.finding
        impact = f.get('impact')
        seen = (
            f', {impact.get("users", "?")} users in {impact["period_days"]} days' if impact else ''
        )
        found.append(
            Item(
                repo,
                DECIDE,
                f'{name} acts on it once approved: {f["title"]} ({f["severity"]}{seen})',
                f'mason approve {c.ref} --project {repo}, or mason dismiss … --reason',
                c.ref,
            )
        )
    return found


def person_items(
    repo: str, enabled: Mapping[str, skills.Workflow], env: Mapping[str, str]
) -> list[Item]:
    """Critical findings no workflow acts on, such as an error that needs analysis or a blocked
    upgrade, until a person deals with them and says so (`mason dismiss`)."""
    try:
        found = approvals.unattended(repo, enabled, env)
    except (approvals.ApprovalError, results.ResultError) as exc:
        return [Item(repo, BROKEN, "can't read the findings that need a person", str(exc))]
    return [
        Item(
            repo,
            DECIDE,
            f'{c.result.workflow} found it, critical, and no workflow acts on it: '
            f'{c.finding["title"]} ({c.finding["kind"].replace("_", " ")})',
            f'mason dismiss {c.ref} --project {repo} --reason <what was done>, once dealt with',
            c.ref,
        )
        for c in found
    ]


def waiting_items(repo: str, env: Mapping[str, str]) -> list[Item]:
    """The project's scheduled runs, if the last `mason run-due` started none of them because
    `gh` or the agent wasn't signed in."""
    found = rundue.waiting(env)
    if not found or repo not in found.get('projects', []):
        return []
    problems = '; '.join(str(p) for p in found.get('problems', []))
    return [
        Item(
            repo,
            BLOCKED,
            f'scheduled runs are waiting on authentication (since {found.get("at")}): {problems}',
            'sign in, then `mason run-due` (or wait for the next start)',
        )
    ]


def publish_items(repo: str, env: Mapping[str, str]) -> list[Item]:
    """Results kept but not published where their settings say, because the publish failed:
    each stays listed until a publish to the same target succeeds."""
    try:
        kept = results.listing(repo, env=env)
    except results.ResultError as exc:
        return [Item(repo, BROKEN, "couldn't read the store", str(exc))]
    found = []
    for result in kept:
        address = f'{result.workflow}/{result.key}'
        try:
            failed_publishes = results.failures(result)
        except results.ResultError as exc:
            found.append(
                Item(repo, BROKEN, f"{address}: can't read its failed publishes", str(exc))
            )
            continue
        for failed in failed_publishes:
            target = failed['target']
            found.append(
                Item(
                    repo,
                    BROKEN,
                    f'{address} is kept but not published to {target} ({failed["at"]}): '
                    f'{failed["error"]}',
                    f'mason publish {address} --project {repo} --to {shlex.quote(target)}',
                )
            )
    return found


def schedule_items(repo: str, env: Mapping[str, str]) -> list[Item]:
    """Periods missed (overdue) and consolidations waiting on their inputs, from the ledger.
    Failed runs are listed already, from how they ended."""
    from . import ledger

    found = []
    try:
        rows = ledger.overview([repo], env)
    except (project.ConfigError, ledger.LedgerError) as exc:
        return [Item(repo, BROKEN, "couldn't read the schedules", str(exc))]
    for row in rows:
        for s in row.open:
            if s.state == ledger.OVERDUE:
                text = f'{row.workflow} {s.key} is overdue (due {s.due:%Y-%m-%d %H:%M})'
                where = f'mason run {row.workflow} --project {repo} --period {s.key}, or mason skip'
                found.append(Item(repo, BROKEN, text, where))
            elif s.state == ledger.BLOCKED:
                found.append(
                    Item(
                        repo,
                        BLOCKED,
                        f'{row.workflow} {s.key}: {s.detail}',
                        f'mason history {repo} {row.workflow}',
                    )
                )
    return found


def collect(
    repos: Sequence[str] | None = None,
    run_gh: projects.Gh = projects.gh,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> list[Item]:
    """Every item for the given projects (default: every active project), most urgent first."""
    env = os.environ if env is None else env
    now = now or datetime.now(UTC)
    found: list[Item] = []
    for repo in repos if repos is not None else projects.added(env):
        try:
            if project.archived(repo, env):
                continue
            workflows = project.enabled_workflows(repo, env)
            remote = project.repo_of(repo, env)
        except project.ConfigError as exc:
            found.append(Item(repo, BROKEN, 'settings file is invalid', str(exc)))
            continue
        found += local_items(repo, workflows, env)
        found += waiting_items(repo, env)
        found += publish_items(repo, env)
        found += schedule_items(repo, env)
        if run_gh is projects.gh:
            try:
                as_project = credentials.environment(repo, base=env, env=env)
            except credentials.CredentialError as exc:
                found.append(Item(repo, BROKEN, "can't use its credentials", str(exc)))
                continue

            def project_gh(args, as_project=as_project):
                return projects.gh(args, env=as_project)

            found += github_items(repo, project_gh, now, remote)
        else:
            found += github_items(repo, run_gh, now, remote)
    return sorted(found, key=lambda i: (ORDER.index(i.kind), i.project))


def render(items: Sequence[Item]) -> str:
    if not items:
        return 'Nothing needs you.\n'
    lines = []
    for repo in dict.fromkeys(i.project for i in items):
        lines.append(repo)
        lines += [i.line() for i in items if i.project == repo]
    counts = {k: sum(1 for i in items if i.kind == k) for k in ORDER}
    lines += ['', ', '.join(f'{n} {k}' for k, n in counts.items() if n)]
    return '\n'.join(lines) + '\n'


def to_json(items: Sequence[Item]) -> str:
    return json.dumps([asdict(i) for i in items], indent=2) + '\n'
