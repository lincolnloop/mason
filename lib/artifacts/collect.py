"""Fetch what `outcomes.build` needs: the I/O half of outcome collection.

GitHub is read through `gh`, so it uses whatever login `gh` has. The project's git history is
read with `git`. Package registries (PyPI, npm) are read anonymously with `urllib`; only package
names are sent. A registry or repository that can't be read gives that package an `error`, not a
failed collection.
"""

import json
import re
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from . import deps, outcomes, paths, posts, pr_records

USER_AGENT = 'mason-retrospective'
PR_FIELDS = (
    'number,title,url,state,isDraft,createdAt,mergedAt,closedAt,headRefName,headRefOid,'
    'body,comments,reviews,statusCheckRollup'
)
ALERT_STATES = 'open,fixed,dismissed,auto_dismissed'
SOURCE_LABELS = ('source', 'repository', 'code', 'github', 'homepage')
# github.com/<these>/… is not a repository.
NOT_OWNERS = {'sponsors', 'orgs', 'users', 'marketplace', 'apps', 'topics', 'features'}

Fetch = Callable[[str], Any]
# A run's record, beside its run.json, when it stopped for an open PR (`render-stopped`).
STOPPED = 'stopped.json'


class CollectError(Exception):
    pass


def gh(*args: str) -> str:
    result = subprocess.run(['gh', *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise CollectError(f'gh {" ".join(args[:2])} failed: {result.stderr.strip()}')
    return result.stdout


# The workflows whose pull requests the dependency retrospective judges.
UPGRADE_WORKFLOWS = ('dependency-upgrades', 'dependency-major-upgrades')


def upgrade_prs(
    repo: str,
    workflow: str | Sequence[str] = 'dependency-upgrades',
    store: str | None = None,
    env: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Every PR the workflow (or any of the workflows) opened, in any state, with what mason put
    in it and in its comments (`posts.attach`), and the workflow that opened it (`workflow`).
    They carry the `automation` label, and are a workflow's by their branch or by the result
    they were published from."""
    workflows = (workflow,) if isinstance(workflow, str) else tuple(workflow)
    text = gh(
        'pr',
        'list',
        '--repo',
        repo,
        '--label',
        'automation',
        '--state',
        'all',
        '--limit',
        '1000',
        '--json',
        PR_FIELDS,
    )
    found = []
    for pr in json.loads(text):
        reference = posts.referenced(pr.get('body') or '')
        owner = next(
            (
                w
                for w in workflows
                if pr['headRefName'].startswith(f'{w}-') or (reference and reference[0] == w)
            ),
            None,
        )
        if owner is not None:
            pr['workflow'] = owner
            posts.attach(store or repo, [pr], env)
            posts.attach(store or repo, pr.get('comments') or [], env)
            found.append(pr)
    return found


def in_open_prs(
    repo: str, workflow: str, store: str | None = None, env: Mapping[str, str] | None = None
) -> set[str]:
    """The fingerprints of the findings the workflow's open pull requests address, read from
    the store: what is already in front of a reviewer."""
    found: set[str] = set()
    for pr in upgrade_prs(repo, workflow, store, env):
        if (pr.get('state') or '').upper() != 'OPEN':
            continue
        addressed = {i for change in posts.of(pr, 'change/1') for i in change.get('findings', [])}
        found |= {f['fingerprint'] for f in posts.of(pr, 'finding/1') if f.get('id') in addressed}
    return found


def hand_upgrades(
    repo: str, findings: list[dict[str, Any]], run_gh: Callable[..., str] | None = None
) -> dict[str, str]:
    """finding id -> URL of an open pull request someone made by hand (one without the
    `automation` label) that already moves the finding's package: it changes a file beside one
    of the finding's manifests, adding a line that names the package. So an upgrade run doesn't
    duplicate it by accident."""
    run_gh = run_gh or gh
    listed = json.loads(
        run_gh(
            'pr',
            'list',
            '--repo',
            repo,
            '--state',
            'open',
            '--limit',
            '200',
            '--json',
            'number,url,labels,files',
        )  # fmt: skip
        or '[]'
    )
    wanted = [f for f in findings if f.get('dependency')]
    found: dict[str, str] = {}
    for pr in listed:
        if any(label.get('name') == 'automation' for label in pr.get('labels') or []):
            continue
        changed = {f.get('path', '') for f in pr.get('files') or []}
        candidates = [f for f in wanted if _beside(changed, f['dependency'].get('manifests', []))]
        if not candidates:
            continue
        added = _added_lines(run_gh('pr', 'diff', str(pr['number']), '--repo', repo))
        for finding in candidates:
            dependency = finding['dependency']
            if finding['id'] not in found and _names(
                dependency['ecosystem'], dependency['package'], added
            ):
                found[finding['id']] = pr['url']
    return found


def _beside(changed: set[str], manifests: list[str]) -> bool:
    folders = {str(PurePosixPath(m).parent) for m in manifests}
    return any(str(PurePosixPath(path).parent) in folders for path in changed)


def _added_lines(diff: str) -> list[str]:
    return [
        line[1:]
        for line in diff.splitlines()
        if line.startswith('+') and not line.startswith('+++')
    ]


def _names(ecosystem: str, package: str, lines: list[str]) -> bool:
    if ecosystem == 'pip':
        # pip treats -, _ and . alike, in any case.
        pattern = re.sub(r'[-_.]+', '[-_.]+', re.escape(package).replace('\\-', '-'))
        found = re.compile(rf'(?<![A-Za-z0-9_.-]){pattern}(?![A-Za-z0-9_-])', re.IGNORECASE)
    else:
        name = re.escape(package)
        found = re.compile(rf'"(?:node_modules/)?{name}"|(?<![\w@/.-]){name}@')
    return any(found.search(line) for line in lines)


def stopped_runs(store: str, env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The records of the runs that stopped because a PR was still open, kept with each run
    on this machine (`render-stopped`)."""
    found = []
    for path in sorted(paths.runs(store, env).glob(f'*/{STOPPED}')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict) and record.get('outcome') == 'stopped_pr_open':
            found.append(record)
    return found


def open_findings(
    repo: str, store: str | None = None, env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """fingerprint -> URL, for every finding mason put in an open automation PR or issue,
    read from the store (`posts`). `store` is the project's name in mason, when it isn't its
    repository's.

    A workflow skips what is already in front of someone, so it doesn't report it twice.
    """
    found: dict[str, str] = {}
    for kind in ('pr', 'issue'):
        items = json.loads(
            gh(
                kind,
                'list',
                '--repo',
                repo,
                '--label',
                'automation',
                '--state',
                'open',
                '--limit',
                '500',
                '--json',
                'url,body',
            )
        )
        for item in posts.attach(store or repo, items, env):
            for finding in posts.of(item, 'finding/1'):
                found.setdefault(finding['fingerprint'], item['url'])
    return dict(sorted(found.items()))


def all_alerts(repo: str) -> list[dict[str, Any]]:
    text = gh(
        'api', f'repos/{repo}/dependabot/alerts?state={ALERT_STATES}&per_page=100', '--paginate'
    )
    alerts: list[dict[str, Any]] = []
    for page in deps.json_stream(text):
        alerts.extend(page if isinstance(page, list) else [page])
    return alerts


def reverts(project: Path, main_branch: str, since: str) -> list[dict[str, Any]]:
    """Commits on the main branch that revert an upgrade commit, since `since`."""
    result = subprocess.run(
        [
            'git',
            '-C',
            str(project),
            'log',
            f'origin/{main_branch}',
            f'--since={since}',
            '--format=%H%x09%cI%x09%s',
            '--grep=^Revert "Upgrade ',
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise CollectError(f'git log failed: {result.stderr.strip()}')
    found = []
    for line in result.stdout.splitlines():
        sha, date, subject = line.split('\t', 2)
        found.append(
            {
                'sha': sha,
                'date': date,
                'subject': subject,
                'package': outcomes.revert_package(subject),
            }
        )
    return found


def packages_to_check(
    alerts: list[dict[str, Any]], raw_prs: list[dict[str, Any]], until: datetime | None = None
) -> list[tuple[str, str, int]]:
    """(ecosystem, package, open alerts) for every package with an open alert, or a finding in an
    upgrade PR (an EOL line or major bump left out is exactly where abandonment shows). With
    `until`, as of then, like the rest of the outcomes: the alerts open at the period's end, and
    the PRs opened before it."""
    counts: dict[tuple[str, str], int] = {}
    for alert in alerts:
        if not (outcomes.open_at(alert, until) if until else alert.get('state') == 'open'):
            continue
        package = alert['dependency']['package']
        key = (package['ecosystem'], deps.normalise(package['ecosystem'], package['name']))
        counts[key] = counts.get(key, 0) + 1
    for raw in raw_prs:
        if until and raw.get('createdAt') and pr_records.parse(raw['createdAt']) >= until:
            continue
        for finding in posts.of(raw, 'finding/1'):
            dependency = finding.get('dependency')
            if dependency:
                counts.setdefault((dependency['ecosystem'], dependency['package']), 0)
    return sorted((eco, name, n) for (eco, name), n in counts.items() if eco in ('pip', 'npm'))


def package_health(ecosystem: str, name: str, open_alerts: int, fetch: Fetch) -> dict[str, Any]:
    record: dict[str, Any] = {
        'ecosystem': ecosystem,
        'package': name,
        'latest': None,
        'latest_released_at': None,
        'deprecated': None,
        'repository': None,
        'archived': None,
        'open_alerts': open_alerts,
        'error': None,
    }
    try:
        if ecosystem == 'pip':
            record |= _pypi(fetch(f'https://pypi.org/pypi/{urllib.parse.quote(name)}/json'))
        else:
            record |= _npm(
                fetch(f'https://registry.npmjs.org/{urllib.parse.quote(name, safe="@")}')
            )
    except Exception as exc:  # any registry failure: record it, don't stop the collection
        record['error'] = f'registry: {exc}'
        return record
    owner_repo = github_repo(record['repository'])
    if owner_repo:
        try:
            info = json.loads(gh('api', f'repos/{owner_repo}', '--jq', '{archived: .archived}'))
            record['archived'] = bool(info.get('archived'))
        except (CollectError, ValueError) as exc:
            record['error'] = f'repository: {exc}'
    return record


def _pypi(data: dict[str, Any]) -> dict[str, Any]:
    info = data['info']
    latest = info['version']
    files = data.get('releases', {}).get(latest) or []
    # Prefer the links a project labels as its source over its homepage, funding or docs.
    labelled = sorted(
        (info.get('project_urls') or {}).items(),
        key=lambda item: next(
            (i for i, word in enumerate(SOURCE_LABELS) if word in item[0].lower()),
            len(SOURCE_LABELS),
        ),
    )
    urls = [*(url for _, url in labelled), info.get('home_page') or '']
    inactive = any('Development Status :: 7 - Inactive' in c for c in info.get('classifiers') or [])
    return {
        'latest': latest,
        'latest_released_at': files[0]['upload_time_iso_8601'] if files else None,
        'deprecated': 'classified as Inactive on PyPI' if inactive else None,
        'repository': next((u for u in urls if github_repo(u)), None),
    }


def _npm(data: dict[str, Any]) -> dict[str, Any]:
    latest = data['dist-tags']['latest']
    repository = data.get('repository')
    url = repository.get('url') if isinstance(repository, dict) else repository
    return {
        'latest': latest,
        'latest_released_at': data.get('time', {}).get(latest),
        'deprecated': data.get('versions', {}).get(latest, {}).get('deprecated') or None,
        'repository': url,
    }


def github_repo(url: str | None) -> str | None:
    """'owner/repo' from a GitHub URL in any of the forms registries use, else None."""
    if not url or 'github.com' not in url:
        return None
    path = url.split('github.com', 1)[1].lstrip(':/')
    parts = [p for p in path.split('/') if p]
    if len(parts) < 2 or parts[0].lower() in NOT_OWNERS:
        return None
    return f'{parts[0]}/{parts[1].removesuffix(".git")}'


def fetch_json(url: str) -> Any:
    request = urllib.request.Request(
        url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)
