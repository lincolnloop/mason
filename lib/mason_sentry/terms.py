"""What the sentry pack adds to mason's `change/2` (packs.ChangeTerms): its signal,
`sentry.errors_quiet`, which says the Sentry issues it names get no new events after the change
is deployed. The Sentry retrospective checks it, from each issue's last event."""

from typing import Any

from artifacts.api import ChangeTerms


def signal(project: str, value: dict[str, Any], when: str) -> list[str]:
    return [
        f'{value["description"].strip().rstrip(".")}. The Sentry retrospective checks this '
        f"{when}, from each issue's last event: {', '.join(value['refs'])}.",
    ]


CHANGES = ChangeTerms(signals=('errors_quiet',), signal=signal)
