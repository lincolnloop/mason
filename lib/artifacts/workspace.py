"""mason's own clone of a project: `mason run --project group/name` works in it, never in a checkout
a developer is using, and needs no checkout at all (docs/packaging.md §6).

The clone is made once and fetched before each run, over HTTPS as the project's group identity
(credentials.github_env), so it never depends on whichever login or SSH key the machine has. A
session can't fetch (runner.DENIED_TOOLS), so what a run needs from GitHub is fetched here first:
the main branch, and a pull request's head for a workflow that acts on one. Nothing in the clone
is reset: a workflow branches from the remote's main branch in a worktree of its own, so the
clone's working tree is never what a run changes.
"""

import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

from . import detect

Run = Callable[..., subprocess.CompletedProcess[str]]


class WorkspaceError(Exception):
    pass


def ensure_clone(
    repo: str,
    directory: Path,
    url: str,
    env: Mapping[str, str] | None = None,
    run: Run = subprocess.run,
) -> str:
    """Clone `repo` from `url` into `directory`, or fetch it if it is there already, with `env`
    (the project's identity). Returns what was done. A clone of another repository is refused."""
    if (directory / '.git').exists():
        found = detect.repo_name(directory)
        if found is not None and found.lower() != repo.lower():
            raise WorkspaceError(f'{directory} is a clone of {found}, not {repo}: move it away')
        _call(run, ['git', '-C', str(directory), 'remote', 'set-url', 'origin', url], env)
        _call(run, ['git', '-C', str(directory), 'fetch', '--prune', '--quiet', 'origin'], env)
        return f'fetched {repo} in {directory}'
    if directory.exists() and any(directory.iterdir()):
        raise WorkspaceError(f'{directory} exists and is not a clone of {repo}: move it away')
    directory.parent.mkdir(parents=True, exist_ok=True)
    _call(run, ['git', 'clone', '--quiet', url, str(directory)], env)
    return f'cloned {repo} into {directory}'


def fetch_checkout(
    directory: Path,
    url: str,
    env: Mapping[str, str] | None = None,
    run: Run = subprocess.run,
) -> str:
    """Fetch a developer's checkout's branches from `url` into its `origin/*` refs, as the
    project's identity: what a session would otherwise fetch itself. Its remotes, branches and
    working tree are left as they are."""
    _call(
        run,
        [
            'git', '-C', str(directory), 'fetch', '--prune', '--quiet', url,
            '+refs/heads/*:refs/remotes/origin/*',
        ],
        env,
    )  # fmt: skip
    return f'fetched {directory}'


def fetch_pr(
    directory: Path,
    url: str,
    number: int,
    env: Mapping[str, str] | None = None,
    run: Run = subprocess.run,
) -> str:
    """Fetch a pull request's head into the clone or checkout, as `refs/mason/pr/<number>`, so
    a session can read it with `git show` without reaching GitHub itself."""
    _call(
        run,
        [
            'git', '-C', str(directory), 'fetch', '--quiet', url,
            f'+refs/pull/{number}/head:{pr_ref(number)}',
        ],
        env,
    )  # fmt: skip
    return f'fetched pull request #{number} as {pr_ref(number)}'


def pr_ref(number: int) -> str:
    """Where a pull request's head is fetched to (`fetch_pr`)."""
    return f'refs/mason/pr/{number}'


def _call(run: Run, command: list[str], env: Mapping[str, str] | None) -> None:
    try:
        run(
            command, capture_output=True, text=True, check=True,
            env=dict(env) if env is not None else None,
        )  # fmt: skip
    except FileNotFoundError as exc:
        raise WorkspaceError(f'{command[0]} is not installed') from exc
    except subprocess.CalledProcessError as exc:
        raise WorkspaceError(f'{" ".join(command[:4])} failed: {exc.stderr.strip()}') from exc
