"""Analyses started by mason: the `brief` input, the `assessment` workflow, and a result kept as
a note (docs/workflows.md §13.8)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import keep, notes, paths, results, run, runner, skills

from . import ROOT
from .fixtures import SHA_A

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'


def note_manifest(**changes: object) -> dict:
    base = {
        'schema': 'result/1',
        'as': 'note',
        'title': 'Django 6 readiness',
        'body': 'note.md',
        'category': 'dependencies',
        'tags': ['django'],
    }
    return {key: value for key, value in {**base, **changes}.items() if value is not None}


class BriefTests(unittest.TestCase):
    def test_the_assessment_takes_a_brief(self) -> None:
        spec = skills.resolve('assessment').workflow
        self.assertTrue(spec.needs_brief)
        self.assertFalse(spec.needs_pr)
        self.assertEqual(spec.produces, ())
        text = runner.prompt('assessment', brief='How ready is it for Django 6?', spec=spec)
        self.assertTrue(text.startswith('Run the assessment for this project on the brief below.'))
        self.assertTrue(text.rstrip().endswith('How ready is it for Django 6?'))
        self.assertIn('unattended.', runner.prompt('assessment', '', '', True, spec, brief='x'))

    def test_refused_without_a_brief_or_too_long(self) -> None:
        spec = skills.resolve('assessment').workflow
        for brief in (None, '  '):
            with self.assertRaisesRegex(ValueError, 'give --brief or --brief-file'):
                runner.prompt('assessment', brief=brief, spec=spec)
        with self.assertRaisesRegex(ValueError, 'at most'):
            runner.prompt('assessment', brief='x' * (runner.BRIEF_LIMIT + 1), spec=spec)

    def test_task_and_inputs_must_agree(self) -> None:
        for metadata in (
            "  mason-task: 'X {brief}'\n",
            "  mason-task: 'X'\n  mason-inputs: 'brief'\n",
        ):
            with self.subTest(metadata=metadata), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'x' / 'SKILL.md'
                path.parent.mkdir()
                path.write_text(f'---\nname: x\nmetadata:\n{metadata}---\n')
                with self.assertRaisesRegex(skills.SkillError, '{brief}'):
                    skills.read(path)


class Store(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.run_dir, _ = run.start(self.tmp / 'runs', 'assessment', REPO, SHA_A, env={})
        (self.run_dir / 'note.md').write_text('# Django 6 readiness\n\nReady.\n', 'utf-8')

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home(), paths.cache_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def leave(self, value: object) -> None:
        (self.run_dir / keep.MANIFEST).write_text(json.dumps(value), encoding='utf-8')


class NoteManifestTests(Store):
    def test_valid(self) -> None:
        self.assertEqual(keep.validate(note_manifest()), [])
        self.assertEqual(keep.validate(note_manifest(category=None, tags=None)), [])

    def test_malformed(self) -> None:
        for changes, where in (
            ({'key': '2026-11'}, '$.key'),
            ({'files': []}, '$.files'),
            ({'comment': 'c.md'}, '$.comment'),
            ({'category': 'Not A Label'}, '$.category'),
            ({'tags': 'django'}, '$.tags'),
            ({'body': '../x.md'}, '$.body'),
            ({'title': None}, '$'),
        ):
            with self.subTest(changes=changes):
                errors = keep.validate(note_manifest(**changes))
                self.assertTrue(any(e.startswith(where) for e in errors), errors)
        errors = keep.validate({**note_manifest(), 'as': 'poem'})
        self.assertTrue(any(e.startswith('$') for e in errors), errors)

    def test_kept_as_a_proposed_note_once(self) -> None:
        self.leave(note_manifest())
        (saved,) = keep.keep(self.run_dir)
        self.assertEqual(saved.workflow, notes.WORKFLOW)
        meta = notes.load(REPO, saved.key).meta
        self.assertEqual(
            (meta['title'], meta['status'], meta['category'], meta['tags']),
            ('Django 6 readiness', 'proposed', 'dependencies', ['django']),
        )
        self.assertEqual(keep.keep(self.run_dir), [])  # already kept

    def test_a_result_takes_its_own_category(self) -> None:
        (self.run_dir / 'body.md').write_text('# Report\n', encoding='utf-8')
        manifest = {
            'schema': 'result/1', 'key': '2026-11', 'title': 'Report', 'body': 'body.md',
            'files': [], 'category': 'billing',
        }  # fmt: skip
        self.leave(manifest)
        (saved,) = keep.keep(self.run_dir)
        self.assertEqual(results.load(REPO, saved.workflow, '2026-11').meta['category'], 'billing')

    def test_a_missing_body_saves_nothing(self) -> None:
        self.leave(note_manifest(body='absent.md'))
        with self.assertRaisesRegex(keep.KeepError, 'does not exist'):
            keep.keep(self.run_dir)
        self.assertEqual(notes.listing(REPO), [])


class CliTests(Store):
    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop('MASON_UNATTENDED', None)
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=env,
        )  # fmt: skip

    def settings(self) -> None:
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('version = 1\n', encoding='utf-8')

    def test_run_with_a_brief(self) -> None:
        self.settings()
        brief = self.tmp / 'brief.md'
        brief.write_text('How ready is it for Django 6?\n', encoding='utf-8')
        result = self.mason(
            'run', 'assessment', '--project', REPO, '--brief-file', str(brief),
            '--category', 'dependencies', '--unattended', '--dry-run',
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('How ready is it for Django 6?', result.stdout)
        self.assertIn('listed under the category dependencies', result.stdout)

    def test_refused(self) -> None:
        self.settings()
        for args, message in (
            (('run', 'assessment', '--project', REPO, '--dry-run'), 'give --brief'),
            (('run', 'dependency-report', '--project', REPO, '--brief', 'x', '--dry-run'),
             'takes no brief'),
            (('run', 'assessment', '--project', REPO, '--brief', 'x', '--category', 'A B',
              '--dry-run'), '--category'),
            (('run', 'assessment', '--project', REPO, '--brief-file', str(self.tmp / 'none'),
              '--dry-run'), '--brief-file'),
        ):  # fmt: skip
            with self.subTest(args=args):
                result = self.mason(*args)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stderr)

    def test_run_end_saves_the_note(self) -> None:
        self.leave(note_manifest())
        result = self.mason('run-end', str(self.run_dir), '--outcome', 'done')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('saved notes/', result.stdout)
        self.assertEqual(len(notes.listing(REPO)), 1)


if __name__ == '__main__':
    unittest.main()
