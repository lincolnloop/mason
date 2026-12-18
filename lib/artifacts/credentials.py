"""Who a project's work acts as on GitHub: chosen once for its group, and never given to a session.

A group is a client, a team or a purpose (docs/design.md §8), and its projects act as one GitHub
identity, named in the group's settings and nowhere else (docs/security.md):

    # ~/.config/mason/groups/acme.toml
    [credentials]
    github = 'gh:acme-bot'                  # a gh login, or 'cmd:<command that prints a token>'
    git_name = 'mason (acme)'               # who mason's commits are from
    git_email = 'mason@acme.example'
    host = 'github.acme.example'            # GitHub Enterprise; github.com when unset

So a project's settings file holds no identity, and copying one between groups can't carry one
across. A project whose group names none doesn't run: mason never falls back to whichever
account `gh` last used.

The token is fetched when mason's own code calls GitHub or git (`github_env`), and given only to
that command. A session gets the commit identity and nothing else: the agent reaches GitHub
through mason's commands (its pack's, `mason pr`, publishing), not with a token of its own. The
settings never hold a secret, only where one is (`secrets.py`). The agent's own token, for
unattended runs, is named the same way in `config.toml` (`agent_token`).
"""

import json
import os
import subprocess
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import paths, secrets

KEYS = ('github', 'git_name', 'git_email', 'host')
# What a group's settings file may hold: its identity, and where its files are published.
GROUP_SECTIONS = {'credentials': KEYS, 'publish': ('folder',)}

# Tokens GitHub's CLI reads, in its order of preference: removed from every environment mason
# makes, so only the identity mason chose is ever used.
GITHUB_VARIABLES = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN')


class CredentialError(Exception):
    pass


def check(section: object) -> list[str]:
    """Problems with a group's [credentials] table."""
    if not isinstance(section, dict):
        return ['must be a table']
    problems = [f'{key}: is not a known field' for key in section if key not in KEYS]
    for key, value in section.items():
        if key in KEYS and (not isinstance(value, str) or not value.strip()):
            problems.append(f'{key}: must be a string')
    source = section.get('github')
    if source is None:
        problems.append("github: is required: 'gh:<account>' or 'cmd:<command that prints it>'")
    elif isinstance(source, str) and not source.startswith('gh:') and secrets.check(source):
        problems.append("github: is 'gh:<account>' or 'cmd:<command that prints a token>'")
    return problems


def read_group(group: str, env: Mapping[str, str] | None = None) -> dict[str, dict[str, str]]:
    """A group's settings file, checked: its [credentials] and [publish]. Empty when there is
    none. Refused (CredentialError) when it can't be read or holds what it shouldn't."""
    path = paths.group_settings(group, env)
    if not path.exists():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CredentialError(f'{path}: is not valid TOML: {exc}') from exc
    problems = [f'[{name}]: is not a known section' for name in data if name not in GROUP_SECTIONS]
    for name, keys in GROUP_SECTIONS.items():
        table = data.get(name)
        if table is None:
            continue
        if not isinstance(table, dict):
            problems.append(f'[{name}]: must be a table')
        elif name == 'credentials':
            problems += [f'[credentials] {p}' for p in check(table)]
        else:
            problems += [f'[{name}] {k}: is not a known field' for k in table if k not in keys]
            problems += [
                f'[{name}] {k}: must be a string'
                for k, v in table.items()
                if k in keys and (not isinstance(v, str) or not v.strip())
            ]
    if problems:
        raise CredentialError(f'{path}: ' + '; '.join(problems))
    return data


@dataclass(frozen=True)
class Identity:
    """Who a project's work acts as, from its group's settings."""

    project: str
    path: Path
    github: str
    host: str | None = None
    git_name: str | None = None
    git_email: str | None = None

    @property
    def group(self) -> str:
        return self.project.split('/')[0]

    def describe(self) -> str:
        """Where the identity comes from, never what the token is."""
        server = self.host or 'github.com'
        commits = (
            f'; commits as {self.git_name or "?"} <{self.git_email or "?"}>'
            if self.git_name or self.git_email
            else ''
        )
        return f'{self.github} on {server} ({self.path}){commits}'


def load(project: str, env: Mapping[str, str] | None = None) -> Identity:
    """The identity a project acts as: its group's. Refused (CredentialError) when the group
    names none, so a project never acts as whoever `gh` last was."""
    group = project.split('/')[0]
    path = paths.group_settings(group, env)
    table = read_group(group, env).get('credentials')
    if not table:
        raise CredentialError(
            f'no GitHub identity for group {group}: name the one its projects act as in {path}, '
            "under [credentials]: github = 'gh:<account>' (a gh login) or 'cmd:<command that "
            "prints a token>'"
        )
    return Identity(
        project=project,
        path=path,
        github=table['github'],
        host=table.get('host'),
        git_name=table.get('git_name'),
        git_email=table.get('git_email'),
    )


def publish_folder(group: str, env: Mapping[str, str] | None = None) -> Path | None:
    """The folder a group's `file:` and `pdf:` targets are published under, or None when its
    settings name none (targets.py)."""
    value = read_group(group, env).get('publish', {}).get('folder')
    return Path(value).expanduser() if value else None


def _gh_token(account: str, host: str | None) -> str:
    command = ['gh', 'auth', 'token', '--user', account]
    if host:
        command += ['--hostname', host]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CredentialError(f'gh auth token failed: {exc}') from exc
    if result.returncode != 0 or not result.stdout.strip():
        raise CredentialError(
            f'gh has no login for {account}{" on " + host if host else ""}: '
            f'`gh auth login{" --hostname " + host if host else ""}` as that account first'
        )
    return result.stdout.strip()


def token(identity: Identity, gh_token: Callable[[str, str | None], str] = _gh_token) -> str:
    """The identity's GitHub token, fetched now."""
    kind, _, name = identity.github.partition(':')
    if kind == 'gh':
        return gh_token(name, identity.host)
    try:
        return secrets.secret(identity.github)
    except secrets.SecretError as exc:
        raise CredentialError(f'{identity.project}: github = {identity.github!r}: {exc}') from exc


def commit_identity(identity: Identity) -> dict[str, str]:
    """The variables that make git's commits the identity's: for a session as well as for
    mason, since they hold no secret."""
    found: dict[str, str] = {}
    if identity.git_name:
        found.update(GIT_AUTHOR_NAME=identity.git_name, GIT_COMMITTER_NAME=identity.git_name)
    if identity.git_email:
        found.update(GIT_AUTHOR_EMAIL=identity.git_email, GIT_COMMITTER_EMAIL=identity.git_email)
    return found


# The project this command acts for, set once by `mason`'s dispatcher (`use`), so mason's GitHub
# calls deep in its code act as that project's identity without each being told.
_current: str | None = None
_tokens: dict[str, str] = {}


def use(project: str | None) -> None:
    """Act for `project` (group/name) in this command. Nothing is fetched until a call needs it."""
    global _current
    _current = project


def current() -> str | None:
    return _current


def github_env(
    project: str | None = None,
    base: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
    gh_token: Callable[[str, str | None], str] = _gh_token,
) -> dict[str, str]:
    """The environment for a `gh` or `git` command mason runs itself, as `project` (default the
    one this command acts for): `base` (default this process's environment) without any GitHub
    token in it, with the identity's token, host and commit identity, and git told to fetch and
    push over HTTPS with that token (gh's credential helper), whatever other helper or key the
    machine has. Never for a session (runner.environment)."""
    name = project or _current
    if name is None:
        raise CredentialError(
            'no project to act as on GitHub: give --project, or run from its checkout'
        )
    identity = load(name, env)
    if name not in _tokens:
        _tokens[name] = token(identity, gh_token)
    found = dict(os.environ if base is None else base)
    for variable in GITHUB_VARIABLES:
        found.pop(variable, None)
    found['GH_TOKEN'] = _tokens[name]
    if identity.host:
        found['GH_HOST'] = identity.host
        found['GH_ENTERPRISE_TOKEN'] = _tokens[name]
    found.update(commit_identity(identity))
    found.update(
        GIT_TERMINAL_PROMPT='0',
        GIT_CONFIG_COUNT='2',
        GIT_CONFIG_KEY_0='credential.helper',
        GIT_CONFIG_VALUE_0='',
        GIT_CONFIG_KEY_1='credential.helper',
        GIT_CONFIG_VALUE_1='!gh auth git-credential',
    )
    return found


def forget() -> None:
    """Drop the tokens fetched in this process, and the project it acts for: for tests."""
    _tokens.clear()
    use(None)


def repo_url(repo: str, host: str | None = None) -> str:
    """The HTTPS address of a repository, which mason clones, fetches and pushes over, so the
    identity's token is what authenticates, never an SSH key the machine happens to hold."""
    return f'https://{host or "github.com"}/{repo}.git'


def agent_token(env: Mapping[str, str] | None = None) -> str | None:
    """Where the agent's token for unattended runs is, from `[agent] token` in `config.toml`
    (`cmd:<command>`), or None when it doesn't say. Refused (CredentialError) when the file or
    the reference is malformed."""
    path = paths.config_file(env)
    if not path.exists():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CredentialError(f'{path}: {exc}') from exc
    agent = data.get('agent', {})
    if not isinstance(agent, dict):
        raise CredentialError(f'{path}: [agent] must be a table')
    reference = agent.get('token')
    if reference is None:
        return None
    if problem := secrets.check(reference):
        raise CredentialError(f'{path}: [agent] token: {problem}')
    return reference


# The agent's own credential: the one secret a session holds, since the agent can't run without
# it (docs/security.md).
AGENT_VARIABLES = ('CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY')


def with_agent_token(
    base: Mapping[str, str], env: Mapping[str, str] | None = None, run=None
) -> dict[str, str]:
    """`base` with the agent's token for an unattended run: as it is when it already has one
    (set by the developer's own means), else fetched where `config.toml` says."""
    found = dict(base)
    if any(found.get(name) for name in AGENT_VARIABLES):
        return found
    reference = agent_token(env)
    if reference is None:
        return found
    try:
        found['CLAUDE_CODE_OAUTH_TOKEN'] = (
            secrets.secret(reference) if run is None else secrets.secret(reference, None, run)
        )
    except secrets.SecretError as exc:
        raise CredentialError(f'the agent token ([agent] token = {reference!r}): {exc}') from exc
    return found


# Classic token scopes beyond reading and writing repositories: mason's work needs none of them,
# and its commands act with the token, so they would be in reach of what the agent asks for.
EXCESS_SCOPES = (
    'admin:enterprise',
    'admin:gpg_key',
    'admin:org',
    'admin:org_hook',
    'admin:public_key',
    'admin:repo_hook',
    'admin:ssh_signing_key',
    'codespace',
    'delete:packages',
    'delete_repo',
    'site_admin',
    'user',
)


def token_checks(environ: Mapping[str, str], run=subprocess.run) -> list[tuple[str, str]]:
    """(status, detail) for the GitHub token a project acts with: whose it is, its scopes when
    it is a classic token, and when it expires, from GitHub's response headers."""
    try:
        result = run(
            ['gh', 'api', '--include', 'user'],
            capture_output=True, text=True, timeout=30, env=dict(environ),
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [('fail', f'gh api user: {exc}')]
    if result.returncode != 0:
        return [('fail', f'gh api user: {(result.stderr or result.stdout).strip()[:200]}')]
    head, _, body = result.stdout.partition('\r\n\r\n')
    if not body:
        head, _, body = result.stdout.partition('\n\n')
    headers = {}
    for line in head.splitlines()[1:]:
        name, _, value = line.partition(':')
        headers[name.strip().lower()] = value.strip()
    try:
        login = json.loads(body).get('login', '?')
    except json.JSONDecodeError:
        login = '?'
    found = [('ok', f'acts as {login}')]
    scopes = headers.get('x-oauth-scopes')
    if scopes is not None:
        granted = {s.strip() for s in scopes.split(',') if s.strip()}
        if 'repo' not in granted and 'public_repo' not in granted:
            found.append(
                ('fail', f'classic token without the repo scope (has: {scopes or "none"})')
            )
        else:
            found.append(('ok', f'classic token, scopes: {scopes}'))
        if excess := sorted(granted & set(EXCESS_SCOPES)):
            found.append(
                (
                    'warn',
                    f'classic token with scopes mason never needs ({", ".join(excess)}): '
                    "mason's commands act with this token, so it can do what they allow; use a "
                    "token without them, or a fine-grained token for the group's repositories",
                )
            )
    else:
        found.append(
            (
                'ok',
                'fine-grained or app token: its repository permissions are checked by `mason project add`',
            )
        )
    if expires := headers.get('github-authentication-token-expiration'):
        try:
            when = datetime.strptime(expires.replace(' UTC', ' +0000'), '%Y-%m-%d %H:%M:%S %z')
        except ValueError:
            found.append(('warn', f'expires {expires}'))
        else:
            days = (when - datetime.now(UTC)).days
            status = 'fail' if days < 0 else 'warn' if days < 14 else 'ok'
            found.append((status, f'expires {when:%Y-%m-%d} ({days} days)'))
    return found


def login(project: str | None = None, run=subprocess.run) -> str | None:
    """The GitHub login the project acts as, or None when it can't be found."""
    try:
        result = run(
            ['gh', 'api', 'user', '--jq', '.login'],
            capture_output=True, text=True, timeout=30, env=github_env(project),
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired, CredentialError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None
