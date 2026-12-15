"""Packs: workflows' skills with the code they need, which mason adds to itself when installed.

A pack is a Python package that declares itself in the `mason.packs` entry point group, naming
a `Pack`:

    [project.entry-points.'mason.packs']
    dependencies = 'mason_dependencies:PACK'

mason adds its commands to `mason`, its schemas to `mason validate` and `mason schema`, and the
renderers that say what changed when a result is published again. Its skills are installed as
any others (`mason skills install`), and declare their workflows as any others do. mason's own
packs ship in this repository, beside the engine, until they move to their own (roadmap.md).

The engine never imports a pack: it reaches one only through this module.
"""

import argparse
import functools
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

GROUP = 'mason.packs'

Handler = Callable[[argparse.Namespace], str | None]
Validator = Callable[[Any], list[str]]
# What changed between the version of a result a post was made from and the current one, for
# the comment a republished issue gets, or '' when nothing did (results.py).
Changes = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], str]


@dataclass(frozen=True)
class Pack:
    name: str
    # The mason versions it works with, as a skill's `mason-requires`; `mason doctor` checks it.
    requires: str
    # The workflow skills it ships, by name.
    skills: tuple[str, ...] = ()
    # schema name ('assessment/1') -> its validator.
    schemas: Mapping[str, Validator] = field(default_factory=dict)
    # Where its schemas' pages are: `<name>.md` for each, read by `mason schema`.
    schema_pages: Path | None = None
    # Adds its commands to mason's, returning each command's handler by name.
    commands: Callable[[Any], Mapping[str, Handler]] | None = None
    changes: Mapping[str, Changes] = field(default_factory=dict)


@dataclass(frozen=True)
class Installed:
    packs: tuple[Pack, ...]
    # A pack that couldn't be loaded, and why: `mason doctor` reports it.
    problems: tuple[tuple[str, str], ...]


@functools.cache
def installed() -> Installed:
    """Every installed pack, by its entry point's name."""
    found, problems = [], []
    for point in sorted(entry_points(group=GROUP), key=lambda p: p.name):
        try:
            pack = point.load()
        except Exception as exc:  # a broken pack mustn't break mason
            problems.append((point.name, f'{type(exc).__name__}: {exc}'))
            continue
        if not isinstance(pack, Pack):
            problems.append((point.name, f'{point.value} is not a Pack'))
            continue
        found.append(pack)
    return Installed(tuple(found), tuple(problems))


def validators() -> dict[str, Validator]:
    return {name: check for pack in installed().packs for name, check in pack.schemas.items()}


def schema_pages() -> dict[str, Path]:
    """schema name without its version ('assessment') -> its page."""
    found = {}
    for pack in installed().packs:
        if pack.schema_pages is None:
            continue
        for page in pack.schema_pages.glob('*.md'):
            if page.stem != 'README':
                found[page.stem] = page
    return found


def changes() -> dict[str, Changes]:
    return {name: render for pack in installed().packs for name, render in pack.changes.items()}


def add_commands(commands: Any) -> tuple[dict[str, Handler], list[tuple[str, str]]]:
    """Each pack's commands, added to mason's subcommands, and the packs whose commands couldn't
    be added, and why: one that fails, or names a command mason or another pack has, doesn't
    stop mason or the other packs. A command it added before failing has no handler."""
    found: dict[str, Handler] = {}
    failed = []
    for pack in installed().packs:
        if pack.commands is None:
            continue
        try:
            added = dict(pack.commands(commands))
        except Exception as exc:
            failed.append((pack.name, f"its commands weren't added: {type(exc).__name__}: {exc}"))
            continue
        if clash := sorted(set(added) & set(found)):
            failed.append((pack.name, f"its commands {', '.join(clash)} are another pack's"))
            continue
        found.update(added)
    return found, failed
