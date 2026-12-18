"""Configuration values worked out from the project's repository, so the file can leave them out.

Each function reads only what git tracks (plus the project's own `.env`), and returns nothing
rather than guessing when the repository doesn't say. A value that can't be detected has to be
set in the developer's settings for the project; `project.resolve` reports which.
"""

import re
import subprocess
from pathlib import Path

GITHUB_REMOTE = re.compile(
    r'^(?:git@github\.com:|ssh://git@github\.com/|https://github\.com/)'
    r'([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$'
)


def _git(project: Path, *args: str) -> str | None:
    result = subprocess.run(['git', '-C', str(project), *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def tracked_files(project: Path) -> list[str]:
    return (_git(project, 'ls-files') or '').splitlines()


def repo_name(project: Path) -> str | None:
    """`owner/repo` from the origin remote, if it is on GitHub: its URL as configured, not as an
    `insteadOf` rule rewrites it."""
    url = _git(project, 'config', '--get', 'remote.origin.url')
    match = GITHUB_REMOTE.match(url or '')
    return match.group(1) if match else None


def main_branch(project: Path) -> str | None:
    """The branch origin/HEAD points at (set by clone, or `git remote set-head origin --auto`)."""
    ref = _git(project, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    if ref and ref.startswith('origin/'):
        return ref.removeprefix('origin/')
    return None


def worktree_copy(project: Path) -> list[str]:
    """`.env`, if the project has one that git ignores: a fresh worktree won't have it."""
    if (project / '.env').is_file() and _git(project, 'check-ignore', '-q', '.env') is not None:
        return ['.env']
    return []


# Where a project keeps its own coding conventions, for people and agents alike.
CONVENTIONS_PATHS = ('docs/conventions.md', 'CONVENTIONS.md', 'docs/CONVENTIONS.md')


def conventions(files: list[str]) -> list[str]:
    """The project's conventions document, if it has one at a usual path."""
    tracked = set(files)
    return [path for path in CONVENTIONS_PATHS if path in tracked]


def ci_config(files: list[str]) -> str | None:
    """The CI configuration that runs on pull requests, if the repository has one."""
    for path in files:
        if path == '.circleci/config.yml' or (
            path.startswith('.github/workflows/') and path.endswith(('.yml', '.yaml'))
        ):
            return path
    return None
