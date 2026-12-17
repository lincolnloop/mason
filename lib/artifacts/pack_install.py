"""`mason pack`: install, list, remove and reinstall packs, each in a directory of its own
outside mason's environment (paths.packs_home), so reinstalling or upgrading mason leaves them
in place. packs.py loads them.

A pack comes from anything uv installs: a git repository at a tag (with `#subdirectory=` for a
repository holding several packs), a local directory, or a package index. So packs can come
from as many repositories as the developer likes. Where each came from is recorded beside
them, for `mason pack sync` to reinstall them all when mason's Python changes.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from configparser import ConfigParser
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import packs, paths

RECORD = 'installed.json'

# Runs `uv pip install --target <directory> <source>`: replaced in tests.
Install = Callable[[str, Path], subprocess.CompletedProcess[str]]
# Shown what a pack would be trusted with, answers whether to install it.
Confirm = Callable[[str], bool]

TRUST = (
    "A pack's code runs inside mason with your access: your files, your logins, and the "
    "network. Its workflows' sessions get the tools its skills declare, and run as the project's "
    'GitHub account. Install packs you would install any other program from.'
)


class PackError(Exception):
    pass


def _uv(source: str, target: Path) -> subprocess.CompletedProcess[str]:
    command = ['uv', 'pip', 'install', '--quiet', '--target', str(target)]
    try:
        return subprocess.run(
            [*command, '--python', sys.executable, source],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
    except FileNotFoundError as exc:
        raise PackError('uv is not on the PATH: mason installs packs with it') from exc


def record(env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """Each pack installed with `mason pack`, by its package's directory: its source, the packs
    it declares and when it was installed."""
    path = paths.packs_home(env) / RECORD
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise PackError(f'{path}: is not valid JSON: {exc}') from exc
    return data if isinstance(data, dict) else {}


def _write(found: dict[str, dict[str, Any]], env: Mapping[str, str] | None) -> None:
    path = paths.packs_home(env) / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def _declared(target: Path) -> tuple[str, list[str]]:
    """The package installed into `target` that declares packs, and their names."""
    found = []
    for points in sorted(target.glob('*.dist-info/entry_points.txt')):
        parser = ConfigParser(delimiters=('=',))
        parser.optionxform = str  # type: ignore[assignment,method-assign]
        parser.read(points, encoding='utf-8')
        if parser.has_section(packs.GROUP):
            package = points.parent.name.split('-')[0].replace('_', '-').lower()
            found.append((package, sorted(parser.options(packs.GROUP))))
    if not found:
        raise PackError(f'it declares no pack (no {packs.GROUP!r} entry point): is it a pack?')
    if len(found) > 1:
        names = ', '.join(package for package, _ in found)
        raise PackError(f'it installs more than one package declaring packs ({names})')
    return found[0]


def _version(info: Path) -> str:
    for line in (info / 'METADATA').read_text(encoding='utf-8', errors='replace').splitlines():
        if line.startswith('Version:'):
            return line.partition(':')[2].strip()
        if not line.strip():
            break
    return 'unknown version'


def summary(source: str, target: Path, package: str, names: list[str]) -> str:
    """What installing the pack staged in `target` would trust, read from its metadata only:
    its code is not run until it is installed."""
    infos = sorted(target.glob('*.dist-info'))
    own = [i for i in infos if i.name.split('-')[0].replace('_', '-').lower() == package]
    others = sorted(
        f'{i.name.removesuffix(".dist-info").rpartition("-")[0]} '
        f'{i.name.removesuffix(".dist-info").rpartition("-")[2]}'
        for i in infos
        if i not in own
    )
    lines = [
        f'{package} {_version(own[0]) if own else "unknown version"}, from {source}',
        f'  declares the pack{"s" if len(names) > 1 else ""} {", ".join(names)}',
        f'  installs with it: {", ".join(others) if others else "nothing else"}',
        '',
        TRUST,
    ]
    return '\n'.join(lines) + '\n'


def install(
    source: str,
    env: Mapping[str, str] | None = None,
    run: Install | None = None,
    now: datetime | None = None,
    confirm: Confirm | None = None,
) -> str:
    """Install the pack at `source`, replacing an earlier install of the same package. With
    `confirm`, only once it has seen what the pack would be trusted with and agreed."""
    run = run or _uv
    home = paths.packs_home(env)
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home, prefix='.installing-') as tmp:
        target = Path(tmp) / 'pack'
        result = run(source, target)
        if result.returncode != 0:
            raise PackError(f'{source}: uv could not install it:\n{result.stderr.strip()}')
        try:
            package, names = _declared(target)
        except PackError as exc:
            raise PackError(f'{source}: {exc}') from exc
        if (target / 'artifacts').exists() or any(target.glob('mason-*.dist-info')):
            raise PackError(
                f'{source}: it installs mason itself, which would replace this one: a pack '
                "names the mason versions it works with in its Pack's `requires`, not in its "
                'dependencies (docs/packs.md §3)'
            )
        if confirm is not None and not confirm(summary(source, target, package, names)):
            return 'Nothing installed.\n'
        final = home / package
        if final.exists():
            shutil.rmtree(final)
        target.rename(final)
    found = record(env)
    found[package] = {
        'source': source,
        'packs': names,
        'installed': (now or datetime.now(UTC)).strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    _write(found, env)
    return f'{package}: installed from {source}, declaring {", ".join(names)} (mason doctor)\n'


def remove(name: str, env: Mapping[str, str] | None = None) -> str:
    """Remove a pack installed with `mason pack`, by its package or a pack it declares."""
    found = record(env)
    package = next((p for p, info in found.items() if name in (p, *info.get('packs', ()))), None)
    if package is None:
        installed = ', '.join(sorted(found)) or 'none'
        raise PackError(f'{name}: not installed with mason pack (installed: {installed})')
    shutil.rmtree(paths.packs_home(env) / package, ignore_errors=True)
    del found[package]
    _write(found, env)
    return f'{package}: removed\n'


def sync(env: Mapping[str, str] | None = None, run: Install | None = None) -> str:
    """Reinstall every pack from where it came, as after mason's Python changes."""
    found = record(env)
    if not found:
        return 'no packs installed with mason pack\n'
    return ''.join(install(info['source'], env, run) for info in found.values())


def listing(env: Mapping[str, str] | None = None) -> str:
    """Every pack mason has: loaded or not, and where it came from."""
    found = record(env)
    sources = {name: info['source'] for info in found.values() for name in info.get('packs', ())}
    loaded = packs.installed()
    lines = []
    for pack in loaded.packs:
        where = sources.get(pack.name, "in mason's environment")
        lines.append(f'{pack.name:<16} for mason {pack.requires:<14} {where}')
    for name, why in loaded.problems:
        lines.append(f'{name:<16} {why}')
    return '\n'.join(sorted(lines)) + '\n' if lines else 'no packs\n'
