"""A group's GitHub identity, for tests: every project acts as its group's (credentials.py)."""

from pathlib import Path

from artifacts import credentials, paths

# A token that is never a real one: `cmd:` runs `echo`, so no keyring or gh login is used.
TOKEN = 'test-token'


def give(group: str, github: str = f'cmd:echo {TOKEN}', extra: str = '') -> Path:
    """Name the identity `group`'s projects act as, in its settings file, and forget any token
    fetched for an earlier test."""
    path = paths.group_settings(group)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"[credentials]\ngithub = '{github}'\n{extra}", encoding='utf-8')
    credentials.forget()
    return path


# The groups the tests' projects are in.
GROUPS = ('o', 'example', 'client', 'acme')


def give_all(folder: Path | None = None) -> None:
    """An identity for every test group, publishing files under `folder` (by default the system's
    temporary directory, where the tests' own folders are)."""
    import tempfile

    root = folder or Path(tempfile.gettempdir())
    for group in GROUPS:
        give(group, extra=f"[publish]\nfolder = '{root}'\n")
