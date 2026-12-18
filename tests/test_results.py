import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from artifacts import paths, project, results

from . import ROOT
from .fixtures import FINDING, RUN, FakeGh, make
from .identity import give_all

REPO = RUN['project']
T1 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


class Clean(unittest.TestCase):
    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.data_home(), paths.config_home()):
            shutil.rmtree(home, ignore_errors=True)

    def run_dir(self, run_id: str = RUN['id']) -> Path:
        directory = self.tmp / run_id
        directory.mkdir()
        (directory / 'run.json').write_text(json.dumps(make(RUN, id=run_id)))
        (directory / 'body.md').write_text(f'# Report\n\nfrom {run_id}\n')
        (directory / 'finding.json').write_text(json.dumps(FINDING))
        return directory

    def save(self, run_dir: Path, now: datetime = T1) -> Path:
        return results.save(
            run_dir / 'run.json',
            '2026-10',
            [run_dir / 'finding.json'],
            run_dir / 'body.md',
            'October report',
            now=now,
        )


class SaveTests(Clean):
    def test_saved_with_its_run_and_what_to_publish(self) -> None:
        saved = self.save(self.run_dir())
        self.assertEqual(saved, paths.results(REPO) / 'dependency-upgrades' / '2026-10')
        self.assertEqual(
            sorted(p.name for p in saved.iterdir()),
            ['body.md', 'finding.json', 'meta.json', 'run.json'],
        )
        meta = json.loads((saved / 'meta.json').read_text())
        self.assertEqual(
            meta,
            {
                'workflow': 'dependency-upgrades',
                'key': '2026-10',
                'title': 'October report',
                'body': 'body.md',
                'saved_at': '2026-11-01T09:00:00Z',
                'run': RUN['id'],
            },
        )

    def test_a_later_run_keeps_the_earlier_version(self) -> None:
        self.save(self.run_dir())
        saved = self.save(self.run_dir('20261112-090000-dependency-upgrades'), T2)
        self.assertIn('20261112', (saved / 'body.md').read_text())
        kept = saved / 'previous' / RUN['id']
        self.assertIn(RUN['id'], (kept / 'body.md').read_text())
        self.assertEqual(
            json.loads((kept / 'meta.json').read_text())['saved_at'], '2026-11-01T09:00:00Z'
        )

    def test_refusals(self) -> None:
        run_dir = self.run_dir()
        (run_dir / 'bad.json').write_text(json.dumps(make(FINDING, severity='urgent')))
        (run_dir / 'meta.json').write_text('{}')
        (run_dir / 'other.json').write_text(json.dumps({'schema': 'run/1'}))
        (run_dir / 'run' / 'x').mkdir(parents=True)
        for files, kwargs, message in (
            ([run_dir / 'bad.json'], {}, r'bad.json: \d error'),
            ([run_dir / 'missing.md'], {}, 'does not exist'),
            ([run_dir / 'meta.json'], {}, 'a name the result keeps'),
            (
                [run_dir / 'body.md', run_dir / 'run' / 'x' / '..' / '..' / 'body.md'],
                {},
                'same name',
            ),
            ([], {'title': ' '}, '--title is empty'),
            ([], {'key': '../x'}, 'letters, digits'),
            ([], {'run_file': run_dir / 'finding.json'}, 'not a run record'),
            ([], {'run_file': run_dir / 'other.json'}, 'project: is required'),
        ):
            arguments = {
                'run_file': run_dir / 'run.json',
                'key': '2026-10',
                'files': files,
                'body': run_dir / 'body.md',
                'title': 'T',
                **kwargs,
            }
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(results.ResultError, message),
            ):
                results.save(**arguments)
        self.assertFalse(paths.results(REPO).exists())


class PublishTests(Clean):
    def test_file_copies_are_replaced_and_recorded(self) -> None:
        result = results.load(REPO, 'dependency-upgrades', self.save(self.run_dir()).name)
        folder = self.tmp / 'shared'
        where = results.publish(result, f'file:{folder}', FakeGh([], []), now=T1)
        self.assertEqual(Path(where).name, 'example-project-dependency-upgrades-2026-10.md')
        self.assertIn('# Report', Path(where).read_text())
        self.save(self.run_dir('20261112-090000-dependency-upgrades'), T2)
        result = results.load(REPO, 'dependency-upgrades', '2026-10')
        self.assertEqual(len(result.stale()), 1)
        self.assertIn('older than the master', results.render([result]))
        results.publish(result, f'file:{folder}', FakeGh([], []), now=T2)
        result = results.load(REPO, 'dependency-upgrades', '2026-10')
        self.assertEqual((len(result.published), result.stale()), (1, []))
        self.assertIn('20261112', Path(where).read_text())

    def test_discussion(self) -> None:
        result = results.load(REPO, 'dependency-upgrades', self.save(self.run_dir()).name)
        gh = FakeGh(['Reports'], [])
        self.assertEqual(
            results.publish(result, 'discussion', gh, category='Reports'), 'https://x/d/9'
        )
        self.assertEqual(gh.created['title'], 'October report')
        self.assertIn('discussion: https://x/d/9', results.render(results.listing(REPO)))
        with self.assertRaisesRegex(results.ResultError, 'already "October report"'):
            found = [
                {'title': 'October report', 'url': 'https://x/d/9', 'category': {'name': 'Reports'}}
            ]
            results.publish(result, 'discussion:Reports', FakeGh(['Reports'], found))

    def test_bad_targets(self) -> None:
        result = results.load(REPO, 'dependency-upgrades', self.save(self.run_dir()).name)
        for target, message in (
            ('slack:#x', 'a target is'),
            ('file:', 'name the directory'),
            ('discussion', 'name the category'),
        ):
            with self.subTest(target=target), self.assertRaisesRegex(results.ResultError, message):
                results.publish(result, target, FakeGh([], []))

    def test_listing_and_removing(self) -> None:
        self.assertEqual(results.render(results.listing(REPO)), 'No results saved yet.\n')
        result = results.load(REPO, 'dependency-upgrades', self.save(self.run_dir()).name)
        self.assertIn('not published', results.render(results.listing(REPO, 'dependency-upgrades')))
        self.assertEqual(results.listing(REPO, 'code-review'), [])
        results.publish(result, f'file:{self.tmp / "x"}', FakeGh([], []))
        message = results.remove(results.load(REPO, 'dependency-upgrades', '2026-10'))
        self.assertIn('published copies are left in place', message)
        with self.assertRaisesRegex(results.ResultError, 'no result'):
            results.load(REPO, 'dependency-upgrades', '2026-10')


class FakeIssues:
    """gh for issues: the open issues it holds, and the calls made."""

    def __init__(self, open_issues: list[dict] | None = None) -> None:
        self.open, self.calls = open_issues or [], []

    def __call__(self, *args: str) -> str:
        self.calls.append(list(args))
        if args[:2] == ('issue', 'list'):
            return json.dumps(self.open)
        if args[:2] == ('issue', 'create'):
            return 'https://github.com/example/project/issues/5\n'
        return ''


class IssueTests(Clean):
    def saved(self, comment: bool) -> results.Result:
        run_dir = self.run_dir()
        (run_dir / 'comment.md').write_text('What changed.')
        results.save(
            run_dir / 'run.json', '2026-11', [], run_dir / 'body.md', 'Dependency assessment: November',
            comment=run_dir / 'comment.md' if comment else None,
        )  # fmt: skip
        return results.load(REPO, 'dependency-upgrades', '2026-11')

    def test_opens_the_issue_with_its_comment(self) -> None:
        gh = FakeIssues([{'number': 3, 'url': 'u3', 'title': 'Dependency assessment: November 2'}])
        result = self.saved(comment=True)
        self.assertEqual(result.meta['comment'], 'comment.md')
        url = results.publish(result, 'issue', gh)
        self.assertEqual(url, 'https://github.com/example/project/issues/5')
        create = next(c for c in gh.calls if c[:2] == ['issue', 'create'])
        self.assertIn('automation', create)
        self.assertEqual(create[create.index('--title') + 1], 'Dependency assessment: November')
        self.assertEqual(gh.calls[-1][:3], ['issue', 'comment', url])

    def test_a_later_version_replaces_the_body_and_comments(self) -> None:
        gh = FakeIssues([{'number': 5, 'url': 'u5', 'title': 'Dependency assessment: November'}])
        self.assertEqual(results.publish(self.saved(comment=True), 'issue', gh), 'u5')
        self.assertEqual(
            [c[:3] for c in gh.calls[1:]], [['issue', 'edit', 'u5'], ['issue', 'comment', 'u5']]
        )
        result = results.load(REPO, 'dependency-upgrades', '2026-11')
        self.assertEqual([p['where'] for p in result.published], ['u5'])

    def test_without_a_comment_an_open_issue_is_not_replaced(self) -> None:
        gh = FakeIssues([{'number': 5, 'url': 'u5', 'title': 'Dependency assessment: November'}])
        with self.assertRaisesRegex(results.ResultError, 'u5 is already'):
            results.publish(self.saved(comment=False), 'issue', gh)
        self.assertEqual(len(gh.calls), 1)


class ContinuedTests(Clean):
    """A result that carries on from an earlier one closes the earlier one's issue, through
    mason: the agent names the result, and never closes an issue itself."""

    def saved(self, key: str, run_id: str, continues: str | None = None) -> results.Result:
        run_dir = self.run_dir(run_id)
        results.save(
            run_dir / 'run.json', key, [], run_dir / 'body.md', f'Assessment {key}',
            continues=continues,
        )  # fmt: skip
        return results.load(REPO, 'dependency-upgrades', key)

    def test_the_earlier_issue_is_closed_pointing_at_the_new_one(self) -> None:
        earlier = self.saved('2026-10', '20261101-090000-dependency-upgrades')
        results.publish(earlier, 'issue', FakeIssues())  # issues/5
        later = self.saved('2026-11', '20261201-090000-dependency-upgrades', continues='2026-10')
        self.assertEqual(later.meta['continues'], '2026-10')

        class Gh(FakeIssues):
            def __call__(self, *args: str) -> str:
                if args[:2] == ('issue', 'view'):
                    self.calls.append(list(args))
                    return '{"state": "OPEN"}'
                if args[:2] == ('issue', 'create'):
                    self.calls.append(list(args))
                    return 'https://github.com/example/project/issues/6\n'
                return super().__call__(*args)

        gh = Gh()
        self.assertEqual(
            results.publish(later, 'issue', gh), 'https://github.com/example/project/issues/6'
        )
        close = [c for c in gh.calls if c[:2] == ['issue', 'close']]
        self.assertEqual(
            close,
            [[
                'issue', 'close', 'https://github.com/example/project/issues/5', '--comment',
                'Continued in https://github.com/example/project/issues/6.',
            ]],
        )  # fmt: skip

    def test_a_pack_reads_where_a_result_went_from_the_store(self) -> None:
        from artifacts import api

        earlier = self.saved('2026-10', '20261101-090000-dependency-upgrades')
        self.assertEqual(
            api.stored_result(REPO, 'dependency-upgrades', '2026-10').published_to('issue'), []
        )
        results.publish(earlier, 'issue', FakeIssues())
        stored = api.stored_result(REPO, 'dependency-upgrades', '2026-10')
        self.assertEqual(
            stored.published_to('issue'), ['https://github.com/example/project/issues/5']
        )
        self.assertEqual(stored.published_to('discussion'), [])

    def test_nothing_is_closed_that_mason_did_not_open_or_is_closed(self) -> None:
        later = self.saved(
            '2026-11', '20261201-090000-dependency-upgrades', continues='2026-09'
        )  # never kept
        gh = FakeIssues()
        results.publish(later, 'issue', gh)
        self.assertFalse([c for c in gh.calls if c[:2] == ['issue', 'close']])

    def test_a_bad_key_is_refused(self) -> None:
        for minute, bad in enumerate(('2026-11', '../x', '')):
            run_id = f'20261201-0{minute}0000-dependency-upgrades'
            with self.subTest(bad=bad), self.assertRaisesRegex(results.ResultError, 'continues'):
                self.saved('2026-11', run_id, continues=bad)


class FolderTests(Clean):
    """file: and pdf: targets publish under the group's folder, and nowhere else."""

    def test_relative_and_absolute(self) -> None:
        from .identity import give

        give('example', extra=f"[publish]\nfolder = '{self.tmp}'\n")
        self.assertEqual(results.folder_of(REPO, 'reports'), self.tmp / 'reports')
        self.assertEqual(results.folder_of(REPO, str(self.tmp / 'a')), self.tmp / 'a')
        for outside in ('/etc', '../elsewhere', str(self.tmp.parent)):
            with self.subTest(outside=outside):
                with self.assertRaisesRegex(results.ResultError, 'outside group example'):
                    results.folder_of(REPO, outside)
        give('example')
        with self.assertRaisesRegex(results.ResultError, 'set \\[publish\\] folder'):
            results.folder_of(REPO, 'reports')


class GetTests(Clean):
    """How one workflow reads another's result (docs/workflows.md §7.3)."""

    def saved(self, key: str, run_id: str, now: datetime) -> None:
        run_dir = self.run_dir(run_id)
        results.save(
            run_dir / 'run.json', key, [run_dir / 'finding.json'], run_dir / 'body.md', key, now=now
        )

    def test_artifacts_of_one_schema(self) -> None:
        self.saved('2026-10', '20261101-090000-dependency-upgrades', T1)
        result = results.load(REPO, 'dependency-upgrades', '2026-10')
        self.assertEqual(results.artifacts(result, 'finding/2'), [FINDING])
        with self.assertRaisesRegex(results.ResultError, 'has no assessment/1: it holds finding/2'):
            results.artifacts(result, 'assessment/1')
        # Another version of the contract is refused too, naming the one it holds.
        with self.assertRaisesRegex(results.ResultError, 'holds finding/2'):
            results.artifacts(result, 'finding/1')

    def test_latest_is_the_last_saved(self) -> None:
        self.saved('2026-11', '20261101-090000-dependency-upgrades', T1)
        self.saved('2026-10', '20261102-090000-dependency-upgrades', T2)  # a late backfill
        self.assertEqual(results.latest(REPO, 'dependency-upgrades').key, '2026-10')
        with self.assertRaisesRegex(results.ResultError, 'no sentry-errors result'):
            results.latest(REPO, 'sentry-errors')

    def test_malformed_json_in_a_result(self) -> None:
        self.saved('2026-10', '20261101-090000-dependency-upgrades', T1)
        result = results.load(REPO, 'dependency-upgrades', '2026-10')
        (result.path / 'broken.json').write_text('{', encoding='utf-8')
        with self.assertRaisesRegex(results.ResultError, 'not valid JSON'):
            results.artifacts(result, 'finding/2')


class CliTests(Clean):
    def mason(self, *args: str, stdin: str = '') -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
            capture_output=True, text=True, input=stdin, check=False,
        )  # fmt: skip

    def test_save_publish_list_remove(self) -> None:
        run_dir = self.run_dir()
        result = self.mason(
            'save-result', str(run_dir / 'finding.json'), '--run', str(run_dir / 'run.json'),
            '--key', '2026-10', '--title', 'October', '--body', str(run_dir / 'body.md'),
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = paths.settings(REPO)
        settings.parent.mkdir(parents=True)
        folder = self.tmp / 'reports'
        settings.write_text(f"version = 2\n[dependency-report]\npublish = ['file:{folder}']\n")
        self.assertEqual(project.value(REPO, 'dependency-report', 'publish'), [f'file:{folder}'])
        self.assertEqual(project.value(REPO, 'dependency-report', 'category'), 'Dependency reports')
        result = self.mason(
            'publish', 'dependency-upgrades/2026-10', '--project', REPO, '--to', f'file:{folder}'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith(f'file:{folder}: {folder}/'))
        result = self.mason('results', '--project', REPO)
        self.assertIn('dependency-upgrades/2026-10  October', result.stdout)
        result = self.mason('publish', 'dependency-upgrades', '--project', REPO)
        self.assertIn('give <workflow>/<key>', result.stderr)
        result = self.mason(
            'results', '--project', REPO, '--remove', 'dependency-upgrades/2026-10', stdin='n\n'
        )
        self.assertEqual(result.stdout, 'Nothing deleted.\n')
        result = self.mason(
            'results', '--project', REPO, '--remove', 'dependency-upgrades/2026-10', '--yes'
        )
        self.assertIn('Removed dependency-upgrades/2026-10', result.stdout)

    def test_get(self) -> None:
        for key, run_id, now in (
            ('2026-10', '20261101-090000-dependency-upgrades', T1),
            ('2026-11', '20261102-090000-dependency-upgrades', T2),
        ):
            run_dir = self.run_dir(run_id)
            results.save(
                run_dir / 'run.json', key, [run_dir / 'finding.json'], run_dir / 'body.md', key,
                now=now,
            )  # fmt: skip
        out = self.tmp / 'got.json'
        result = self.mason(
            'results', 'get', 'dependency-upgrades', '--latest', '--schema', 'finding/2',
            '--project', REPO, '-o', str(out),
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(out.read_text()), [FINDING])
        self.assertIn('from dependency-upgrades/2026-11', result.stderr)
        result = self.mason(
            'results', 'get', 'dependency-upgrades', '--within', '2026', '--schema', 'finding/2',
            '--project', REPO,
        )  # fmt: skip
        self.assertEqual(len(json.loads(result.stdout)), 2)
        result = self.mason(
            'results', 'get', 'dependency-upgrades/2026-10', '--schema', 'finding/2',
            '--project', REPO,
        )  # fmt: skip
        self.assertEqual(json.loads(result.stdout), [FINDING])

    def test_get_refusals(self) -> None:
        def get(*args: str) -> str:
            result = self.mason('results', 'get', *args)
            self.assertEqual(result.returncode, 1)
            return result.stderr

        self.assertIn('--schema', get('dependency-upgrades/2026-10', '--project', REPO))
        self.assertIn(
            'exactly one',
            get('dependency-upgrades', '--schema', 'finding/2', '--project', REPO),
        )
        self.assertIn(
            'exactly one',
            get('dependency-upgrades/2026-10', '--latest', '--schema', 'x/1', '--project', REPO),
        )
        self.assertIn(
            'no result', get('dependency-upgrades/2026-10', '--schema', 'x/1', '--project', REPO)
        )
        self.assertIn(
            'no dependency-upgrades results within',
            get('dependency-upgrades', '--within', '2026', '--schema', 'x/1', '--project', REPO),
        )
        self.assertIn(
            'not a',
            get('dependency-upgrades', '--within', 'soon', '--schema', 'x/1', '--project', REPO),
        )
        self.assertIn(
            'one project',
            get('w', '--latest', '--schema', 'x/1', '--project', 'a/b', '--project', 'c/d'),
        )
        result = self.mason('results', 'list', 'dependency-upgrades/2026-10')
        self.assertIn('`mason results get` takes a result', result.stderr)
        result = self.mason('results', 'dependency-upgrades/2026-10')
        self.assertIn('invalid choice', result.stderr)

    def test_an_empty_publish_setting_keeps_the_result_only(self) -> None:
        run_dir = self.run_dir()
        results.save(run_dir / 'run.json', '2026-10', [], run_dir / 'body.md', 'T')
        settings = paths.settings(REPO)
        settings.parent.mkdir(parents=True)
        settings.write_text('version = 2\n[dependency-upgrades]\npublish = []\n')
        # An empty `publish`: nothing is published.
        result = self.mason('publish', 'dependency-upgrades/2026-10', '--project', REPO)
        self.assertIn('kept, not published', result.stdout)


if __name__ == '__main__':
    unittest.main()
