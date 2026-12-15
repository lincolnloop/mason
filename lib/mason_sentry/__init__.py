"""The Sentry pack: the workflows that triage a project's errors, fix the ones a person approves,
and check that the fixes worked, with the code they need.

- `sentry-errors` triages one environment's unresolved Sentry issues into findings;
- `sentry-fixes` fixes one approved finding per run;
- `sentry-retrospective` checks whether each fix's errors stopped (`sentry-outcomes/2`).

mason adds the pack's commands and schema to its own (artifacts/packs.py).
"""

from pathlib import Path

from artifacts.api import Pack

from . import cli, sentry_outcomes, terms

PACK = Pack(
    name='sentry',
    requires='>=0.9,<0.10',
    skills=('sentry-errors', 'sentry-fixes', 'sentry-retrospective'),
    schemas={sentry_outcomes.SCHEMA: sentry_outcomes.validate},
    schema_pages=Path(__file__).resolve().parent / 'schemas',
    commands=cli.register,
    change_terms=terms.CHANGES,
)
