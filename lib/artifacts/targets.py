"""Where a workflow's result is published, and when (docs/workflows.md §13.4).

A workflow's `publish` setting is a list of targets, each published when the run saves the
result, or a table that says, for each target, when:

    [dependency-assessment.publish]
    issue = 'on-save'                         # when the run saves it
    'discussion:Security' = 'monthly day 1'   # the period just ended's result, on a schedule
    'pdf:~/Reports/acme' = 'manual'           # only by `mason publish`

A target is `issue`, `discussion[:<category>]`, `file:<directory>` or `pdf:<directory>`, for any
result; `review`, which posts a code review on its pull request, for a result holding `review/1`;
or `pull-request`, which opens the pull request for a branch the run pushed, for a result holding
`change/1` (docs/workflows.md §14.2).
"""

from datetime import datetime
from typing import Any

from . import schedules

KINDS = ('discussion', 'issue', 'file', 'pdf', 'review', 'pull-request')
# Targets that publish one kind of result, by the schema it must hold.
NEEDS = {'review': 'review/1', 'pull-request': 'change/1'}
ON_SAVE, MANUAL = 'on-save', 'manual'
HINT = (
    'a target is issue, discussion[:<category>], file:<directory>, pdf:<directory>, review or '
    'pull-request'
)


def parse(value: Any) -> list[tuple[str, str]]:
    """The setting as (target, timing) pairs, in order. Assumes it is valid (`check`)."""
    if not value:
        return []
    if isinstance(value, list):
        return [(target, ON_SAVE) for target in value]
    return [(target, timing) for target, timing in value.items()]


def on_save(value: Any) -> list[str]:
    return [target for target, timing in parse(value) if timing == ON_SAVE]


def scheduled(value: Any) -> list[tuple[str, schedules.Schedule]]:
    return [
        (target, schedules.parse(timing))
        for target, timing in parse(value)
        if timing not in (ON_SAVE, MANUAL)
    ]


def check_target(target: Any) -> str | None:
    """What is wrong with a target, or None."""
    if not isinstance(target, str):
        return f'must be a string, got {type(target).__name__}'
    kind, colon, argument = target.partition(':')
    if kind not in KINDS:
        return f'{target!r}: {HINT}'
    if kind in ('file', 'pdf') and not argument:
        return f'{target!r}: name the directory ({kind}:<directory>)'
    if kind in ('issue', *NEEDS) and colon:
        return f'{target!r}: takes no argument: it goes in the project ({HINT})'
    return None


def check_timing(timing: Any) -> str | None:
    if not isinstance(timing, str):
        return f'must be {ON_SAVE!r}, {MANUAL!r} or a schedule, got {type(timing).__name__}'
    if timing in (ON_SAVE, MANUAL):
        return None
    try:
        schedule = schedules.parse(timing)
    except schedules.ScheduleError as exc:
        return f'{timing!r}: must be {ON_SAVE!r}, {MANUAL!r} or a schedule ({exc})'
    if schedule.interval is None:
        return f'{timing!r}: a target that is never published is {MANUAL!r}'
    return None


def check(value: Any) -> list[tuple[str, str]]:
    """Problems with a `publish` setting, as (where below the setting, problem) pairs."""
    problems: list[tuple[str, str]] = []
    if isinstance(value, list):
        for index, target in enumerate(value):
            if problem := check_target(target):
                problems.append((f'[{index}]', problem))
    elif isinstance(value, dict):
        for target, timing in value.items():
            if problem := check_target(target):
                problems.append((f'.{target}', problem))
            if problem := check_timing(timing):
                problems.append((f'.{target}', problem))
    else:
        problems.append(('', 'must be a list of targets, or a table of target = when'))
    return problems


def last_closed(schedule: schedules.Schedule, now: datetime) -> str:
    """The key of the period whose copy the schedule most recently made due: a target published
    `monthly day 1` gets the month just ended, as a report does (`schedules.slot`)."""
    assert schedule.interval is not None
    period = schedules.containing(now, schedule.interval).previous()
    while schedules.slot(schedule, 'report', period).due > now:
        period = period.previous()
    return period.key
