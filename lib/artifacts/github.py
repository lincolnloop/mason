"""What a session may change on GitHub through mason, beyond publishing: `mason pr comment` and
`mason pr close`, on a pull request mason opened (it carries the `automation` label) in the
project's repository, and on no other. A session reads nothing from GitHub through mason: what a
workflow needs, its pack's commands fetch (docs/security.md).
"""

import json
from collections.abc import Callable
from typing import Any

LABEL = 'automation'

Gh = Callable[..., str]


class GitHubError(Exception):
    pass


def masons_pr(gh: Gh, repo: str, number: int) -> dict[str, Any]:
    """The pull request, when it is one mason opened in `repo` (it carries the `automation`
    label) and still open; refused (GitHubError) otherwise."""
    if number < 1:
        raise GitHubError(f'#{number} is not a pull request number')
    data = json.loads(
        gh('pr', 'view', str(number), '--repo', repo, '--json', 'number,state,labels,url') or '{}'
    )
    labels = {label.get('name') for label in data.get('labels') or []}
    if LABEL not in labels:
        raise GitHubError(
            f'#{number} in {repo} is not a pull request mason opened (it has no `{LABEL}` '
            'label): mason comments on and closes only its own'
        )
    if data.get('state') != 'OPEN':
        raise GitHubError(f'#{number} in {repo} is not open')
    return data
