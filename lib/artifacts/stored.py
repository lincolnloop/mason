"""The store, read by a pack's code: its workflows' results, without where or how they are kept.

A pack's commands read what earlier runs kept, such as the triage an investigation follows up,
through these, never through the store's directories (docs/packs.md §9.1). They read only: a
result is kept by its run's manifest and `mason keep`, and a pack's own state is its key/value
store (`kv.py`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import results
from .results import ResultError


@dataclass(frozen=True)
class StoredResult:
    """One kept result, as its latest version holds it."""

    workflow: str
    key: str
    title: str
    # When this version was saved, as artifacts write times (`2026-12-17T10:00:00Z`).
    saved_at: str
    # The run that saved it (`run/1`).
    run: dict[str, Any]
    _result: results.Result = field(repr=False, compare=False)

    def artifacts(self, schema: str) -> list[dict[str, Any]]:
        """Its artifacts of one schema, as `finding/2`. Refused (`ResultError`) when it holds
        none of that schema, naming the ones it does: a reader never works from the wrong
        version of a contract."""
        return results.artifacts(self._result, schema)

    def file(self, name: str) -> str:
        """One of the files its run kept, by name: data with no schema of its own."""
        return results.file(self._result, name)

    def published_to(self, target: str) -> list[str]:
        """Where mason published it to a kind of target (`issue`, `discussion`, `file`, …):
        the address of each copy, as GitHub's URL or a file's path, oldest first. So a workflow
        reads where its earlier results went from the store, not by searching GitHub."""
        kind = target.split(':')[0]
        return [
            str(copy['where'])
            for copy in self._result.published
            if str(copy.get('target', '')).split(':')[0] == kind and copy.get('where')
        ]


def _view(result: results.Result) -> StoredResult:
    run = results.read_json(result.path / results.RUN)
    return StoredResult(
        workflow=result.workflow,
        key=result.key,
        title=str(result.meta.get('title', '')),
        saved_at=str(result.meta.get('saved_at', '')),
        run=run if isinstance(run, dict) else {},
        _result=result,
    )


def stored_results(
    store: str,
    workflow: str,
    within: str | None = None,
    env: Mapping[str, str] | None = None,
) -> list[StoredResult]:
    """A workflow's results for a project, oldest saved first; with `within` (a period key, as
    `2026-11`), only those keyed by a period inside it."""
    found = results.listing(store, workflow, env, within)
    return [_view(r) for r in sorted(found, key=lambda r: (r.meta.get('saved_at', ''), r.key))]


def latest_result(
    store: str, workflow: str, env: Mapping[str, str] | None = None
) -> StoredResult | None:
    """A workflow's most recently saved result for a project, or None before its first."""
    found = stored_results(store, workflow, env=env)
    return found[-1] if found else None


def stored_result(
    store: str, workflow: str, key: str, env: Mapping[str, str] | None = None
) -> StoredResult | None:
    """One result by its key, or None when there is no such result."""
    try:
        return _view(results.load(store, workflow, key, env))
    except ResultError:
        return None


__all__ = ['ResultError', 'StoredResult', 'latest_result', 'stored_result', 'stored_results']
