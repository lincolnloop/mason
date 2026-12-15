"""A pull request's record, as every retrospective's outcomes hold it: its state and dates, its
CI, the run that opened it, whether anyone changed it, what it closed and what people said.

`pr_record` is pure: it takes what `gh pr list` returned, with what mason put in the PR attached
(`posts.attach`).
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from . import posts

PR_STATES = ('open', 'merged', 'closed')


# Check conclusions (CheckRun) and states (StatusContext), as gh reports them.
PASSED = {'SUCCESS', 'NEUTRAL', 'SKIPPED'}


FAILED = {'FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'ACTION_REQUIRED', 'STARTUP_FAILURE'}


COMMENT_LIMIT = 2000


# The fields of one PR's record, shared with the other workflows' outcomes.
PR_FIELDS = (
    'number',
    'url',
    'title',
    'state',
    'draft',
    'created_at',
    'decided_at',
    'days_open',
    'stale',
    'run',
    'edited',
    'ci',
    'alerts_closed',
    'findings',
    'comments',
)


def pr_record(raw: dict[str, Any], until: datetime, policy: dict[str, Any]) -> dict[str, Any]:
    artifacts = posts.of(raw)
    change = next((a for a in artifacts if a.get('schema') == 'change/1'), None)
    run = next((a for a in artifacts if a.get('schema') == 'run/1'), None)
    findings = [a for a in artifacts if a.get('schema') == 'finding/1']
    in_pr = set(change['findings']) if change else set()
    state = raw['state'].lower()
    created = parse(raw['createdAt'])
    decided = raw.get('mergedAt') or raw.get('closedAt')
    end = parse(decided) if decided and state != 'open' else until
    days_open = round((end - created) / timedelta(days=1), 1)
    opened_at = change.get('head_sha') if change else None
    return {
        'number': raw['number'],
        **({'workflow': raw['workflow']} if raw.get('workflow') else {}),
        'url': raw['url'],
        'title': raw['title'],
        'state': state,
        'draft': bool(raw.get('isDraft')),
        'created_at': stamp(created),
        'decided_at': stamp(end) if state != 'open' else None,
        'days_open': days_open,
        'stale': state == 'open' and days_open > policy['stale_pr_after_days'],
        'run': (
            {k: run[k] for k in ('id', 'trigger', 'started_by', 'started_at')} if run else None
        ),
        # Someone pushed to the PR after it was opened (for a merged PR: before merging it).
        'edited': None if opened_at is None else raw.get('headRefOid') != opened_at,
        'ci': _ci(raw.get('statusCheckRollup') or []),
        'alerts_closed': (
            [a['number'] for a in change.get('alerts', {}).get('closed', [])] if change else []
        ),
        'findings': {
            'in_pr': sorted(in_pr),
            'left_out': sorted(f['id'] for f in findings if f['id'] not in in_pr),
        },
        'comments': _said(raw),
    }


def _said(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """What people said on the PR, as comments or reviews, oldest first. What mason posted, a
    run's record among it, is data (`stopped_runs`), not something a person said."""
    said = [
        {
            'kind': 'comment',
            'author': (comment.get('author') or {}).get('login') or 'unknown',
            'created_at': comment['createdAt'],
            'body': comment['body'][:COMMENT_LIMIT],
        }
        for comment in raw.get('comments') or []
        if not posts.is_masons(comment.get('body') or '')
    ]
    said += [
        {
            'kind': f'review: {(review.get("state") or "").lower() or "comment"}',
            'author': (review.get('author') or {}).get('login') or 'unknown',
            'created_at': review.get('submittedAt') or '',
            'body': (review.get('body') or '')[:COMMENT_LIMIT],
        }
        for review in raw.get('reviews') or []
        if review.get('body') or review.get('state') in ('APPROVED', 'CHANGES_REQUESTED')
    ]
    return sorted(said, key=lambda item: item['created_at'])


def in_period(pr: dict[str, Any], since: datetime) -> bool:
    if pr['state'] == 'open':
        return True
    return parse(pr['created_at']) >= since or parse(pr['decided_at']) >= since


def _ci(rollup: list[dict[str, Any]]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {'passed': [], 'failed': [], 'pending': []}
    for check in rollup:
        name = check.get('name') or check.get('context') or 'unnamed'
        outcome = (check.get('conclusion') or check.get('state') or '').upper()
        key = 'passed' if outcome in PASSED else 'failed' if outcome in FAILED else 'pending'
        result[key].append(name)
    return {key: sorted(names) for key, names in result.items()}


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def stamp(value: datetime) -> str:
    return f'{value.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}'
