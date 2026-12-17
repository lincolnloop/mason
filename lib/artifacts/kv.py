"""What a pack keeps for itself between runs: a small key/value store, one per pack per project.

Results are for people: listed, published, decided on. A pack sometimes needs to remember
something only its own code reads later, such as the runs that stopped for an open pull request,
which a retrospective counts. That is kept here, beside the project's results in the store
(`paths.results`), in one SQLite file, so runs that overlap can't corrupt it and nothing about its
layout is a pack's concern (docs/packs.md §9.1).

It is deliberately small:

- a value is JSON, at most `MAX_VALUE` bytes encoded: enough for a record, not for a document;
- a key is a short path of plain segments (`stopped/<run>`), so a prefix lists a group;
- a pack keeps at most `MAX_KEYS` values in a project, and a value may expire;
- each pack has its own space: a pack's code names itself, and a skill's space is the pack that
  ships its workflow, worked out from its run (`mason kv`), so a skill can't name another's.

mason never reads or migrates the values: their meaning, and their format over time, are the
pack's.
"""

import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import paths

FILE = 'pack-state.sqlite3'
MAX_VALUE = 8 * 1024
MAX_KEYS = 1000
MAX_KEY = 200
KEY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*$')
PACK = re.compile(r'^[a-z][a-z0-9-]*$')
DURATION = re.compile(r'^(\d+)([dhm])$')

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    pack TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    PRIMARY KEY (pack, key)
)
"""


class KVError(ValueError):
    """A key, value or pack the store refuses, or a store it can't open."""


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now(UTC)).astimezone(UTC)


def _stamp(when: datetime) -> str:
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def duration(text: str) -> timedelta:
    """'30d', '12h' or '45m', as a command takes an expiry."""
    match = DURATION.match(text)
    if not match or int(match.group(1)) == 0:
        raise KVError(
            f'an expiry is a number of days, hours or minutes, as 30d, 12h or 45m: {text!r}'
        )
    amount, unit = int(match.group(1)), match.group(2)
    return {
        'd': timedelta(days=amount),
        'h': timedelta(hours=amount),
        'm': timedelta(minutes=amount),
    }[unit]


def check_key(key: Any) -> str:
    if not isinstance(key, str) or len(key) > MAX_KEY or not KEY.match(key):
        raise KVError(
            f'a key is up to {MAX_KEY} letters, digits, ".", "_" and "-", in segments joined '
            f'by "/" (stopped/<run>): {key!r}'
        )
    return key


def _prefix(prefix: str) -> str:
    if prefix and not KEY.match(prefix.rstrip('/')):
        raise KVError(f'a prefix is the start of a key: {prefix!r}')
    return prefix


class Store:
    """One pack's values in one project's store."""

    def __init__(self, store: str, pack: str, env: Mapping[str, str] | None = None) -> None:
        if not isinstance(pack, str) or not PACK.match(pack):
            raise KVError(f'a pack is named in lower case, as in its Pack: {pack!r}')
        try:
            self.path: Path = paths.results(store, env) / FILE
        except ValueError as exc:
            raise KVError(str(exc)) from exc
        self.store = store
        self.pack = pack

    @contextmanager
    def _db(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        if not write and not self.path.exists():
            # Reading never creates the store: an empty one holds nothing.
            with closing(sqlite3.connect(':memory:')) as empty:
                empty.execute(SCHEMA)
                yield empty
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=30)) as db:
                db.execute(SCHEMA)
                with db:
                    yield db
        except sqlite3.Error as exc:
            raise KVError(f'{self.path}: {exc}') from exc

    def get(self, key: str, default: Any = None, now: datetime | None = None) -> Any:
        """The value, or `default` when there is none or it has expired."""
        check_key(key)
        with self._db() as db:
            row = db.execute(
                'SELECT value FROM kv WHERE pack = ? AND key = ? '
                'AND (expires_at IS NULL OR expires_at > ?)',
                (self.pack, key, _stamp(_now(now))),
            ).fetchone()
        return default if row is None else json.loads(row[0])

    def set(
        self,
        key: str,
        value: Any,
        expires: timedelta | None = None,
        now: datetime | None = None,
    ) -> None:
        """Keep a value, replacing any under the key; with `expires`, only for that long."""
        check_key(key)
        try:
            text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise KVError(f'{key}: the value is not JSON: {exc}') from exc
        if len(text.encode('utf-8')) > MAX_VALUE:
            raise KVError(
                f'{key}: the value is {len(text.encode("utf-8"))} bytes, over {MAX_VALUE}: keep '
                'a record here, and anything larger as a result'
            )
        if expires is not None and expires <= timedelta(0):
            raise KVError(f'{key}: an expiry must be in the future')
        when = _now(now)
        until = None if expires is None else _stamp(when + expires)
        with self._db(write=True) as db:
            db.execute(
                'DELETE FROM kv WHERE pack = ? AND expires_at IS NOT NULL AND expires_at <= ?',
                (self.pack, _stamp(when)),
            )
            exists = db.execute(
                'SELECT 1 FROM kv WHERE pack = ? AND key = ?', (self.pack, key)
            ).fetchone()
            (count,) = db.execute('SELECT COUNT(*) FROM kv WHERE pack = ?', (self.pack,)).fetchone()
            if not exists and count >= MAX_KEYS:
                raise KVError(
                    f'{key}: the {self.pack} pack already keeps {MAX_KEYS} values for '
                    f'{self.store}; delete some, or let them expire'
                )
            db.execute(
                'INSERT OR REPLACE INTO kv (pack, key, value, updated_at, expires_at) '
                'VALUES (?, ?, ?, ?, ?)',
                (self.pack, key, text, _stamp(when), until),
            )

    def delete(self, key: str) -> bool:
        """Remove a value: whether there was one."""
        check_key(key)
        if not self.path.exists():
            return False
        with self._db(write=True) as db:
            cursor = db.execute('DELETE FROM kv WHERE pack = ? AND key = ?', (self.pack, key))
        return cursor.rowcount > 0

    def keys(self, prefix: str = '', now: datetime | None = None) -> list[str]:
        """The keys held, in order; with a prefix, those that start with it."""
        return [key for key, _, _ in self.entries(prefix, now)]

    def entries(
        self, prefix: str = '', now: datetime | None = None
    ) -> list[tuple[str, str, str | None]]:
        """(key, when it was set, when it expires or None) for each value held, in key order."""
        _prefix(prefix)
        with self._db() as db:
            rows = db.execute(
                'SELECT key, updated_at, expires_at FROM kv WHERE pack = ? '
                'AND (expires_at IS NULL OR expires_at > ?) ORDER BY key',
                (self.pack, _stamp(_now(now))),
            ).fetchall()
        return [(k, u, e) for k, u, e in rows if k.startswith(prefix)]


def store(store: str, pack: str, env: Mapping[str, str] | None = None) -> Store:
    """A pack's values for one project (`api.store_name` names the project's store)."""
    return Store(store, pack, env)
