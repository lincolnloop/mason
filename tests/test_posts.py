"""What mason put in a post on GitHub, read from the store (docs/workflows.md §8.3)."""

import json
import os
import shutil
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from artifacts import collect, embed, keep, paths, posts, results, run

from . import ROOT
from .fixtures import FINDING, RUN, SHA_A, make

REPO = FINDING['project']
SCRIPT = ROOT / 'bin' / 'artifact'


class Store(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = dict(os.environ)
        self.minute = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)
        shutil.rmtree(paths.state_home(), ignore_errors=True)

    def kept(self, finding: dict, key: str = '2026-11') -> results.Result:
        """A sentry-errors result holding one finding, as a run keeps it."""
        self.minute += 1
        now = datetime(2026, 11, 2, 9, self.minute, tzinfo=UTC)
        run_dir, _ = run.start(self.tmp / 'runs', 'sentry-errors', REPO, SHA_A, env={}, now=now)
        (run_dir / 'body.md').write_text('# Triage\n', encoding='utf-8')
        (run_dir / 'findings' / 'one.json').write_text(json.dumps(finding), encoding='utf-8')
        manifest = {
            'schema': 'result/1',
            'key': key,
            'title': 'Sentry triage',
            'body': 'body.md',
            'files': ['findings/*.json'],
        }
        (run_dir / keep.MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
        (saved,) = keep.keep(run_dir)
        return saved

    def post(self, result: results.Result) -> str:
        """The body as published on GitHub."""
        return results._posted(result, result.body() or '')


class ReferenceTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        line = posts.reference('sentry-errors', '2026-11', '20261102-000000-sentry-errors')
        body = f'# Triage\n\nFor people.\n\n{line}\n'
        self.assertEqual(
            posts.referenced(body), ('sentry-errors', '2026-11', '20261102-000000-sentry-errors')
        )
        self.assertTrue(posts.is_masons(body))

    def test_a_result_no_run_saved(self) -> None:
        line = posts.reference('notes', '2026-11-02-readiness', None)
        self.assertEqual(posts.referenced(line), ('notes', '2026-11-02-readiness', None))

    def test_what_people_wrote(self) -> None:
        for body in ('Looks good.', '<!-- mason:result ../x run y -->', ''):
            with self.subTest(body=body):
                self.assertIsNone(posts.referenced(body))
                self.assertFalse(posts.is_masons(body))
        self.assertTrue(posts.is_masons(posts.record(RUN['id'], 'stopped_pr_open')))
        self.assertTrue(posts.is_masons(embed.embed(FINDING)))  # posted before 0.7


class ArtifactTests(Store):
    def test_read_from_the_store(self) -> None:
        saved = self.kept(FINDING)
        body = self.post(saved)
        self.assertEqual(embed.extract(body), [])
        found = posts.artifacts(REPO, body, self.env)
        self.assertEqual({a['schema'] for a in found}, {'finding/2', 'run/1'})
        self.assertIn(FINDING, found)

    def test_the_version_that_was_posted(self) -> None:
        first = self.post(self.kept(FINDING))
        later = make(FINDING, title='A later wording')
        second = self.post(self.kept(later))
        self.assertIn(FINDING, posts.artifacts(REPO, first, self.env))
        self.assertIn(later, posts.artifacts(REPO, second, self.env))

    def test_a_post_from_before_the_store(self) -> None:
        self.assertEqual(posts.artifacts(REPO, embed.embed(FINDING), self.env), [FINDING])
        damaged = embed.embed(FINDING).replace('"schema"', '"schema')
        self.assertEqual(posts.artifacts(REPO, damaged, self.env), [])

    def test_a_result_this_machine_does_not_hold(self) -> None:
        body = posts.reference('sentry-errors', '2025-01', RUN['id'])
        self.assertEqual(posts.artifacts(REPO, body, self.env), [])

    def test_attach_and_of(self) -> None:
        body = self.post(self.kept(FINDING))
        (post,) = posts.attach(REPO, [{'body': body}], self.env)
        self.assertEqual(posts.of(post, 'finding/2'), [FINDING])
        self.assertEqual(posts.of({'body': embed.embed(FINDING)}, 'finding/2'), [FINDING])
        self.assertEqual(posts.of({'body': None}), [])


class ReaderTests(Store):
    def test_open_findings_from_the_store(self) -> None:
        body = self.post(self.kept(FINDING))
        issues = [{'url': 'https://github.com/example/project/issues/3', 'body': body}]
        older = [{'url': 'https://github.com/example/project/pull/2', 'body': 'Not mason.'}]

        def gh(kind: str, *args: str) -> str:
            return json.dumps(issues if kind == 'issue' else older)

        with mock.patch.object(collect, 'gh', gh):
            found = collect.open_findings(REPO, env=self.env)
        self.assertEqual(found, {FINDING['fingerprint']: issues[0]['url']})


if __name__ == '__main__':
    unittest.main()
