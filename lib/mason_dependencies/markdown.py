"""Small helpers for writing Markdown, copied from mason's own rather than imported, so the
pack depends only on artifacts.api."""

from typing import Any


def link(url: str) -> str:
    """A tracking URL as a reader would name it: #N for an issue or PR, the branch for a tree."""
    parts = url.rstrip('/').split('/')
    if len(parts) >= 2 and parts[-2] in ('issues', 'pull') and parts[-1].isdigit():
        return f'#{parts[-1]}'
    if 'tree' in parts:
        branch = '/'.join(parts[parts.index('tree') + 1 :])
        return f'branch [`{branch}`]({url})'
    return f'<{url}>'


def quantity(number: int, noun: str, plural: str | None = None) -> str:
    return f'{number} {noun if number == 1 else plural or noun + "s"}'


def cell(text: str) -> str:
    return text.replace('|', '\\|').replace('\n', ' ')


def month_name(month: str) -> str:
    year, number = month.split('-')
    return f'{MONTH_NAMES[int(number) - 1]} {year}'


def day_name(stamp: str) -> str:
    year, month, day = stamp[:10].split('-')
    return f'{int(day)} {MONTH_NAMES[int(month) - 1]} {year}'


def run_details(run: dict[str, Any]) -> str:
    sha = run['produced_by']['automation_sha']
    sha = sha[:10] + (' with uncommitted changes' if sha.endswith('-dirty') else '')
    produced_by = run['produced_by']
    skill = produced_by['skill'] + (
        f' {produced_by["skill_version"]}' if 'skill_version' in produced_by else ''
    )
    if produced_by.get('skill_source', 'installed') != 'installed':
        skill += f' ({produced_by["skill_source"]})'
    if 'mason_version' in produced_by:
        mason = f'mason {produced_by["mason_version"]} ({sha})'
    else:
        mason = f'mason {sha}'
    return f'{run["started_by"]} ({run["trigger"]}) at {run["started_at"]}, {skill}, {mason}'


MONTH_NAMES = (
    'January',
    'February',
    'March',
    'April',
    'May',
    'June',
    'July',
    'August',
    'September',
    'October',
    'November',
    'December',
)
