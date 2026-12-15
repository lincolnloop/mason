"""Small helpers for writing Markdown, copied from mason's own rather than imported, so the
pack depends only on artifacts.api."""

from typing import Any


def measure(finding: dict[str, Any]) -> tuple[int, str]:
    """How big a finding is: its Dependabot alerts; for an error, its events; otherwise how many
    things it cites."""
    refs = finding['source']['refs']
    alerts = sum(1 for ref in refs if ref.startswith('dependabot#'))
    if alerts:
        return alerts, 'alert'
    if finding.get('impact'):
        return finding['impact'].get('events', 0), 'event'
    return len(refs), 'issue'


def quantity(number: int, noun: str, plural: str | None = None) -> str:
    return f'{number} {noun if number == 1 else plural or noun + "s"}'
