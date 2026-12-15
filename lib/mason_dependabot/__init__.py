"""The dependabot pack: the workflows that keep a project's dependencies free of known
vulnerabilities, and the code they need.

- `dependency-assessment` classifies every open Dependabot alert (`assessment/1`);
- `dependency-upgrades` ships the easy fixes, and `dependency-major-upgrades` the major
  upgrades a person approves;
- `dependency-report` counts a month's fixes for the people the project answers to
  (`dependency-report/1`);
- `dependency-retrospective` judges the upgrade pull requests and the time to fix
  (`outcomes/2`).

They work as a unit: the upgrades act on the assessment's findings, the report counts with the
retrospective's rules, and the retrospective judges the upgrades. mason adds the pack's commands
and schemas to its own (artifacts/packs.py).
"""

from pathlib import Path

from artifacts.api import Pack

from . import assessment, cli, outcomes, render, report, terms

PACK = Pack(
    name='dependabot',
    requires='>=0.9,<0.10',
    skills=(
        'dependency-assessment',
        'dependency-upgrades',
        'dependency-major-upgrades',
        'dependency-report',
        'dependency-retrospective',
    ),
    schemas={
        assessment.SCHEMA: assessment.validate,
        outcomes.SCHEMA: outcomes.validate,
        report.SCHEMA: report.validate,
    },
    schema_pages=Path(__file__).resolve().parent / 'schemas',
    commands=cli.register,
    changes={assessment.SCHEMA: render.assessment_changes},
    finding_terms=terms.FINDINGS,
    change_terms=terms.CHANGES,
)
