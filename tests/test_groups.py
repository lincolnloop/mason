"""Projects named by group, with the repository as a setting (docs/design.md §8)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import credentials, inbox, paths, project, projects, results, run

from . import ROOT
from .test_projects import REPO, FakeGh, make_clone

SCRIPT = ROOT / 'bin' / 'artifact'
SHA = 'a' * 40


def write_settings(name: str, text: str) -> Path:
    path = paths.settings(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'version = 1\n{text}', encoding='utf-8')
    return path


class Clean(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        for home in (paths.config_home(), paths.cache_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(paths.data_home() / 'results', ignore_errors=True)

    def checkout(self, repo: str = REPO) -> Path:
        directory = self.tmp / 'checkout'
        make_clone(repo, directory)
        return directory


class PathTests(unittest.TestCase):
    def test_group_and_name(self) -> None:
        self.assertEqual(paths.settings('acme/app').parts[-2:], ('acme', 'app.toml'))
        self.assertEqual(paths.group_settings('acme').name, 'acme.toml')
        self.assertEqual(paths.group_settings('acme').parent.name, 'groups')

    def test_bad_names(self) -> None:
        for bad in ('acme', 'a/b/c', '../x', 'a b/c'):
            with self.assertRaisesRegex(ValueError, 'group/name'):
                paths.settings(bad)
        for bad in ('', '..', 'a/b', 'a b'):
            with self.assertRaisesRegex(ValueError, 'a group'):
                paths.group_settings(bad)


class NamedTests(Clean):
    def test_a_repository_no_project_names_is_a_project_of_its_name(self) -> None:
        self.assertEqual(project.named(self.checkout()), REPO)
        self.assertEqual(project.repo_of(REPO), REPO)

    def test_found_by_repository(self) -> None:
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        self.assertEqual(project.named(self.checkout()), 'client/app')
        self.assertEqual(project.repo_of('client/app'), REPO)

    def test_found_by_path_first(self) -> None:
        directory = self.checkout()
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        write_settings('mine/app', f"[repo]\nname = 'o/app'\npath = '{directory}'\n")
        self.assertEqual(project.named(directory), 'mine/app')

    def test_two_projects_claiming_one_repository_are_refused(self) -> None:
        write_settings('a/app', "[repo]\nname = 'o/app'\n")
        write_settings('b/app', "[repo]\nname = 'o/app'\n")
        with self.assertRaisesRegex(project.ConfigError, 'a/app and b/app'):
            project.named(self.checkout())

    def test_masons_clone_is_its_project(self) -> None:
        clone = paths.clone('client/app')
        make_clone(REPO, clone)
        self.assertEqual(project.named(clone), 'client/app')

    def test_no_remote(self) -> None:
        directory = self.tmp / 'bare'
        subprocess.run(['git', 'init', '-q', str(directory)], check=True)
        self.assertIsNone(project.named(directory))

    def test_an_unreadable_settings_file_is_skipped(self) -> None:
        broken = paths.settings('x/broken')
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text('not toml [', encoding='utf-8')
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        self.assertEqual(project.named(self.checkout()), 'client/app')

    def test_settings_are_read_from_the_projects_file(self) -> None:
        write_settings('client/app', "[repo]\nname = 'o/app'\n\n[limits]\nopen_agent_prs = 7\n")
        resolved = project.resolve(self.checkout())
        self.assertEqual(resolved.file_path, paths.settings('client/app'))
        self.assertEqual(resolved.config['limits']['open_agent_prs'], 7)
        self.assertEqual(resolved.config['repo']['name'], REPO)

    def test_path_must_be_a_string(self) -> None:
        errors = project.check({'repo': {'path': 3}})
        self.assertTrue(any(e.startswith('$.repo.path') for e in errors), errors)


class AddTests(Clean):
    def plan(self, name: str | None = None):
        return projects.plan(REPO, ['code-review'], FakeGh(), clone=make_clone, name=name)

    def test_add_as_another_name(self) -> None:
        plan = self.plan('client/app')
        self.assertEqual(plan.clone, paths.clone('client/app'))
        self.assertEqual(plan.settings, paths.settings('client/app'))
        self.assertIn('client/app (repository o/app)', plan.describe())
        self.assertIn('name = "o/app"', plan.settings_text)  # written, not commented out
        self.assertNotIn('# name = "o/app"', plan.settings_text)
        self.assertIn('Added client/app', projects.apply(plan, FakeGh()))
        self.assertEqual(project.repo_of('client/app'), REPO)
        listed = projects.render_list(projects.entries())
        self.assertIn('client/app (active, repository o/app)', listed)

    def test_a_repository_belongs_to_one_project(self) -> None:
        projects.apply(self.plan('client/app'), FakeGh())
        with self.assertRaisesRegex(projects.ProjectError, 'already the repository of client/app'):
            self.plan('other/app')

    def test_bad_names(self) -> None:
        with self.assertRaisesRegex(projects.ProjectError, 'group/name'):
            self.plan('no-group')
        with self.assertRaisesRegex(projects.ProjectError, 'owner/name'):
            projects.plan('no-owner', ['code-review'], FakeGh(), clone=make_clone, name='a/b')


class RunRecordTests(Clean):
    def test_the_name_is_kept_locally_and_not_published(self) -> None:
        directory, record = run.start(
            self.tmp / 'runs', 'dependency-report', REPO, SHA, env={}, login='me',
            name='client/app',
        )  # fmt: skip
        self.assertEqual(record['project'], REPO)
        self.assertEqual(record['mason_project'], 'client/app')
        self.assertEqual(run.validate(record), [])
        self.assertNotIn('mason_project', run.published(record, 'issue_opened'))
        self.assertNotIn('host', run.published(record, 'issue_opened'))

    def test_not_recorded_when_it_is_the_repository(self) -> None:
        _, record = run.start(
            self.tmp / 'runs', 'dependency-report', REPO, SHA, env={}, login='me', name=REPO
        )
        self.assertNotIn('mason_project', record)

    def test_malformed_name(self) -> None:
        _, record = run.start(self.tmp / 'runs', 'dependency-report', REPO, SHA, env={})
        errors = run.validate({**record, 'mason_project': 'no-group'})
        self.assertTrue(any(e.startswith('$.mason_project') for e in errors), errors)


class ResultTests(Clean):
    def saved(self) -> results.Result:
        directory, _ = run.start(
            self.tmp / 'runs', 'dependency-report', REPO, SHA, env={}, login='me',
            name='client/app',
        )  # fmt: skip
        body = self.tmp / 'body.md'
        body.write_text('# Report\n', encoding='utf-8')
        path = results.save(directory / 'run.json', '2026-11', [body], body, 'Report')
        self.assertEqual(path, paths.results('client/app') / 'dependency-report' / '2026-11')
        return results.load('client/app', 'dependency-report', '2026-11')

    def test_saved_under_the_project_and_published_to_its_repository(self) -> None:
        result = self.saved()
        calls: list[tuple[str, ...]] = []

        def gh(*args: str) -> str:
            calls.append(args)
            return '[]' if args[1] == 'list' else 'https://github.com/o/app/issues/1\n'

        results.publish(result, 'issue', gh)
        self.assertTrue(all(call[call.index('--repo') + 1] == REPO for call in calls), calls)
        results.publish(result, 'issue', gh, repo='o/moved')
        self.assertEqual(calls[-1][calls[-1].index('--repo') + 1], 'o/moved')


class CredentialTests(Clean):
    def test_group_settings_and_the_old_owners_file(self) -> None:
        old = paths.config_home() / 'owners' / 'client.toml'
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text("[credentials]\ngit_name = 'old'\n", encoding='utf-8')
        self.assertEqual(credentials.load('client/app').get('git_name'), 'old')
        new = paths.group_settings('client')
        new.parent.mkdir(parents=True, exist_ok=True)
        new.write_text("[credentials]\ngit_name = 'group'\n", encoding='utf-8')
        self.assertEqual(credentials.load('client/app').get('git_name'), 'group')
        write_settings('client/app', "[credentials]\ngit_name = 'project'\n")
        self.assertEqual(credentials.load('client/app').get('git_name'), 'project')


class InboxTests(Clean):
    def test_github_items_come_from_the_projects_repository(self) -> None:
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        seen: list[list[str]] = []

        def gh(args):
            seen.append(list(args))
            return 0, '[]', ''

        inbox.collect(['client/app'], gh, env=dict(os.environ))
        self.assertTrue(seen)
        self.assertTrue(all(args[args.index('--repo') + 1] == REPO for args in seen), seen)


class CliTests(Clean):
    def mason(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, cwd=cwd,
        )  # fmt: skip

    def test_project_and_the_old_repo_option(self) -> None:
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        result = self.mason('results', '--project', 'client/app')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('--repo is now --project', result.stderr)
        result = self.mason('results', '--repo', 'client/app')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--repo is now --project', result.stderr)

    def test_run_start_records_the_project(self) -> None:
        directory = self.checkout()
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        result = self.mason('run-start', str(directory), 'dependency-report', cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        started = json.loads(result.stdout)
        self.assertTrue(Path(started['dir']).is_relative_to(paths.runs('client/app')))
        record = json.loads((Path(started['dir']) / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual((record['project'], record['mason_project']), (REPO, 'client/app'))

    def test_run_by_name_uses_the_projects_clone(self) -> None:
        write_settings('client/app', "[repo]\nname = 'o/app'\n")
        result = self.mason('run', 'dependency-report', '--project', 'client/app', '--dry-run')
        self.assertIn(f'cd {paths.clone("client/app")}', result.stdout, result.stderr)


if __name__ == '__main__':
    unittest.main()
