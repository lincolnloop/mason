"""Fetch what `outcomes.build` needs: the I/O half of outcome collection.

GitHub is read through `gh`, so it uses whatever login `gh` has. The project's git history is
read with `git`. Package registries (PyPI, npm) are read anonymously with `urllib`; only package
names are sent. A registry or repository that can't be read gives that package an `error`, not a
failed collection.
"""

import json
import subprocess
from collections.abc import Mapping, Sequence
from typing import Any

from . import posts

PR_FIELDS = (
    'number,title,url,state,isDraft,createdAt,mergedAt,closedAt,headRefName,headRefOid,'
    'body,comments,reviews,statusCheckRollup'
)


class CollectError(Exception):
    pass


def gh(*args: str) -> str:
    result = subprocess.run(['gh', *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise CollectError(f'gh {" ".join(args[:2])} failed: {result.stderr.strip()}')
    return result.stdout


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
