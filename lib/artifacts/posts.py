"""What mason put in a post on GitHub, read from the store (docs/workflows.md §8.3).

GitHub is a destination: an issue, a pull request, a discussion or a review is written for
people. What a workflow reads back about a post (the findings an open issue already reports, the
change a pull request made, the review posted on it) comes from mason's store. A post carries one
hidden reference to the result it was published from, the workflow, key and run:

    <!-- mason:result dependency-upgrades/20261214-090000 run 20261214-090000-dependency-upgrades -->

Posts made before 0.7 carried the artifacts themselves, embedded in the markdown (embed.py);
those are still read from the post, since the store may not hold them.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import embed, migrate

if TYPE_CHECKING:
    from . import results

REFERENCE = re.compile(
    r'<!-- mason:result (?P<workflow>[a-z0-9][a-z0-9-]*)/(?P<key>[A-Za-z0-9][A-Za-z0-9._-]*)'
    r'(?: run (?P<run>\d{8}-\d{6}-[a-z0-9][a-z0-9-]*))? -->'
)
# A record a run leaves on a post that is not a result, such as the comment on an open pull
# request a run stopped for: it says the post is mason's, not something a person said.
RECORD = re.compile(r'<!-- mason:run (?P<run>\d{8}-\d{6}-[a-z0-9][a-z0-9-]*) (?P<what>[a-z_]+) -->')


def reference(workflow: str, key: str, run: str | None) -> str:
    """The hidden line that ties a post to the result it was published from: the version a run
    saved, or, for a result no run saved (a note), the result."""
    version = f' run {run}' if run else ''
    return f'<!-- mason:result {workflow}/{key}{version} -->'


def record(run: str, what: str) -> str:
    """The hidden line that marks a post as a run's record, not something a person said."""
    return f'<!-- mason:run {run} {what} -->'


def referenced(markdown: str) -> tuple[str, str, str | None] | None:
    """The (workflow, key, run) a post was published from, or None. The run is None for a
    result no run saved."""
    found = REFERENCE.search(markdown)
    return None if found is None else (found['workflow'], found['key'], found['run'])


def is_masons(markdown: str) -> bool:
    """Whether mason wrote the post: a result, a run's record, or an artifact embedded before
    0.7. What people said is everything else."""
    if REFERENCE.search(markdown) or RECORD.search(markdown):
        return True
    try:
        return bool(embed.extract(markdown))
    except ValueError:
        return False


def artifacts(
    repo: str, markdown: str, env: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """What mason put in a post: the artifacts of the version of the result it was published
    from, and that run's record. A post from before 0.7 gives the artifacts embedded in it. A
    post that isn't mason's, whose result this machine doesn't hold, or whose embedded data is
    damaged gives none: a reader reports it as such rather than stopping."""
    found = referenced(markdown)
    if found is None:
        try:
            return embed.extract(markdown)
        except ValueError:
            return []
    from . import results  # results publishes, adding the reference: imported here

    workflow, key, run = found
    try:
        result = results.load(repo, workflow, key, env)
    except results.ResultError:
        return []
    return held(version(result, run))


def version(result: 'results.Result', run: str | None) -> Path:
    """The directory holding the version of a result one run saved: the result's own, or the
    earlier version kept under `previous/`. The latest, when the run's version isn't kept."""
    from . import results

    if run is None or result.meta.get('run') == run:
        return result.path
    earlier = result.path / results.PREVIOUS / run
    return earlier if earlier.is_dir() else result.path


def held(directory: Path) -> list[dict[str, Any]]:
    """Every artifact in a result's directory, the run record among them, in name order."""
    from . import results

    found: list[dict[str, Any]] = []
    for path in sorted(directory.glob('*.json')):
        if path.name in results.OWN and path.name != results.RUN:
            continue
        try:
            data = results.read_json(path)
        except results.ResultError:
            continue
        for artifact in data if isinstance(data, list) else [data]:
            if isinstance(artifact, dict) and isinstance(artifact.get('schema'), str):
                found.append(artifact)
    # A review was posted with an `inline` setting, kept in its payload, which the
    # retrospective compares (review_outcomes); reviews embedded before 0.7 carried it.
    payload = directory / results.PAYLOAD
    if payload.is_file():
        try:
            inline = (results.read_json(payload) or {}).get('inline')
        except (results.ResultError, AttributeError):
            inline = None
        for artifact in found:
            if artifact['schema'] == results.REVIEW and inline is not None:
                artifact.setdefault('inline', inline)
    return found


def attach(
    repo: str, posts: list[dict[str, Any]], env: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Each post, as `gh` returned it, with what mason put in it under `artifacts`: done when
    collecting, so that what builds on the posts reads no store and stays pure (`of`)."""
    for post in posts:
        post['artifacts'] = artifacts(repo, post.get('body') or '', env)
    return posts


def of(post: dict[str, Any], schema: str | None = None) -> list[dict[str, Any]]:
    """What mason put in a post `attach` has been through; for one it hasn't, the artifacts
    embedded in it. With `schema`, only those of that schema.

    A post keeps the format it was made in, so what it holds is read through the migrations
    (`migrate.upgrade`), as `mason migrate` rewrites the store: a reader sees only the current
    formats."""
    if 'artifacts' in post:
        found = post['artifacts']
    else:
        try:
            found = embed.extract(post.get('body') or '')
        except ValueError:
            found = []
    found = [migrate.upgrade(a) for a in found]
    return [a for a in found if schema is None or a.get('schema') == schema]
