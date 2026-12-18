"""Findings a change workflow acts on: approved one by one, or safe by the measure of the
workflow that found them (docs/workflows.md §10)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from artifacts import approvals, inbox, ledger, paths, results, run, rundue, skills

from . import ROOT
from .fixtures import CHANGE, FINDING, SHA_A, make

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'
FIXER = skills.Workflow(
    task='Fix', acts_on=('triage',), acts_on_kinds=('code_fix',), approval='each'
)


def bug(number: int, **changes: object) -> dict:
    base = {
        'id': f'triage-{number}',
        'fingerprint': f'shop/bug-{number}',
        'source': {'process': 'triage', 'refs': [f'EX-{number}']},
        'kind': 'code_fix',
        'title': f'Bug {number}',
        'example': ...,
    }
    return make(FINDING, **{**base, **changes})


class Store(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.minute = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def save(self, workflow: str, key: str, artifacts: list[dict], name: str = 'findings.json'):
        self.minute += 1  # a run's id is its start, to the second
        directory, _ = run.start(
            self.tmp / f'runs-{self.minute}', workflow, REPO, SHA_A, env={},
            now=datetime(2026, 12, 1, 9, self.minute, tzinfo=UTC),
        )  # fmt: skip
        data = directory / name
        data.write_text(json.dumps(artifacts), encoding='utf-8')
        body = directory / 'body.md'
        body.write_text('# Triage\n', encoding='utf-8')
        at = datetime(2026, 12, 1, 10, self.minute, tzinfo=UTC)
        results.save(directory / 'run.json', key, [data], body, f'{workflow} {key}', now=at)
        return results.load(REPO, workflow, key)


class DeclarationTests(unittest.TestCase):
    def read(self, metadata: str) -> skills.Skill:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x' / 'SKILL.md'
            path.parent.mkdir()
            path.write_text(f"---\nname: x\nmetadata:\n  mason-task: 'X'\n{metadata}---\n")
            return skills.read(path)

    def test_declared(self) -> None:
        spec = self.read("  mason-acts-on: 'a, b: code_fix, investigate'\n").workflow
        self.assertEqual(
            (spec.acts_on, spec.acts_on_kinds), (('a', 'b'), ('code_fix', 'investigate'))
        )
        self.assertEqual(spec.approval, 'each')
        spec = self.read(
            "  mason-acts-on: 'a: example.upgrade'\n  mason-approval: 'none'\n"
        ).workflow
        self.assertEqual(spec.approval, 'none')
        fixes = skills.resolve('sentry-fixes').workflow
        self.assertEqual(
            (fixes.acts_on, fixes.acts_on_kinds, fixes.approval, fixes.env),
            (('sentry-errors',), ('code_fix',), 'each', ()),  # it reads no Sentry
        )
        self.assertNotIn('code_fix', skills.resolve('sentry-errors').workflow.acts_on_kinds)
        changes = skills.resolve('skill-changes').workflow
        self.assertEqual(
            (changes.acts_on, changes.acts_on_kinds, changes.approval),
            (('*',), ('skill_change',), 'each'),
        )
        # Every workflow's skill changes, a pack's added later included; it reads none first.
        self.assertTrue(changes.acts_on_workflow('dependency-retrospective'))
        self.assertTrue(changes.acts_on_workflow('a-pack-added-later'))
        self.assertEqual(changes.reads, ())
        for text, message in (
            ("'*, a: skill_change'", 'stands alone'),
            ("'a b: code_fix'", 'not a workflow name'),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(skills.SkillError, message):
                self.read(f'  mason-acts-on: {text}\n')
        upgrades = skills.resolve('dependency-upgrades').workflow
        self.assertEqual(
            (upgrades.acts_on, upgrades.acts_on_kinds, upgrades.approval),
            (('dependency-assessment',), ('example.upgrade',), 'none'),
        )

    def test_malformed(self) -> None:
        for metadata, message in (
            ("  mason-acts-on: 'a'\n", '<workflow>'),
            ("  mason-acts-on: ': code_fix'\n", '<workflow>'),
            ("  mason-acts-on: 'A B: code_fix'\n", 'not a workflow name'),
            ("  mason-acts-on: 'a: fix'\n", 'not a finding kind'),
            ("  mason-acts-on: 'a: code_fix'\n  mason-approval: 'some'\n", 'each or none'),
            ("  mason-approval: 'each'\n", 'only for a workflow'),
        ):
            with (
                self.subTest(metadata=metadata),
                self.assertRaisesRegex(skills.SkillError, message),
            ):
                self.read(metadata)


class DecisionTests(Store):
    def test_waiting_then_approved(self) -> None:
        triage = self.save('triage', 'production-2026-12-01', [bug(1), bug(2, severity='critical')])
        waiting = approvals.waiting(REPO, 'fixer', FIXER)
        self.assertEqual([c.ref for c in waiting], [
            'triage/production-2026-12-01#triage-2', 'triage/production-2026-12-01#triage-1'
        ])  # fmt: skip
        self.assertEqual(approvals.actionable(REPO, 'fixer', FIXER), [])
        approvals.decide(triage, 'triage-1', approvals.APPROVED, 'clear cause')
        (approved,) = approvals.actionable(REPO, 'fixer', FIXER)
        self.assertEqual(approved.finding['id'], 'triage-1')
        self.assertEqual(approved.decision['note'], 'clear cause')
        approvals.decide(triage, 'triage-2', approvals.DISMISSED, 'a library bug')
        self.assertEqual(approvals.waiting(REPO, 'fixer', FIXER), [])
        self.assertEqual(len(approvals.actionable(REPO, 'fixer', FIXER)), 1)

    def test_the_assessments_major_upgrades_wait_for_approval(self) -> None:
        skill = skills.read(ROOT / 'tests' / 'skills' / 'dependency-major-upgrades' / 'SKILL.md')
        spec = skill.workflow
        self.assertEqual(spec.reads, ('dependency-assessment',))
        major = {**FINDING['example'], 'classification': 'major'}
        upgrade = make(FINDING, id='django', fingerprint='deps/pip/django', kind='example.major_upgrade',
                       example=major, tracked_by=None)  # fmt: skip
        self.save('dependency-assessment', '2026-12', [upgrade, make(FINDING, id='easy')])
        (waiting,) = approvals.waiting(REPO, 'dependency-major-upgrades', spec)
        self.assertEqual(waiting.ref, 'dependency-assessment/2026-12#django')

    def test_skill_changes_from_any_workflow(self) -> None:
        spec = skills.resolve('skill-changes').workflow
        lesson = bug(1, kind='skill_change', fingerprint='skills/x/lesson')
        self.save('a-pack-added-later', '2026-11', [lesson, bug(2)])
        self.save('sentry-retrospective', '2026-11', [bug(3, kind='skill_change')])
        waiting = approvals.waiting(REPO, 'skill-changes', spec)
        self.assertEqual(
            sorted(c.ref for c in waiting),
            ['a-pack-added-later/2026-11#triage-1', 'sentry-retrospective/2026-11#triage-3'],
        )

    def test_critical_findings_only_a_person_deals_with(self) -> None:
        triage_spec = skills.Workflow(task='Triage', produces=('finding/2',))
        enabled = {'triage': triage_spec, 'fixer': FIXER}
        tracked = {**FINDING['example'], 'classification': 'blocked'}
        triage = self.save('triage', 'production-2026-12-01', [
            bug(1, kind='investigate', severity='critical'),
            bug(2, kind='investigate'),  # not critical
            bug(3, severity='critical'),  # code_fix: the fixer acts on it, once approved
            bug(4, kind='investigate', severity='critical', example=tracked,
                tracked_by='https://x'),
            bug(5, kind='external', severity='critical'),  # waiting on others
        ])  # fmt: skip
        found = approvals.unattended(REPO, enabled)
        self.assertEqual([c.finding['id'] for c in found], ['triage-1'])
        without_fixer = approvals.unattended(REPO, {'triage': triage_spec})
        self.assertEqual([c.finding['id'] for c in without_fixer], ['triage-1', 'triage-3'])
        approvals.decide(triage, 'triage-1', approvals.DISMISSED, 'opened an issue')
        self.assertEqual(approvals.unattended(REPO, enabled), [])

    def test_only_the_kinds_it_acts_on(self) -> None:
        self.save('triage', 'production-2026-12-01', [bug(1, kind='investigate')])
        self.save('other', '2026-12', [bug(2)])
        self.assertEqual(approvals.waiting(REPO, 'fixer', FIXER), [])

    def test_a_changed_finding_waits_again(self) -> None:
        triage = self.save('triage', 'production-2026-12-01', [bug(1)])
        approvals.decide(triage, 'triage-1', approvals.APPROVED)
        # The same day's triage run again: the counts moved, which changes nothing decided.
        impact = {'period_days': 14, 'events': 900, 'users': 99}
        self.save('triage', 'production-2026-12-01', [bug(1, impact=impact)])
        self.assertEqual(len(approvals.actionable(REPO, 'fixer', FIXER)), 1)
        # Run again, it now claims something else: the approval was for what it said before.
        self.save('triage', 'production-2026-12-01', [bug(1, claim='A different cause.')])
        self.assertEqual(approvals.actionable(REPO, 'fixer', FIXER), [])
        self.assertEqual(len(approvals.waiting(REPO, 'fixer', FIXER)), 1)

    def test_a_cause_found_again_is_asked_about_once(self) -> None:
        self.save('triage', 'production-2026-12-01', [bug(1)])
        self.save('triage', 'production-2026-12-08', [bug(1, id='triage-1b')])
        (waiting,) = approvals.waiting(REPO, 'fixer', FIXER)
        self.assertEqual(waiting.ref, 'triage/production-2026-12-08#triage-1b')

    def test_not_once_acted_on(self) -> None:
        triage = self.save('triage', 'production-2026-12-01', [bug(1)])
        approvals.decide(triage, 'triage-1', approvals.APPROVED)
        change = make(
            CHANGE, findings=['triage-1'], produced_by={'skill': 'fixer', 'automation_sha': SHA_A}
        )
        self.save('fixer', '20261202-090000', [change], 'change.json')
        self.assertEqual(approvals.actionable(REPO, 'fixer', FIXER), [])
        self.assertEqual(approvals.waiting(REPO, 'fixer', FIXER), [])

    def test_with_no_approval_the_latest_result_counts(self) -> None:
        measured = skills.Workflow(
            task='X', acts_on=('triage',), acts_on_kinds=('code_fix',), approval='none'
        )
        self.save('triage', 'production-2026-12-01', [bug(1)])
        latest = self.save('triage', 'production-2026-12-08', [bug(2), bug(3)])
        self.assertEqual([c.finding['id'] for c in approvals.actionable(REPO, 'x', measured)], [
            'triage-2', 'triage-3'
        ])  # fmt: skip
        self.assertEqual(approvals.waiting(REPO, 'x', measured), [])
        approvals.decide(latest, 'triage-3', approvals.DISMISSED, 'not now')
        self.assertEqual(len(approvals.actionable(REPO, 'x', measured)), 1)

    def test_with_no_approval_a_kept_change_does_not_take_its_findings(self) -> None:
        measured = skills.Workflow(
            task='X', acts_on=('triage',), acts_on_kinds=('code_fix',), approval='none'
        )
        self.save('triage', 'production-2026-12-01', [bug(1)])
        change = make(
            CHANGE, findings=['triage-1'], produced_by={'skill': 'x', 'automation_sha': SHA_A}
        )
        self.save('x', '20261202-090000', [change], 'change.json')
        # A stale PR closed to be replaced: the finding is still there to act on.
        (still,) = approvals.actionable(REPO, 'x', measured)
        self.assertEqual(still.finding['id'], 'triage-1')

    def test_urgent(self) -> None:
        def candidate(severity: str, fingerprint: str) -> approvals.Candidate:
            finding = {'id': fingerprint, 'severity': severity, 'fingerprint': fingerprint}
            return approvals.Candidate(None, finding, None)  # type: ignore[arg-type]

        found = [candidate('critical', 'a'), candidate('critical', 'b'), candidate('high', 'c')]
        self.assertEqual([c.finding['fingerprint'] for c in approvals.urgent(found, {'b'})], ['a'])

    def test_malformed(self) -> None:
        triage = self.save('triage', 'production-2026-12-01', [bug(1)])
        for ref in ('triage#x', 'triage/key', 'triage/key#X Y'):
            with (
                self.subTest(ref=ref),
                self.assertRaisesRegex(approvals.ApprovalError, 'finding is'),
            ):
                approvals.parse_ref(ref)
        with self.assertRaisesRegex(approvals.ApprovalError, 'no finding triage-9'):
            approvals.decide(triage, 'triage-9', approvals.APPROVED)
        with self.assertRaisesRegex(approvals.ApprovalError, 'a decision is'):
            approvals.decide(triage, 'triage-1', 'maybe')
        (triage.path / approvals.DECISIONS).write_text('{', encoding='utf-8')
        with self.assertRaisesRegex(approvals.ApprovalError, 'not valid JSON'):
            approvals.current(triage)
        (triage.path / approvals.DECISIONS).write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(approvals.ApprovalError, 'a list of decisions'):
            approvals.current(triage)


class ProjectTests(Store):
    """Through the commands, with a change workflow the project maps to its own skill."""

    def setUp(self) -> None:
        super().setUp()
        skill = self.tmp / 'fixer' / 'SKILL.md'
        skill.parent.mkdir()
        skill.write_text(
            "---\nname: fixer\nmetadata:\n  mason-requires: '>=0.7'\n  mason-task: 'Fix it'\n"
            "  mason-schedule: 'daily 08:00'\n  mason-acts-on: 'triage: code_fix'\n---\n"
        )
        settings = paths.settings(REPO)
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(
            "version = 2\n[workflows]\nenabled = ['fixer']\n"
            f"[skills]\nfixer = '{skill.parent}'\n"
            "[schedule]\nfixer = { every = 'daily 08:00', since = 2026-12-01 }\n",
            encoding='utf-8',
        )
        self.triage = self.save('triage', 'production-2026-12-01', [bug(1)])

    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=dict(os.environ),
        )  # fmt: skip

    def test_dismissing_what_only_a_person_deals_with(self) -> None:
        self.save('triage', 'production-2026-12-01', [
            bug(1), bug(2, kind='investigate', severity='critical'), bug(3, kind='external', severity='critical')
        ])  # fmt: skip
        done = self.mason('dismiss', 'triage/production-2026-12-01#triage-2', '--project', REPO,
                          '--reason', 'opened an issue')  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        refused = self.mason('dismiss', 'triage/production-2026-12-01#triage-3', '--project', REPO,
                             '--reason', 'x')  # fmt: skip
        self.assertEqual(refused.returncode, 1)
        self.assertIn('nothing to decide', refused.stderr)

    def test_listed_in_the_inbox(self) -> None:
        items = inbox.local_items(REPO, ['fixer'], dict(os.environ))
        (item,) = [i for i in items if i.kind == inbox.DECIDE]
        self.assertEqual(item.id, 'triage/production-2026-12-01#triage-1')
        self.assertIn('fixer acts on it once approved: Bug 1', item.text)

    def test_approved_and_listed(self) -> None:
        ref = 'triage/production-2026-12-01#triage-1'
        approved = self.mason('approve', ref, '--project', REPO, '--yes', '--note', 'clear')
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertIn('Bug 1 (code_fix, important)', approved.stderr)
        self.assertIn(f'mason run fixer --project {REPO}', approved.stdout)
        out = self.tmp / 'todo.json'
        listed = self.mason('findings', '--for', 'fixer', '--project', REPO, '-o', str(out))
        self.assertEqual(listed.returncode, 0, listed.stderr)
        (entry,) = json.loads(out.read_text())
        self.assertEqual(entry['ref'], ref)
        self.assertEqual(entry['result'], 'triage/production-2026-12-01')
        self.assertEqual(entry['finding']['id'], 'triage-1')
        waiting = self.mason('findings', '--for', 'fixer', '--project', REPO, '--waiting')
        self.assertEqual(json.loads(waiting.stdout), [])

    def test_dismissed(self) -> None:
        ref = 'triage/production-2026-12-01#triage-1'
        refused = self.mason('dismiss', ref, '--project', REPO, '--reason', ' ')
        self.assertIn('--reason is empty', refused.stderr)
        dismissed = self.mason('dismiss', ref, '--project', REPO, '--reason', 'upstream')
        self.assertEqual(dismissed.returncode, 0, dismissed.stderr)
        self.assertEqual(approvals.current(self.triage)['triage-1']['decision'], 'dismissed')

    def test_refused(self) -> None:
        for args, message in (
            (('approve', 'triage/production-2026-12-01#triage-9', '--yes'), 'no finding'),
            (('approve', 'other/2026-12#x', '--yes'), 'no result'),
            (('findings', '--for', 'triage'), 'not a change workflow'),
        ):
            with self.subTest(args=args):
                result = self.mason(*args, '--project', REPO)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stderr)
        self.save('triage', 'production-2026-12-02', [bug(2, kind='investigate')])
        nothing = self.mason(
            'approve', 'triage/production-2026-12-02#triage-2', '--project', REPO, '--yes'
        )
        self.assertIn('nothing to decide', nothing.stderr)

    def test_a_measured_workflow_s_finding_is_dismissed_not_approved(self) -> None:
        skill = self.tmp / 'upgrader' / 'SKILL.md'
        skill.parent.mkdir()
        skill.write_text(
            "---\nname: upgrader\nmetadata:\n  mason-requires: '>=0.7'\n"
            "  mason-task: 'Upgrade'\n  mason-acts-on: 'triage: example.upgrade'\n"
            "  mason-approval: 'none'\n---\n"
        )
        paths.settings(REPO).write_text(
            "version = 2\n[workflows]\nenabled = ['fixer', 'upgrader']\n"
            f"[skills]\nfixer = '{self.tmp / 'fixer'}'\nupgrader = '{skill.parent}'\n",
            encoding='utf-8',
        )
        upgrade = bug(2, kind='example.upgrade', example=FINDING['example'])
        latest = self.save('triage', 'production-2026-12-02', [upgrade])
        ref = 'triage/production-2026-12-02#triage-2'
        approved = self.mason('approve', ref, '--project', REPO, '--yes')
        self.assertEqual(approved.returncode, 1, approved.stdout)
        self.assertIn('nothing to approve', approved.stderr)
        self.assertIn('mason dismiss', approved.stderr)
        listed = self.mason('findings', '--for', 'upgrader', '--project', REPO)
        self.assertEqual([e['ref'] for e in json.loads(listed.stdout)], [ref])
        dismissed = self.mason('dismiss', ref, '--project', REPO, '--reason', 'pinned upstream')
        self.assertEqual(dismissed.returncode, 0, dismissed.stderr)
        self.assertEqual(approvals.current(latest)['triage-2']['decision'], 'dismissed')
        listed = self.mason('findings', '--for', 'upgrader', '--project', REPO)
        self.assertEqual(json.loads(listed.stdout), [])

    def test_run_due_starts_no_agent_with_nothing_approved(self) -> None:
        now = datetime(2026, 12, 2, 9)
        todo, notes = rundue.plan([REPO], now=now)
        self.assertEqual(todo, [])
        self.assertIn(f'{REPO} fixer: no finding approved to act on', notes)
        self.assertEqual(ledger.facts(REPO, 'fixer').skipped, {})  # a plan records nothing
        rundue.plan([REPO], now=now, record=True)
        self.assertIn('2026-12-02', ledger.facts(REPO, 'fixer').skipped)
        approvals.decide(self.triage, 'triage-1', approvals.APPROVED)
        todo, _ = rundue.plan([REPO], now=datetime(2026, 12, 3, 9))
        self.assertEqual([(t.workflow, t.period) for t in todo], [('fixer', '2026-12-03')])


if __name__ == '__main__':
    unittest.main()
