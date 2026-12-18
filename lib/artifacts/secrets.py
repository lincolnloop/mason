"""A secret, fetched where it is kept when it is needed, and never written down by mason.

Settings name where a secret is, never the secret: `cmd:<command>` runs a command that prints it
(`secret-tool lookup service sentry`, `security find-generic-password -s sentry -w`, `op read
op://vault/sentry/token`, `pass show sentry`). This is the one way a secret reaches mason, and
the environment mason runs in decides what the command reaches: a keyring, a secret manager, a
placeholder a proxy replaces (docs/security.md). There is no `env:`: a variable in mason's
environment would be in every session's too. A pack fetches its secrets with `api.secret`
(docs/packs.md §9.3); mason fetches the GitHub identity (`credentials.py`) and the agent's token
for unattended runs the same way.

The command runs without a shell, so a reference can't run anything but the one command, and
with a timeout, since a locked keyring may wait for a password nobody will type. What it prints
is never put in an error: a failure says which command failed and how, not what it printed.
"""

import os
import shlex
import subprocess
from collections.abc import Callable, Mapping

TIMEOUT = 30
KINDS = ('cmd',)

Run = Callable[..., subprocess.CompletedProcess[str]]


class SecretError(Exception):
    """A secret that couldn't be fetched, saying why without saying what it is."""


def check(reference: object) -> str | None:
    """What is wrong with a reference, for a settings checker; None when it is well formed.

    It never repeats the reference: what was written may be the secret itself, pasted where its
    reference belongs."""
    named = "a secret is named as 'cmd:<command that prints it>'"
    if not isinstance(reference, str):
        return named
    kind, sep, rest = reference.partition(':')
    if kind == 'env' and sep:
        return f"{named}: env: is no longer read, since a variable is in every session's reach"
    if not sep or kind not in KINDS or not rest.strip():
        return f'{named}, never the secret itself'
    try:
        shlex.split(rest)
    except ValueError as exc:
        return f'cmd: {exc}'
    return None


def secret(
    reference: str,
    env: Mapping[str, str] | None = None,
    run: Run = subprocess.run,
    timeout: float = TIMEOUT,
) -> str:
    """The secret a reference names: printed by its command (`cmd:`), without the trailing
    newline. The command runs with `env` (default this process's environment)."""
    if problem := check(reference):
        raise SecretError(problem)
    _, _, rest = reference.partition(':')
    source = os.environ if env is None else env
    argv = shlex.split(rest)
    try:
        result = run(
            argv, capture_output=True, text=True, timeout=timeout, env=dict(source), check=False
        )
    except FileNotFoundError as exc:
        raise SecretError(f'`{argv[0]}` is not installed or not on the PATH') from exc
    except subprocess.TimeoutExpired as exc:
        raise SecretError(
            f'`{argv[0]}` took longer than {timeout:g}s: is the keyring locked?'
        ) from exc
    except OSError as exc:
        raise SecretError(f'`{argv[0]}` could not run: {exc.strerror or exc}') from exc
    if result.returncode != 0:
        raise SecretError(f'`{argv[0]}` failed with status {result.returncode}')
    value = result.stdout.rstrip('\r\n')
    if not value.strip():
        raise SecretError(f'`{argv[0]}` printed nothing')
    return value
