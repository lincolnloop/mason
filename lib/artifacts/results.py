"""What workflows produce, kept by mason as the master copy, and published from there
(docs/workflows.md §7).

A result is a directory under the project's results directory (`paths.results`), named by the
workflow and a key the workflow chooses (a month, a period):

    results/dependency-report/2026-10/
      meta.json        title, the file to publish, when it was saved, the run that saved it
      report.md        the files the run saved, its data among them
      report.json
      run.json         the run that produced it
      published.json   each copy made of it: target, where, when, the version it was made from
      previous/<run>/  an earlier version, kept when a later run saves the same key

The master is this directory until the developer removes it. Everything published is a copy,
and a result can be published to several places. Each publish is recorded, so `mason results`
shows where a result went and which copies are older than the master.
"""

import difflib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import credentials, detect, discussions, packs, paths, posts, schedules, targets, validate

KEY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
META, PUBLISHED, RUN, PREVIOUS = 'meta.json', 'published.json', 'run.json', 'previous'
# What a person decided about the result's findings (approvals.py): kept across versions, since
# each decision says which version of a finding it was about.
DECISIONS = 'decisions.json'
# Publishes that failed, by target, until one to the same target succeeds: `mason inbox` lists
# them. Kept across versions, as `published.json` is.
FAILED = 'failed.json'
# The files a result keeps for itself, beside the ones its run saved.
OWN = (META, PUBLISHED, RUN, DECISIONS, FAILED)
# The longest body (or comment) GitHub takes for an issue, a pull request, a discussion or a
# review. A body's length is its target's limit, checked when publishing: a result too long for
# one target is still kept, and can go to another.
GITHUB_BODY_LIMIT = 65_536
GITHUB_TARGETS = ('issue', 'discussion', 'pull-request', 'review')
# Targets: `discussion[:<category>]` (the workflow's `category` setting when none is given),
# `issue` (in the project, with the `automation` label), `file:<directory>`, `pdf:<directory>`,
# `review` and `pull-request` (targets.py).
TARGETS = targets.KINDS
LABEL = 'automation'
# Replaced when published again: nobody replies to a file, and an issue's or a pull request's
# body is replaced.
REPLACED = ('file', 'pdf', 'issue', 'pull-request')
REVIEW = targets.NEEDS['review']
# The review a `review` target posts: the GitHub API payload the run rendered beside review.json.
PAYLOAD = 'payload.json'


Gh = Callable[..., str]


class ResultError(Exception):
    pass


def _now(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).strftime('%Y-%m-%dT%H:%M:%SZ')


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        raise ResultError(f'{path}: is not valid JSON: {exc}') from exc


def read_json(path: Path) -> Any:
    """A JSON file in the store: None when it doesn't exist, refused when it isn't JSON."""
    return _json(path)


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def directory(repo: str, workflow: str, key: str, env: Mapping[str, str] | None = None) -> Path:
    if not KEY.fullmatch(key) or not KEY.fullmatch(workflow):
        raise ResultError(f'{workflow}/{key}: a workflow and key are letters, digits, . _ and -')
    try:
        return paths.results(repo, env) / workflow / key
    except ValueError as exc:
        raise ResultError(str(exc)) from exc


def save(
    run_file: Path,
    key: str,
    files: Sequence[Path],
    body: Path | None,
    title: str,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
    comment: Path | None = None,
    category: str | None = None,
    continues: str | None = None,
) -> Path:
    """Save a run's output as the result for `key`, keeping any earlier version. Every JSON file
    that is an artifact is validated first; nothing is saved if one is invalid. `category` is
    this result's own label, over its workflow's. A result with no `body` holds data only: it is
    kept, and a target that publishes a body refuses it. `continues` is the key of an earlier
    result of the workflow that this one carries on from: its issue is closed when this one's is
    opened (`_issue`)."""
    record = _json(run_file)
    if not isinstance(record, dict) or record.get('schema') != 'run/1':
        raise ResultError(f'{run_file}: is not a run record (run.json)')
    if errors := validate(record):
        raise ResultError(f'{run_file}: {errors[0]}')
    if not title.strip():
        raise ResultError('--title is empty')
    if continues is not None and (continues == key or not KEY.fullmatch(continues)):
        raise ResultError(f'continues: {continues!r} is not the key of an earlier result')
    if body is None and not files:
        raise ResultError('a result holds a body, data files, or both: it was given neither')
    if body is not None and body not in files:
        files = [*files, body]
    if comment is not None and comment not in files:
        files = [*files, comment]
    # A review is checked against the diff it was written for, which the result keeps with it.
    diffs = [p for p in files if p.suffix == '.diff' and p.is_file()]
    diff_text = diffs[0].read_text(encoding='utf-8') if diffs else None
    for path in files:
        if not path.is_file():
            raise ResultError(f'{path}: does not exist')
        if path.name in OWN:
            raise ResultError(f'{path}: {path.name} is a name the result keeps for itself')
        if path.suffix == '.json':
            data = _json(path)
            for artifact in data if isinstance(data, list) else [data]:
                if isinstance(artifact, dict) and 'schema' in artifact:
                    is_review = artifact.get('schema') == REVIEW
                    if is_review and diff_text is None:
                        raise ResultError(
                            f'{path}: a review is kept with the diff it was checked against: '
                            'add the PR diff (pr.diff) to the files'
                        )
                    if errors := validate(artifact, diff_text if is_review else None):
                        raise ResultError(f'{path}: {len(errors)} error(s): {errors[0]}')
    if len({p.name for p in files}) != len(files):
        raise ResultError('two files have the same name')
    workflow = record['produced_by']['skill']
    # The project's name in mason, which the run records when it isn't its repository's.
    target = directory(record.get('mason_project') or record['project'], workflow, key, env)
    if target.exists():
        old = _json(target / META) or {}
        kept = target / PREVIOUS / str(old.get('run', 'unknown'))
        number = 1
        while kept.exists():  # the same run saved the key twice: keep both
            number += 1
            kept = kept.with_name(f'{str(old.get("run", "unknown"))}-{number}')
        kept.mkdir(parents=True)
        for item in target.iterdir():
            if item.name not in (PREVIOUS, PUBLISHED, DECISIONS, FAILED):
                shutil.move(str(item), kept / item.name)
    target.mkdir(parents=True, exist_ok=True)
    for path in files:
        shutil.copy2(path, target / path.name)
    shutil.copy2(run_file, target / RUN)
    write_json(
        target / META,
        {
            'workflow': workflow,
            'key': key,
            'title': title.strip(),
            **({'body': body.name} if body is not None else {}),
            **({'comment': comment.name} if comment is not None else {}),
            **({'category': category} if category is not None else {}),
            **({'continues': continues} if continues is not None else {}),
            'saved_at': _now(now),
            'run': record['id'],
        },
    )
    return target


@dataclass
class Result:
    repo: str
    workflow: str
    key: str
    path: Path
    meta: dict[str, Any]
    published: list[dict[str, Any]]

    def stale(self) -> list[dict[str, Any]]:
        """Copies made from an earlier version than the master."""
        return [p for p in self.published if p.get('version') != self.meta.get('saved_at')]

    def body(self) -> str | None:
        """The body to publish, or None for a result that holds data only."""
        name = self.meta.get('body')
        return None if name is None else (self.path / name).read_text(encoding='utf-8')


def load(repo: str, workflow: str, key: str, env: Mapping[str, str] | None = None) -> Result:
    path = directory(repo, workflow, key, env)
    meta = _json(path / META)
    if not isinstance(meta, dict):
        raise ResultError(
            f'no result {workflow}/{key} for {repo} (`mason results --project {repo}`)'
        )
    published = _json(path / PUBLISHED) or []
    return Result(repo, workflow, key, path, meta, published)


def listing(
    repo: str,
    workflow: str | None = None,
    env: Mapping[str, str] | None = None,
    within: str | None = None,
) -> list[Result]:
    """A project's results; with `within`, only those keyed by a period inside it (the weeks
    of a month, by the rule in `schedules.within`), for a workflow that consolidates them."""
    if within is not None:
        schedules.from_key(within)
    try:
        root = paths.results(repo, env)
    except ValueError as exc:
        raise ResultError(str(exc)) from exc
    found = []
    for meta in sorted(root.glob(f'{workflow or "*"}/*/{META}')):
        key = meta.parent.name
        if within is not None and not _inside(key, within):
            continue
        found.append(load(repo, meta.parent.parent.name, key, env))
    return found


def latest(repo: str, workflow: str, env: Mapping[str, str] | None = None) -> Result:
    """A workflow's most recently saved result for the project."""
    found = listing(repo, workflow, env)
    if not found:
        raise ResultError(
            f'no {workflow} result for {repo} yet (`mason results --project {repo}` lists them)'
        )
    return max(found, key=lambda r: (r.meta.get('saved_at', ''), r.key))


def artifacts(result: Result, schema: str) -> list[dict[str, Any]]:
    """The artifacts of one schema a result holds, from its JSON files in name order: how one
    workflow hands its result to another (docs/workflows.md §7.3). Refused, naming the schemas
    it does hold, when it has none of this one, so a reader never works from the wrong version
    of a contract."""
    found: list[dict[str, Any]] = []
    held: set[str] = set()
    for path in sorted(result.path.glob('*.json')):
        if path.name in OWN:
            continue
        data = _json(path)
        for artifact in data if isinstance(data, list) else [data]:
            if isinstance(artifact, dict) and isinstance(artifact.get('schema'), str):
                held.add(artifact['schema'])
                if artifact['schema'] == schema:
                    found.append(artifact)
    if not found:
        has = ', '.join(sorted(held)) or 'no artifacts'
        from . import migrate

        hint = '; run `mason migrate` to rewrite it' if any(map(migrate.replaced, held)) else ''
        raise ResultError(f'{result.workflow}/{result.key} has no {schema}: it holds {has}{hint}')
    return found


def file(result: Result, name: str) -> str:
    """One of the files the run kept in the result, by its name: data a later workflow reads that
    has no schema of its own, such as the Sentry events a triage read."""
    path = result.path / name
    if Path(name).name != name or name in OWN or not path.is_file():
        kept = sorted(p.name for p in result.path.iterdir() if p.is_file() and p.name not in OWN)
        raise ResultError(
            f'{result.workflow}/{result.key} has no file {name!r}: it keeps {", ".join(kept)}'
        )
    return path.read_text(encoding='utf-8')


def version(result: Result, saved_at: str) -> Path | None:
    """The directory of the result's version saved at `saved_at`: the master, or one kept under
    `previous/`. None when that version is no longer kept."""
    if result.meta.get('saved_at') == saved_at:
        return result.path
    for meta in sorted((result.path / PREVIOUS).glob(f'*/{META}')):
        found = _json(meta)
        if isinstance(found, dict) and found.get('saved_at') == saved_at:
            return meta.parent
    return None


def versions(result: Result) -> list[tuple[str, Path]]:
    """Every kept version, as (saved_at, directory), oldest first; the master last."""
    found = []
    for meta in (result.path / PREVIOUS).glob(f'*/{META}'):
        data = _json(meta)
        if isinstance(data, dict) and isinstance(data.get('saved_at'), str):
            found.append((data['saved_at'], meta.parent))
    return [*sorted(found), (result.meta['saved_at'], result.path)]


def show(result: Result, category: str | None = None) -> str:
    """The result's body, under what it is and where it went."""
    meta = result.meta
    header = [
        f'# {meta["title"]}',
        '',
        f'{result.workflow}/{result.key} · saved {meta["saved_at"]} · run {meta.get("run", "?")}',
    ]
    if category:
        header.append(f'Category: {category}')
    if earlier := len(versions(result)) - 1:
        header.append(f'Earlier versions: {earlier} (`mason results diff`)')
    for copy in result.published:
        header.append(f'Published: {copy["target"]}: {copy["where"]} ({copy["at"]})')
    body = result.body()
    if body is None:
        kept = sorted(p.name for p in result.path.iterdir() if p.is_file() and p.name not in OWN)
        body = f'No body: this result holds data only ({", ".join(kept)}).\n'
    return '\n'.join(header) + '\n\n---\n\n' + body


def diff(result: Result, since: str | None = None) -> str:
    """The body's changes since the version saved at `since`, or since the one before the
    master. Refused when there is no such version."""
    kept = versions(result)
    if since is None:
        if len(kept) < 2:
            raise ResultError(f'{result.workflow}/{result.key} has no earlier version')
        since, old = kept[-2]
    else:
        old = version(result, since)
        if old is None:
            have = ', '.join(s for s, _ in kept)
            raise ResultError(f'no version saved at {since}: there are {have}')
    old_meta = _json(old / META) or {}
    before = (old / old_meta['body']).read_text(encoding='utf-8') if old_meta.get('body') else ''
    after = result.body() or ''
    lines = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f'{result.workflow}/{result.key} {since}',
        tofile=f'{result.workflow}/{result.key} {result.meta["saved_at"]}',
    )  # fmt: skip
    return ''.join(lines) or 'No change to the body.\n'


def covered(found: Sequence[Result], period: str) -> bool:
    """Whether a result is for `period`: keyed by it, keyed by a period that holds it (a
    month's assessment, saved by daily runs), or saved by a run started for it."""
    try:
        wanted = schedules.from_key(period)
    except schedules.ScheduleError:
        return any(r.key == period for r in found)
    for result in found:
        if result.key == period:
            return True
        try:
            outer = schedules.from_key(result.key)
        except schedules.ScheduleError:
            outer = None
        if outer is not None and outer.start <= wanted.start < outer.end:
            return True
        record = _json(result.path / RUN)
        if isinstance(record, dict) and record.get('period') == period:
            return True
    return False


def _held(folder: Path, schema: str) -> dict[str, Any] | None:
    for path in sorted(folder.glob('*.json')):
        if path.name in OWN:
            continue
        data = _json(path)
        for artifact in data if isinstance(data, list) else [data]:
            if isinstance(artifact, dict) and artifact.get('schema') == schema:
                return artifact
    return None


def changes_since(result: Result, saved_at: str) -> str | None:
    """What changed between the version saved at `saved_at` and the master, rendered now
    (docs/workflows.md §8.2): so a copy published later than the result was saved says what
    changed since *that* copy. '' when nothing did; None when the result's data has no such
    renderer, or the version is no longer kept."""
    old = version(result, saved_at)
    run_record = _json(result.path / RUN)
    if old is None or not isinstance(run_record, dict):
        return None
    for schema, renderer in packs.changes().items():
        current, previous = _held(result.path, schema), _held(old, schema)
        if current is not None and previous is not None:
            return renderer(previous, current, run_record)
    return None


def due(
    repo: str,
    workflow: str,
    setting: Any,
    now: datetime,
    env: Mapping[str, str] | None = None,
) -> list[tuple[Result, str]]:
    """The copies a `publish` setting's schedules make due now: for each scheduled target, the
    result for the period its schedule most recently closed, when that target has no copy of it
    yet. A period with no result has nothing to publish."""
    found = []
    for target, schedule in targets.scheduled(setting):
        try:
            result = load(repo, workflow, targets.last_closed(schedule, now), env)
        except ResultError:
            continue
        if not any(copy['target'] == target for copy in result.published):
            found.append((result, target))
    return found


def _inside(key: str, outer: str) -> bool:
    try:
        period = schedules.from_key(key)
    except schedules.ScheduleError:
        return False
    return key in schedules.within(outer, period.interval)


def render(
    found: Sequence[Result],
    wanted: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    category: Callable[[Result], str | None] | None = None,
) -> str:
    """Each result and its copies. `wanted` is each workflow's `publish` setting, as (target,
    when) pairs, so a target with no copy yet is shown with when it will get one. With
    `category`, results are grouped under their labels, those with none last."""
    if not found:
        return 'No results saved yet.\n'
    if category is not None:
        labels = {id(r): category(r) for r in found}
        groups = sorted({labels[id(r)] for r in found}, key=lambda c: (c is None, c or ''))
        if groups != [None]:
            return ''.join(
                f'[{group or "no category"}]\n'
                + render([r for r in found if labels[id(r)] == group], wanted)
                for group in groups
            )
    lines = []
    for result in found:
        made = {copy['target'] for copy in result.published}
        missing = [(t, at) for t, at in (wanted or {}).get(result.workflow, ()) if t not in made]
        stale = {id(p) for p in result.stale()}
        lines.append(
            f'{result.workflow}/{result.key}  {result.meta["title"]}  '
            f'(saved {result.meta["saved_at"]})'
        )
        for copy in result.published:
            note = '  older than the master' if id(copy) in stale else ''
            lines.append(f'  {copy["target"]}: {copy["where"]} ({copy["at"]}){note}')
        for target, when in missing:
            lines.append(f'  {target}: not published yet ({when})')
        if not result.published and not missing:
            lines.append('  not published')
    return '\n'.join(lines) + '\n'


def publish(
    result: Result,
    target: str,
    gh: Gh,
    category: str | None = None,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
    repo: str | None = None,
) -> str:
    """Make a copy of the result at `target`, and record it. Returns where it went. A GitHub
    target goes to `repo`, the project's repository (`project.repo_of`): by default the one its
    run was for, else the project's own name. A publish that fails is recorded with the result
    (`failed.json`), for `mason inbox`, and raised; the result stays kept. One that succeeds
    clears the target's failures."""
    try:
        where = _publish(result, target, gh, category, now, repo)
    except Exception as exc:
        _failed(result, target, exc, now)
        raise
    failed = [f for f in _failures_or_none(result) if f['target'] != target]
    if failed:
        write_json(result.path / FAILED, failed)
    else:
        (result.path / FAILED).unlink(missing_ok=True)
    return where


def failures(result: Result) -> list[dict[str, Any]]:
    """The targets the result's latest publish to failed, with when and why."""
    found = _json(result.path / FAILED)
    if found is None:
        return []
    if not isinstance(found, list) or not all(
        isinstance(f, dict) and isinstance(f.get('target'), str) for f in found
    ):
        raise ResultError(f'{result.path / FAILED}: must be a list of failed publishes')
    return found


def _failures_or_none(result: Result) -> list[dict[str, Any]]:
    """As `failures`, for rewriting the file: one that can't be read is replaced."""
    try:
        return failures(result)
    except ResultError:
        return []


def _failed(result: Result, target: str, exc: Exception, now: datetime | None) -> None:
    why = (str(exc).strip() or type(exc).__name__).splitlines()[0][:500]
    entry = {'target': target, 'at': _now(now), 'version': result.meta['saved_at'], 'error': why}
    kept = [f for f in _failures_or_none(result) if f['target'] != target]
    write_json(result.path / FAILED, [*kept, entry])


def _posted(result: Result, body: str) -> str:
    """The body as posted on GitHub: for people, with one hidden line referring back to the
    result in the store, which is where a workflow reads what mason posted (`posts`)."""
    reference = posts.reference(result.workflow, result.key, result.meta.get('run'))
    return f'{body.rstrip()}\n\n{reference}\n'


def _too_long(text: str, what: str) -> None:
    if len(text) > GITHUB_BODY_LIMIT:
        raise ResultError(
            f'the {what} is {len(text)} characters; GitHub allows {GITHUB_BODY_LIMIT}. The result '
            'is kept: publish it elsewhere, or shorten the body and keep it again'
        )


def _publish(
    result: Result,
    target: str,
    gh: Gh,
    category: str | None,
    now: datetime | None,
    repo: str | None,
) -> str:
    run_record = _json(result.path / RUN)
    remote = repo or (
        run_record['project'] if isinstance(run_record, dict) and 'project' in run_record
        else result.repo
    )  # fmt: skip
    if problem := targets.check_target(target):
        raise ResultError(problem)
    kind, _, argument = target.partition(':')
    before = next((p for p in result.published if p['target'] == target), None)
    body = result.body()
    if body is None and kind != 'review':
        raise ResultError(
            f'{target}: {result.workflow}/{result.key} holds data only, with no body to publish'
        )
    posted = _posted(result, body or '')
    if kind in GITHUB_TARGETS and kind != 'review':
        _too_long(posted, f'{kind} body')
    if kind == 'issue' and result.meta.get('comment'):
        _too_long(file(result, result.meta['comment']), 'issue comment')
    if kind == 'discussion':
        category = argument or category
        if not category:
            raise ResultError('discussion: name the category (discussion:<category>)')
        try:
            where = discussions.post(gh, remote, category, result.meta['title'], posted)
        except discussions.DiscussionError as exc:
            raise ResultError(str(exc)) from exc
    elif kind in ('issue', 'review', 'pull-request'):
        with tempfile.TemporaryDirectory() as tmp:
            body_file = Path(tmp) / 'body.md'
            body_file.write_text(posted, encoding='utf-8')
            if kind == 'issue':
                where = _issue(result, gh, remote, before, body_file)
            elif kind == 'review':
                where = _review(result, gh, remote, before, Path(tmp))
            else:
                where = _pull_request(result, gh, remote, before, body_file)
    else:
        folder = folder_of(result.repo, argument)
        name = f'{result.repo.replace("/", "-")}-{result.workflow}-{result.key}'
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if kind == 'pdf':
                where = str(_pdf(result.path / result.meta['body'], folder / f'{name}.pdf'))
            else:
                copy = folder / f'{name}.md'
                copy.write_text(body or '', encoding='utf-8')
                where = str(copy)
        except OSError as exc:
            raise ResultError(f'{target}: {exc}') from exc
    result.published = [
        p for p in result.published if not (p['target'] == target and kind in REPLACED)
    ]
    result.published.append(
        {'target': target, 'where': where, 'at': _now(now), 'version': result.meta['saved_at']}
    )
    write_json(result.path / PUBLISHED, result.published)
    return where


def folder_of(project: str, argument: str, env: Mapping[str, str] | None = None) -> Path:
    """Where a `file:` or `pdf:` target publishes a project's result: under its group's folder
    (`[publish] folder` in the group's settings), never anywhere else, so a target copied from
    another group's project can't put one client's report in another's folder. A relative
    directory is taken from the group's folder."""
    group = project.split('/')[0]
    try:
        root = credentials.publish_folder(group, env)
    except credentials.CredentialError as exc:
        raise ResultError(str(exc)) from exc
    if root is None:
        raise ResultError(
            f"file: and pdf: targets publish under the group's folder: set [publish] folder in "
            f'{paths.group_settings(group, env)}'
        )
    folder = Path(argument).expanduser()
    folder = folder if folder.is_absolute() else root / folder
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ResultError(f"{argument} is outside group {group}'s folder, {root}")
    return folder


def _pdf(body: Path, out: Path) -> Path:
    """The body as a PDF, converted with pandoc (`mason doctor` checks for it)."""
    pandoc = shutil.which('pandoc')
    if pandoc is None:
        raise ResultError('pdf: needs pandoc, which is not installed (`mason doctor`)')
    done = subprocess.run(
        [pandoc, str(body), '--from', 'gfm', '-o', str(out)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ResultError(f'pdf: pandoc failed: {done.stderr.strip() or done.returncode}')
    return out


def _issue(result: Result, gh: Gh, repo: str, before: dict[str, Any] | None, body: Path) -> str:
    """Open the result's issue, or, when one is already open under its title, replace its body
    and add a comment on what changed: since the version this target's copy was made from, when
    the result's data says (`changes_since`), else the comment the run saved. A copy already of
    this version is left as it is. The issue is found on GitHub, not in this machine's records,
    so runs on two machines keep one issue."""
    title = result.meta['title']
    found = json.loads(
        gh(
            'issue',
            'list',
            '--repo',
            repo,
            '--label',
            LABEL,
            '--state',
            'open',
            '--search',
            f'in:title "{title}"',
            '--json',
            'number,url,title',
        )  # fmt: skip
        or '[]'
    )
    existing = next((i for i in found if i.get('title') == title), None)
    folder = result.path
    current = result.meta['saved_at']
    if existing is not None and before is not None and before.get('version') == current:
        return existing['url']  # already this version
    if existing is not None and before is not None and before.get('version'):
        if (changed := changes_since(result, before['version'])) is not None:
            _too_long(changed, 'issue comment')
            gh('issue', 'edit', existing['url'], '--body-file', str(body))
            if changed:  # nothing changed: the body says when it was last checked
                with tempfile.TemporaryDirectory() as tmp:
                    comment = Path(tmp) / 'comment.md'
                    comment.write_text(changed, encoding='utf-8')
                    gh('issue', 'comment', existing['url'], '--body-file', str(comment))
            return existing['url']
    if existing is None:
        url = gh(
            'issue', 'create', '--repo', repo, '--title', title, '--label', LABEL,
            '--body-file', str(body),
        ).strip()  # fmt: skip
        if 'comment' in result.meta:
            gh('issue', 'comment', url, '--body-file', str(folder / result.meta['comment']))
        _close_continued(result, gh, repo, url)
        return url
    if 'comment' not in result.meta:
        raise ResultError(
            f'{existing["url"]} is already "{title}". A published issue is not replaced: post a '
            'correction as a comment on it.'
        )
    gh('issue', 'edit', existing['url'], '--body-file', str(body))
    gh('issue', 'comment', existing['url'], '--body-file', str(folder / result.meta['comment']))
    return existing['url']


def _close_continued(result: Result, gh: Gh, repo: str, url: str) -> None:
    """Close the issue of the earlier result this one continues (`continues`), pointing at the
    new one: only an issue mason published for that result, in this repository, and still open.
    The agent asks for it by naming the result; it never closes an issue itself."""
    key = result.meta.get('continues')
    if not key:
        return
    try:
        earlier = load(result.repo, result.workflow, key)
    except ResultError:
        return
    # The new issue's repository, as GitHub (or GitHub Enterprise) addresses it.
    prefix = url.split('/issues/')[0] + '/issues/'
    for copy in earlier.published:
        where = str(copy.get('where', ''))
        if copy.get('target') != 'issue' or not where.startswith(prefix):
            continue
        state = json.loads(gh('issue', 'view', where, '--json', 'state') or '{}').get('state')
        if state == 'OPEN':
            gh('issue', 'close', where, '--comment', f'Continued in {url}.')


def _review(result: Result, gh: Gh, repo: str, before: dict[str, Any] | None, tmp: Path) -> str:
    """Post the review the result holds on its pull request, once. GitHub refuses a payload
    bound to a head the pull request has moved on from, so a review of an old head is never
    posted."""
    review = artifacts(result, targets.NEEDS['review'])[0]
    if before is not None:
        if before.get('version') == result.meta['saved_at']:
            return before['where']
        raise ResultError(
            f'{result.workflow}/{result.key}: its review is already posted ({before["where"]}): a '
            'later review of the pull request is a new result'
        )
    payload = result.path / PAYLOAD
    if not payload.is_file():
        raise ResultError(
            f'{result.workflow}/{result.key}: a review is published from {PAYLOAD} '
            '(`mason render-review --payload`), and the result has none'
        )
    sent = _json(payload)
    if not isinstance(sent, dict):
        raise ResultError(f'{payload}: is not a review payload')
    sent.pop('inline', None)  # kept for the retrospective, not GitHub's
    sent['body'] = _posted(result, str(sent.get('body', '')))
    _too_long(sent['body'], 'review comment')
    payload = tmp / PAYLOAD
    write_json(payload, sent)
    posted = gh(
        'api', '--method', 'POST', f'repos/{repo}/pulls/{review["pr"]}/reviews',
        '--input', str(payload),
    )  # fmt: skip
    try:
        return json.loads(posted)['html_url']
    except (json.JSONDecodeError, KeyError, TypeError):
        return f'https://github.com/{repo}/pull/{review["pr"]}'


def _pull_request(
    result: Result, gh: Gh, project: str, before: dict[str, Any] | None, body: Path
) -> str:
    """Push the branch the change names and open its pull request, in the repository it names
    (the project's, or the skills' own for a skill change), or, when one is already open from
    that branch, replace its body. mason pushes, as the project's identity: a session can't. A
    change with a check that ran nowhere is opened as a draft, so whoever merges leaves it alone.
    Only the project's own pull requests carry the `automation` label, which other repositories
    may not have."""
    change = artifacts(result, targets.NEEDS['pull-request'])[0]
    repo, branch = change['project'], change['branch']
    if repo != project and repo not in skill_repositories():
        raise ResultError(
            f"the change is for {repo}, which is neither the project's repository ({project}) "
            "nor one mason's or a pack's skills come from: mason opens it nowhere else"
        )
    PUSH(result.repo, change, repo)
    found = json.loads(
        gh(
            'pr',
            'list',
            '--repo',
            repo,
            '--head',
            branch,
            '--state',
            'open',
            '--json',
            'number,url',
        )  # fmt: skip
        or '[]'
    )
    if found:
        url = found[0]['url']
        if before is None or before.get('version') != result.meta['saved_at']:
            gh('pr', 'edit', url, '--body-file', str(body))
        return url
    draft = any(check.get('result') == 'skipped' for check in change.get('verified', []))
    label = ['--label', LABEL] if repo == project else []
    return gh(
        'pr', 'create', '--repo', repo, '--head', branch, '--title', result.meta['title'],
        '--body-file', str(body), *label, *(['--draft'] if draft else []),
    ).strip()  # fmt: skip


def skill_repositories() -> set[str]:
    """The GitHub repositories mason's and the installed packs' skills come from: where a skill
    change may open a pull request."""
    from . import version

    urls = []
    try:
        urls.append(version.source_url())
    except version.VersionError:
        pass
    for origin in packs.installed().origins.values():
        try:
            urls.append(version.pack_source(origin.read_text('direct_url.json'))[0])
        except version.VersionError:
            continue
    found = set()
    for url in urls:
        if match := detect.GITHUB_REMOTE.match(url):
            found.add(match.group(1))
    return found


def push_branch(
    project: str, change: dict[str, Any], repo: str, run: Callable[..., Any] = subprocess.run
) -> None:
    """Push the change's commit (`head_sha`) to its branch in `repo`, as the project's identity
    and over HTTPS (credentials.github_env), from whichever of the run's git directories, mason's
    clone or the developer's checkout holds it. Never forced: a branch that has moved on is
    refused, so a run never adds to someone's pull request."""
    sha, branch = change['head_sha'], change['branch']
    try:
        env = credentials.github_env(project)
        identity = credentials.load(project)
    except credentials.CredentialError as exc:
        raise ResultError(str(exc)) from exc
    run_dir = paths.runs(project) / change['run']
    places = (
        sorted(d for d in run_dir.iterdir() if (d / '.git').exists()) if run_dir.is_dir() else []
    )
    places.append(paths.clone(project))
    if isinstance(checkout := _settings_path(project), Path):
        places.append(checkout)
    for place in places:
        found = run(
            ['git', '-C', str(place), 'cat-file', '-e', f'{sha}^{{commit}}'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        if found.returncode == 0:
            break
    else:
        raise ResultError(f'{sha}: no git directory of run {change["run"]} holds the commit')
    pushed = run(
        [
            'git', '-C', str(place), 'push', '--quiet',
            credentials.repo_url(repo, identity.host), f'{sha}:refs/heads/{branch}',
        ],
        capture_output=True, text=True, check=False, env=env,
    )  # fmt: skip
    if pushed.returncode != 0:
        raise ResultError(f'git push of {branch} to {repo} failed: {pushed.stderr.strip()}')


def _settings_path(project: str) -> Path | None:
    """The developer's own checkout of the project (`[repo] path`), if its settings name one."""
    from . import project as settings

    try:
        value = settings.settings(project).get('repo', {}).get('path')
    except settings.ConfigError:
        return None
    return Path(value).expanduser() if isinstance(value, str) else None


# How a pull request's branch is pushed: replaced in tests.
PUSH = push_branch


def remove(result: Result) -> str:
    """Delete the master. Published copies are left where they are."""
    shutil.rmtree(result.path)
    copies = ''.join(f'\n- {p["target"]}: {p["where"]}' for p in result.published)
    left = f' Its published copies are left in place:{copies}' if copies else ''
    return f'Removed {result.workflow}/{result.key}.{left}\n'
