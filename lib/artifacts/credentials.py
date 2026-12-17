"""Which identity a project's work runs as: its tokens, and who its commits are from.

A developer working for several organisations shouldn't run every project with one GitHub
account that reaches all of them. A project's settings, or the settings for every project in its
group (`~/.config/mason/groups/<group>.toml`, docs/design.md §8), say which it runs as:

    [credentials]
    github = 'gh:acme-bot'                  # GH_TOKEN from a gh account, or 'cmd:…', 'env:NAME'
    git_name = 'mason (acme)'               # who mason's commits are from
    git_email = 'mason@acme.example'
    host = 'github.acme.example'            # GitHub Enterprise; github.com when unset

GitHub, and who commits, are mason's: it publishes there, reads its results back, and every
skill uses git and gh. Every other service is its pack's: the pack fetches its own secrets
(`api.secret`) and checks it can reach the service before a run (`Pack.checks`), so mason holds
no service's token and puts none in a session's environment (docs/packs.md §9.3).

The settings never hold a secret, only where one is (`secrets.py`). The agent's own token, for
unattended runs, is named the same way in `config.toml` (`agent_token`).
"""

import json
import os
import subprocess
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import paths, secrets

KEYS = ('github', 'git_name', 'git_email', 'host')
# Read before 0.10, now ignored: `mason doctor` says what to do instead.
OBSOLETE = ('env_file',)
# Tokens GitHub's CLI reads, in its order of preference; a project's own replaces them all.
GITHUB_VARIABLES = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN')


class CredentialError(Exception):
    pass


def group_settings(group: str, env: Mapping[str, str] | None = None) -> Path:
    """The group's settings file: `groups/<group>.toml`, or, until it is renamed, the
    `owners/<group>.toml` that held them before groups (read for one release)."""
    path = paths.group_settings(group, env)
    old = paths.config_home(env) / 'owners' / f'{group}.toml'
    return old if not path.exists() and old.exists() else path


def check(section: object) -> list[str]:
    """Problems with a [credentials] table, for the settings checker."""
    if not isinstance(section, dict):
        return ['must be a table']
    problems = [f'{key}: is not a known field' for key in section if key not in (*KEYS, *OBSOLETE)]
    for key, value in section.items():
        if key in KEYS and (not isinstance(value, str) or not value.strip()):
            problems.append(f'{key}: must be a string')
    source = section.get('github')
    if isinstance(source, str) and not source.startswith('gh:') and secrets.check(source):
        problems.append("github: is 'gh:<account>', 'cmd:<command>' or 'env:<VARIABLE>'")
    return problems


def _settings_table(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except tomllib.TOMLDecodeError as exc:
        raise CredentialError(f'{path}: is not valid TOML: {exc}') from exc
    table = data.get('credentials', {})
    if problems := check(table):
        raise CredentialError(f'{path}: [credentials] ' + '; '.join(problems))
    return table


@dataclass
class Credentials:
    repo: str
    # The settings in effect, key -> (value, the file it came from).
    settings: dict[str, tuple[str, Path]] = field(default_factory=dict)

    def get(self, key: str) -> str | None:
        found = self.settings.get(key)
        return found[0] if found else None

    def describe(self) -> str:
        if not self.settings:
            return f'{self.repo}: the gh login and git identity of whoever runs mason (no [credentials] set)'
        lines = [f'{self.repo}:']
        for key in KEYS:
            if key in self.settings:
                value, source = self.settings[key]
                lines.append(f'  {key} = {value}  ({source})')
        return '\n'.join(lines)


def load(repo: str, env: Mapping[str, str] | None = None) -> Credentials:
    """The project's own [credentials], key by key over its group's."""
    group = repo.split('/')[0]
    found = Credentials(repo)
    for path in (group_settings(group, env), paths.settings(repo, env)):
        for key, value in _settings_table(path).items():
            found.settings[key] = (value, path)
    return found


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


def environment(
    repo: str,
    base: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
    gh_token=_gh_token,
) -> dict[str, str]:
    """`base` (default: this process's environment) as the project's work should see it."""
    base = dict(os.environ if base is None else base)
    creds = load(repo, env)
    if not creds.settings:
        return base
    own: dict[str, str] = {}
    host = creds.get('host')
    source = creds.get('github')
    if source:
        kind, _, name = source.partition(':')
        if kind == 'gh':
            token = gh_token(name, host)
        else:
            try:
                token = secrets.secret(source, base)
            except secrets.SecretError as exc:
                raise CredentialError(f'{repo}: github = {source!r}: {exc}') from exc
        for variable in GITHUB_VARIABLES:
            base.pop(variable, None)
        own['GH_TOKEN'] = token
    if host:
        own['GH_HOST'] = host
        if 'GH_TOKEN' in own:
            own['GH_ENTERPRISE_TOKEN'] = own['GH_TOKEN']
    for key, variables in (
        ('git_name', ('GIT_AUTHOR_NAME', 'GIT_COMMITTER_NAME')),
        ('git_email', ('GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_EMAIL')),
    ):
        if value := creds.get(key):
            own.update(dict.fromkeys(variables, value))
    return base | own


def agent_token(env: Mapping[str, str] | None = None) -> str | None:
    """Where the agent's token for unattended runs is, from `[agent] token` in `config.toml`
    (`cmd:<command>` or `env:<VARIABLE>`), or None when it doesn't say. Refused
    (CredentialError) when the file or the reference is malformed."""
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
            secrets.secret(reference, base) if run is None else secrets.secret(reference, base, run)
        )
    except secrets.SecretError as exc:
        raise CredentialError(f'the agent token ([agent] token = {reference!r}): {exc}') from exc
    return found


def activate(repo: str, env: Mapping[str, str] | None = None) -> None:
    """Run the rest of this command as the project's identity: for a command that works on one
    project and calls gh or git itself."""
    updated = environment(repo, env=env)
    for name in set(os.environ) - set(updated):
        del os.environ[name]
    os.environ.update(updated)


# Classic token scopes beyond reading and writing repositories: mason's work needs none of them,
# and a session runs with the token, so it could use them.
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
    """(status, detail) for the GitHub token a project runs with: whose it is, its scopes when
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
                    f'classic token with scopes mason never needs ({", ".join(excess)}): a '
                    'session runs with this token, so it can do what they allow; use a token '
                    "without them, or a fine-grained token for the project's repository",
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
