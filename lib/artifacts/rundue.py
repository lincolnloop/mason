"""Run whatever is due, across every project: `mason run-due`, the one command a scheduler
starts (docs/workflows.md §11.5).

A scheduler (cron, a systemd timer, a GitHub Actions schedule) only has to start this regularly;
mason decides what to run from each workflow's schedule and the ledger. So changing a schedule
never means editing a timer, and an overdue workflow means something is wrong, not that nobody
wrote a timer for it.

For each enabled, scheduled workflow of each active project, the open periods (due, overdue,
or failed fewer than `RETRIES` times) are run oldest first, unattended, one at a time:

- `catch_up = 'all'` (reports, where every period matters) runs each open period;
- `catch_up = 'latest'` (checks, where only the current state matters) runs the latest, and
  records the older ones as skipped, superseded by it.

A workflow whose lock is held (a run in progress) is left alone until the next start. A change
workflow that acts only on approved findings, with none approved, isn't started: its period is
recorded as skipped, so no agent runs to find nothing to do.

Before starting anything, it checks that `gh` and the agent are signed in. A heartbeat that
fires while the keyring is still locked, or after the agent's sign-in has expired, starts
nothing: the periods stay due, and `mason inbox` says the runs are waiting on authentication
until a later start finds both signed in. What each run did is read from its own record, not
from how the agent exited.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from . import approvals, doctor, ledger, lock, paths, project, results, skills

RETRIES = 2
# Written when a start found a sign-in missing, and removed when one finds both: what `mason
# inbox` reads to say the runs are waiting on authentication.
WAITING = 'waiting-on-authentication.json'


@dataclass
class Planned:
    repo: str
    workflow: str
    period: str
    # Older periods a 'latest' workflow's run supersedes; recorded as skipped when it runs.
    superseded: list[str]


def plan(
    repos: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
    record: bool = False,
) -> tuple[list[Planned], list[str]]:
    """What to run now, and notes on what is left alone and why. With `record`, the periods of
    a change workflow with nothing approved are recorded as skipped."""
    now = now or datetime.now()
    todo, notes = [], []
    reads: dict[tuple[str, str], tuple[str, ...]] = {}
    for row in ledger.overview(repos, env, now):
        if not row.open:
            continue
        skill = skills.resolve(row.workflow, project.skill_paths(row.repo, env), env)
        spec = skill.workflow if skill else None
        if spec is None:
            continue
        if spec.needs_pr:
            notes.append(f'{row.repo} {row.workflow}: acts on one PR; not run on a schedule')
            continue
        if lock.path(paths.project_state(row.repo, env), row.workflow).exists():
            notes.append(f'{row.repo} {row.workflow}: a run is in progress')
            continue
        known = ledger.facts(row.repo, row.workflow, env)
        open_slots = []
        for s in row.open:
            if s.state == ledger.BLOCKED:
                notes.append(f'{row.repo} {row.workflow} {s.key}: {s.detail}')
                continue
            if s.state == ledger.FAILED and known.failures.get(s.key, 0) > RETRIES:
                notes.append(
                    f'{row.repo} {row.workflow} {s.key}: failed {known.failures[s.key]} times; '
                    'left for a person (mason inbox)'
                )
                continue
            open_slots.append(s)
        if not open_slots:
            continue
        if spec.acts_on and spec.approval == approvals.EACH:
            try:
                approved = approvals.actionable(row.repo, row.workflow, spec, env)
            except (approvals.ApprovalError, results.ResultError) as exc:
                notes.append(f'{row.repo} {row.workflow}: {exc}')
                continue
            if not approved:
                for s in open_slots if record else ():
                    ledger.skip(row.repo, row.workflow, s.key, 'no finding approved to act on', env)
                notes.append(f'{row.repo} {row.workflow}: no finding approved to act on')
                continue
        reads[(row.repo, row.workflow)] = spec.reads
        if spec.catch_up == 'latest':
            latest = open_slots[-1]
            todo.append(
                Planned(row.repo, row.workflow, latest.key, [s.key for s in open_slots[:-1]])
            )
        else:
            todo += [Planned(row.repo, row.workflow, s.key, []) for s in open_slots]
    return ordered(todo, reads), notes


def ordered(
    todo: Sequence[Planned], reads: Mapping[tuple[str, str], Sequence[str]]
) -> list[Planned]:
    """The plan with each workflow after the ones it reads that are due in the same project, so
    the upgrades work from the assessment made in the same start. Otherwise in the order given.
    A cycle (two workflows reading each other) keeps the given order for those."""
    left = list(todo)
    done: list[Planned] = []
    while left:
        waiting = {(t.repo, t.workflow) for t in left}
        ready = [
            t
            for t in left
            if not any(
                (t.repo, source) in waiting and source != t.workflow
                for source in reads.get((t.repo, t.workflow), ())
            )
        ]
        if not ready:  # a cycle: take the rest as given
            ready = left
        done += ready
        left = [t for t in left if t not in ready]
    return done


Run = Callable[[Planned], int]


def run_all(todo: Sequence[Planned], start: Run, env: Mapping[str, str] | None = None) -> list[str]:
    """Run each planned period in turn with `start` (which runs `mason run … --unattended`).
    Returns a line for each, saying what the run's own record says it did."""
    lines = []
    for item in todo:
        before = _run_ids(item, env)
        status = start(item)
        succeeded, state = ended(item, sorted(_run_ids(item, env) - before), status, env)
        if succeeded:
            for key in item.superseded:
                ledger.skip(
                    item.repo, item.workflow, key, f'superseded by the run for {item.period}', env
                )
        lines.append(f'{item.repo} {item.workflow} {item.period}: {state}')
    return lines


def _run_ids(item: Planned, env: Mapping[str, str] | None) -> set[str]:
    runs = paths.runs(item.repo, env)
    return {p.name for p in runs.glob(f'*-{item.workflow}')} if runs.is_dir() else set()


def ended(
    item: Planned, started: Sequence[str], status: int, env: Mapping[str, str] | None = None
) -> tuple[bool, str]:
    """Whether the run for a period succeeded, and what to say about it: from the record of
    the run it started, since an agent can exit cleanly from a run that failed, or fail after
    keeping its result."""
    exited = '' if status == 0 else f'; the agent exited with status {status}'
    records = []
    for run_id in started:
        try:
            record = json.loads(
                (paths.runs(item.repo, env) / run_id / 'run.json').read_text(encoding='utf-8')
            )
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict) and record.get('period') in (item.period, None):
            records.append(record)
    if not records:
        return False, f'failed: no run started{exited}'
    record = records[-1]
    saved = ledger.facts(item.repo, item.workflow, env).succeeded.get(item.period) == record['id']
    outcome = record.get('outcome')
    if outcome == 'nothing_to_do':
        return True, f'nothing to do (run {record["id"]}){exited}'
    if outcome == ledger.DONE or saved:
        return True, f'done (run {record["id"]}){exited}'
    if outcome == ledger.FAILED:
        return False, f'failed: run {record["id"]} recorded that it failed{exited}'
    return False, f'failed: run {record["id"]} ended without recording how{exited}'


# --- Signing in ----------------------------------------------------------------------------------

Command = Callable[[Sequence[str]], tuple[int, str]]


def sign_in_problems(claude: str = 'claude', run: Command = doctor._run) -> list[str]:
    """What stops an unattended run signing in: `gh` (its token is in the keyring, which may
    still be locked) and the agent (whose sign-in expires)."""
    problems = []
    if doctor.check_gh_auth(run=run).status != doctor.OK:
        problems.append('gh is not signed in (`gh auth status`; is the keyring unlocked?)')
    status, output = run([claude, 'auth', 'status', '--json'])
    try:
        signed_in = status == 0 and bool(json.loads(output).get('loggedIn'))
    except (json.JSONDecodeError, AttributeError):
        signed_in = False
    if not signed_in:
        problems.append(f'{claude} is not signed in (`{claude} auth status`)')
    return problems


def waiting(env: Mapping[str, str] | None = None) -> dict | None:
    """What the last start was waiting on, or None."""
    try:
        found = json.loads((paths.state_home(env) / WAITING).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None
    return found if isinstance(found, dict) else None


def record_waiting(
    problems: Sequence[str],
    repos: Sequence[str],
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> None:
    """Say the runs of `repos` are waiting on `problems`; with none, that nothing is waiting."""
    path = paths.state_home(env) / WAITING
    if not problems:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = f'{(now or datetime.now(UTC)):%Y-%m-%dT%H:%M:%SZ}'
    record = {'at': stamp, 'problems': list(problems), 'projects': sorted(set(repos))}
    path.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')


def describe(todo: Sequence[Planned], notes: Sequence[str]) -> str:
    lines = [
        f'{t.repo} {t.workflow} {t.period}'
        + (f' (supersedes {", ".join(t.superseded)})' if t.superseded else '')
        for t in todo
    ]
    lines += [f'not run: {n}' for n in notes]
    return '\n'.join(lines) + '\n' if lines else 'Nothing is due.\n'


# --- The heartbeat -------------------------------------------------------------------------------

UNIT = 'mason-run-due'


def cron_line(mason: str, minutes: int, log: str) -> str:
    return f'*/{minutes} * * * * {mason} run-due --trigger cron >> {log} 2>&1'


def systemd_units(mason: str, minutes: int) -> dict[str, str]:
    """A user service that runs `mason run-due`, and a timer that starts it every few minutes.
    It reads no tokens from a file: the agent's is fetched where `config.toml` says, and each
    pack fetches its own (credentials.py)."""
    service = f"""[Unit]
Description=mason: run every workflow period that is due

[Service]
Type=oneshot
# uv's usual install location: a user unit's PATH doesn't include it.
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart={mason} run-due --trigger 'systemd timer {UNIT}.timer'
"""
    timer = f"""[Unit]
Description=mason: start {UNIT}.service every {minutes} minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec={minutes}min
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {f'{UNIT}.service': service, f'{UNIT}.timer': timer}
