"""`sentry-outcomes/2`: whether the fixes `sentry-fixes` shipped made their errors stop.

The facts the Sentry retrospective judges, collected by a script:

- each fix PR: merged (and edited first), closed or still open, its CI results, what people said,
  its **class** of error (the first part of its finding's fingerprint, as the triage writes it),
  and its **signal**: for every Sentry issue the fix was meant to quiet, the issue's last event,
  and whether that came after the fix was merged and deployed;
- the same, counted by class: the evidence for whether fixes of one class can ever be trusted
  more than one approval at a time (docs/workflows.md §1);
- each triage issue the workflow opened, and whether it is still open;
- how many issues are unresolved now, by environment.

A fix's signal is `met` when none of its issues has had an event since the merge (plus a grace
period for the deploy) and `quiet_after_days` have passed; `not_met` as soon as one has; and
`pending` until then. `build` is pure; `collect` fetches. See schemas/sentry-outcomes.md.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from artifacts import api
from artifacts.api import ENVELOPE_FIELDS, RUN_ID_PATTERN, Checker, check_envelope

from . import sentry

SCHEMA = 'sentry-outcomes/2'
SIGNALS = ('met', 'not_met', 'pending', 'not_applicable')
FIELDS = ('run', 'period', 'policy', 'prs', 'by_class', 'triage_issues', 'unresolved_now')
# The classes of error the triage names in a finding's fingerprint (`<class>/<area>/<slug>`),
# so fixes can be counted by class. A fix whose finding names none is `unclassified`.
CLASSES = (
    'n-plus-one',
    'slow-query',
    'missing-guard',
    'bad-input',
    'integration',
    'concurrency',
    'configuration',
    'data',
    'diagnostics',
    'other',
)
UNCLASSIFIED = 'unclassified'
COUNTS = ('fixes', 'merged', 'merged_unchanged', 'met', 'not_met', 'pending')
# The workflows whose pull requests are fixes: sentry-fixes, and sentry-errors before it.
FIX_WORKFLOWS = ('sentry-fixes', 'sentry-errors')


def validate(artifact: Any) -> list[str]:
    checker = Checker()
    if not checker.object(artifact, '$', ENVELOPE_FIELDS + FIELDS):
        return checker.errors
    check_envelope(checker, artifact, SCHEMA)
    checker.string(artifact.get('run'), '$.run', pattern=RUN_ID_PATTERN, pattern_hint='a run id')
    period = artifact.get('period')
    if checker.object(period, '$.period', ('since', 'until')):
        checker.timestamp(period.get('since'), '$.period.since')
        checker.timestamp(period.get('until'), '$.period.until')
    checker.object(
        artifact.get('policy'),
        '$.policy',
        ('quiet_after_days', 'deploy_grace_hours', 'stale_pr_after_days'),
    )

    def pr(value: Any, path: str) -> None:
        if checker.object(value, path, (*api.PR_FIELDS, 'alerts_closed', 'class', 'signal')):
            checker.choice(value.get('class'), f'{path}.class', (*CLASSES, UNCLASSIFIED))
            signal = value.get('signal')
            if checker.object(signal, f'{path}.signal', ('status', 'issues')):
                checker.choice(signal.get('status'), f'{path}.signal.status', SIGNALS)

    checker.array(artifact.get('prs'), '$.prs', pr)
    by_class = artifact.get('by_class')
    if not isinstance(by_class, dict):
        checker.error('$.by_class', 'must be an object of class: counts')
    else:
        for name, counts in by_class.items():
            where = f'$.by_class.{name}'
            checker.choice(name, where, (*CLASSES, UNCLASSIFIED))
            if checker.object(counts, where, COUNTS):
                for key in COUNTS:
                    checker.integer(counts.get(key), f'{where}.{key}', minimum=0)
    checker.array(
        artifact.get('triage_issues'),
        '$.triage_issues',
        lambda v, p: checker.object(v, p, ('number', 'url', 'state', 'created_at', 'findings')),
    )
    unresolved = artifact.get('unresolved_now')
    if not isinstance(unresolved, dict):
        checker.error('$.unresolved_now', 'must be an object of environment: count')
    else:
        for environment, count in unresolved.items():
            checker.integer(count, f'$.unresolved_now.{environment}', minimum=0)
    return checker.errors


def build(
    *,
    repo: str,
    run: dict[str, Any],
    since: datetime,
    until: datetime,
    policy: dict[str, Any],
    raw_prs: list[dict[str, Any]],
    last_events: dict[str, str | None],
    raw_triage: list[dict[str, Any]],
    unresolved_now: dict[str, int],
) -> dict[str, Any]:
    """`last_events` maps each Sentry short id to its last event's time (None if unknown). Pure."""
    prs = []
    for raw in raw_prs:
        record = api.pr_record(raw, until, policy)
        record.pop('workflow', None)  # sentry-outcomes/2 has none: the class says more
        record['alerts_closed'] = []  # in sentry-outcomes/2's shape: a fix closes no alerts
        if not api.in_period(record, since):
            continue
        prs.append(
            {
                **record,
                'class': fix_class(raw),
                'signal': signal(record, _refs(raw), last_events, until, policy),
            }
        )
    return {
        'schema': SCHEMA,
        'project': repo,
        'produced_by': {
            'skill': 'sentry-retrospective',
            'automation_sha': run['produced_by']['automation_sha'],
        },
        'run': run['id'],
        'period': {'since': _stamp(since), 'until': _stamp(until)},
        'policy': policy,
        'prs': sorted(prs, key=lambda p: p['number']),
        'by_class': by_class(prs),
        'triage_issues': [_triage(issue) for issue in raw_triage],
        'unresolved_now': unresolved_now,
    }


def signal(
    pr: dict[str, Any],
    refs: list[str],
    last_events: dict[str, str | None],
    until: datetime,
    policy: dict[str, Any],
) -> dict[str, Any]:
    if pr['state'] != 'merged':
        return {'status': 'not_applicable', 'issues': [_issue(r, last_events, None) for r in refs]}
    fixed_at = _parse(pr['decided_at']) + timedelta(hours=policy['deploy_grace_hours'])
    issues = [_issue(r, last_events, fixed_at) for r in refs]
    if any(i['after_fix'] for i in issues):
        status = 'not_met'
    elif until - _parse(pr['decided_at']) >= timedelta(days=policy['quiet_after_days']):
        status = 'met'
    else:
        status = 'pending'
    return {'status': status, 'issues': issues}


def _issue(
    short_id: str, last_events: dict[str, str | None], fixed_at: datetime | None
) -> dict[str, Any]:
    last = last_events.get(short_id)
    return {
        'short_id': short_id,
        'last_event': last,
        'after_fix': bool(fixed_at and last and _parse(last) > fixed_at),
    }


def fix_class(raw: dict[str, Any]) -> str:
    """The class of error a fix PR is for: the first part of the fingerprint of the finding its
    change fixes, when that is one the triage names."""
    changes = api.artifacts_in(raw, 'change/2')
    found = api.artifacts_in(raw, 'finding/2')
    fixed = {i for change in changes for i in change.get('findings', [])}
    for item in found:
        name = item.get('fingerprint', '').split('/')[0]
        if item.get('id') in fixed and name in CLASSES:
            return name
    return UNCLASSIFIED


def by_class(prs: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """How the fixes of each class fared: merged, merged as opened, and their signals."""
    found: dict[str, dict[str, int]] = {}
    for pr in prs:
        counts = found.setdefault(pr['class'], dict.fromkeys(COUNTS, 0))
        counts['fixes'] += 1
        if pr['state'] == 'merged':
            counts['merged'] += 1
            if not pr['edited']:
                counts['merged_unchanged'] += 1
        if (status := pr['signal']['status']) in COUNTS:
            counts[status] += 1
    return dict(sorted(found.items()))


def _refs(raw: dict[str, Any]) -> list[str]:
    """The Sentry issues the PR's change said it would quiet."""
    for change in api.artifacts_in(raw, 'change/2'):
        if change['success_signal']['kind'] == 'sentry.errors_quiet':
            return list(change['success_signal']['refs'])
    return []


def _triage(issue: dict[str, Any]) -> dict[str, Any]:
    found = api.artifacts_in(issue, 'finding/2')
    return {
        'number': issue['number'],
        'url': issue['url'],
        'state': issue['state'].lower(),
        'created_at': issue['createdAt'],
        'findings': sorted(f['fingerprint'] for f in found),
    }


def collect(
    repo: str,
    run: dict[str, Any],
    since: datetime,
    until: datetime,
    policy: dict[str, Any],
    settings: dict[str, Any],
    client: sentry.Client,
    store: str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    raw_prs = [pr for name in FIX_WORKFLOWS for pr in api.workflow_prs(repo, name, store, env)]
    last_events: dict[str, str | None] = {}
    for raw in raw_prs:
        for short_id in _refs(raw):
            if short_id in last_events:
                continue
            try:
                issue_id = client.by_short_id(short_id)
                seen = [
                    client.issue(issue_id, env)['last_seen'] for env in settings['environments']
                ]
                last_events[short_id] = max((s for s in seen if s), default=None)
            except (sentry.SentryError, KeyError):
                last_events[short_id] = None
    raw_triage = json.loads(
        api.gh(
            'issue',
            'list',
            '--repo',
            repo,
            '--label',
            'automation',
            '--state',
            'all',
            '--search',
            'in:title "Sentry triage"',
            '--limit',
            '200',
            '--json',
            'number,url,state,createdAt,body',
        )
    )
    raw_triage = api.attach_posts(
        store or repo, [i for i in raw_triage if _parse(i['createdAt']) >= since], env
    )
    period = f'{settings["period_days"]}d'
    unresolved = {env: len(client.unresolved(env, period)) for env in settings['environments']}
    return build(
        repo=repo,
        run=run,
        since=since,
        until=until,
        policy=policy,
        raw_prs=raw_prs,
        last_events=last_events,
        raw_triage=raw_triage,
        unresolved_now=unresolved,
    )


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _stamp(value: datetime) -> str:
    return f'{value.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}'
