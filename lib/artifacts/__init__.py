"""Artifact contracts.

The engine's, which any workflow may use:

- `finding`: one thing a workflow found.
- `change`: the pull request it opens (the `pull-request` target's contract).
- `review`: a review of a pull request (the `review` target's contract).
- `run`: who started a run, where, and how it ended.
- `result`: what a run leaves for mason to keep (`keep.py`).

and each installed pack's (packs.py).

Each module has `SCHEMA` (the value of the artifact's `schema` field) and `validate(artifact)`,
which returns a list of errors, empty when the artifact is valid. A review is validated against
the PR's unified diff as well, to check its locations.
"""

from typing import Any

from . import (
    change,
    finding,
    keep,
    review,
    run,
)

VALIDATORS = {
    finding.SCHEMA: finding.validate,
    change.SCHEMA: change.validate,
    run.SCHEMA: run.validate,
    keep.SCHEMA: keep.validate,
}


def validate(artifact: Any, diff_text: str | None = None) -> list[str]:
    """Validate any artifact, choosing the validator from its `schema` field."""
    schema = artifact.get('schema') if isinstance(artifact, dict) else None
    if schema == review.SCHEMA:
        if diff_text is None:
            return ['$: a review must be validated against the PR diff (pass --diff)']
        return review.validate(artifact, diff_text)
    from . import packs  # a pack imports this package, so it is looked up only when needed

    every = {**VALIDATORS, **packs.validators()}
    validator = every.get(schema)
    from . import migrate

    if validator is None and migrate.replaced(schema):
        new = migrate.upgrade(artifact).get('schema')
        return [f'$.schema: {schema} is now {new}: run `mason migrate` to rewrite the store']
    if validator is None:
        known = ', '.join(sorted([*every, review.SCHEMA]))
        return [f'$.schema: must be one of {known}, got {schema!r}']
    if diff_text is not None:
        return ['$: --diff only applies to a review']
    if schema in VALIDATORS:
        return validator(artifact)
    try:
        return validator(artifact)
    except Exception as exc:  # a fault in a pack, which mustn't look like the artifact's
        return [
            f"$: {schema}'s validator failed ({type(exc).__name__}: {exc}): a fault in its pack"
        ]
