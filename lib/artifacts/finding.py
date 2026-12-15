"""`finding/2`: one thing a workflow found, and what should happen to it. See schemas/finding.md."""

import re
from typing import Any

from .checker import ENVELOPE_FIELDS, SLUG_PATTERN, Checker, check_envelope

SCHEMA = 'finding/2'

# What should happen to a finding, as mason acts on it. code_fix: a code change, which goes into
# a fix PR. data_fix: bad data to correct, by a person. archive: noise to archive or resolve where
# it was reported, by a person. investigate: needs a person or its own PR. external: waiting on
# someone else, such as an upstream fix. skill_change: a change to a pack's skills, from a
# retrospective, made by skill-changes once a person approves it. A pack adds kinds of its own,
# for its workflows to act on, written `<pack>.<kind>` (packs.FindingTerms).
KINDS = ('code_fix', 'data_fix', 'archive', 'investigate', 'external', 'skill_change')
SEVERITIES = ('critical', 'important', 'suggestion')
EVIDENCE_STATUSES = ('verified', 'inferred')
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]*$')
FINGERPRINT_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)+$')
FIELDS = ('id', 'fingerprint', 'source', 'kind', 'title', 'claim', 'severity', 'evidence')
# impact: how much it happens. tracked_by: the issue or pull request already tracking the work,
# or null once a search found none. And a key for each pack that says what the finding is about.
OPTIONAL = ('impact', 'tracked_by')


def kinds() -> list[str]:
    """Every kind a finding can have here: mason's, and each installed pack's."""
    from . import packs  # a pack imports this package, so it is looked up only when needed

    own = [
        f'{name}.{kind}' for name, terms in packs.finding_terms().items() for kind in terms.kinds
    ]
    return [*KINDS, *own]


def validate(artifact: Any) -> list[str]:
    checker = Checker()
    from . import packs

    terms = packs.finding_terms()
    if not checker.object(artifact, '$', ENVELOPE_FIELDS + FIELDS, (*OPTIONAL, *terms)):
        return checker.errors
    check_envelope(checker, artifact, SCHEMA)
    check_finding(checker, artifact, '$')
    return checker.errors


def check_finding(checker: Checker, finding: dict[str, Any], path: str) -> None:
    checker.string(
        finding.get('id'), f'{path}.id', pattern=ID_PATTERN, pattern_hint='a lowercase slug'
    )
    checker.string(
        finding.get('fingerprint'),
        f'{path}.fingerprint',
        pattern=FINGERPRINT_PATTERN,
        pattern_hint='area/slug, e.g. deps/pip/django',
    )
    source = finding.get('source')
    if checker.object(source, f'{path}.source', ('process', 'refs')):
        checker.string(source.get('process'), f'{path}.source.process', pattern=SLUG_PATTERN)
        checker.string_array(source.get('refs'), f'{path}.source.refs', min_items=1)
    kind = finding.get('kind')
    checker.choice(kind, f'{path}.kind', kinds())
    checker.string(finding.get('title'), f'{path}.title', max_length=200)
    checker.string(finding.get('claim'), f'{path}.claim')
    checker.choice(finding.get('severity'), f'{path}.severity', SEVERITIES)
    checker.array(
        finding.get('evidence'),
        f'{path}.evidence',
        lambda v, p: _evidence(checker, v, p),
        min_items=1,
    )
    if 'impact' in finding:
        _impact(checker, finding['impact'], f'{path}.impact')
    if 'tracked_by' in finding:
        checker.string(finding['tracked_by'], f'{path}.tracked_by', nullable=True)
    # Each pack checks its part: its key, and the rules its kinds carry.
    from . import packs

    for name, terms in packs.finding_terms().items():
        if terms.check and (name in finding or str(kind).startswith(f'{name}.')):
            terms.check(checker, finding, path)


def _evidence(checker: Checker, value: Any, path: str) -> None:
    if checker.object(value, path, ('ref', 'note', 'status')):
        checker.string(value.get('ref'), f'{path}.ref')
        checker.string(value.get('note'), f'{path}.note')
        checker.choice(value.get('status'), f'{path}.status', EVIDENCE_STATUSES)


def _impact(checker: Checker, value: Any, path: str) -> None:
    """How much it happens: events and users over a period, to rank findings by."""
    if checker.object(value, path, ('period_days',), ('events', 'users')):
        checker.integer(value.get('period_days'), f'{path}.period_days', minimum=1)
        for key in ('events', 'users'):
            if key in value:
                checker.integer(value[key], f'{path}.{key}', minimum=0)
