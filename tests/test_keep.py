"""The engine keeps a run's result (docs/workflows.md §6.2): `result/1`, `mason keep`, run-end."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import inbox, keep, paths, results, run, skills

from . import ROOT
from .fixtures import FINDING, SHA_A
from .identity import give_all

REPO = FINDING['project']
SCRIPT = ROOT / 'bin' / 'artifact'


def manifest(**changes: object) -> dict:
    base = {
        'schema': 'result/1',
        'key': '2026-11',
        'title': 'Sentry triage (production): 2026-11-02',
        'body': 'body.md',
        'files': ['findings/*.json'],
    }
    return {**base, **changes}


class Clean(unittest.TestCase):
    workflow = 'sentry-errors'

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.run_dir, _ = run.start(self.tmp / 'runs', self.workflow, REPO, SHA_A, env={})
        (self.run_dir / 'body.md').write_text('# Triage\n', encoding='utf-8')
        (self.run_dir / 'findings' / 'one.json').write_text(json.dumps(FINDING), encoding='utf-8')

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def leave(self, value: object) -> None:
        (self.run_dir / keep.MANIFEST).write_text(json.dumps(value), encoding='utf-8')


class ValidateTests(unittest.TestCase):
    def test_valid(self) -> None:
        self.assertEqual(keep.validate(manifest()), [])
        self.assertEqual(keep.validate(manifest(comment='comment.md')), [])

    def test_malformed(self) -> None:
        for changes, where in (
            ({'schema': 'result/2'}, '$.schema'),
            ({'key': '../2026'}, '$.key'),
            ({'key': ''}, '$.key'),
            ({'title': 3}, '$.title'),
            ({'body': '/etc/passwd'}, '$.body'),
            ({'comment': '../x.md'}, '$.comment'),
            ({'files': 'a.json'}, '$.files'),
            ({'files': ['ok.json', '../../x.json']}, '$.files[1]'),
            ({'extra': 1}, '$.extra'),
        ):
            with self.subTest(changes=changes):
                errors = keep.validate(manifest(**changes))
                self.assertTrue(any(e.startswith(where) for e in errors), errors)
        self.assertTrue(keep.validate([]))
        self.assertTrue(keep.validate('result'))


class KeepTests(Clean):
    def test_nothing_left(self) -> None:
        self.assertEqual(keep.manifests(self.run_dir), [])
        self.assertEqual(keep.keep(self.run_dir), [])

    def test_kept_once(self) -> None:
        self.leave(manifest())
        saved = keep.keep(self.run_dir, ('finding/2',))
        self.assertEqual([(r.workflow, r.key) for r in saved], [(self.workflow, '2026-11')])
        self.assertTrue((saved[0].path / 'one.json').exists())
        self.assertEqual(keep.keep(self.run_dir, ('finding/2',)), [])  # already kept
        self.assertEqual(len(keep.kept(self.run_dir)), 1)

    def test_several_results(self) -> None:
        self.leave([manifest(), manifest(key='2026-10')])
        self.assertEqual(len(keep.keep(self.run_dir)), 2)

    def test_a_glob_may_match_nothing_but_a_name_must_exist(self) -> None:
        self.leave(manifest(files=['none/*.json']))
        self.assertEqual(len(keep.keep(self.run_dir)), 1)
        self.leave(manifest(key='2026-10', files=['missing.json']))
        with self.assertRaisesRegex(keep.KeepError, 'missing.json: does not exist'):
            keep.keep(self.run_dir)

    def test_what_the_workflow_produces_must_be_there(self) -> None:
        self.leave(manifest(files=[]))
        with self.assertRaisesRegex(keep.KeepError, 'produces assessment/1, but .* hold no'):
            keep.keep(self.run_dir, ('assessment/1', 'finding/2'))
        self.assertEqual(keep.kept(self.run_dir), [])

    def test_malformed_manifests(self) -> None:
        for value, message in (
            ('{', 'not valid JSON'),
            ([], 'empty list'),
            ([manifest(), manifest()], 'same key'),
            (manifest(key='a b'), r'\$.key'),
        ):
            with self.subTest(value=value):
                path = self.run_dir / keep.MANIFEST
                path.write_text(value if isinstance(value, str) else json.dumps(value))
                with self.assertRaisesRegex(keep.KeepError, message):
                    keep.manifests(self.run_dir)

    def test_an_invalid_artifact_saves_nothing(self) -> None:
        bad = {**FINDING, 'severity': 'apocalyptic'}
        (self.run_dir / 'findings' / 'one.json').write_text(json.dumps(bad), encoding='utf-8')
        self.leave(manifest())
        with self.assertRaisesRegex(keep.KeepError, 'error'):
            keep.keep(self.run_dir)
        self.assertEqual(results.listing(REPO), [])


class DeclarationTests(unittest.TestCase):
    def test_produces(self) -> None:
        skill = skills.resolve('dependency-assessment')
        self.assertEqual(skill.workflow.produces, ('assessment/1', 'finding/2'))
        self.assertEqual(skills.resolve('code-review').workflow.produces, ('review/1',))
        self.assertEqual(skills.resolve('example-investigation').workflow.produces, ())

    def test_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x' / 'SKILL.md'
            path.parent.mkdir()
            path.write_text(
                "---\nname: x\nmetadata:\n  mason-task: 'X'\n  mason-produces: 'x'\n---\n"
            )
            with self.assertRaisesRegex(skills.SkillError, 'mason-produces'):
                skills.read(path)


def data_only() -> dict:
    return {k: v for k, v in manifest().items() if k != 'body'}


class FakeGh:
    """GitHub, for an issue target: no issue open yet, and a new one opened."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        if args[:2] == ('issue', 'list'):
            return '[]'
        return 'https://github.com/example/project/issues/9\n'


class SeparateTests(Clean):
    """Keeping never depends on publishing (docs/workflows.md §6.2)."""

    def test_data_without_a_body_is_kept(self) -> None:
        self.leave(data_only())
        (saved,) = keep.keep(self.run_dir, ('finding/2',))
        self.assertIsNone(saved.body())
        self.assertNotIn('body', saved.meta)
        self.assertIn('holds data only (one.json)', results.show(saved))
        with self.assertRaisesRegex(results.ResultError, 'no body to publish'):
            results.publish(saved, f'file:{self.tmp / "out"}', FakeGh())
        (failed,) = results.failures(saved)
        self.assertEqual(failed['target'], f'file:{self.tmp / "out"}')
        (item,) = inbox.publish_items(REPO, dict(os.environ))
        self.assertEqual(item.kind, inbox.BROKEN)
        self.assertIn('kept but not published', item.text)
        self.assertIn(f'mason publish sentry-errors/2026-11 --project {REPO} --to', item.where)
        for text in ('{', '{}', '[1]'):
            with self.subTest(text=text):
                (saved.path / results.FAILED).write_text(text, encoding='utf-8')
                (broken,) = inbox.publish_items(REPO, dict(os.environ))
                self.assertIn("can't read its failed publishes", broken.text)
        # The next failed publish replaces a file that can't be read.
        with self.assertRaises(results.ResultError):
            results.publish(saved, 'issue', FakeGh(), repo=REPO)
        self.assertEqual([f['target'] for f in results.failures(saved)], ['issue'])

    def test_neither_body_nor_data_is_refused(self) -> None:
        self.leave({**data_only(), 'files': ['none/*.json']})
        with self.assertRaisesRegex(keep.KeepError, 'a body, data files, or both'):
            keep.keep(self.run_dir)

    def test_too_long_for_github_is_kept_and_goes_elsewhere(self) -> None:
        (self.run_dir / 'body.md').write_text('x' * 70_000, encoding='utf-8')
        self.leave(manifest())
        (saved,) = keep.keep(self.run_dir, ('finding/2',))
        gh = FakeGh()
        with self.assertRaisesRegex(results.ResultError, 'GitHub allows 65536. The result is kept'):
            results.publish(saved, 'issue', gh, repo=REPO)
        self.assertEqual(gh.calls, [])  # refused before anything was sent
        where = results.publish(saved, f'file:{self.tmp / "out"}', gh)
        self.assertTrue(Path(where).is_file())
        self.assertEqual([f['target'] for f in results.failures(saved)], ['issue'])

    def test_a_publish_that_succeeds_clears_its_failure(self) -> None:
        (self.run_dir / 'body.md').write_text('x' * 70_000, encoding='utf-8')
        self.leave(manifest())
        (saved,) = keep.keep(self.run_dir, ('finding/2',))
        with self.assertRaises(results.ResultError):
            results.publish(saved, 'issue', FakeGh(), repo=REPO)
        # A shorter version of the same result: the failure is kept with it until it publishes.
        again, _ = run.start(self.tmp / 'again', self.workflow, REPO, SHA_A, env={})
        (again / 'body.md').write_text('# Triage\n', encoding='utf-8')
        (again / keep.MANIFEST).write_text(json.dumps({**manifest(), 'files': []}))
        (later,) = keep.keep(again)
        self.assertEqual(len(results.failures(later)), 1)
        self.assertEqual(len(inbox.publish_items(REPO, dict(os.environ))), 1)
        self.assertIn('issues/9', results.publish(later, 'issue', FakeGh(), repo=REPO))
        self.assertEqual(results.failures(later), [])
        self.assertFalse((later.path / results.FAILED).exists())
        self.assertEqual(inbox.publish_items(REPO, dict(os.environ)), [])


class CliTests(Clean):
    def mason(self, *args: str, unattended: bool = False) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop('MASON_UNATTENDED', None)
        if unattended:
            env['MASON_UNATTENDED'] = '1'
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=env,
        )  # fmt: skip

    def publish_to(self) -> Path:
        folder = self.tmp / 'published'
        settings = paths.settings(REPO)
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(f"version = 2\n[sentry-errors]\npublish = ['file:{folder}']\n")
        return folder

    def test_done_without_a_result_is_refused(self) -> None:
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done')
        self.assertEqual(result.returncode, 1)
        self.assertIn('the run left none', result.stderr)
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'nothing_to_do')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unattended_run_end_keeps_and_publishes(self) -> None:
        folder = self.publish_to()
        self.leave(manifest())
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done', unattended=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('saved sentry-errors/2026-11', result.stdout)
        self.assertIn(f'file:{folder}: ', result.stdout)
        self.assertEqual(len(list(folder.iterdir())), 1)

    def test_interactive_publishes_only_once_confirmed(self) -> None:
        folder = self.publish_to()
        self.leave(manifest())
        result = self.mason('keep', str(self.run_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('not published', result.stdout)
        self.assertIn(f"--to 'file:{folder}'", result.stdout)
        self.assertFalse(folder.exists())
        self.leave([manifest(), manifest(key='2026-10')])
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done', '--publish')
        self.assertEqual(result.returncode, 0, result.stderr)
        # Only the result not yet kept is saved and published at the end.
        self.assertIn('saved sentry-errors/2026-10', result.stdout)
        self.assertNotIn('saved sentry-errors/2026-11', result.stdout)
        self.assertEqual(len(list(folder.iterdir())), 1)

    def test_a_failed_publish_leaves_the_result_kept(self) -> None:
        blocked = self.tmp / 'a-file'
        blocked.write_text('not a directory')
        settings = paths.settings(REPO)
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(f"version = 2\n[sentry-errors]\npublish = ['file:{blocked}/x']\n")
        self.leave(manifest())
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done', unattended=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('saved sentry-errors/2026-11', result.stdout)
        self.assertIn('not published', result.stdout)
        self.assertIn('`mason inbox` lists it', result.stdout)
        self.assertEqual(json.loads((self.run_dir / 'run.json').read_text())['outcome'], 'done')
        (item,) = inbox.publish_items(REPO, dict(os.environ))
        self.assertIn(f'file:{blocked}/x', item.text)
        # `mason publish`, asked for by name, still fails as it did.
        again = self.mason('publish', 'sentry-errors/2026-11', '--project', REPO)
        self.assertEqual(again.returncode, 1)

    def test_a_bad_result_stops_run_end(self) -> None:
        self.leave(manifest(files=['missing.json']))
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done')
        self.assertEqual(result.returncode, 1)
        self.assertIn('does not exist', result.stderr)
        record = json.loads((self.run_dir / 'run.json').read_text())
        self.assertNotIn('outcome', record)  # not recorded as done

    def test_no_run_record(self) -> None:
        result = self.mason('keep', str(self.tmp))
        self.assertIn('no readable run record', result.stderr)


if __name__ == '__main__':
    unittest.main()
