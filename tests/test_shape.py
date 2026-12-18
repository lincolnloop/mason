"""One shape for every workflow: a run keeps a result, and mason publishes it, whether it is a
report, a review or a change (docs/workflows.md §1)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from artifacts import embed, keep, paths, posts, results, run, skills, targets

from . import ROOT
from .fixtures import CHANGE, DIFF, REVIEW, SHA_A, make
from .identity import give_all

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'


def mason(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, '-I', str(SCRIPT), *args],
        capture_output=True, text=True, check=False, env=dict(os.environ),
    )  # fmt: skip


class FakeGh:
    """GitHub, as `gh` answers: `open_prs` are the pull requests open from the branch."""

    def __init__(self, open_prs: list[dict] | None = None) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.open_prs = open_prs or []
        self.sent: list[str] = []  # the files given as a body or input, as they were sent

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        for flag in ('--body-file', '--input'):
            if flag in args:
                self.sent.append(Path(args[args.index(flag) + 1]).read_text(encoding='utf-8'))
        if args[:2] == ('pr', 'list'):
            return json.dumps(self.open_prs)
        if args[:2] == ('pr', 'create'):
            return 'https://github.com/example/project/pull/9\n'
        if args[0] == 'api':
            return json.dumps({'html_url': 'https://github.com/example/project/pull/7#review-1'})
        return ''

    def made(self, *prefix: str) -> list[tuple[str, ...]]:
        return [c for c in self.calls if c[: len(prefix)] == prefix]


class Store(unittest.TestCase):
    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.minute = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def start(self, workflow: str) -> Path:
        self.minute += 1  # a run's id is its start, to the second
        directory, _ = run.start(
            self.tmp / f'runs-{self.minute}', workflow, REPO, SHA_A, env={},
            now=datetime(2026, 12, 1, 9, self.minute, tzinfo=UTC),
        )  # fmt: skip
        return directory

    def write(self, directory: Path, name: str, value: object) -> Path:
        path = directory / name
        text = value if isinstance(value, str) else json.dumps(value)
        path.write_text(text, encoding='utf-8')
        return path

    def review_run(self, diff: bool = True) -> Path:
        directory = self.start('code-review')
        self.write(directory, 'review.json', REVIEW)
        self.write(directory, 'payload.json', {'event': 'COMMENT', 'body': 'Review'})
        self.write(directory, 'comment.md', '# Review\n')
        files = ['review.json', 'payload.json']
        if diff:
            self.write(directory, 'pr.diff', DIFF)
            files.append('pr.diff')
        self.write(directory, keep.MANIFEST, {
            'schema': 'result/1', 'key': 'pr-7-cccccccccccc', 'title': 'Code review of #7',
            'body': 'comment.md', 'files': files,
        })  # fmt: skip
        return directory

    def change_run(self, **changes: object) -> results.Result:
        directory = self.start('dependency-upgrades')
        self.write(directory, 'change.json', make(CHANGE, **changes))
        self.write(directory, 'body.md', '# Upgrades\n')
        self.write(directory, keep.MANIFEST, {
            'schema': 'result/1', 'key': '20261201-090100', 'title': CHANGE['summary'],
            'body': 'body.md', 'files': ['change.json'],
        })  # fmt: skip
        (saved,) = keep.keep(directory, ('change/2', 'finding/2'))
        return saved


class FileTests(Store):
    def test_one_of_the_results_files(self) -> None:
        directory = self.start('sentry-errors')
        self.write(directory, 'EXAMPLE-1A2.json', {'frames': []})
        self.write(directory, 'triage.md', '# Triage\n')
        result_dir = results.save(
            directory / 'run.json', 'production-2026-12-01', [directory / 'EXAMPLE-1A2.json'],
            directory / 'triage.md', 'Sentry triage',
        )  # fmt: skip
        result = results.load(REPO, 'sentry-errors', result_dir.name)
        self.assertEqual(json.loads(results.file(result, 'EXAMPLE-1A2.json')), {'frames': []})
        for name in ('meta.json', '../run.json', 'absent.json'):
            with self.subTest(name=name), self.assertRaisesRegex(results.ResultError, 'it keeps'):
                results.file(result, name)
        address = f'sentry-errors/{result.key}'
        got = mason('results', 'get', address, '--file', 'EXAMPLE-1A2.json', '--project', REPO)
        self.assertEqual(json.loads(got.stdout), {'frames': []})
        for args, message in (
            (('results', 'get', address, '--file', 'x', '--schema', 'finding/2'), 'one of'),
            (('results', 'get', 'sentry-errors', '--latest', '--file', 'x'), '<workflow>/<key>'),
        ):
            with self.subTest(args=args):
                refused = mason(*args, '--project', REPO)
                self.assertIn(message, refused.stderr)


class TargetTests(unittest.TestCase):
    def test_review_and_pull_request(self) -> None:
        self.assertEqual(targets.check(['review', 'pull-request']), [])
        self.assertEqual(targets.NEEDS, {'review': 'review/1', 'pull-request': 'change/2'})
        for bad in ('review:7', 'pull-request:main'):
            with self.subTest(bad=bad):
                self.assertIn('takes no argument', targets.check([bad])[0][1])


class ReviewTests(Store):
    def test_kept_with_its_diff(self) -> None:
        (saved,) = keep.keep(self.review_run(), ('review/1',))
        self.assertEqual(saved.workflow, 'code-review')
        self.assertTrue((saved.path / 'pr.diff').is_file())
        with self.assertRaisesRegex(keep.KeepError, 'add the PR diff'):
            keep.keep(self.review_run(diff=False), ('review/1',))

    def test_posted_once(self) -> None:
        (saved,) = keep.keep(self.review_run(), ('review/1',))
        gh = FakeGh()
        where = results.publish(saved, 'review', gh, repo=REPO)
        self.assertEqual(where, 'https://github.com/example/project/pull/7#review-1')
        (call,) = gh.made('api')
        self.assertIn('repos/example/project/pulls/7/reviews', call)
        (sent,) = gh.sent
        body = json.loads(sent)['body']
        # Posted for people, with one reference back to the store, where the review is read.
        self.assertEqual(embed.extract(body), [])
        self.assertEqual(posts.referenced(body), ('code-review', saved.key, saved.meta['run']))
        (review,) = posts.of({'body': body, 'artifacts': posts.artifacts(REPO, body)}, 'review/1')
        self.assertEqual(review['pr'], 7)
        again = results.load(REPO, 'code-review', saved.key)
        self.assertEqual(results.publish(again, 'review', gh, repo=REPO), where)
        self.assertEqual(len(gh.made('api')), 1)  # this version is already posted

    def test_a_new_version_is_not_posted_over_the_old(self) -> None:
        (saved,) = keep.keep(self.review_run(), ('review/1',))
        results.publish(saved, 'review', FakeGh(), repo=REPO)
        keep.keep(self.review_run(), ('review/1',), now=datetime(2026, 12, 2, tzinfo=UTC))
        later = results.load(REPO, 'code-review', saved.key)
        with self.assertRaisesRegex(results.ResultError, 'already posted'):
            results.publish(later, 'review', FakeGh(), repo=REPO)

    def test_refused_for_a_result_with_no_review(self) -> None:
        result = self.change_run()
        with self.assertRaisesRegex(results.ResultError, 'has no review/1'):
            results.publish(result, 'review', FakeGh(), repo=REPO)


class PullRequestTests(Store):
    def setUp(self) -> None:
        super().setUp()
        self.pushed: list[tuple[str, str, str]] = []
        self.addCleanup(setattr, results, 'PUSH', results.PUSH)
        results.PUSH = lambda project, change, repo: self.pushed.append(
            (project, change['branch'], repo)
        )

    def test_opened_from_the_branch(self) -> None:
        gh = FakeGh()
        where = results.publish(self.change_run(), 'pull-request', gh, repo=REPO)
        self.assertEqual(where, 'https://github.com/example/project/pull/9')
        # mason pushes the branch first, as the project's identity: a session can't.
        self.assertEqual(self.pushed, [(REPO, CHANGE['branch'], REPO)])
        (call,) = gh.made('pr', 'create')
        self.assertEqual(call[call.index('--head') + 1], CHANGE['branch'])
        self.assertEqual(call[call.index('--title') + 1], CHANGE['summary'])
        self.assertIn('automation', call)
        self.assertNotIn('--draft', call)

    def test_a_draft_when_a_check_ran_nowhere(self) -> None:
        verified = [{'check': 'make test', 'result': 'skipped', 'note': 'no CI'}]
        result = self.change_run(verified=verified, not_verified=['make test'])
        gh = FakeGh()
        results.publish(result, 'pull-request', gh, repo=REPO)
        self.assertIn('--draft', gh.made('pr', 'create')[0])

    def test_an_open_pull_request_gets_the_new_body(self) -> None:
        url = 'https://github.com/example/project/pull/5'
        gh = FakeGh(open_prs=[{'number': 5, 'url': url}])
        self.assertEqual(results.publish(self.change_run(), 'pull-request', gh, repo=REPO), url)
        self.assertEqual(gh.made('pr', 'create'), [])
        (edit,) = gh.made('pr', 'edit')
        self.assertEqual(edit[2], url)

    def test_another_repository_gets_no_label(self) -> None:
        from unittest import mock

        result = self.change_run(project='example/mason')
        gh = FakeGh()
        with mock.patch.object(results, 'skill_repositories', return_value={'example/mason'}):
            results.publish(result, 'pull-request', gh, repo=REPO)
        (call,) = gh.made('pr', 'create')
        self.assertEqual(call[call.index('--repo') + 1], 'example/mason')
        self.assertNotIn('--label', call)

    def test_only_the_projects_or_the_skills_repository(self) -> None:
        # A change naming any other repository (an agent's mistake, or worse) opens nothing.
        result = self.change_run(project='someone/else')
        gh = FakeGh()
        with self.assertRaisesRegex(results.ResultError, 'mason opens it nowhere else'):
            results.publish(result, 'pull-request', gh, repo=REPO)
        self.assertEqual((gh.made('pr', 'create'), self.pushed), ([], []))


class PushTests(unittest.TestCase):
    """How mason pushes a change's branch: its commit, from the run, never forced."""

    def setUp(self) -> None:
        from .test_projects import github_stand_in

        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.stand_in = github_stand_in(self.tmp / 'github', (REPO,))
        self.bare = self.tmp / 'github' / 'remote' / f'{REPO}.git'
        self.run_dir = paths.runs(REPO) / CHANGE['run']
        worktree = self.run_dir / 'worktree'
        subprocess.run(['git', 'clone', '-q', str(self.bare), str(worktree)], check=True)
        git = ['git', '-C', str(worktree), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
        (worktree / 'change.txt').write_text('upgrade\n')
        subprocess.run([*git, 'add', '.'], check=True)
        subprocess.run([*git, 'commit', '-q', '-m', 'Upgrade'], check=True)
        self.sha = subprocess.run(
            [*git, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True
        ).stdout.strip()
        self._saved = {k: os.environ.get(k) for k in self.stand_in}
        os.environ.update(self.stand_in)

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)

    def branch(self) -> str:
        return subprocess.run(
            ['git', '-C', str(self.bare), 'rev-parse', f'refs/heads/{CHANGE["branch"]}'],
            capture_output=True, text=True, check=False,
        ).stdout.strip()  # fmt: skip

    def test_the_commit_is_pushed_to_its_branch(self) -> None:
        results.push_branch(REPO, make(CHANGE, head_sha=self.sha), REPO)
        self.assertEqual(self.branch(), self.sha)
        results.push_branch(REPO, make(CHANGE, head_sha=self.sha), REPO)  # again: nothing to do

    def test_a_commit_the_run_never_made_is_refused(self) -> None:
        with self.assertRaisesRegex(results.ResultError, 'holds the commit'):
            results.push_branch(REPO, make(CHANGE, head_sha='e' * 40), REPO)
        self.assertEqual(self.branch(), f'refs/heads/{CHANGE["branch"]}')  # not made

    def test_a_branch_that_moved_on_is_never_overwritten(self) -> None:
        main = subprocess.run(
            ['git', '-C', str(self.bare), 'rev-parse', 'HEAD'], capture_output=True, text=True,
            check=True,
        ).stdout.strip()  # fmt: skip
        other = self.tmp / 'other'
        subprocess.run(['git', 'clone', '-q', str(self.bare), str(other)], check=True)
        git = ['git', '-C', str(other), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
        (other / 'theirs.txt').write_text('theirs\n')
        subprocess.run([*git, 'add', '.'], check=True)
        subprocess.run([*git, 'commit', '-q', '-m', 'Theirs'], check=True)
        subprocess.run(
            [*git, 'push', '-q', 'origin', f'HEAD:refs/heads/{CHANGE["branch"]}'], check=True
        )
        theirs = self.branch()
        self.assertNotEqual(theirs, main)
        with self.assertRaisesRegex(results.ResultError, 'git push of .* failed'):
            results.push_branch(REPO, make(CHANGE, head_sha=self.sha), REPO)
        self.assertEqual(self.branch(), theirs)


class DeclaredTests(unittest.TestCase):
    def test_a_workflow_that_keeps_a_result_says_where_it_goes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x' / 'SKILL.md'
            path.parent.mkdir()
            path.write_text(
                "---\nname: x\nmetadata:\n  mason-task: 'X'\n  mason-produces: 'finding/2'\n---\n"
            )
            with self.assertRaisesRegex(skills.SkillError, 'publish'):
                skills.read(path)
            (path.parent / 'settings.toml').write_text("[publish]\ntype = 'list'\n")
            with self.assertRaisesRegex(skills.SkillError, "type 'targets'"):
                skills.read(path)
            (path.parent / 'settings.toml').write_text(
                "[publish]\ntype = 'targets'\ndefault = []\n"
            )
            self.assertEqual(skills.read(path).workflow.produces, ('finding/2',))

    def test_every_workflow_keeps_a_result(self) -> None:
        root = Path(__file__).resolve().parent.parent / 'skills'
        for path in sorted(root.glob('*/SKILL.md')):
            skill = skills.read(path)
            if skill.workflow is None:
                continue
            with self.subTest(skill=skill.name):
                self.assertTrue(skill.workflow.produces)
                self.assertEqual(skill.settings.keys['publish'].kind, 'targets')


if __name__ == '__main__':
    unittest.main()
