"""`result/1`: what a run leaves for mason to keep, and keeping it (docs/workflows.md §6.2).

A skill decides what its result says; saving it is mason's. So a skill doesn't call
`save-result` itself: it leaves a manifest, `<run>/result.json`, naming the result's key, its
title, its data files and the file to publish, if any, and `mason keep` (or `mason run-end`,
which every workflow skill calls on every path out) saves it. Keeping never depends on
publishing: a result with data and no body is kept, and a publish that fails leaves it kept.
The manifest may be a list, for a run that makes several results (a backfill of several
months).

A workflow declares what its result holds (`mason-produces: 'assessment/1, finding/2'`): the
first schema must be there, the others may be. A workflow that declares it and ends `done`
without a result is refused, so a skill swapped for another can't leave a run without one.

A manifest with `"as": "note"` is saved as a note instead (`notes.py`), with status `proposed`:
an analysis started by mason (docs/workflows.md §9.2). Its key is made from the date and title,
and it has a body only.

Keeping is recorded beside the manifest (`result.kept.json`), so `keep` then `run-end` saves once.
"""

import glob
import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .checker import Checker

if TYPE_CHECKING:
    from .results import Result

SCHEMA = 'result/1'
MANIFEST = 'result.json'
KEPT = 'result.kept.json'
FIELDS = ('schema', 'key', 'title', 'files')
OPTIONAL = ('body', 'comment', 'as', 'category', 'tags')
# A note has a body only, and mason makes its key.
NOTE_FIELDS = ('schema', 'as', 'title', 'body')
NOTE_OPTIONAL = ('category', 'tags')
KINDS = ('result', 'note')
# As `results.KEY`: a result's key names its directory. (results imports the validators, so this
# module, which is one, doesn't import results at load time.)
KEY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
# As `skills.CATEGORY`.
CATEGORY = re.compile(r'^[a-z][a-z0-9-]*$')


class KeepError(Exception):
    pass


def validate(manifest: Any) -> list[str]:
    checker = Checker()
    note = isinstance(manifest, dict) and manifest.get('as') == 'note'
    fields, optional = (NOTE_FIELDS, NOTE_OPTIONAL) if note else (FIELDS, OPTIONAL)
    if not checker.object(manifest, '$', fields, optional):
        return checker.errors
    if manifest.get('schema') != SCHEMA:
        checker.error('$.schema', f'must be {SCHEMA!r}, got {manifest.get("schema")!r}')
    if 'as' in manifest:
        checker.choice(manifest['as'], '$.as', KINDS)
    checker.string(manifest.get('title'), '$.title', max_length=200)
    for name in ('body', 'comment'):
        if name in manifest and checker.string(manifest[name], f'$.{name}'):
            _relative(checker, manifest[name], f'$.{name}')
    if 'category' in manifest:
        checker.string(
            manifest['category'], '$.category', pattern=CATEGORY,
            pattern_hint='lowercase letters, digits and -',
        )  # fmt: skip
    if 'tags' in manifest:
        checker.string_array(manifest['tags'], '$.tags')
    if note:
        return checker.errors
    checker.string(manifest.get('key'), '$.key', pattern=KEY, pattern_hint='letters, digits, . _ -')
    checker.array(
        manifest.get('files'),
        '$.files',
        lambda value, where: checker.string(value, where) and _relative(checker, value, where),
    )
    return checker.errors


def identity(manifest: Mapping[str, Any]) -> str:
    """What names a manifest's result within a run: its key, or a note's title."""
    return f'note:{manifest["title"]}' if manifest.get('as') == 'note' else manifest['key']


def _relative(checker: Checker, value: str, where: str) -> bool:
    """A path inside the run directory: relative, and never climbing out of it."""
    if Path(value).is_absolute() or '..' in Path(value).parts:
        checker.error(where, f'must be a path inside the run directory, got {value!r}')
        return False
    return True


def manifests(run_dir: Path) -> list[dict[str, Any]]:
    """The results a run left, checked; empty when it left none."""
    path = run_dir / MANIFEST
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise KeepError(f'{path}: is not valid JSON: {exc}') from exc
    found = data if isinstance(data, list) else [data]
    if not found:
        raise KeepError(f'{path}: is an empty list: leave the file out when there is no result')
    for index, manifest in enumerate(found):
        if errors := validate(manifest):
            where = f'{path}' + (f' [{index}]' if isinstance(data, list) else '')
            raise KeepError(f'{where}: {len(errors)} error(s): {errors[0]}')
    keys = [identity(m) for m in found]
    if len(set(keys)) != len(keys):
        raise KeepError(f'{path}: two results have the same key (or two notes the same title)')
    return found


def files(run_dir: Path, manifest: Mapping[str, Any]) -> list[Path]:
    """The data files a manifest names, globs expanded in name order. A name that isn't a glob
    must exist; a glob may match nothing (a run with no findings)."""
    found: list[Path] = []
    for name in manifest['files']:
        if glob.has_magic(name):
            found += sorted(Path(p) for p in glob.glob(str(run_dir / name)) if Path(p).is_file())
        elif (run_dir / name).is_file():
            found.append(run_dir / name)
        else:
            raise KeepError(f'{run_dir / name}: does not exist (named in {MANIFEST})')
    return found


def schemas_held(paths: Sequence[Path]) -> set[str]:
    held: set[str] = set()
    for path in paths:
        if path.suffix != '.json':
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as exc:
            raise KeepError(f'{path}: is not valid JSON: {exc}') from exc
        for artifact in data if isinstance(data, list) else [data]:
            if isinstance(artifact, dict) and isinstance(artifact.get('schema'), str):
                held.add(artifact['schema'])
    return held


def kept(run_dir: Path) -> list[dict[str, str]]:
    path = run_dir / KEPT
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise KeepError(f'{path}: is not valid JSON: {exc}') from exc
    return data if isinstance(data, list) else []


def keep(
    run_dir: Path,
    produces: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> list['Result']:
    """Save every result the run left that isn't saved yet. Returns the results saved now."""
    from . import notes, results

    done = {entry.get('id', entry.get('key')) for entry in kept(run_dir)}
    saved = []
    for manifest in manifests(run_dir):
        if identity(manifest) in done:
            continue
        record = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
        name = record.get('mason_project') or record['project']
        if manifest.get('as') == 'note':
            try:
                key = notes.save(
                    name, run_dir / manifest['body'], manifest['title'], status='proposed',
                    tags=manifest.get('tags', ()), env=env, now=now,
                    category=manifest.get('category'),
                )  # fmt: skip
            except notes.NoteError as exc:
                raise KeepError(str(exc)) from exc
            result = notes.load(name, key, env)
            saved.append(result)
            _record(run_dir, identity(manifest), key, result.path)
            continue
        data = files(run_dir, manifest)
        if produces and produces[0] not in (held := schemas_held(data)):
            has = ', '.join(sorted(held)) or 'no artifacts'
            raise KeepError(
                f'{manifest["key"]}: the workflow produces {produces[0]}, but the files in '
                f'{MANIFEST} hold {has}'
            )
        body = run_dir / manifest['body'] if 'body' in manifest else None
        comment = run_dir / manifest['comment'] if 'comment' in manifest else None
        try:
            path = results.save(
                run_dir / 'run.json', manifest['key'], data, body, manifest['title'], env, now,
                comment, manifest.get('category'),
            )  # fmt: skip
        except results.ResultError as exc:
            raise KeepError(str(exc)) from exc
        result = results.load(name, path.parent.name, path.name, env)
        saved.append(result)
        _record(run_dir, identity(manifest), manifest['key'], path)
    return saved


def _record(run_dir: Path, identity: str, key: str, path: Path) -> None:
    entries = [*kept(run_dir), {'id': identity, 'key': key, 'path': str(path)}]
    (run_dir / KEPT).write_text(json.dumps(entries, indent=2) + '\n', encoding='utf-8')
