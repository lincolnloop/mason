"""Browsing the store: categories, what is missing, and reviewing a result
(docs/workflows.md §13.6, §13.7)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from artifacts import cli, notes, paths, project, results, run, skills

from . import ROOT
from .fixtures import SHA_A

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'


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

    def settings(self, text: str) -> None:
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'version = 1\n{text}', encoding='utf-8')

    def save(
        self, workflow: str, key: str, body: str = '# Report\n', at: datetime | None = None
    ) -> results.Result:
        self.minute += 1  # a run's id is its start, to the second
        directory, _ = run.start(
            self.tmp / f'runs-{self.minute}', workflow, REPO, SHA_A, env={},
            now=datetime(2026, 11, 1, 9, self.minute, tzinfo=UTC),
        )  # fmt: skip
        path = directory / 'body.md'
        path.write_text(body, encoding='utf-8')
        results.save(directory / 'run.json', key, [path], path, f'{workflow} {key}', now=at)
        return results.load(REPO, workflow, key)

    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=dict(os.environ),
        )  # fmt: skip


class CategoryTests(Store):
    def test_declared_by_the_skill(self) -> None:
        skill = skills.resolve('dependency-report')
        self.assertEqual(skill.workflow.category, 'dependencies')
        self.assertEqual(skills.resolve('code-review').workflow.category, 'reviews')
        self.assertIsNone(skills.resolve('assessment').workflow.category)
        self.assertEqual(project.category(REPO, 'sentry-errors'), 'errors')

    def test_a_project_overrides_it(self) -> None:
        self.settings("[categories]\ndependency-report = 'client-reports'\n")
        self.assertEqual(project.category(REPO, 'dependency-report'), 'client-reports')
        self.assertEqual(project.category(REPO, 'dependency-assessment'), 'dependencies')
        self.assertIsNone(project.category(REPO, 'not-a-workflow'))

    def test_malformed(self) -> None:
        for bad in ({'categories': 'x'}, {'categories': {'dependency-report': 'Client Reports'}}):
            with self.subTest(bad=bad):
                errors = project.check({'version': 1, **bad})
                self.assertTrue(any(e.startswith('$.categories') for e in errors), errors)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x' / 'SKILL.md'
            path.parent.mkdir()
            path.write_text(
                "---\nname: x\nmetadata:\n  mason-task: 'X'\n  mason-category: 'A B'\n---\n"
            )
            with self.assertRaisesRegex(skills.SkillError, 'mason-category'):
                skills.read(path)

    def test_a_note_takes_its_own(self) -> None:
        source = self.tmp / 'note.md'
        source.write_text('An analysis.\n', encoding='utf-8')
        key = notes.save(REPO, source, 'Upgrade options', category='dependencies')
        self.assertEqual(notes.load(REPO, key).meta['category'], 'dependencies')
        notes.save(REPO, source, update=key)  # a new version keeps it
        self.assertEqual(notes.load(REPO, key).meta['category'], 'dependencies')
        with self.assertRaisesRegex(notes.NoteError, '--category'):
            notes.save(REPO, source, 'Other', category='Not A Label')

    def test_listed_by_category(self) -> None:
        self.settings('')
        self.save('dependency-report', '2026-10')
        self.save('sentry-errors', 'production-2026-11-02')
        self.save('unlabelled', '2026-10')
        listed = cli._listing(REPO, results.listing(REPO))
        self.assertLess(listed.index('[dependencies]'), listed.index('[errors]'))
        self.assertLess(listed.index('[errors]'), listed.index('[no category]'))
        only = cli._listing(REPO, results.listing(REPO), 'errors')
        self.assertIn('sentry-errors/production-2026-11-02', only)
        self.assertNotIn('dependency-report', only)
        self.assertIn('No results in reviews', cli._listing(REPO, results.listing(REPO), 'reviews'))

    def test_no_categories_no_headings(self) -> None:
        self.settings('')
        self.save('unlabelled', '2026-10')
        self.assertNotIn('[', cli._listing(REPO, results.listing(REPO)))


class ReviewTests(Store):
    def test_show(self) -> None:
        result = self.save('dependency-report', '2026-10', '# October\n')
        shown = results.show(result, 'dependencies')
        self.assertTrue(shown.startswith('# dependency-report 2026-10\n'))
        self.assertIn('Category: dependencies', shown)
        self.assertTrue(shown.endswith('# October\n'))
        self.assertNotIn('Earlier versions', shown)

    def test_diff_against_the_previous_version_or_a_chosen_one(self) -> None:
        first = datetime(2026, 11, 1, tzinfo=UTC)
        self.save('dependency-report', '2026-10', 'one\n', at=first)
        with self.assertRaisesRegex(results.ResultError, 'no earlier version'):
            results.diff(results.load(REPO, 'dependency-report', '2026-10'))
        self.save('dependency-report', '2026-10', 'two\n', at=datetime(2026, 11, 2, tzinfo=UTC))
        latest = self.save(
            'dependency-report', '2026-10', 'three\n', at=datetime(2026, 11, 3, tzinfo=UTC)
        )
        self.assertIn('Earlier versions: 2', results.show(latest))
        changed = results.diff(latest)
        self.assertIn('-two\n', changed)
        self.assertIn('+three\n', changed)
        self.assertIn('-one\n', results.diff(latest, '2026-11-01T00:00:00Z'))
        with self.assertRaisesRegex(results.ResultError, 'no version saved at'):
            results.diff(latest, '2020-01-01T00:00:00Z')
        self.assertEqual(results.diff(latest, latest.meta['saved_at']), 'No change to the body.\n')

    def test_cli(self) -> None:
        self.settings('')
        result = self.save('dependency-report', '2026-10', '# October\n')
        address = 'dependency-report/2026-10'
        shown = self.mason('results', 'show', address, '--project', REPO)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn('Category: dependencies', shown.stdout)
        opened = self.mason('results', 'open', address, '--project', REPO)
        self.assertEqual(opened.stdout, f'{result.path}\n')  # not a terminal: only printed
        refused = self.mason('results', 'diff', address, '--project', REPO)
        self.assertEqual(refused.returncode, 1)
        self.assertIn('no earlier version', refused.stderr)
        missing = self.mason('results', 'show', '--project', REPO)
        self.assertIn('give the result', missing.stderr)
        two = self.mason('results', 'show', address, '--project', REPO, '--project', 'o/b')
        self.assertIn('give one project', two.stderr)


class MissingTests(Store):
    def test_covered(self) -> None:
        month = self.save('dependency-assessment', '2026-11')
        self.assertTrue(results.covered([month], '2026-11'))
        self.assertTrue(results.covered([month], '2026-11-05'))  # a daily run in the month
        self.assertFalse(results.covered([month], '2026-12-01'))
        self.assertFalse(results.covered([], '2026-11'))
        triage = self.save('sentry-errors', 'production-2026-11-02')
        self.assertTrue(results.covered([triage], 'production-2026-11-02'))
        self.assertFalse(results.covered([triage], '2026-W45'))

    def test_saved_by_a_run_for_the_period(self) -> None:
        directory, _ = run.start(
            self.tmp / 'runs', 'sentry-errors', REPO, SHA_A, env={}, period='2026-W45'
        )
        body = directory / 'body.md'
        body.write_text('# Triage\n', encoding='utf-8')
        results.save(directory / 'run.json', 'production-2026-11-02', [body], body, 'Triage')
        found = results.listing(REPO, 'sentry-errors')
        self.assertTrue(results.covered(found, '2026-W45'))

    def test_the_periods_with_no_result(self) -> None:
        self.settings(
            "[workflows]\nenabled = ['dependency-report', 'code-review']\n"
            "[schedule]\ndependency-report = { every = 'monthly day 2', since = 2026-08-01 }\n"
        )
        self.save('dependency-report', '2026-09')
        # October's run found nothing to do: there is nothing missing for it.
        directory, _ = run.start(
            paths.runs(REPO), 'dependency-report', REPO, SHA_A, env={}, period='2026-10'
        )
        run.end(directory, 'nothing_to_do')
        found = cli._missing([REPO], None, None, datetime(2026, 12, 5))
        self.assertIn('dependency-report/2026-07: no result (overdue)', found)
        self.assertIn('dependency-report/2026-08: no result', found)
        self.assertIn('dependency-report/2026-11: no result', found)
        self.assertNotIn('2026-09', found)
        self.assertNotIn('2026-10', found)
        self.assertNotIn('code-review', found)  # keeps no result
        self.assertIn(
            'nothing missing', cli._missing([REPO], None, 'errors', datetime(2026, 12, 5))
        )
        self.assertIn(
            'nothing missing', cli._missing([REPO], 'code-review', None, datetime(2026, 12, 5))
        )

    def test_cli(self) -> None:
        self.settings('[workflows]\nenabled = []\n')
        listed = self.mason('results', '--missing', '--project', REPO)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(listed.stdout, f'{REPO}\n  nothing missing\n')


if __name__ == '__main__':
    unittest.main()
