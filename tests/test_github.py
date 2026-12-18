"""What a session may change on GitHub through mason (github.py), and the settings checks that keep
a project from acting on another's repository (project.consistency, project add --identity)."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import credentials, github, paths, project, projects

from . import ROOT
from .identity import give, give_all
from .test_projects import make_clone

REPO = 'o/app'


class LabelTests(unittest.TestCase):
    """A run of a workflow whose copies carry the `automation` label waits for the label, so its
    skill needn't look for it: mason makes it with `project add`, and checks it before a run."""

    def setUp(self) -> None:
        from unittest import mock

        from artifacts import cli

        give_all()
        self.cli = cli
        self.asked: list[list[str]] = []
        self.labels = '[{"name": "automation"}]'
        self.status = 0

        def gh(args: list[str], project: str | None = None) -> tuple[int, str, str]:
            self.asked.append(args)
            return self.status, self.labels, 'HTTP 401' if self.status else ''

        patcher = mock.patch.object(projects, 'gh', gh)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, paths.config_home(), True)

    def settings(self, text: str) -> None:
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('version = 2\n' + text, encoding='utf-8')

    def test_a_workflow_that_opens_issues_or_pull_requests_needs_it(self) -> None:
        self.settings("[example-change]\npublish = ['pull-request']\n")
        self.assertIsNone(self.cli._label_missing(REPO, REPO, 'example-change'))
        self.assertEqual(self.asked[0][:4], ['label', 'list', '--repo', REPO])
        self.labels = '[]'
        problem = self.cli._label_missing(REPO, REPO, 'example-change')
        self.assertIn('o/app has no `automation` label', problem)
        self.assertIn('mason doctor --project o/app', problem)
        self.status = 1
        self.assertIn(
            "can't read o/app's labels: HTTP 401",
            self.cli._label_missing(REPO, REPO, 'example-change'),
        )

    def test_others_dont_ask(self) -> None:
        self.settings("[example-report]\npublish = ['discussion:General', 'file:x.md']\n")
        self.assertIsNone(self.cli._label_missing(REPO, REPO, 'example-report'))
        self.assertEqual(self.asked, [])


class MasonsPrTests(unittest.TestCase):
    def gh(self, labels: list[str], state: str = 'OPEN'):
        def run(*args: str) -> str:
            self.assertEqual(args[:4], ('pr', 'view', '7', '--repo'))
            data = {'number': 7, 'state': state, 'url': 'u7'}
            return json.dumps(data | {'labels': [{'name': name} for name in labels]})

        return run

    def test_only_an_open_pull_request_mason_opened(self) -> None:
        self.assertEqual(github.masons_pr(self.gh(['automation']), REPO, 7)['url'], 'u7')
        with self.assertRaisesRegex(github.GitHubError, 'not a pull request mason opened'):
            github.masons_pr(self.gh(['bug']), REPO, 7)
        with self.assertRaisesRegex(github.GitHubError, 'is not open'):
            github.masons_pr(self.gh(['automation'], 'MERGED'), REPO, 7)
        with self.assertRaisesRegex(github.GitHubError, 'not a pull request number'):
            github.masons_pr(self.gh([]), REPO, 0)


FAKE_GH = """#!/bin/sh
echo "$GH_TOKEN|$GH_REPO|$*" >> "{record}"
case "$1 $2" in
  "pr view") echo '{{"number": 7, "state": "OPEN", "url": "u7", "labels": [{{"name": "{label}"}}]}}' ;;
  *) echo "read it" ;;
esac
"""


class CliTests(unittest.TestCase):
    """`mason pr`, as a session calls it: with no token of its own."""

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.record = self.tmp / 'calls'
        self.fake('automation')
        env = {k: v for k, v in os.environ.items() if k not in credentials.GITHUB_VARIABLES}
        self.env = dict(env, PATH=f'{self.tmp}:{os.environ["PATH"]}')
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('version = 2\n', encoding='utf-8')

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def fake(self, label: str) -> None:
        fake = self.tmp / 'gh'
        fake.write_text(FAKE_GH.format(record=self.record, label=label))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)

    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
            capture_output=True, text=True, env=self.env, check=False,
        )  # fmt: skip

    def calls(self) -> list[str]:
        return self.record.read_text().splitlines() if self.record.exists() else []

    def test_a_project_whose_group_names_no_identity_acts_on_nothing(self) -> None:
        give('o', 'gh:someone').unlink()
        result = self.mason('pr', 'close', '7', '--project', REPO, '--comment', 'x')
        self.assertEqual(result.returncode, 1)
        self.assertIn('no GitHub identity for group o', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_reading_github_is_not_masons(self) -> None:
        # A session reads GitHub through its pack's commands, not a general one of mason's.
        result = self.mason('gh', '--project', REPO, 'issue', 'list')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_comment_and_close_masons_own(self) -> None:
        body = self.tmp / 'comment.md'
        body.write_text('Superseded by #8.\n')
        result = self.mason('pr', 'comment', '7', '--project', REPO, '--body-file', str(body))
        self.assertEqual(result.stdout, 'commented on u7\n', result.stderr)
        result = self.mason('pr', 'close', '7', '--project', REPO, '--comment', 'Superseded')
        self.assertEqual(result.stdout, 'closed u7\n', result.stderr)
        made = [call.split('|')[2] for call in self.calls()]
        self.assertIn(f'pr comment 7 --repo {REPO} --body-file {body}', made)
        self.assertIn(f'pr close 7 --repo {REPO} --comment Superseded', made)

    def test_anyone_elses_pull_request_is_refused(self) -> None:
        self.fake('dependencies')
        result = self.mason('pr', 'close', '7', '--project', REPO, '--comment', 'x')
        self.assertEqual(result.returncode, 1)
        self.assertIn('not a pull request mason opened', result.stderr)
        self.assertFalse([c for c in self.calls() if '|pr close' in c])
        empty = self.tmp / 'empty.md'
        empty.write_text('  \n')
        self.fake('automation')
        result = self.mason('pr', 'comment', '7', '--project', REPO, '--body-file', str(empty))
        self.assertIn('is empty', result.stderr)


class ConsistencyTests(unittest.TestCase):
    """What would make a project act on another's repository, most likely a copied file."""

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.cache_home()):
            shutil.rmtree(home, ignore_errors=True)

    def settings(self, name: str, text: str = '') -> None:
        path = paths.settings(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'version = 2\n{text}', encoding='utf-8')

    def test_nothing_disagrees(self) -> None:
        self.settings('client/app', "[repo]\nname = 'o/app'\n")
        make_clone('o/app', paths.clone('client/app'))
        self.assertEqual(project.consistency('client/app'), [])

    def test_two_projects_naming_one_repository(self) -> None:
        self.settings('client/app', "[repo]\nname = 'o/app'\n")
        self.settings('acme/app', "[repo]\nname = 'o/app'\n")
        (problem,) = project.consistency('acme/app')
        self.assertIn('also the repository of client/app', problem)

    def test_a_checkout_of_another_repository(self) -> None:
        checkout = self.tmp / 'checkout'
        make_clone('o/other', checkout)
        self.settings('client/app', f"[repo]\nname = 'o/app'\npath = '{checkout}'\n")
        (problem,) = project.consistency('client/app')
        self.assertIn(f'{checkout} is a checkout of o/other, but client/app is o/app', problem)

    def test_a_run_is_refused_when_they_disagree(self) -> None:
        self.settings('client/app', "[repo]\nname = 'o/app'\n")
        self.settings('acme/app', "[repo]\nname = 'o/app'\n")
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'run', 'dependency-report',
             '--project', 'acme/app', '--dry-run'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertEqual(result.returncode, 1)
        self.assertIn('also the repository of client/app', result.stderr)
        self.assertIn('dependency-report not started', result.stderr)


class IdentityTests(unittest.TestCase):
    """`mason project add --identity`: naming who a new group's projects act as."""

    def tearDown(self) -> None:
        shutil.rmtree(paths.config_home(), ignore_errors=True)
        credentials.forget()

    def test_set_once(self) -> None:
        path = paths.group_settings('acme')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[publish]\nfolder = '~/Reports/acme'\n", encoding='utf-8')
        self.assertEqual(projects.set_identity('acme', 'gh:acme-bot'), path)
        credentials.forget()
        self.assertEqual(credentials.load('acme/app').github, 'gh:acme-bot')
        self.assertIn("folder = '~/Reports/acme'", path.read_text())  # kept
        self.assertEqual(projects.set_identity('acme', 'gh:acme-bot'), path)  # the same: fine
        with self.assertRaisesRegex(projects.ProjectError, 'already acts as gh:acme-bot'):
            projects.set_identity('acme', 'gh:someone-else')

    def test_a_bad_source_is_refused(self) -> None:
        for bad in ('env:GH_TOKEN', 'acme-bot', 'ghp_pastedtoken'):
            with self.subTest(bad=bad), self.assertRaisesRegex(projects.ProjectError, '--identity'):
                projects.set_identity('acme', bad)
        self.assertFalse(paths.group_settings('acme').exists())

    def test_project_add_needs_one(self) -> None:
        def mason(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'project', 'add', *args],
                capture_output=True, text=True, check=False,
            )  # fmt: skip

        result = mason('acme/app', '--workflow', 'code-review', '--yes')
        self.assertEqual(result.returncode, 1)
        self.assertIn('group acme names no GitHub identity', result.stderr)
        result = mason('acme/app', '--workflow', 'code-review', '--dry-run', '--identity', 'gh:x')
        self.assertIn('Would set group acme to act as gh:x', result.stderr)
        self.assertFalse(paths.group_settings('acme').exists())


if __name__ == '__main__':
    unittest.main()
