"""Publishing on its own timing, "what changed" at publish time, and the PDF target
(docs/workflows.md §8.2, §13.5)."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from artifacts import cli, doctor, paths, posts, project, results, run, schedules, skills, targets

from . import ROOT
from .fixtures import SHA_A
from .test_assessment import ALERTS, FINDINGS, alert, build, finding

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'


class TargetTests(unittest.TestCase):
    def test_a_list_is_every_target_on_save(self) -> None:
        self.assertEqual(
            targets.parse(['issue', 'file:/x']), [('issue', 'on-save'), ('file:/x', 'on-save')]
        )
        self.assertEqual(targets.parse([]), [])
        self.assertEqual(targets.parse(None), [])

    def test_a_table_says_when(self) -> None:
        value = {'issue': 'on-save', 'discussion:Security': 'monthly day 1', 'pdf:~/r': 'manual'}
        self.assertEqual(targets.check(value), [])
        self.assertEqual(targets.on_save(value), ['issue'])
        self.assertEqual(
            targets.scheduled(value), [('discussion:Security', schedules.parse('monthly day 1'))]
        )

    def test_malformed(self) -> None:
        for value, where, message in (
            (['tweet'], '[0]', 'a target is'),
            (['file:'], '[0]', 'name the directory'),
            (['pdf:'], '[0]', 'name the directory'),
            (['issue:x'], '[0]', 'goes in the project'),
            ([3], '[0]', 'must be a string'),
            ({'issue': 'sometimes'}, '.issue', 'a schedule'),
            ({'issue': 'off'}, '.issue', 'manual'),
            ({'issue': 1}, '.issue', 'must be'),
            ('issue', '', 'a list of targets'),
        ):
            with self.subTest(value=value):
                problems = targets.check(value)
                self.assertTrue(problems, value)
                self.assertEqual(problems[0][0], where)
                self.assertIn(message, problems[0][1])

    def test_the_period_a_schedule_last_closed(self) -> None:
        monthly = schedules.parse('monthly day 1')
        self.assertEqual(targets.last_closed(monthly, datetime(2026, 12, 5)), '2026-11')
        self.assertEqual(targets.last_closed(monthly, datetime(2026, 12, 1, 0, 0)), '2026-11')
        late = schedules.parse('monthly day 10')
        self.assertEqual(targets.last_closed(late, datetime(2026, 12, 5)), '2026-10')
        weekly = schedules.parse('weekly mon 07:00')
        self.assertEqual(targets.last_closed(weekly, datetime(2026, 12, 7, 8)), '2026-W49')

    def test_declared_and_checked_as_a_setting(self) -> None:
        self.assertTrue(skills._is('targets', {'issue': 'manual'}))
        self.assertTrue(skills._is('targets', ['issue']))
        self.assertFalse(skills._is('targets', {'issue': 'never'}))
        errors = project.check(
            {'version': 1, 'dependency-assessment': {'publish': {'x': 'manual'}}}
        )
        self.assertTrue(
            any(e.startswith('$.dependency-assessment.publish.x') for e in errors), errors
        )
        self.assertEqual(
            project.check(
                {'version': 1, 'dependency-assessment': {'publish': {'issue': 'monthly day 1'}}}
            ),
            [],
        )


class Store(unittest.TestCase):
    workflow = 'dependency-assessment'

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.runs = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def save(
        self, data: dict, key: str = '2026-11', at: datetime | None = None, runs: str = 'runs'
    ) -> results.Result:
        self.runs += 1  # a run's id is its start, to the second: one a minute apart
        directory, _ = run.start(
            self.tmp / runs, self.workflow, REPO, SHA_A, env={},
            now=datetime(2026, 11, 19, 9, self.runs, tzinfo=UTC),
        )  # fmt: skip
        (directory / 'assessment.json').write_text(json.dumps(data), encoding='utf-8')
        body = directory / 'body.md'
        body.write_text('# Assessment\n', encoding='utf-8')
        comment = directory / 'comment.md'
        comment.write_text('saved comment\n', encoding='utf-8')
        results.save(
            directory / 'run.json', key, [directory / 'assessment.json'], body,
            'Dependency assessment: November 2026', now=at, comment=comment,
        )  # fmt: skip
        return results.load(REPO, self.workflow, key)

    def settings(self, text: str) -> None:
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'version = 1\n{text}', encoding='utf-8')


def later_assessment() -> dict:
    findings = [
        finding('dependabot-2026-11-pillow', 'pillow', [1, 2], 'blocked'),
        FINDINGS[1],
        finding('dependabot-2026-11-qs', 'qs', [5], 'easy'),
    ]
    return build(
        alerts=[*ALERTS[:3], alert(5, 'qs', 'medium')], findings=findings, already_fixed=()
    )


class FakeGh:
    """An issue that is already open under the result's title."""

    def __init__(self, existing: bool = True) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.comments: list[str] = []
        self.existing = existing

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ('issue', 'list'):
            if not self.existing:
                return '[]'
            title = 'Dependency assessment: November 2026'
            return json.dumps(
                [{'number': 1, 'url': 'https://github.com/o/p/issues/1', 'title': title}]
            )
        if args[:2] == ('issue', 'comment'):
            self.comments.append(Path(args[args.index('--body-file') + 1]).read_text())
        if args[:2] == ('issue', 'create'):
            return 'https://github.com/o/p/issues/1\n'
        return ''


class ChangesTests(Store):
    def test_what_changed_since_the_copy_at_that_target(self) -> None:
        first = self.save(build(), at=datetime(2026, 11, 19, tzinfo=UTC))
        gh = FakeGh(existing=False)
        results.publish(first, 'issue', gh)
        self.assertEqual(gh.comments, ['saved comment\n'])  # a new issue: the run's comment

        # Two later runs; the issue was not published in between.
        self.save(build(), at=datetime(2026, 11, 20, tzinfo=UTC))
        latest = self.save(later_assessment(), at=datetime(2026, 11, 21, tzinfo=UTC))
        self.assertIsNotNone(results.version(latest, '2026-11-19T00:00:00Z'))
        gh = FakeGh()
        results.publish(latest, 'issue', gh)
        # Rendered from the copy's version (19 November), not the run's comment.
        self.assertEqual(len(gh.comments), 1)
        self.assertIn('1 new alert', gh.comments[0])
        self.assertNotIn('saved comment', gh.comments[0])
        self.assertIn(('issue', 'edit'), [c[:2] for c in gh.calls])

    def test_a_reassessment_that_found_nothing_new_adds_no_comment(self) -> None:
        first = self.save(build(), at=datetime(2026, 11, 19, tzinfo=UTC))
        results.publish(first, 'issue', FakeGh(existing=False))
        same = self.save(build(), at=datetime(2026, 11, 20, tzinfo=UTC))
        gh = FakeGh()
        results.publish(same, 'issue', gh)
        self.assertEqual(gh.comments, [])
        (edit,) = [c for c in gh.calls if c[:2] == ('issue', 'edit')]  # the body is refreshed
        self.assertEqual(results.changes_since(same, '2026-11-19T00:00:00Z'), '')

    def test_posted_for_people_with_a_reference_to_the_store(self) -> None:
        result = self.save(build())
        sent: list[str] = []

        class Recording(FakeGh):
            def __call__(self, *args: str) -> str:
                if args[:2] == ('issue', 'create'):
                    sent.append(Path(args[args.index('--body-file') + 1]).read_text())
                return super().__call__(*args)

        results.publish(result, 'issue', Recording(existing=False))
        (body,) = sent
        self.assertTrue(body.startswith('# Assessment\n'))
        self.assertEqual(posts.referenced(body), (self.workflow, '2026-11', result.meta['run']))
        (held,) = posts.of({'body': body, 'artifacts': posts.artifacts(REPO, body)}, 'assessment/1')
        self.assertEqual(held, build())

    def test_a_copy_already_of_this_version_is_left_alone(self) -> None:
        result = self.save(build())
        results.publish(result, 'issue', FakeGh(existing=False))
        gh = FakeGh()
        self.assertEqual(results.publish(result, 'issue', gh), 'https://github.com/o/p/issues/1')
        self.assertEqual([c[:2] for c in gh.calls], [('issue', 'list')])

    def test_every_version_is_kept_when_one_run_saves_twice(self) -> None:
        self.save(build(), at=datetime(2026, 11, 19, tzinfo=UTC))
        self.runs -= 1  # the same run's id again
        self.save(build(), at=datetime(2026, 11, 20, tzinfo=UTC), runs='again')
        self.runs -= 1
        latest = self.save(build(), at=datetime(2026, 11, 21, tzinfo=UTC), runs='and-again')
        self.assertEqual(len(list((latest.path / 'previous').iterdir())), 2)
        self.assertIsNotNone(results.version(latest, '2026-11-19T00:00:00Z'))

    def test_a_version_no_longer_kept_uses_the_runs_comment(self) -> None:
        result = self.save(build())
        self.assertIsNone(results.version(result, '2020-01-01T00:00:00Z'))
        self.assertIsNone(results.changes_since(result, '2020-01-01T00:00:00Z'))


class DueTests(Store):
    def test_the_period_just_ended_is_due_once(self) -> None:
        folder = self.tmp / 'monthly'
        setting = {'issue': 'on-save', f'file:{folder}': 'monthly day 1'}
        self.save(build())
        now = datetime(2026, 12, 5)
        due = results.due(REPO, self.workflow, setting, now)
        self.assertEqual([(r.key, t) for r, t in due], [('2026-11', f'file:{folder}')])
        results.publish(due[0][0], due[0][1], FakeGh())
        self.assertEqual(results.due(REPO, self.workflow, setting, now), [])
        # Before December's first day, November hasn't closed: October's is due, and isn't kept.
        self.assertEqual(results.due(REPO, self.workflow, setting, datetime(2026, 11, 25)), [])

    def test_cli_publishes_due_copies_and_reports_failures(self) -> None:
        folder = self.tmp / 'monthly'
        self.settings(
            f"[workflows]\nenabled = ['{self.workflow}']\n"
            f"[{self.workflow}.publish]\n'file:{folder}' = 'monthly day 1'\n"
            f"'pdf:{self.tmp / 'pdf'}' = 'monthly day 1'\n"
        )
        self.save(build())
        now = datetime(2026, 12, 5)
        self.assertIn('would publish', cli._publish_due([REPO], now, dry_run=True))
        self.assertFalse(folder.exists())
        with mock.patch('artifacts.results.shutil.which', return_value=None):
            out = cli._publish_due([REPO], now, dry_run=False)
        self.assertIn(f'published {REPO} {self.workflow}/2026-11 to file:{folder}', out)
        self.assertIn('not published', out)
        self.assertIn('needs pandoc', out)
        self.assertEqual(len(list(folder.iterdir())), 1)


class PdfTests(Store):
    def test_converted_with_pandoc(self) -> None:
        pandoc = self.tmp / 'pandoc'
        pandoc.write_text(
            '#!/bin/sh\nwhile [ "$1" != "-o" ]; do shift; done\nprintf "%%PDF" > "$2"\n'
        )
        pandoc.chmod(pandoc.stat().st_mode | stat.S_IEXEC)
        result = self.save(build())
        with mock.patch('artifacts.results.shutil.which', return_value=str(pandoc)):
            where = results.publish(result, f'pdf:{self.tmp / "out"}', FakeGh())
        self.assertTrue(where.endswith(f'{self.workflow}-2026-11.pdf'))
        self.assertEqual(Path(where).read_text(), '%PDF')

    def test_without_pandoc_or_when_it_fails(self) -> None:
        result = self.save(build())
        with mock.patch('artifacts.results.shutil.which', return_value=None):
            with self.assertRaisesRegex(results.ResultError, 'needs pandoc'):
                results.publish(result, f'pdf:{self.tmp}', FakeGh())
        with mock.patch('artifacts.results.shutil.which', return_value='/bin/false'):
            with self.assertRaisesRegex(results.ResultError, 'pandoc failed'):
                results.publish(result, f'pdf:{self.tmp}', FakeGh())
        self.assertEqual(results.load(REPO, self.workflow, '2026-11').published, [])

    def test_doctor_checks_for_pandoc(self) -> None:
        self.assertEqual(doctor.PANDOC.name, 'pandoc')


class CliTests(Store):
    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop('MASON_UNATTENDED', None)
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=env,
        )  # fmt: skip

    def test_on_save_targets_only_when_kept(self) -> None:
        now_folder, later_folder = self.tmp / 'now', self.tmp / 'later'
        self.settings(
            f"[{self.workflow}.publish]\n'file:{now_folder}' = 'on-save'\n"
            f"'file:{later_folder}' = 'manual'\n"
        )
        directory, _ = run.start(self.tmp / 'runs', self.workflow, REPO, SHA_A, env={})
        (directory / 'assessment.json').write_text(json.dumps(build()), encoding='utf-8')
        (directory / 'body.md').write_text('# Assessment\n', encoding='utf-8')
        manifest = {
            'schema': 'result/1', 'key': '2026-11', 'title': 'Assessment', 'body': 'body.md',
            'files': ['assessment.json'],
        }  # fmt: skip
        (directory / 'result.json').write_text(json.dumps(manifest), encoding='utf-8')
        result = self.mason('keep', str(directory), '--publish')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(now_folder.exists())
        self.assertFalse(later_folder.exists())

        listed = self.mason('results', '--project', REPO)
        self.assertIn(f'file:{later_folder}: not published yet (manual)', listed.stdout)

        # `mason publish` with no --to goes to every target, whenever it is published.
        result = self.mason('publish', f'{self.workflow}/2026-11', '--project', REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(later_folder.exists())

    def test_only_later_targets(self) -> None:
        self.settings(f"[{self.workflow}.publish]\n'file:{self.tmp}' = 'manual'\n")
        result = self.save(build())
        lines = cli._publish_to(REPO, result, when=targets.ON_SAVE)
        self.assertEqual(len(lines), 1)
        self.assertIn('published later', lines[0])
        self.assertIn('(manual)', lines[0])

    def test_a_bad_setting_is_refused(self) -> None:
        self.settings(f"[{self.workflow}.publish]\nissue = 'sometimes'\n")
        self.save(build())
        result = self.mason('publish', f'{self.workflow}/2026-11', '--project', REPO)
        self.assertEqual(result.returncode, 1)
        self.assertIn('publish.issue', result.stderr)
        self.assertIn('sometimes', result.stderr)
        self.assertIn('not published', cli._publish_due([REPO], datetime(2026, 12, 5), False))


if __name__ == '__main__':
    unittest.main()
