"""Packs: workflows' skills with the code they need, which mason adds to itself when installed.

A pack is a Python package that declares itself in the `mason.packs` entry point group, naming
a `Pack`:

    [project.entry-points.'mason.packs']
    dependencies = 'mason_dependabot:PACK'

mason adds its commands to `mason`, its schemas to `mason validate` and `mason schema`, and the
renderers that say what changed when a result is published again.

A pack is installed with `mason pack install` into a directory of its own (paths.packs_home,
pack_install.py), which mason adds to the import path, or into mason's own environment (`uv tool
install mason --with`). One installed with `mason pack` wins over one of the same name in
mason's environment, and one for another mason isn't loaded. Its skills are installed as any
others (`mason skills install`), and declare their workflows as any others do. mason's own packs
are in their own repository, mason-packs.

The engine never imports a pack: it reaches one only through this module.
"""

import argparse
import functools
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from . import paths, skills, version

GROUP = 'mason.packs'

Handler = Callable[[argparse.Namespace], str | None]
Validator = Callable[[Any], list[str]]
# What changed between the version of a result a post was made from and the current one, for
# the comment a republished issue gets, or '' when nothing did (results.py).
Changes = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], str]


# Checks a pack's part of an artifact: (checker, the artifact, its path).
Check = Callable[[Any, dict[str, Any], str], None]


@dataclass(frozen=True)
class FindingTerms:
    """What a pack adds to `finding/2`: kinds of its own, which its workflows act on, written
    `<pack>.<kind>`; and what a finding is about, under a key named after the pack."""

    # Its kinds, without the prefix: 'upgrade' is written 'dependabot.upgrade'.
    kinds: tuple[str, ...] = ()
    # Checks a finding that has the pack's key or one of its kinds.
    check: Check | None = None
    # What one of its findings is, and how big: ('eol', 3, 'alert'). None for the default: the
    # kind, and the events in its `impact`, or else the references it cites.
    summary: Callable[[dict[str, Any]], tuple[str, int, str] | None] | None = None


@dataclass(frozen=True)
class ChangeTerms:
    """What a pack adds to `change/2`: signals of its own, written `<pack>.<signal>`; and its
    part of the pull request, under a key named after the pack."""

    signals: tuple[str, ...] = ()
    # Checks a change that has the pack's key or one of its signals.
    check: Check | None = None
    # Its sections of the pull request's body, after the findings it addresses.
    sections: Callable[[dict[str, Any]], list[str]] | None = None
    # How a reviewer checks one of its signals: (project, signal, when) -> lines of Markdown,
    # under "How we will know it worked". `when` reads 'at merge' or '7 days after merge'.
    signal: Callable[[str, dict[str, Any], str], list[str]] | None = None


@dataclass(frozen=True)
class DetectTerms:
    """What a pack can find in a project's repository, so a project's settings can leave it out:
    detectors its workflows' settings name as `detect = '<pack>.<name>'`."""

    # Each detector, without the prefix, and how it finds its value, as `mason config` says.
    detectors: Mapping[str, str]
    # (the project's checkout, the files git tracks there) -> what it found: detector name ->
    # value. A detector that finds nothing is left out, so the setting's default applies.
    detect: Callable[[Path, Sequence[str]], Mapping[str, Any]]
    # (the same) -> what `mason config` should say it found and can't read, such as a lockfile
    # of a kind the pack doesn't support.
    notes: Callable[[Path, Sequence[str]], Sequence[str]] | None = None


@dataclass(frozen=True)
class Pack:
    name: str
    # The mason versions it works with, as a skill's `mason-requires`; `mason doctor` checks it.
    requires: str
    # The workflow skills it ships, by name.
    skills: tuple[str, ...] = ()
    # schema name ('tally/1') -> its validator.
    schemas: Mapping[str, Validator] = field(default_factory=dict)
    # Where its schemas' pages are: `<name>.md` for each, read by `mason schema`.
    schema_pages: Path | None = None
    # Adds its commands to mason's, returning each command's handler by name.
    commands: Callable[[Any], Mapping[str, Handler]] | None = None
    changes: Mapping[str, Changes] = field(default_factory=dict)
    finding_terms: FindingTerms | None = None
    change_terms: ChangeTerms | None = None
    detect_terms: DetectTerms | None = None
    # (the project's checkout, its name in mason) -> (status, detail) for each thing the pack
    # needs and can check, such as a login to its service or a secret it can fetch: status is
    # 'ok', 'warn' or 'fail'. `mason doctor` shows them, and a run of one of its workflows
    # doesn't start while one fails (docs/packs.md §9.3).
    checks: Callable[[Path, str], Sequence[tuple[str, str]]] | None = None


@dataclass(frozen=True)
class Installed:
    packs: tuple[Pack, ...]
    # A pack that couldn't be loaded, and why: `mason doctor` reports it.
    problems: tuple[tuple[str, str], ...]
    # Each loaded pack's distribution, by the pack's name: where it was installed from.
    origins: Mapping[str, Any] = field(default_factory=dict)


def _directories() -> list[Path]:
    home = paths.packs_home()
    return sorted(d for d in home.iterdir() if d.is_dir()) if home.is_dir() else []


def _separate(point: Any, directories: list[Path]) -> bool:
    """Whether an entry point comes from a pack installed with `mason pack`."""
    try:
        where = Path(point.dist.locate_file('')).resolve()
    except Exception:
        return False
    return any(where == d.resolve() for d in directories)


@functools.cache
def installed() -> Installed:
    """Every installed pack that is for this mason, by its entry point's name."""
    directories = _directories()
    for directory in directories:
        # After mason's own environment, so a pack can never replace mason's modules.
        if str(directory) not in sys.path:
            sys.path.append(str(directory))
    points: dict[str, Any] = {}
    for point in entry_points(group=GROUP):
        if point.name not in points or _separate(point, directories):
            points[point.name] = point
    engine = version.package_version()
    found, problems, origins = [], [], {}
    for point in sorted(points.values(), key=lambda p: p.name):
        try:
            pack = point.load()
        except Exception as exc:  # a broken pack mustn't break mason
            problems.append((point.name, f'{type(exc).__name__}: {exc}'))
            continue
        if not isinstance(pack, Pack):
            problems.append((point.name, f'{point.value} is not a Pack'))
            continue
        if engine != 'unknown' and not skills.satisfies(engine, pack.requires):
            problems.append(
                (point.name, f'is for mason {pack.requires}, and this is {engine}: not loaded')
            )
            continue
        found.append(pack)
        origins[pack.name] = point.dist
    return Installed(tuple(found), tuple(problems), origins)


def shipping(workflow: str) -> Pack | None:
    """The installed pack that ships a workflow's skill, or None (mason's own, or no pack's)."""
    return next((pack for pack in installed().packs if workflow in pack.skills), None)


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


def finding_terms() -> dict[str, FindingTerms]:
    """Each pack's terms for `finding/2`, by the pack's name."""
    return {pack.name: pack.finding_terms for pack in installed().packs if pack.finding_terms}


def change_terms() -> dict[str, ChangeTerms]:
    """Each pack's terms for `change/2`, by the pack's name."""
    return {pack.name: pack.change_terms for pack in installed().packs if pack.change_terms}


def detect_terms() -> dict[str, DetectTerms]:
    """Each pack's detectors, by the pack's name."""
    return {pack.name: pack.detect_terms for pack in installed().packs if pack.detect_terms}


def changes() -> dict[str, Changes]:
    return {name: render for pack in installed().packs for name, render in pack.changes.items()}


def commands_of(pack: Pack) -> list[str]:
    """The names of the commands a pack adds to mason's, read by adding them to a parser of
    their own; none when it adds none, or adding them fails (`add_commands` reports that)."""
    if pack.commands is None:
        return []
    import argparse

    try:
        return sorted(pack.commands(argparse.ArgumentParser().add_subparsers()))
    except Exception:
        return []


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
