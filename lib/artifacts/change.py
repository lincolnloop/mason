"""`change/2`: what a workflow attaches to the pull request it opens. See schemas/change.md."""

import re
from typing import Any

from .checker import ENVELOPE_FIELDS, SHA_PATTERN, Checker, check_envelope
from .finding import ID_PATTERN
from .run import ID_PATTERN as RUN_ID_PATTERN

SCHEMA = 'change/2'

# ci: not run here; CI runs it on the pull request, and whoever merges checks the result.
CHECK_RESULTS = ('pass', 'ci', 'skipped')
# manual: a person checks, as described. A pack adds signals of its own, which its
# retrospective checks, written `<pack>.<signal>` (packs.ChangeTerms).
SIGNAL_KINDS = ('manual',)
BRANCH_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]*$')

FIELDS = (
    'run',
    'findings',
    'branch',
    'head_sha',
    'summary',
    'effect',
    'blast_radius',
    'verified',
    'not_verified',
    'success_signal',
    'revert',
)


def signals() -> list[str]:
    """Every signal kind a change can have here: mason's, and each installed pack's."""
    from . import packs  # a pack imports this package, so it is looked up only when needed

    own = [
        f'{name}.{kind}' for name, terms in packs.change_terms().items() for kind in terms.signals
    ]
    return [*SIGNAL_KINDS, *own]


def validate(artifact: Any) -> list[str]:
    checker = Checker()
    from . import packs

    terms = packs.change_terms()
    # A key for each pack: its part of the pull request, such as the packages an upgrade moves.
    if not checker.object(artifact, '$', ENVELOPE_FIELDS + FIELDS, tuple(terms)):
        return checker.errors
    check_envelope(checker, artifact, SCHEMA)

    checker.string(artifact.get('run'), '$.run', pattern=RUN_ID_PATTERN, pattern_hint='a run id')
    findings = artifact.get('findings')
    checker.array(
        findings,
        '$.findings',
        lambda v, p: checker.string(v, p, pattern=ID_PATTERN, pattern_hint='a finding id'),
        min_items=1,
    )
    if isinstance(findings, list):
        checker.unique(((f'$.findings[{i}]', v) for i, v in enumerate(findings)), 'id')
    checker.string(
        artifact.get('branch'), '$.branch', pattern=BRANCH_PATTERN, pattern_hint='a branch name'
    )
    # The commit the PR was opened at. A merged head that differs means someone changed it first.
    checker.string(
        artifact.get('head_sha'), '$.head_sha', pattern=SHA_PATTERN, pattern_hint='a commit SHA'
    )
    checker.string(artifact.get('summary'), '$.summary', max_length=200)
    checker.string(artifact.get('effect'), '$.effect')
    checker.string_array(artifact.get('blast_radius'), '$.blast_radius', min_items=1)
    checker.array(artifact.get('verified'), '$.verified', lambda v, p: _check_run(checker, v, p))
    checker.string_array(artifact.get('not_verified'), '$.not_verified')
    verified = artifact.get('verified')
    not_verified = artifact.get('not_verified')
    if verified == [] and not_verified == []:
        checker.error(
            '$.verified', 'and $.not_verified are both empty: say what was checked, or what was not'
        )
    _signal(checker, artifact.get('success_signal'), '$.success_signal')
    checker.string(artifact.get('revert'), '$.revert')
    signal = artifact.get('success_signal')
    kind = signal.get('kind') if isinstance(signal, dict) else None
    for name, each in terms.items():
        if each.check and (name in artifact or str(kind).startswith(f'{name}.')):
            each.check(checker, artifact, '$')
    return checker.errors


def _check_run(checker: Checker, value: Any, path: str) -> None:
    if not checker.object(value, path, ('check', 'result'), ('note',)):
        return
    checker.string(value.get('check'), f'{path}.check')
    result = value.get('result')
    if result == 'fail':
        checker.error(
            f'{path}.result',
            'is fail: a change with a failing check is not ready for a pull request. Fix it, or '
            'move the check to not_verified and say why it cannot pass',
        )
    else:
        checker.choice(result, f'{path}.result', CHECK_RESULTS)
    if result == 'skipped' and not value.get('note'):
        checker.error(
            f'{path}.note', 'is required when result is skipped: say why the check did not run'
        )
    if 'note' in value:
        checker.string(value['note'], f'{path}.note')


def _signal(checker: Checker, value: Any, path: str) -> None:
    if not checker.object(value, path, ('kind', 'refs', 'check_after_days', 'description')):
        return
    kind = value.get('kind')
    checker.choice(kind, f'{path}.kind', signals())
    checker.string_array(value.get('refs'), f'{path}.refs')
    if kind != 'manual' and value.get('refs') == []:
        checker.error(f'{path}.refs', f'must name what to check when kind is {kind}')
    checker.integer(
        value.get('check_after_days'), f'{path}.check_after_days', minimum=0, maximum=90
    )
    checker.string(value.get('description'), f'{path}.description')
