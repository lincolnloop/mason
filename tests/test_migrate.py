"""`mason migrate`: the store, rewritten in the current formats (docs/workflows.md §7.6)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import migrate, posts, validate
from artifacts.embed import embed

from . import ROOT
from .fixtures import SHA_A, envelope

OLD_FINDING = {
    **envelope('finding/1', 'dependency-assessment'),
    'id': 'dependabot-2026-11-django',
    'fingerprint': 'deps/pip/django',
    'source': {'process': 'dependency-assessment', 'refs': ['dependabot#212']},
    'kind': 'investigate',
    'title': 'Django 5.1 is end-of-life',
    'claim': 'No 5.1 release fixes the advisory.',
    'severity': 'important',
    'evidence': [{'ref': 'requirements/base.txt', 'note': 'django==5.1.14', 'status': 'verified'}],
    'dependency': {
        'ecosystem': 'pip',
        'package': 'django',
        'installed': '5.1.14',
        'fixed': None,
        'manifests': ['requirements/base.txt'],
        'classification': 'eol',
        'tracked_by': 'https://github.com/example/project/issues/120',
    },
}
OLD_CHANGE = {
    **envelope('change/1', 'dependency-upgrades'),
    'run': '20261111-093000-dependency-upgrades',
    'findings': ['dependabot-2026-11-pillow'],
    'branch': 'dependency-upgrades-20261111-093000',
    'head_sha': SHA_A,
    'summary': 'Security upgrades',
    'effect': 'Closes 1 high alert.',
    'blast_radius': ['requirements/base.txt'],
    'verified': [{'check': 'make test', 'result': 'pass'}],
    'not_verified': [],
    'success_signal': {
        'kind': 'alerts_closed',
        'refs': ['dependabot#7'],
        'check_after_days': 1,
        'description': 'Dependabot closes alert 7',
    },
    'revert': 'Revert the PR.',
    'alerts': {
        'open_before': {'critical': 0, 'high': 1, 'medium': 0, 'low': 0},
        'closed': [{'number': 7, 'package': 'pillow', 'severity': 'high'}],
        'already_fixed': [],
        'undecided': [],
    },
}


class UpgradeTests(unittest.TestCase):
    def test_a_finding(self) -> None:
        new = migrate.upgrade(OLD_FINDING)
        # The dependabot pack checks what is under its key: mason-packs tests that it accepts it.
        package = {k: v for k, v in OLD_FINDING['dependency'].items() if k != 'tracked_by'}
        self.assertEqual(new['dependabot'], package)
        self.assertEqual(new['schema'], 'finding/2')
        self.assertEqual(new['tracked_by'], 'https://github.com/example/project/issues/120')
        self.assertNotIn('tracked_by', new['dependabot'])
        self.assertNotIn('dependency', new)
        self.assertEqual(OLD_FINDING['dependency']['tracked_by'][:5], 'https')  # not changed

    def test_the_kinds(self) -> None:
        for old, new in (
            ('dependency', 'dependabot.upgrade'),
            ('major_upgrade', 'dependabot.major_upgrade'),
            ('code_fix', 'code_fix'),
        ):
            with self.subTest(old=old):
                self.assertEqual(migrate.upgrade({**OLD_FINDING, 'kind': old})['kind'], new)

    def test_a_finding_about_no_package(self) -> None:
        bare = {k: v for k, v in OLD_FINDING.items() if k != 'dependency'}
        new = migrate.upgrade({**bare, 'kind': 'code_fix'})
        self.assertNotIn('dependabot', new)
        self.assertNotIn('tracked_by', new)
        self.assertEqual(validate(new), [])

    def test_a_change(self) -> None:
        new = migrate.upgrade(OLD_CHANGE)
        self.assertEqual(new['schema'], 'change/2')
        self.assertNotIn('alerts', new)
        self.assertEqual(new['success_signal']['kind'], 'dependabot.alerts_closed')
        self.assertEqual(new['dependabot'], {'alerts': OLD_CHANGE['alerts']})
        quiet = {**OLD_CHANGE['success_signal'], 'kind': 'sentry_quiet', 'refs': ['EX-1']}
        fix = {k: v for k, v in OLD_CHANGE.items() if k != 'alerts'}
        new = migrate.upgrade({**fix, 'success_signal': quiet})
        self.assertEqual(new['success_signal']['kind'], 'sentry.errors_quiet')
        self.assertNotIn('dependabot', new)

    def test_anything_else_is_left_alone(self) -> None:
        for value in ({'schema': 'run/1'}, {'schema': 'finding/2'}, [], 'text', {'no': 'schema'}):
            with self.subTest(value=value):
                self.assertIs(migrate.upgrade(value), value)

    def test_an_old_artifact_in_a_post_is_read_as_the_current_one(self) -> None:
        post = {'body': '\n'.join([embed(OLD_CHANGE), embed(OLD_FINDING)])}
        self.assertEqual([a['schema'] for a in posts.of(post)], ['change/2', 'finding/2'])
        (change,) = posts.of(post, 'change/2')
        self.assertEqual(change['dependabot']['alerts']['closed'][0]['number'], 7)
        self.assertEqual(posts.of(post, 'change/1'), [])


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.env = {'MASON_RESULTS_HOME': str(self.root)}
        self.result = self.root / 'example' / 'project' / 'dependency-upgrades' / '2026-11'
        self.result.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, path: Path, data: object) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def test_rewrites_every_version_and_leaves_the_rest(self) -> None:
        findings = self.write(self.result / 'findings.json', [OLD_FINDING, OLD_FINDING])
        change = self.write(self.result / 'change.json', OLD_CHANGE)
        older = self.write(self.result / 'versions' / '1' / 'change.json', OLD_CHANGE)
        meta = self.write(self.result / 'meta.json', {'title': 'x'})
        before = meta.read_text()

        report = migrate.run(self.env, dry_run=True)
        self.assertEqual((report.artifacts, len(report.files)), (4, 3))
        self.assertIn('would rewrite 4 artifacts in 3 files', report.render(True))
        self.assertEqual(json.loads(change.read_text())['schema'], 'change/1')  # dry run

        report = migrate.run(self.env)
        self.assertIn('rewrote 4 artifacts in 3 files', report.render(False))
        self.assertEqual([a['schema'] for a in json.loads(findings.read_text())], ['finding/2'] * 2)
        for path in (change, older):
            self.assertEqual(json.loads(path.read_text()), migrate.upgrade(OLD_CHANGE))
        self.assertEqual(meta.read_text(), before)
        self.assertEqual(list(self.root.rglob('.*.migrating')), [])

        again = migrate.run(self.env)
        self.assertEqual(
            again.render(False), 'the store is in the current formats: nothing to migrate\n'
        )
        self.assertEqual(migrate.pending(self.env), 0)

    def test_doctor_says_to_migrate(self) -> None:
        from artifacts import doctor

        self.write(self.result / 'change.json', OLD_CHANGE)
        (check,) = doctor.check_store(migrate.pending(self.env))
        self.assertEqual(
            (check.status, check.detail),
            (doctor.FAIL, '1 artifacts in an old format: run `mason migrate`'),
        )
        self.assertEqual(doctor.check_store(0), [])

    def test_a_file_it_cannot_read_is_reported_not_fatal(self) -> None:
        (self.result / 'broken.json').write_text('{', encoding='utf-8')
        self.write(self.result / 'change.json', OLD_CHANGE)
        report = migrate.run(self.env)
        self.assertEqual(report.artifacts, 1)
        self.assertIn('broken.json: is not valid JSON', report.render(False))

    def test_an_empty_or_missing_store(self) -> None:
        self.assertEqual(migrate.run({'MASON_RESULTS_HOME': str(self.root / 'none')}).files, [])

    def test_a_bad_store_setting(self) -> None:
        with self.assertRaises(migrate.MigrateError):
            migrate.run({'MASON_RESULTS_HOME': 'relative/path'})

    def test_through_the_command_line(self) -> None:
        self.write(self.result / 'change.json', OLD_CHANGE)
        env = {**os.environ, **self.env}
        command = [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'migrate']
        dry = subprocess.run([*command, '--dry-run'], capture_output=True, text=True, env=env)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn('would rewrite 1 artifacts in 1 files', dry.stdout)
        done = subprocess.run(command, capture_output=True, text=True, env=env)
        self.assertIn('rewrote 1 artifacts', done.stdout)
        self.assertEqual(
            json.loads((self.result / 'change.json').read_text())['schema'], 'change/2'
        )


if __name__ == '__main__':
    unittest.main()
